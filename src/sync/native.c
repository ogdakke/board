#define _GNU_SOURCE
#include <curl/curl.h>
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/hmac.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>

/* Sync provider transport and webhook crypto. Every provider request is an
 * explicit HTTPS call (or loopback HTTP for operator-side fixture servers);
 * redirects are refused and credentials live only in request headers. */
struct sync_buf {
    unsigned char *data;
    size_t length, capacity, limit;
    int overflow;
};

static char *sync_string(const unsigned char *p, size_t n) {
    return n && !memchr(p, 0, n) ? strndup((const char *)p, n) : NULL;
}

static size_t sync_append(char *p, size_t size, size_t count, void *ctx) {
    struct sync_buf *b = ctx;
    size_t n = size * count;
    if (n > b->limit - b->length) { b->overflow = 1; return 0; }
    if (n > b->capacity - b->length) {
        size_t cap = b->capacity ? 2 * b->capacity : 4096;
        if (cap < b->length + n) cap = b->length + n;
        if (cap > b->limit) cap = b->limit;
        void *next = realloc(b->data, cap);
        if (!next) return 0;
        b->data = next;
        b->capacity = cap;
    }
    if (n) memcpy(b->data + b->length, p, n);
    b->length += n;
    return n;
}

static int sync_loopback_host(const char *host) {
    return !strcasecmp(host, "localhost") || !strcmp(host, "127.0.0.1") ||
           !strcmp(host, "[::1]") || !strcmp(host, "::1");
}

static int sync_url_allowed(const char *url) {
    if (!strncmp(url, "https://", 8)) return 8;
    if (!strncmp(url, "http://", 7)) {
        const char *h = url + 7;
        const char *end = h;
        while (*end && *end != '/' && *end != ':' && *end != '?' && *end != '#') end++;
        size_t n = (size_t)(end - h);
        char host[128];
        if (n == 0 || n >= sizeof host) return 0;
        memcpy(host, h, n);
        host[n] = 0;
        return sync_loopback_host(host) ? 7 : 0;
    }
    return 0;
}

/* Header block is CRLF-separated "Name: value" lines. */
static int sync_headers(const unsigned char *p, size_t n, struct curl_slist **list) {
    while (n) {
        const unsigned char *end = memchr(p, '\n', n);
        size_t len = end ? (size_t)(end - p) : n;
        if (len && p[len - 1] == '\r') len--;
        if (len && memchr(p, 0, len)) return -1;
        if (len) {
            char *line = strndup((const char *)p, len);
            if (!line) return -1;
            struct curl_slist *next = curl_slist_append(*list, line);
            free(line);
            if (!next) return -1;
            *list = next;
        }
        if (!end) break;
        n -= (size_t)(end - p) + 1;
        p = end + 1;
    }
    struct curl_slist *next = curl_slist_append(*list, "Expect:");
    if (!next) return -1;
    *list = next;
    return 0;
}

/* 0 ok; 1 transport/HTTP error; 2 response exceeded limit; 3 invalid input. */
int32_t plasma_sync_http(const unsigned char *url, uint64_t url_len,
        const unsigned char *method, uint64_t method_len,
        const unsigned char *fields, uint64_t fields_len,
        const unsigned char *body, uint64_t body_len, uint64_t limit,
        uint64_t timeout_ms, int32_t *status, uint64_t *frame, uint64_t *length) {
    if (status) *status = 0;
    if (frame) *frame = 0;
    if (length) *length = 0;
    if (!url || !method || !status || !frame || !length || !url_len || !method_len ||
        url_len > 4096 || method_len > 16 || limit == 0 || limit > 16u * 1024u * 1024u)
        return 3;
    char *target = sync_string(url, url_len);
    char *verb = sync_string(method, method_len);
    if (!target || !verb) { free(target); free(verb); return 3; }
    int kind = sync_url_allowed(target);
    if (!kind) { free(target); free(verb); return 3; }
    CURL *curl = curl_easy_init();
    struct curl_slist *list = NULL;
    struct sync_buf b = {.limit = limit};
    int result = 1;
    if (!curl || sync_headers(fields, fields_len, &list)) goto done;
#define SET(k, v) if (curl_easy_setopt(curl, CURLOPT_##k, v) != CURLE_OK) goto done
    SET(URL, target);
#if LIBCURL_VERSION_NUM >= 0x075500
    SET(PROTOCOLS_STR, kind == 8 ? "https" : "http");
#else
    SET(PROTOCOLS, kind == 8 ? (long)CURLPROTO_HTTPS : (long)CURLPROTO_HTTP);
#endif
    SET(FOLLOWLOCATION, 0L);
    SET(PROXY, "");
    SET(SSL_VERIFYPEER, 1L);
    SET(SSL_VERIFYHOST, 2L);
    SET(NOSIGNAL, 1L);
    SET(CONNECTTIMEOUT_MS, 10000L);
    SET(TIMEOUT_MS, (long)(timeout_ms ? timeout_ms : 30000u));
    SET(CUSTOMREQUEST, verb);
    SET(HTTPHEADER, list);
    SET(WRITEFUNCTION, sync_append);
    SET(WRITEDATA, &b);
    if (strcmp(verb, "GET") && strcmp(verb, "HEAD")) {
        SET(POSTFIELDS, body_len ? (const char *)body : "");
        SET(POSTFIELDSIZE_LARGE, (curl_off_t)body_len);
    }
#undef SET
    CURLcode outcome = curl_easy_perform(curl);
    long code = 0;
    if (curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &code) != CURLE_OK) goto done;
    if (outcome != CURLE_OK) { result = b.overflow ? 2 : 1; goto done; }
    if (b.overflow) { result = 2; goto done; }
    *status = (int32_t)code;
    *frame = (uint64_t)(uintptr_t)b.data;
    *length = b.length;
    b.data = NULL;
    result = 0;
