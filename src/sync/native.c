#define _GNU_SOURCE
#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/hmac.h>
#include <stdint.h>
#include <time.h>

/* Schema-free webhook primitives. All buffers are borrowed read-only from the
 * caller for the duration of the call; neither function allocates or returns
 * memory, and no network or environment access is available. */

/* Constant-time HMAC-SHA256 check against exactly 64 hex characters
 * (case-insensitive). Returns 1 only on an exact match, otherwise 0.
 * Bounds: key_ptr/msg_ptr/sig_ptr must be non-NULL; key_len is 1..4096 bytes;
 * msg_len is 0..16 MiB; sig_len must be exactly 64. The comparison visits all
 * 64 signature characters without an early exit and cleanses the computed MAC
 * from the stack before returning. */
int32_t plasma_sync_hmac_verify(const unsigned char *key_ptr, uint64_t key_len,
        const unsigned char *msg_ptr, uint64_t msg_len,
        const unsigned char *sig_ptr, uint64_t sig_len) {
    if (!key_ptr || !msg_ptr || !sig_ptr || !key_len || key_len > 4096 ||
        msg_len > 16u * 1024u * 1024u || sig_len != 64)
        return 0;
    unsigned char raw[32];
    unsigned int raw_len = 0;
    if (!HMAC(EVP_sha256(), key_ptr, (int)key_len, msg_ptr, (size_t)msg_len,
              raw, &raw_len) || raw_len != 32)
        return 0;
    static const char *hex = "0123456789abcdef";
    unsigned char expected[64];
    for (int i = 0; i < 32; i++) {
        expected[i * 2] = (unsigned char)hex[raw[i] >> 4];
        expected[i * 2 + 1] = (unsigned char)hex[raw[i] & 15];
    }
    int same = 1;
    for (int i = 0; i < 64; i++) {
        unsigned char supplied = sig_ptr[i];
        if (supplied >= 'A' && supplied <= 'F')
            supplied = (unsigned char)(supplied + 32);
        same &= (expected[i] == supplied);
    }
    OPENSSL_cleanse(raw, sizeof raw);
    OPENSSL_cleanse(expected, sizeof expected);
    return same;
}

/* Wall-clock milliseconds since the Unix epoch, used only to enforce the
 * Slack 300-second signature timestamp window. No memory is touched. */
uint64_t plasma_sync_now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_REALTIME, &ts) != 0) return 0;
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
}
