/*
 * Board S1 host boundary: POSIX dirfd operations and maintained cryptography only.
 * Object framing, limits, authorization-facing API and stream state live in Blood.
 */
#define _POSIX_C_SOURCE 200809L
#define _DARWIN_C_SOURCE 1
#define _GNU_SOURCE 1
#include <sys/types.h>
#include <sys/stat.h>
#include <sys/file.h>
#include <fcntl.h>
#include <unistd.h>
#include <dirent.h>
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <stdbool.h>
#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#else
#include <openssl/evp.h>
#include <openssl/rand.h>
#endif

/* Stable ABI: must match Error mapping in store.blood. No raw errno/path leaks. */
enum { OK=0, INVALID_KEY=1, INVALID_RANGE=2, LIMIT_EXCEEDED=3, INVALID_CONTENT=4,
       ALREADY_EXISTS=5, NOT_FOUND=6, CORRUPT=7, FORBIDDEN=8, RESOURCE_EXHAUSTED=9,
       UNAVAILABLE=10, UNKNOWN_COMMIT=11, CANCELLED=12, UNSUPPORTED=13 };
static int host_error(int e) {
    switch (e) {
      case ENOENT: return NOT_FOUND;
      case EEXIST: return ALREADY_EXISTS;
      case EACCES: case EPERM: case EROFS: return FORBIDDEN;
      case ENOSPC: case EDQUOT: case ENOMEM: case EMFILE: case ENFILE: case EFBIG:
        return RESOURCE_EXHAUSTED;
      case ELOOP: case ENOTDIR: case EISDIR: return CORRUPT;
      case ENOSYS: case EOPNOTSUPP: case EXDEV: return UNSUPPORTED;
      default: return UNAVAILABLE;
    }
}
static int component(const unsigned char *s, size_t n, char out[NAME_MAX + 1]) {
    if (!s || n == 0 || n > NAME_MAX || memchr(s, 0, n) || memchr(s, '/', n) ||
        (n == 1 && s[0] == '.') || (n == 2 && s[0] == '.' && s[1] == '.')) return INVALID_KEY;
    memcpy(out, s, n); out[n] = '\0'; return OK;
}
static int sync_fd(int fd) {
    while (fsync(fd) < 0) { if (errno != EINTR) return host_error(errno); }
    return OK;
}
static bool private_dir(const struct stat *st) {
    return S_ISDIR(st->st_mode) && st->st_uid == geteuid() && (st->st_mode & 07777) == 0700;
}
static bool safe_parent(const struct stat *st) {
    if (!S_ISDIR(st->st_mode) || (st->st_uid != 0 && st->st_uid != geteuid())) return false;
    /* A root-owned sticky directory (e.g. /tmp) protects the next owned component. */
    return !(st->st_mode & 0022) || (st->st_uid == 0 && (st->st_mode & 01000));
}
static int verify_file(int fd, uint64_t max_links, struct stat *st) {
    if (fstat(fd, st) != 0) return host_error(errno);
    if (!S_ISREG(st->st_mode) || !st->st_nlink || st->st_nlink > max_links) return CORRUPT;
    if (st->st_uid != geteuid() || (st->st_mode & 07777) != 0600) return FORBIDDEN;
    if (st->st_size < 0) return CORRUPT;
    return OK;
}
static int verify_entry(int dir, const char *name, uint64_t max_links, struct stat *st) {
    if (fstatat(dir, name, st, AT_SYMLINK_NOFOLLOW) != 0) return host_error(errno);
    if (!S_ISREG(st->st_mode) || !st->st_nlink || st->st_nlink > max_links) return CORRUPT;
    if (st->st_uid != geteuid() || (st->st_mode & 07777) != 0600) return FORBIDDEN;
    if (st->st_size < 0) return CORRUPT;
    return OK;
}
int32_t plasma_s1_root(const unsigned char *path, size_t n, int32_t *out) {
    if (!path || n < 2 || n > 4096 || path[0] != '/' || path[n-1] == '/' || memchr(path,0,n))
        return INVALID_KEY;
    int fd = open("/", O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if (fd < 0) return host_error(errno);
    size_t off = 1;
    while (off < n) {
        size_t end = off;
        while (end < n && path[end] != '/') end++;
        char name[NAME_MAX+1]; int code=component(path+off,end-off,name);
        if(code){ close(fd); return code; }
        struct stat st;
        if(fstat(fd,&st)!=0){ code=host_error(errno); close(fd); return code; }
        if(!safe_parent(&st)){ close(fd); return FORBIDDEN; }
        bool final=end==n;
        bool created=false;
        int next=openat(fd,name,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
        if(next<0 && errno==ENOENT && final){
            if(mkdirat(fd,name,0700)==0) created=true;
            else if(errno!=EEXIST){ code=host_error(errno); close(fd); return code; }
            next=openat(fd,name,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
        }
        if(next<0){ code=host_error(errno); close(fd); return code; }
        if(fstat(next,&st)!=0){ code=host_error(errno); close(next); close(fd); return code; }
        if(final ? !private_dir(&st) : !safe_parent(&st)){
            close(next); close(fd); return FORBIDDEN;
        }
        /* The child name is durable before use, even if a predecessor died before sync. */
        if(final || created){
            code=sync_fd(fd); if(code){close(next);close(fd);return code;}
        }
        close(fd); fd=next; off=end+1;
    }
    *out=fd; return OK;
}
int32_t plasma_s1_lock(int32_t root, int32_t *out) {
    struct stat entry, st;
    int pre=verify_entry(root,".board-blob.lock",1,&entry);
    if(pre!=OK && pre!=NOT_FOUND)return pre;
    int fd;
    if(pre==NOT_FOUND) {
        fd=openat(root,".board-blob.lock",O_RDWR|O_CREAT|O_EXCL|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC,0600);
        if(fd<0 && errno==EEXIST) {
            pre=verify_entry(root,".board-blob.lock",1,&entry);
            if(pre)return pre;
            fd=openat(root,".board-blob.lock",O_RDWR|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
        }
    } else fd=openat(root,".board-blob.lock",O_RDWR|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    if(fd<0) return host_error(errno);
    int code=verify_file(fd,1,&st);
    if(!code && pre==OK && (entry.st_ino!=st.st_ino || entry.st_dev!=st.st_dev))code=CORRUPT;
    if(code){close(fd);return code;}
    if(flock(fd,LOCK_EX|LOCK_NB)!=0) {
        int e=errno; close(fd);
        return (e==EAGAIN || e==EWOULDBLOCK) ? RESOURCE_EXHAUSTED : host_error(e);
    }
    code=sync_fd(root);
    if(code){close(fd);return code;}
    *out=fd; return OK;
}
int32_t plasma_s1_dir(int32_t parent,const unsigned char *s,size_t n,int32_t create,int32_t *out){
    char name[NAME_MAX+1]; int code=component(s,n,name); if(code)return code;
    int fd=openat(parent,name,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if(fd<0 && errno==ENOENT && create){
        if(mkdirat(parent,name,0700)!=0 && errno!=EEXIST) return host_error(errno);
        fd=openat(parent,name,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    }
    if(fd<0)return host_error(errno);
    struct stat st;
    if(fstat(fd,&st)!=0){code=host_error(errno);close(fd);return code;}
    if(!private_dir(&st)){close(fd);return FORBIDDEN;}
    struct stat parent_stat;
    if(fstat(parent,&parent_stat)!=0){code=host_error(errno);close(fd);return code;}
    if(st.st_dev!=parent_stat.st_dev){close(fd);return UNSUPPORTED;}
    if(create){code=sync_fd(parent);if(code){close(fd);return code;}}
    *out=fd;return OK;
}
int32_t plasma_s1_stage(int32_t dir,const unsigned char*s,size_t n,int32_t*out){
    char name[NAME_MAX+1]; int code=component(s,n,name); if(code)return code;
    int fd=openat(dir,name,O_RDWR|O_CREAT|O_EXCL|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC,0600);
    if(fd<0){
        if(errno==EEXIST){struct stat occupied;code=verify_entry(dir,name,2,&occupied);return code?code:ALREADY_EXISTS;}
        return host_error(errno);
    }
    struct stat st; code=verify_file(fd,1,&st);
    if(code){ close(fd); /* Only the just-created name. */ (void)unlinkat(dir,name,0); return code; }
    *out=fd;return OK;
}
int32_t plasma_s1_open(int32_t dir,const unsigned char*s,size_t n,int32_t*out){
    char name[NAME_MAX+1]; int code=component(s,n,name); if(code)return code;
    struct stat before, st;
    code=verify_entry(dir,name,2,&before);if(code)return code;
    int fd=openat(dir,name,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
    if(fd<0)return host_error(errno);
    code=verify_file(fd,2,&st);
    if(!code && (st.st_dev!=before.st_dev || st.st_ino!=before.st_ino))code=CORRUPT;
    if(code){close(fd);return code;}
    *out=fd;return OK;
}
int32_t plasma_s1_size(int32_t fd,uint64_t*out) {
    struct stat st;
    /* An already-open committed object may have zero links after authorized deletion. */
    if(fstat(fd,&st)!=0)return host_error(errno);
    if(!S_ISREG(st.st_mode)||st.st_nlink>2||st.st_size<0)return CORRUPT;
    if(st.st_uid!=geteuid()||(st.st_mode&07777)!=0600)return FORBIDDEN;
    *out=(uint64_t)st.st_size;return OK;
}
int32_t plasma_s1_read(int32_t fd,uint64_t offset,unsigned char *p,size_t n,uint64_t *got){
    if(n>1048576||offset>INT64_MAX||n>(uint64_t)INT64_MAX-offset)return LIMIT_EXCEEDED;
    ssize_t count; do {count=pread(fd,p,n,(off_t)offset);} while(count<0&&errno==EINTR);
    if(count<0)return host_error(errno);
    *got=(uint64_t)count;return OK;
}
int32_t plasma_s1_write(int32_t fd,uint64_t offset,const unsigned char*p,size_t n){
    if(n>1048576||offset>INT64_MAX||n>(uint64_t)INT64_MAX-offset)return LIMIT_EXCEEDED;
    size_t done=0;
    while(done<n){
        ssize_t count=pwrite(fd,p+done,n-done,(off_t)(offset+done));
        if(count<0){if(errno==EINTR)continue;return host_error(errno);}
        if(!count)return UNAVAILABLE;
        done+=(size_t)count;
    }
    return OK;
}
int32_t plasma_s1_sync(int32_t fd){return sync_fd(fd);}
int32_t plasma_s1_publish(int32_t stage,const unsigned char *s,size_t sn,int32_t dest,const unsigned char *d,size_t dn){
    char src[NAME_MAX+1],dst[NAME_MAX+1];
    int code=component(s,sn,src);if(code)return code;
    code=component(d,dn,dst);if(code)return code;
    struct stat st;code=verify_entry(stage,src,1,&st);if(code)return code;
    if(linkat(stage,src,dest,dst,0)<0){
        int e=errno;
        if(e==EEXIST){
            code=verify_entry(dest,dst,2,&st);
            return code ? code : ALREADY_EXISTS;
        }
        /* I/O/interruption from publication can leave its result ambiguous. */
        code=host_error(e);
        return code==UNAVAILABLE ? UNKNOWN_COMMIT : code;
    }
    return OK;
}
int32_t plasma_s1_remove(int32_t dir,const unsigned char*s,size_t n){
    char name[NAME_MAX+1]; int code=component(s,n,name);if(code)return code;
    struct stat st;code=verify_entry(dir,name,2,&st);
    if(code==NOT_FOUND)return OK;
    if(code)return code;
    if(unlinkat(dir,name,0)<0 && errno!=ENOENT){
        code=host_error(errno);return code==UNAVAILABLE ? UNKNOWN_COMMIT : code;
    }
    return OK;
}
static bool stage_name(const char *n){
    if(strlen(n)!=34||n[0]!='s'||n[1]!='-')return false;
    for(int i=2;i<34;i++)if(!((n[i]>='0'&&n[i]<='9')||(n[i]>='a'&&n[i]<='f')))return false;
    return true;
}
int32_t plasma_s1_cleanup(int32_t dir){
    /* Caller holds stable exclusive store lock and no worker has started. */
    int dupfd=openat(dir,".",O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if(dupfd<0)return host_error(errno);
    DIR *d=fdopendir(dupfd);
    if(!d){int e=errno;close(dupfd);return host_error(e);}
    int code=OK; struct dirent *entry; size_t scanned=0;
    for(;;){
        errno=0;entry=readdir(d);
        if(!entry){if(errno)code=host_error(errno);break;}
        const char *name=entry->d_name;
        if(!strcmp(name,".")||!strcmp(name,".."))continue;
        if(++scanned>1024){code=RESOURCE_EXHAUSTED;break;}
        if(!stage_name(name)){code=CORRUPT;break;}
        code=plasma_s1_remove(dir,(const unsigned char*)name,strlen(name));
        if(code)break;
    }
    if(closedir(d)!=0 && !code)code=host_error(errno);
    int sync=sync_fd(dir);return code ? code : sync;
}
void plasma_s1_close(int32_t fd){if(fd>=0)(void)close(fd);}
int32_t plasma_s1_random(unsigned char*p,size_t n){
    if(n!=16)return INVALID_CONTENT;
#ifdef __APPLE__
    arc4random_buf(p,n);return OK;
#else
    return RAND_bytes(p,(int)n)==1 ? OK : UNAVAILABLE;
#endif
}
int32_t plasma_s1_sha_start(uint64_t*out){
#ifdef __APPLE__
    CC_SHA256_CTX *ctx=calloc(1,sizeof *ctx);
    if(!ctx)return RESOURCE_EXHAUSTED;
    if(!CC_SHA256_Init(ctx)){free(ctx);return UNAVAILABLE;}
#else
    EVP_MD_CTX *ctx=EVP_MD_CTX_new();
    if(!ctx)return RESOURCE_EXHAUSTED;
    if(EVP_DigestInit_ex(ctx,EVP_sha256(),NULL)!=1){EVP_MD_CTX_free(ctx);return UNAVAILABLE;}
#endif
    *out=(uint64_t)(uintptr_t)ctx;return OK;
}
int32_t plasma_s1_sha_update(uint64_t h,const unsigned char*p,size_t n){
    if(!h||n>1048576)return INVALID_CONTENT;
#ifdef __APPLE__
    return CC_SHA256_Update((CC_SHA256_CTX*)(uintptr_t)h,p,(CC_LONG)n)==1 ? OK : UNAVAILABLE;
#else
    return EVP_DigestUpdate((EVP_MD_CTX*)(uintptr_t)h,p,n)==1 ? OK : UNAVAILABLE;
#endif
}
int32_t plasma_s1_sha_finish(uint64_t h,unsigned char*p,size_t n){
    if(!h||n!=32)return INVALID_CONTENT;
#ifdef __APPLE__
    return CC_SHA256_Final(p,(CC_SHA256_CTX*)(uintptr_t)h)==1 ? OK : UNAVAILABLE;
#else
    unsigned int got=0;
    return EVP_DigestFinal_ex((EVP_MD_CTX*)(uintptr_t)h,p,&got)==1&&got==32 ? OK : UNAVAILABLE;
#endif
}
void plasma_s1_sha_free(uint64_t h){
#ifdef __APPLE__
    free((void*)(uintptr_t)h);
#else
    EVP_MD_CTX_free((EVP_MD_CTX*)(uintptr_t)h);
#endif
}
