#define _GNU_SOURCE
#include <curl/curl.h>
#include <errno.h>
#include <fcntl.h>
#include <openssl/rand.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

struct buffer {
    unsigned char *data;
    size_t length, capacity, limit;
    int overflow;
    int json, session, retry, challenge;
    const char *challenge_metadata;
};

static char *string(const unsigned char *p, size_t n) {
    return n && !memchr(p, 0, n) ? strndup((const char *)p, n) : NULL;
}

static size_t append(char *p, size_t size, size_t count, void *ctx) {
    struct buffer *b = ctx;
    size_t n = size * count;
    if (n > b->limit - b->length) {
        b->overflow = 1;
        return 0;
    }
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

static size_t header(char *p, size_t size, size_t count, void *ctx) {
    struct buffer *b = ctx;
    size_t n = size * count;
    if (n >= 5 && !memcmp(p, "HTTP/", 5)) {
        b->json = b->session = b->retry = b->challenge = 0;
        return n;
    }
    char *colon = memchr(p, ':', n);
    if (!colon) return n;
    size_t key = colon - p;
    const char *v = colon + 1, *end = p + n;
    while (v < end && (*v == ' ' || *v == '\t')) v++;
    while (end > v && strchr(" \t\r\n", end[-1])) end--;
    if (key == 12 && !strncasecmp(p, "Content-Type", key)) {
        const char *semi = memchr(v, ';', end - v);
        if (!semi) semi = end;
        while (semi > v && semi[-1] == ' ') semi--;
        b->json = (semi - v == 16 && !strncasecmp(v, "application/json", 16));
    } else if (key == 14 && !strncasecmp(p, "Mcp-Session-Id", key)) {
        b->session = 1;
    } else if (key == 11 && !strncasecmp(p, "Retry-After", key) &&
               end > v && end - v <= 4 && *v != '0') {
        int seconds = 0;
        for (; v < end && *v >= '0' && *v <= '9'; v++) seconds = seconds * 10 + *v - '0';
        if (v == end) b->retry = seconds;
    } else if (key == 16 && !strncasecmp(p, "WWW-Authenticate", key) &&
               end - v > 7 && !strncasecmp(v, "Bearer ", 7) && b->challenge_metadata) {
        b->challenge = memmem(v, end - v, b->challenge_metadata, strlen(b->challenge_metadata)) != NULL;
    }
    return n;
}

static int headers(const unsigned char *p, size_t n, struct curl_slist **list) {
    while (n) {
        const unsigned char *end = memchr(p, '\n', n);
        size_t len = end ? (size_t)(end - p) : n;
        if (memchr(p, '\r', len)) return -1;
        char *line = string(p, len);
        if (!line) return -1;
        struct curl_slist *next = curl_slist_append(*list, line);
        free(line);
        if (!next) return -1;
        *list = next;
        if (!end) break;
        n -= len + 1;
        p = end + 1;
    }
    struct curl_slist *next = curl_slist_append(*list, "Expect:");
    if (!next) return -1;
    *list = next;
    return 0;
}

static pthread_once_t curl_once = PTHREAD_ONCE_INIT;

static void curl_init_once(void) { curl_global_init(CURL_GLOBAL_DEFAULT); }

int32_t plasma_cli_http(const unsigned char *url, uint64_t url_len,
        const unsigned char *method, uint64_t method_len,
        const unsigned char *fields, uint64_t fields_len,
        const unsigned char *body, uint64_t body_len, uint64_t limit,
        uint64_t timeout, int32_t *status, int32_t *flags, int32_t *retry,
        uint64_t *frame, uint64_t *length) {
    pthread_once(&curl_once, curl_init_once);
    char *target = string(url, url_len), *verb = string(method, method_len);
    CURL *curl = curl_easy_init();
    struct curl_slist *list = NULL;
    struct buffer b = {.limit = limit};
    int result = 1;
    char *metadata = NULL;
    if (!target || !verb || !curl || headers(fields, fields_len, &list)) goto done;
    if (url_len > 4 && !strcmp(target + url_len - 4, "/mcp")) {
        int len = asprintf(&metadata,
            "resource_metadata=\"%.*s/.well-known/oauth-protected-resource/mcp\"",
            (int)url_len - 4, target);
        if (len < 0) goto done;
        b.challenge_metadata = metadata;
    }
#define SET(k, v) if (curl_easy_setopt(curl, CURLOPT_##k, v) != CURLE_OK) goto done
    SET(URL, target);
#if LIBCURL_VERSION_NUM >= 0x075500
    SET(PROTOCOLS_STR, "https,http");
#else
    SET(PROTOCOLS, (long)(CURLPROTO_HTTPS | CURLPROTO_HTTP));
#endif
    SET(FOLLOWLOCATION, 0L);
    SET(PROXY, "");
    SET(SSL_VERIFYPEER, 1L);
    SET(SSL_VERIFYHOST, 2L);
    SET(NOSIGNAL, 1L);
    SET(CONNECTTIMEOUT_MS, 10000L);
    SET(TIMEOUT_MS, (long)timeout);
    SET(CUSTOMREQUEST, verb);
    SET(HTTPHEADER, list);
    SET(WRITEFUNCTION, append);
    SET(WRITEDATA, &b);
    SET(HEADERFUNCTION, header);
    SET(HEADERDATA, &b);
    if (strcmp(verb, "GET")) {
        SET(POSTFIELDS, body_len ? (const char *)body : "");
        SET(POSTFIELDSIZE_LARGE, (curl_off_t)body_len);
    }
#undef SET
    CURLcode outcome = curl_easy_perform(curl);
    long code = 0;
    if (curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &code) != CURLE_OK) goto done;
    if (outcome != CURLE_OK && !(b.overflow && code >= 300)) {
        result = b.overflow ? 2 : 1;
        goto done;
    }
    *status = (int32_t)code;
    *flags = b.json + 2 * b.session + 4 * b.challenge;
    *retry = b.retry;
    *frame = (uintptr_t)b.data;
    *length = b.length;
    b.data = NULL;
    result = 0;
done:
    free(b.data);
    curl_slist_free_all(list);
    curl_easy_cleanup(curl);
    free(metadata);
    free(target);
    free(verb);
    return result;
}

