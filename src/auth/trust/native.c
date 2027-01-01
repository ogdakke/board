/*
 * A0 narrow maintained trust primitives. No network, provider calls, logging,
 * filesystem writes or generic signing oracle. Authorization/expiry/identity
 * remain in Blood; this boundary only handles cryptographic operations and
 * checks a trusted installation before provider processes may be launched.
 */
#define _POSIX_C_SOURCE 200809L
#define _DARWIN_C_SOURCE 1
#define _GNU_SOURCE 1
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/rand.h>
#include <openssl/opensslv.h>
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <string.h>
#include <dirent.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
#include <errno.h>
#include <limits.h>

#if OPENSSL_VERSION_MAJOR < 3
#error Board requires a maintained OpenSSL 3 installation
#endif

enum { A0_OK = 0, A0_INVALID = 1, A0_UNAVAILABLE = 2, A0_UNSAFE = 3 };
enum {
    RANDOM_BYTES = 32, TOKEN_LEN = 43, DIGEST_LEN = 64,
    SHA_MAX = 100 * 1024 * 1024,
    CURSOR_PLAIN_MAX = 4096, IV_LEN = 12, TAG_LEN = 16,
    CURSOR_RAW_MAX = 1 + IV_LEN + CURSOR_PLAIN_MAX + TAG_LEN,
    CURSOR_WIRE_MAX = 4 * ((CURSOR_RAW_MAX + 2) / 3),
    PATH_MAX_A0 = 4096, TREE_MAX = 8192, DEPTH_MAX = 32
};
static const unsigned char AAD[] = "board/events/cursor/v1";

/* Canonical, unpadded RFC4648 base64url. EVP handles bit packing; the adapter
 * only maps the alphabet and refuses noncanonical padding bits. */
static size_t encode64(const unsigned char *in, size_t n,
                       unsigned char *out, size_t capacity) {
    unsigned char tmp[CURSOR_WIRE_MAX + 1];
    if (!in || !out || n == 0 || n > CURSOR_RAW_MAX) return 0;
    int encoded = EVP_EncodeBlock(tmp, in, (int)n);
    if (encoded <= 0 || (size_t)encoded > CURSOR_WIRE_MAX) {
        OPENSSL_cleanse(tmp, sizeof tmp);
        return 0;
    }
    size_t len = (size_t)encoded;
    while (len && tmp[len - 1] == '=') --len;
    if (len > capacity) {
        OPENSSL_cleanse(tmp, sizeof tmp);
        return 0;
    }
    for (size_t i = 0; i < len; ++i)
        out[i] = tmp[i] == '+' ? '-' : tmp[i] == '/' ? '_' : tmp[i];
    OPENSSL_cleanse(tmp, sizeof tmp);
    return len;
}
static size_t decode64(const unsigned char *in, size_t n,
                       unsigned char *out, size_t capacity) {
    unsigned char tmp[CURSOR_WIRE_MAX], decoded[CURSOR_RAW_MAX + 2];
    unsigned char canonical[CURSOR_WIRE_MAX];
    size_t result = 0;
    if (!in || !out || n == 0 || n > CURSOR_WIRE_MAX || n % 4 == 1) return 0;
    for (size_t i = 0; i < n; ++i) {
        unsigned char c = in[i];
        if ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
            (c >= '0' && c <= '9')) tmp[i] = c;
        else if (c == '-') tmp[i] = '+';
        else if (c == '_') tmp[i] = '/';
        else goto finish;
    }
    size_t padded = (n + 3u) & ~(size_t)3u;
    if (padded > sizeof tmp) goto finish;
    for (size_t i = n; i < padded; ++i) tmp[i] = '=';
    int decoded_n = EVP_DecodeBlock(decoded, tmp, (int)padded);
    if (decoded_n < 0 || (size_t)decoded_n < padded - n) goto finish;
    size_t len = (size_t)decoded_n - (padded - n);
    if (len == 0 || len > capacity ||
        encode64(decoded, len, canonical, sizeof canonical) != n ||
        CRYPTO_memcmp(canonical, in, n) != 0) goto finish;
    memcpy(out, decoded, len);
    result = len;