done:
    free(b.data);
    curl_slist_free_all(list);
    curl_easy_cleanup(curl);
    free(target);
    free(verb);
    return result;
}

void plasma_sync_free(uint64_t frame) { free((void *)(uintptr_t)frame); }

int32_t plasma_sync_copy(uint64_t frame, unsigned char *out, uint64_t n) {
    if (n) memcpy(out, (const void *)(uintptr_t)frame, n);
    return 0;
}

/* Constant-time HMAC-SHA256 check against 64 hex characters (case-insensitive). */
int32_t plasma_sync_hmac_verify(const unsigned char *key, uint64_t key_len,
        const unsigned char *msg, uint64_t msg_len,
        const unsigned char *sig, uint64_t sig_len) {
    if (!key || !msg || !sig || !key_len || key_len > 4096 || msg_len > 16u * 1024u * 1024u || sig_len != 64)
        return 0;
    unsigned char raw[32];
    unsigned int raw_n = 0;
    if (!HMAC(EVP_sha256(), key, (int)key_len, msg, (size_t)msg_len, raw, &raw_n) || raw_n != 32)
        return 0;
    static const char *hex = "0123456789abcdef";
    unsigned char expect[64];
    for (int i = 0; i < 32; i++) {
        expect[i * 2] = (unsigned char)hex[raw[i] >> 4];
        expect[i * 2 + 1] = (unsigned char)hex[raw[i] & 15];
    }
    int same = 1;
    for (int i = 0; i < 64; i++) {
        unsigned char c = sig[i];
        if (c >= 'A' && c <= 'F') c = (unsigned char)(c + 32);
        same &= (expect[i] == c);
    }
    OPENSSL_cleanse(raw, sizeof raw);
    return same;
}

uint64_t plasma_sync_now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_REALTIME, &ts) != 0) return 0;
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}

/* Copies the configured provider JSON environment value into an owned frame.
 * Returns 0 found, 1 absent, 2 invalid/too large. */
int32_t plasma_sync_getenv(const unsigned char *name, uint64_t name_len,
        uint64_t *frame, uint64_t *length) {
    if (frame) *frame = 0;
    if (length) *length = 0;
    if (!name || !name_len || name_len > 128 || !frame || !length) return 2;
    char *key = sync_string(name, name_len);
    if (!key) return 2;
    const char *value = getenv(key);
    free(key);
    if (!value) return 1;
    size_t n = strlen(value);
    if (n == 0 || n > 1048576u) return 2;
    unsigned char *copy = malloc(n);
    if (!copy) return 2;
    memcpy(copy, value, n);
    *frame = (uint64_t)(uintptr_t)copy;
    *length = (uint64_t)n;
    return 0;
}

void plasma_sync_sleep_ms(uint64_t ms) {
    if (ms > 5000u) ms = 5000u;
    struct timespec ts;
    ts.tv_sec = (time_t)(ms / 1000u);
    ts.tv_nsec = (long)((ms % 1000u) * 1000000u);
    while (nanosleep(&ts, &ts) != 0) {}
}