void plasma_cli_free(uint64_t frame) { free((void *)(uintptr_t)frame); }

struct pending_request {
    unsigned char *url, *method, *fields, *body;
    uint64_t url_len, method_len, fields_len, body_len, limit, timeout;
    pthread_t thread;
    pthread_mutex_t lock;
    CURLM *multi;
    int pipefd[2];
    atomic_int cancel;
    int result;
    int32_t status, flags, retry;
    uint64_t frame, length;
};

static unsigned char *copy_bytes(const unsigned char *p, uint64_t n) {
    unsigned char *out = malloc((size_t)n + 1);
    if (!out) return NULL;
    if (n) memcpy(out, p, n);
    out[n] = 0;
    return out;
}

static int set_nonblock_cloexec(int fd) {
    int fl = fcntl(fd, F_GETFL, 0);
    if (fl < 0 || fcntl(fd, F_SETFL, fl | O_NONBLOCK) < 0) return -1;
    int fdt = fcntl(fd, F_GETFD, 0);
    if (fdt < 0 || fcntl(fd, F_SETFD, fdt | FD_CLOEXEC) < 0) return -1;
    return 0;
}

static void *pending_run(void *ctx) {
    struct pending_request *pr = ctx;
    CURL *curl = NULL;
    CURLM *multi = pr->multi;
    struct curl_slist *list = NULL;
    struct buffer b = {.limit = pr->limit};
    char *target = NULL, *verb = NULL, *metadata = NULL;
    int rc = 1;
    if (atomic_load_explicit(&pr->cancel, memory_order_relaxed)) { rc = 3; goto done; }
    curl = curl_easy_init();
    target = string(pr->url, pr->url_len);
    verb = string(pr->method, pr->method_len);
    if (!curl || !multi || !target || !verb || headers(pr->fields, pr->fields_len, &list)) goto done;
    if (pr->url_len > 4 && !memcmp(target + pr->url_len - 4, "/mcp", 4)) {
        int len = asprintf(&metadata,
            "resource_metadata=\"%.*s/.well-known/oauth-protected-resource/mcp\"",
            (int)pr->url_len - 4, target);
        if (len < 0) goto done;
        b.challenge_metadata = metadata;
    }
#define SET(k, v) if (curl_easy_setopt(curl, CURLOPT_##k, v) != CURLE_OK) goto done
    SET(URL, target);
#if LIBCURL_VERSION_NUM >= 0x075500
    SET(PROTOCOLS_STR, "https,http");
#else
    SET(PROTOCOLS, (long)(CURLPROTO_HTTPS | CURLPROTO_HTTP));
#endif
    SET(FOLLOWLOCATION, 0L);
    SET(PROXY, "");
    SET(SSL_VERIFYPEER, 1L);
    SET(SSL_VERIFYHOST, 2L);
    SET(NOSIGNAL, 1L);
    SET(CONNECTTIMEOUT_MS, 10000L);
    SET(TIMEOUT_MS, (long)pr->timeout);
    SET(CUSTOMREQUEST, verb);
    SET(HTTPHEADER, list);
    SET(WRITEFUNCTION, append);
    SET(WRITEDATA, &b);
    SET(HEADERFUNCTION, header);
    SET(HEADERDATA, &b);
    if (strcmp(verb, "GET")) {
        SET(POSTFIELDS, pr->body_len ? (const char *)pr->body : "");
        SET(POSTFIELDSIZE_LARGE, (curl_off_t)pr->body_len);
    }
#undef SET
    if (curl_multi_add_handle(multi, curl) != CURLM_OK) goto done;
    int running = 0;
    for (;;) {
        CURLMcode mc = curl_multi_perform(multi, &running);
        if (mc != CURLM_OK) goto done;
        if (atomic_load_explicit(&pr->cancel, memory_order_relaxed)) { rc = 3; goto done; }
        if (!running) break;
#if LIBCURL_VERSION_NUM >= 0x074400
        mc = curl_multi_poll(multi, NULL, 0, 60000, NULL);
#else
        mc = curl_multi_poll(multi, NULL, 0, 50, NULL);
#endif
        if (mc != CURLM_OK) goto done;
        if (atomic_load_explicit(&pr->cancel, memory_order_relaxed)) { rc = 3; goto done; }
    }
    CURLcode outcome = CURLE_OK;
    int found = 0, queued = 0;
    CURLMsg *msg;
    while ((msg = curl_multi_info_read(multi, &queued))) {
        if (msg->msg == CURLMSG_DONE && msg->easy_handle == curl) {
            outcome = msg->data.result;
            found = 1;
        }
    }
    long code = 0;
    if (!found || curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &code) != CURLE_OK) goto done;
    if (outcome != CURLE_OK && !(b.overflow && code >= 300)) {
        rc = b.overflow ? 2 : 1;
        goto done;
    }
    pr->status = (int32_t)code;
    pr->flags = b.json + 2 * b.session + 4 * b.challenge;
    pr->retry = b.retry;
    pr->frame = (uintptr_t)b.data;
    pr->length = b.length;
    b.data = NULL;
    rc = 0;