finish:
    OPENSSL_cleanse(tmp, sizeof tmp);
    OPENSSL_cleanse(decoded, sizeof decoded);
    OPENSSL_cleanse(canonical, sizeof canonical);
    return result;
}
static bool valid_token(const unsigned char *token, size_t n) {
    unsigned char raw[RANDOM_BYTES];
    bool good = n == TOKEN_LEN && decode64(token, n, raw, sizeof raw) == sizeof raw;
    OPENSSL_cleanse(raw, sizeof raw);
    return good;
}
static void hex32(const unsigned char digest[32], unsigned char out[DIGEST_LEN]) {
    const unsigned char digits[] = "0123456789abcdef";
    for (size_t i = 0; i < 32; ++i) {
        out[i * 2] = digits[digest[i] >> 4];
        out[i * 2 + 1] = digits[digest[i] & 15];
    }
}
static bool valid_hex(const unsigned char *value, size_t n) {
    if (!value || n != DIGEST_LEN) return false;
    for (size_t i = 0; i < n; ++i) {
        unsigned char c = value[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    }
    return true;
}
int32_t plasma_a0_random_token(unsigned char *out, size_t out_n) {
    unsigned char raw[RANDOM_BYTES];
    int32_t result = A0_UNAVAILABLE;
    if (!out || out_n != TOKEN_LEN) return A0_INVALID;
    // Command-line safe ids: never mint a token that starts with '-', which
    // flag parsers read as an option (matching pinned Board attachment ids).
    for (int attempt = 0; attempt < 64; ++attempt) {
        if (RAND_bytes(raw, sizeof raw) != 1) break;
        if (encode64(raw, sizeof raw, out, out_n) != TOKEN_LEN) break;
        if (out[0] != '-') {
            result = A0_OK;
            break;
        }
    }
    if (result != A0_OK) OPENSSL_cleanse(out, out_n);
    OPENSSL_cleanse(raw, sizeof raw);
    return result;
}
int32_t plasma_a0_sha256(const unsigned char *data, size_t data_n,
                       unsigned char *out, size_t out_n) {
    unsigned char raw[32];
    unsigned int raw_n = 0;
    int32_t result = A0_UNAVAILABLE;
    if (!out || out_n != DIGEST_LEN || (!data && data_n) || data_n > SHA_MAX)
        return A0_INVALID;
    if (EVP_Digest(data, data_n, raw, &raw_n, EVP_sha256(), NULL) == 1 &&
        raw_n == sizeof raw) {
        hex32(raw, out);
        result = A0_OK;
    }
    if (result != A0_OK) OPENSSL_cleanse(out, out_n);
    OPENSSL_cleanse(raw, sizeof raw);
    return result;
}
/* Domain 0 is intentionally the historical raw ASCII SHA-256 used by A1/A2.
 * 1 and 2 exactly match A5 maintained Authlib token/code storage. */
int32_t plasma_a0_token_digest(int32_t domain,
                             const unsigned char *token, size_t n,
                             unsigned char *out, size_t out_n) {
    static const unsigned char access[] = "board-mcp:access";
    static const unsigned char code[] = "board-mcp:code";
    const unsigned char *prefix = NULL;
    size_t prefix_n = 0;
    unsigned char raw[32];
    unsigned int raw_n = 0;
    int32_t result = A0_UNAVAILABLE;
    if (!out || out_n != DIGEST_LEN || !valid_token(token, n)) return A0_INVALID;
    switch (domain) {
      case 0: break;
      case 1: prefix = access; prefix_n = sizeof access; break; /* includes NUL */
      case 2: prefix = code; prefix_n = sizeof code; break;
      default: return A0_INVALID;
    }
    EVP_MD_CTX *ctx = EVP_MD_CTX_new();
    if (ctx && EVP_DigestInit_ex(ctx, EVP_sha256(), NULL) == 1 &&
        (!prefix_n || EVP_DigestUpdate(ctx, prefix, prefix_n) == 1) &&
        EVP_DigestUpdate(ctx, token, n) == 1 &&
        EVP_DigestFinal_ex(ctx, raw, &raw_n) == 1 && raw_n == sizeof raw) {
        hex32(raw, out);
        result = A0_OK;
    }
    EVP_MD_CTX_free(ctx);
    if (result != A0_OK) OPENSSL_cleanse(out, out_n);
    OPENSSL_cleanse(raw, sizeof raw);
    return result;
}
int32_t plasma_a0_same_digest(const unsigned char *a, size_t a_n,
                            const unsigned char *b, size_t b_n, int32_t *same) {
    if (!same) return A0_INVALID;
    *same = 0;
    if (!valid_hex(a, a_n) || !valid_hex(b, b_n)) return A0_INVALID;
    /* Both operands already have a fixed valid public encoding/length. */
    *same = CRYPTO_memcmp(a, b, DIGEST_LEN) == 0 ? 1 : 0;
    return A0_OK;
}

/* C8 cursor envelope: v1 | random 96-bit IV | AES-256-GCM ciphertext | tag.
 * Independent C7 cursor key only. Authenticated plaintext includes the trusted
 * deployment, principal, epoch, filter, expiry and scan position (E2 owns
 * serialization and authorization; this module neither creates nor validates
 * those semantics). No partial plaintext leaves an invalid tag. */
int32_t plasma_a0_seal_cursor(const unsigned char *key_text, size_t key_n,
                            const unsigned char *plain, size_t n,
                            unsigned char *out, size_t out_n, uint64_t *written) {
    unsigned char key[RANDOM_BYTES], raw[CURSOR_RAW_MAX];
    EVP_CIPHER_CTX *ctx = NULL;
    int32_t result = A0_INVALID;
    if (!written || !out || out_n != CURSOR_WIRE_MAX) return A0_INVALID;
    *written = 0;
    if (!plain || n == 0 || n > CURSOR_PLAIN_MAX || key_n != TOKEN_LEN ||
        decode64(key_text, key_n, key, sizeof key) != sizeof key) goto finish;
    raw[0] = 1;
    result = A0_UNAVAILABLE;
    int count = 0, tail = 0;
    ctx = EVP_CIPHER_CTX_new();
    if (!ctx || RAND_bytes(raw + 1, IV_LEN) != 1 ||
        EVP_EncryptInit_ex(ctx, EVP_aes_256_gcm(), NULL, NULL, NULL) != 1 ||
        EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_IVLEN, IV_LEN, NULL) != 1 ||
        EVP_EncryptInit_ex(ctx, NULL, NULL, key, raw + 1) != 1 ||
        EVP_EncryptUpdate(ctx, NULL, &count, AAD, sizeof AAD) != 1 ||
        EVP_EncryptUpdate(ctx, raw + 1 + IV_LEN, &count, plain, (int)n) != 1 ||
        count < 0 || (size_t)count > n ||
        EVP_EncryptFinal_ex(ctx, raw + 1 + IV_LEN + count, &tail) != 1 ||
        tail < 0 || (size_t)(count + tail) != n ||
        EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_GET_TAG, TAG_LEN,
                            raw + 1 + IV_LEN + n) != 1) goto finish;
    size_t encoded = encode64(raw, 1 + IV_LEN + n + TAG_LEN, out, out_n);
    if (!encoded) goto finish;
    *written = (uint64_t)encoded;
    result = A0_OK;