done:
    pthread_mutex_lock(&pr->lock);
    CURLM *owned = pr->multi;
    pr->multi = NULL;
    pthread_mutex_unlock(&pr->lock);
    if (owned && curl) curl_multi_remove_handle(owned, curl);
    if (curl) curl_easy_cleanup(curl);
    if (owned) curl_multi_cleanup(owned);
    curl_slist_free_all(list);
    free(b.data);
    free(metadata);
    free(target);
    free(verb);
    pr->result = rc;
    char done = 1;
    ssize_t wrote;
    do { wrote = write(pr->pipefd[1], &done, 1); } while (wrote < 0 && errno == EINTR);
    return NULL;
}

int32_t plasma_cli_http_start(const unsigned char *url, uint64_t url_len,
        const unsigned char *method, uint64_t method_len,
        const unsigned char *fields, uint64_t fields_len,
        const unsigned char *body, uint64_t body_len, uint64_t limit,
        uint64_t timeout, uint64_t *handle) {
    if (!handle) return 1;
    *handle = 0;
    pthread_once(&curl_once, curl_init_once);
    struct pending_request *pr = calloc(1, sizeof *pr);
    if (!pr) return 1;
    pr->pipefd[0] = pr->pipefd[1] = -1;
    pr->url = copy_bytes(url, url_len);
    pr->method = copy_bytes(method, method_len);
    pr->fields = copy_bytes(fields, fields_len);
    pr->body = copy_bytes(body, body_len);
    if (!pr->url || !pr->method || !pr->fields || !pr->body) {
        free(pr->url); free(pr->method); free(pr->fields); free(pr->body); free(pr);
        return 1;
    }
    pr->url_len = url_len; pr->method_len = method_len;
    pr->fields_len = fields_len; pr->body_len = body_len;
    pr->limit = limit; pr->timeout = timeout;
    atomic_init(&pr->cancel, 0);
    if (pthread_mutex_init(&pr->lock, NULL) != 0) {
        free(pr->url); free(pr->method); free(pr->fields); free(pr->body); free(pr);
        return 1;
    }
    pr->multi = curl_multi_init();
    if (!pr->multi) {
        pthread_mutex_destroy(&pr->lock);
        free(pr->url); free(pr->method); free(pr->fields); free(pr->body); free(pr);
        return 1;
    }
    if (pipe(pr->pipefd) != 0 || set_nonblock_cloexec(pr->pipefd[0]) != 0 ||
            set_nonblock_cloexec(pr->pipefd[1]) != 0) {
        if (pr->pipefd[0] >= 0) close(pr->pipefd[0]);
        if (pr->pipefd[1] >= 0) close(pr->pipefd[1]);
        curl_multi_cleanup(pr->multi);
        pthread_mutex_destroy(&pr->lock);
        free(pr->url); free(pr->method); free(pr->fields); free(pr->body); free(pr);
        return 1;
    }
    if (pthread_create(&pr->thread, NULL, pending_run, pr) != 0) {
        close(pr->pipefd[0]); close(pr->pipefd[1]);
        curl_multi_cleanup(pr->multi);
        pthread_mutex_destroy(&pr->lock);
        free(pr->url); free(pr->method); free(pr->fields); free(pr->body); free(pr);
        return 1;
    }
    *handle = (uint64_t)(uintptr_t)pr;
    return 0;
}

int32_t plasma_cli_http_fd(uint64_t handle) {
    if (!handle) return -1;
    struct pending_request *pr = (struct pending_request *)(uintptr_t)handle;
    return pr->pipefd[0];
}

int32_t plasma_cli_http_finish(uint64_t handle, int32_t *status, int32_t *flags,
        int32_t *retry, uint64_t *frame, uint64_t *length) {
    if (!handle) return 1;
    struct pending_request *pr = (struct pending_request *)(uintptr_t)handle;
    pthread_join(pr->thread, NULL);
    int rc = pr->result;
    if (status) *status = rc == 0 ? pr->status : 0;
    if (flags) *flags = rc == 0 ? pr->flags : 0;
    if (retry) *retry = rc == 0 ? pr->retry : 0;
    if (frame) *frame = rc == 0 ? pr->frame : 0;
    if (length) *length = rc == 0 ? pr->length : 0;
    close(pr->pipefd[0]);
    close(pr->pipefd[1]);
    pthread_mutex_destroy(&pr->lock);
    free(pr->url); free(pr->method); free(pr->fields); free(pr->body); free(pr);
    return rc;
}

void plasma_cli_http_abort(uint64_t handle) {
    if (!handle) return;
    struct pending_request *pr = (struct pending_request *)(uintptr_t)handle;
    atomic_store_explicit(&pr->cancel, 1, memory_order_relaxed);
    pthread_mutex_lock(&pr->lock);
    CURLM *multi = pr->multi;
#if LIBCURL_VERSION_NUM >= 0x074400
    if (multi) curl_multi_wakeup(multi);
#endif
    pthread_mutex_unlock(&pr->lock);
    pthread_join(pr->thread, NULL);
    if (pr->result == 0 && pr->frame) free((void *)(uintptr_t)pr->frame);
    close(pr->pipefd[0]);
    close(pr->pipefd[1]);
    pthread_mutex_destroy(&pr->lock);
    free(pr->url); free(pr->method); free(pr->fields); free(pr->body); free(pr);
}


int32_t plasma_cli_copy(uint64_t frame, unsigned char *out, uint64_t n) {
    if (n) memcpy(out, (const void *)(uintptr_t)frame, n);
    return 0;
}

// Open each component relative to an already verified parent directory.
static int parent(char *path, char **name, int private) {
    if (path[0] != '/' || !path[1]) return -1;
    int fd = open("/", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd < 0) return -1;
    char *part = path + 1;
    for (;;) {
        struct stat st;
        char *slash = strchr(part, '/');
        if (fstat(fd, &st) || (st.st_uid != 0 && st.st_uid != getuid()) ||
            (st.st_mode & 0022) || (!slash && private &&
            (st.st_uid != getuid() || (st.st_mode & 0077)))) break;
        if (slash) *slash = 0;
        if (!*part || !strcmp(part, ".") || !strcmp(part, "..")) break;
        if (!slash) {
            *name = part;
            return fd;
        }
        int next = openat(fd, part, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        if (next < 0) break;
        close(fd);
        fd = next;
        part = slash + 1;
    }
    close(fd);
    return -1;
}

int32_t plasma_cli_read(const unsigned char *path, uint64_t n, uint64_t cap,
        int32_t protected, uint64_t *frame, uint64_t *length) {
    char *p = string(path, n), *name = p;
    if (!p) return 1;
    int dir = protected ? parent(p, &name, 0) : AT_FDCWD;
    int fd = (dir >= 0 || !protected)
        ? openat(dir, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC) : -1;
    if (dir >= 0) close(dir);
    free(p);
    if (fd < 0) return 1;
    struct stat st;
    struct buffer b = {.limit = cap};
    int result = 1;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode)) goto done;
    if (protected && (st.st_uid != getuid() || (st.st_mode & 0077) ||
                      st.st_nlink != 1 || st.st_size < 1)) goto done;
    if ((uint64_t)st.st_size > cap) { result = 2; goto done; }
    char chunk[65536];
    for (;;) {
        ssize_t got = read(fd, chunk, sizeof chunk);
        if (got < 0 && errno == EINTR) continue;
        if (got < 0) goto done;
        if (!got) break;
        if (!append(chunk, 1, got, &b)) { result = b.overflow ? 2 : 1; goto done; }
    }
    *frame = (uintptr_t)b.data;
    *length = b.length;
    b.data = NULL;
    result = 0;