finish:
    EVP_CIPHER_CTX_free(ctx);
    if (result != A0_OK) OPENSSL_cleanse(out, out_n);
    OPENSSL_cleanse(key, sizeof key);
    OPENSSL_cleanse(raw, sizeof raw);
    return result;
}
int32_t plasma_a0_open_cursor(const unsigned char *key_text, size_t key_n,
                            const unsigned char *wire, size_t wire_n,
                            unsigned char *out, size_t out_n, uint64_t *written) {
    unsigned char key[RANDOM_BYTES], raw[CURSOR_RAW_MAX];
    unsigned char plain[CURSOR_PLAIN_MAX + EVP_MAX_BLOCK_LENGTH];
    EVP_CIPHER_CTX *ctx = NULL;
    int32_t result = A0_INVALID;
    if (!written || !out || out_n != CURSOR_PLAIN_MAX) return A0_INVALID;
    *written = 0;
    if (key_n != TOKEN_LEN || decode64(key_text, key_n, key, sizeof key) != sizeof key)
        goto finish;
    size_t raw_n = decode64(wire, wire_n, raw, sizeof raw);
    if (raw_n <= 1 + IV_LEN + TAG_LEN || raw[0] != 1) goto finish;
    size_t n = raw_n - 1 - IV_LEN - TAG_LEN;
    if (n > out_n) goto finish;
    int count = 0, tail = 0;
    result = A0_UNAVAILABLE;
    ctx = EVP_CIPHER_CTX_new();
    if (!ctx ||
        EVP_DecryptInit_ex(ctx, EVP_aes_256_gcm(), NULL, NULL, NULL) != 1 ||
        EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_IVLEN, IV_LEN, NULL) != 1 ||
        EVP_DecryptInit_ex(ctx, NULL, NULL, key, raw + 1) != 1 ||
        EVP_DecryptUpdate(ctx, NULL, &count, AAD, sizeof AAD) != 1 ||
        EVP_DecryptUpdate(ctx, plain, &count, raw + 1 + IV_LEN, (int)n) != 1 ||
        count < 0 || (size_t)count > n ||
        EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_TAG, TAG_LEN,
                            raw + 1 + IV_LEN + n) != 1) goto finish;
    result = A0_INVALID;
    if (EVP_DecryptFinal_ex(ctx, plain + count, &tail) != 1 ||
        tail < 0 || (size_t)(count + tail) != n) goto finish;
    memcpy(out, plain, n);
    *written = (uint64_t)n;
    result = A0_OK;
finish:
    EVP_CIPHER_CTX_free(ctx);
    if (result != A0_OK) OPENSSL_cleanse(out, out_n);
    OPENSSL_cleanse(key, sizeof key);
    OPENSSL_cleanse(raw, sizeof raw);
    OPENSSL_cleanse(plain, sizeof plain);
    return result;
}

/* Install preflight. Production requires root-owned immutable-to-runtime
 * ancestors/files, nonroot runtime; local development may trust the invoking
 * user, explicitly selected by validated loopback configuration. Never infer
 * dev mode from caller/Host. No writes or symlink resolution. This checks file
 * and directory topology/permissions, not the contents or provenance of deps. */
static bool owner_ok(const struct stat *st, int32_t mode) {
    return st->st_uid == 0 || (mode == 1 && st->st_uid == geteuid());
}
static bool perms_ok(const struct stat *st, int32_t mode) {
    return owner_ok(st, mode) && !(st->st_mode & (S_ISUID | S_ISGID | S_IWGRP | S_IWOTH));
}
static int32_t trusted_open(const unsigned char *path, size_t n, int32_t mode,
                            bool directory, bool executable, int *out) {
    if (!path || n < 2 || n > PATH_MAX_A0 || path[0] != '/' || path[n-1] == '/' ||
        memchr(path, 0, n) || (mode != 0 && mode != 1)) return A0_INVALID;
    if (mode == 0 && geteuid() == 0) return A0_UNSAFE;
    int fd = open("/", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) return A0_UNAVAILABLE;
    size_t offset = 1;
    int32_t result = A0_UNSAFE;
    struct stat st, before, after;
    if (fstat(fd, &st) || !S_ISDIR(st.st_mode) || !perms_ok(&st, mode)) goto fail;
    while (offset < n) {
        size_t end = offset;
        while (end < n && path[end] != '/') ++end;
        size_t len = end - offset;
        char name[NAME_MAX + 1];
        if (!len || len > NAME_MAX || (len == 1 && path[offset] == '.') ||
            (len == 2 && path[offset] == '.' && path[offset+1] == '.')) {
            result = A0_INVALID;
            goto fail;
        }
        memcpy(name, path + offset, len);
        name[len] = 0;
        bool final = end == n, dir = !final || directory;
        if (fstatat(fd, name, &before, AT_SYMLINK_NOFOLLOW) != 0 ||
            !perms_ok(&before, mode) || (dir ? !S_ISDIR(before.st_mode) : !S_ISREG(before.st_mode))) goto fail;
        int next = openat(fd, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC | (dir ? O_DIRECTORY : 0));
        if (next < 0) goto fail;
        if (fstat(next, &after) != 0 || before.st_dev != after.st_dev ||
            before.st_ino != after.st_ino || !perms_ok(&after, mode) ||
            (dir ? !S_ISDIR(after.st_mode) : !S_ISREG(after.st_mode)) ||
            (final && executable && faccessat(fd, name, X_OK, AT_EACCESS) != 0)) {
            close(next);
            goto fail;
        }
        close(fd);
        fd = next;
        offset = end + 1;
    }
    *out = fd;
    return A0_OK;
fail:
    close(fd);
    return result;
}
int32_t plasma_a0_verify_file(const unsigned char *path, size_t n, int32_t mode,
                            int32_t executable) {
    if (executable != 0 && executable != 1) return A0_INVALID;
    int fd = -1;
    int32_t result = trusted_open(path, n, mode, false, executable == 1, &fd);
    if (result == A0_OK) close(fd);
    return result;
}
/* Verify dedicated provider install tree, fail on symlinks/nonregular files,
 * unsafe modes/owners or exceeding the bounded traversal. The root must be
 * the runtime bundle, not the entire filesystem or user's git checkout.
 * fdopendir takes ownership of fd on success. */