done:
    free(b.data);
    close(fd);
    return result;
}

static int write_all(int fd, const unsigned char *data, size_t n) {
    while (n) {
        ssize_t wrote = write(fd, data, n);
        if (wrote < 0 && errno == EINTR) continue;
        if (wrote <= 0) return -1;
        data += wrote;
        n -= wrote;
    }
    return 0;
}

// Protected files use a directory-relative lock and fsync'd atomic publication.
int32_t plasma_cli_store(const unsigned char *path, uint64_t n, int32_t action,
        const unsigned char *data, uint64_t length) {
    char *p = string(path, n), *name;
    if (!p) return 1;
    int dir = parent(p, &name, 1);
    if (dir < 0) { free(p); return 1; }
    int result = 1;
    char *lock = NULL, *temp = NULL;
    if (action == 0 || action == 1) {
        if (asprintf(&lock, "%s.lock", name) < 0) goto done;
        if (action == 0) {
            int fd = openat(dir, lock, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
            if (fd >= 0) { close(fd); result = 0; }
            else if (errno == EEXIST) result = 2;
        } else if (!unlinkat(dir, lock, 0)) result = 0;
    } else if (action == 2) {
        struct stat st;
        if (!fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW)) result = 2;
        else if (errno == ENOENT) result = 0;
    } else if (action == 3) {
        if (!unlinkat(dir, name, 0) && !fsync(dir)) result = 0;
    } else {
        unsigned char random[12];
        const char hex[] = "0123456789abcdef";
        char suffix[sizeof random * 2 + 1];
        if (RAND_bytes(random, sizeof random) != 1) goto done;
        for (size_t i = 0; i < sizeof random; i++) {
            suffix[i * 2] = hex[random[i] >> 4];
            suffix[i * 2 + 1] = hex[random[i] & 15];
        }
        suffix[sizeof suffix - 1] = 0;
        if (asprintf(&temp, ".plasma-%s.tmp", suffix) < 0) goto done;
        int fd = openat(dir, temp, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (fd < 0) goto done;
        int synced = !write_all(fd, data, length) && !fsync(fd);
        if (close(fd)) synced = 0;
        int published = -1;
        if (synced) {
            published = action == 4 ? linkat(dir, temp, dir, name, 0)
                                    : renameat(dir, temp, dir, name);
        }
        if (action == 4 || published) {
            if (unlinkat(dir, temp, 0)) published = -1;
        }
        if (!published && !fsync(dir)) result = 0;
    }
done:
    free(temp);
    free(lock);
    close(dir);
    free(p);
    return result;
}

int32_t plasma_cli_output(const unsigned char *path, uint64_t n,
        const unsigned char *data, uint64_t length) {
    char *p = string(path, n);
    if (!p) return 1;
    int fd = open(p, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (fd < 0) { int err = errno; free(p); return err == EEXIST ? 2 : 1; }
    int result = write_all(fd, data, length);
    if (close(fd)) result = -1;
    if (result) unlink(p);
    free(p);
    return result ? 1 : 0;
}

uint64_t plasma_cli_millis(int32_t wall) {
    struct timespec t;
    if (clock_gettime(wall ? CLOCK_REALTIME : CLOCK_MONOTONIC, &t)) return 0;
    return (uint64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

void plasma_cli_pause(uint64_t ms) {
    struct timespec t = {.tv_sec = ms / 1000, .tv_nsec = (ms % 1000) * 1000000};
    while (nanosleep(&t, &t) && errno == EINTR) {}
}