static int32_t verify_tree(int fd, int32_t mode, unsigned int depth,
                           unsigned int *remaining) {
    DIR *dir = fdopendir(fd);
    if (!dir) { close(fd); return A0_UNAVAILABLE; }
    int32_t result = A0_OK;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(dir);
        if (!entry) {
            if (errno) result = A0_UNAVAILABLE;
            break;
        }
        if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")) continue;
        if (!*remaining || depth >= DEPTH_MAX) { result = A0_UNSAFE; break; }
        --*remaining;
        struct stat st;
        if (fstatat(dirfd(dir), entry->d_name, &st, AT_SYMLINK_NOFOLLOW) != 0 ||
            !perms_ok(&st, mode) || (!S_ISREG(st.st_mode) && !S_ISDIR(st.st_mode))) {
            result = A0_UNSAFE;
            break;
        }
        if (S_ISDIR(st.st_mode)) {
            int child = openat(dirfd(dir), entry->d_name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            struct stat actual;
            if (child < 0 || fstat(child, &actual) != 0 || actual.st_dev != st.st_dev ||
                actual.st_ino != st.st_ino || !perms_ok(&actual, mode) || !S_ISDIR(actual.st_mode)) {
                if (child >= 0) close(child);
                result = A0_UNSAFE;
                break;
            }
            result = verify_tree(child, mode, depth + 1, remaining);
            if (result != A0_OK) break;
        }
    }
    closedir(dir);
    return result;
}
int32_t plasma_a0_verify_tree(const unsigned char *path, size_t n, int32_t mode) {
    int fd = -1;
    int32_t result = trusted_open(path, n, mode, true, false, &fd);
    if (result != A0_OK) return result;
    unsigned int remaining = TREE_MAX;
    return verify_tree(fd, mode, 0, &remaining);
}
