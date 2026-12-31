/* D3 host boundary: stable POSIX lock and maintained SHA-256 only. */
#define _POSIX_C_SOURCE 200809L
#define _DARWIN_C_SOURCE 1
#define _GNU_SOURCE 1
#include <sys/types.h>
#include <sys/stat.h>
#include <sys/file.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <string.h>
#include <limits.h>
#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#else
#include <openssl/evp.h>
#endif

enum { D3_OK=0, D3_INVALID=1, D3_BUSY=2, D3_ABSENT=3, D3_IO=4, D3_CRYPTO=5 };

static int safe_dir(int fd, bool private_leaf) {
    struct stat s;
    if (fstat(fd, &s) != 0) return D3_IO;
    if (!S_ISDIR(s.st_mode)) return D3_INVALID;
    if (private_leaf)
        return s.st_uid == geteuid() && (s.st_mode & 07777) == 0700 ? D3_OK : D3_INVALID;
    if (s.st_uid != 0 && s.st_uid != geteuid()) return D3_INVALID;
    if ((s.st_mode & 0022) && !(s.st_uid == 0 && (s.st_mode & 01000))) return D3_INVALID;
    return D3_OK;
}

static int entry(int dir, const char *name, struct stat *s) {
    if (fstatat(dir, name, s, AT_SYMLINK_NOFOLLOW) != 0)
        return errno == ENOENT ? D3_ABSENT : D3_IO;
    if (!S_ISREG(s->st_mode) || s->st_nlink != 1 || s->st_uid != geteuid() ||
        (s->st_mode & 07777) != 0600) return D3_INVALID;
    return D3_OK;
}

static int verify_open(int dir, const char *name, int fd) {
    struct stat opened, named;
    if (fstat(fd, &opened) != 0) return D3_IO;
    int r=entry(dir, name, &named);
    if (r != D3_OK) return r;
    return opened.st_dev == named.st_dev && opened.st_ino == named.st_ino ? D3_OK : D3_INVALID;
}

static int sync_fd(int fd) {
    while (fsync(fd) != 0) { if (errno != EINTR) return D3_IO; }
    return D3_OK;
}

/* Requires a normalized absolute DB path, private parent (auto may create its final component) and a
 * trusted runtime UID. Existing files/sidecars/lock must be private regular
 * single-link files. Only auto mode may create the DB file. Lock is adjacent
 * to DB, never unlinked; all trusted service/migrate processes use same lock.
 */
int32_t plasma_d3_lock(const unsigned char *path, size_t n, int32_t allow_create, int32_t *out) {
    if (!out || !path || n < 4 || n > 4096 || path[0] != '/' || path[n-1] == '/' || memchr(path,0,n))
        return D3_INVALID;
    int dir=open("/",O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
    if (dir < 0) return D3_IO;
    int lock=-1, db=-1, result=D3_INVALID;
    char name[NAME_MAX+1], lockname[NAME_MAX+1], side[NAME_MAX+1];
    size_t off=1, len=0;
    while (off<n) {
        size_t end=off;
        while (end<n && path[end]!='/') end++;
        len=end-off;
        if (!len || len>NAME_MAX || (len==1 && path[off]=='.') ||
            (len==2 && path[off]=='.' && path[off+1]=='.')) goto done;
        memcpy(name,path+off,len); name[len]=0;
        result=safe_dir(dir,end==n);
        if (result != D3_OK) goto done;
        if (end==n) break;
        int next=openat(dir,name,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
        /* Auto can create only the final DB parent, never arbitrary missing ancestors. */
        if (next<0 && errno==ENOENT && allow_create==1 && !memchr(path+end+1,'/',n-end-1)) {
            if (mkdirat(dir,name,0700)!=0 && errno!=EEXIST) { result=D3_IO;goto done; }
            result=sync_fd(dir); if(result!=D3_OK)goto done;
            next=openat(dir,name,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
        }
        if (next<0) { result=errno==ELOOP||errno==ENOTDIR?D3_INVALID:((errno==ENOENT && allow_create!=1)?D3_ABSENT:D3_IO); goto done; }
        close(dir);dir=next;off=end+1;
    }
    /* Leave room for longest sidecar/lock suffix. */
    if (len + sizeof(".board.lock")-1 > NAME_MAX) { result=D3_INVALID;goto done; }
    memcpy(lockname,name,len); memcpy(lockname+len,".board.lock",sizeof(".board.lock"));
    struct stat s;
    result=entry(dir,lockname,&s);
    if (result!=D3_OK && result!=D3_ABSENT) goto done;
    lock=openat(dir,lockname,O_RDWR|O_CREAT|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC,0600);
    if(lock<0){ result=errno==ELOOP?D3_INVALID:D3_IO;goto done; }
    result=verify_open(dir,lockname,lock);
    if(result!=D3_OK)goto done;
    if(flock(lock,LOCK_EX|LOCK_NB)!=0){result=errno==EWOULDBLOCK||errno==EAGAIN?D3_BUSY:D3_IO;goto done;}
    result=verify_open(dir,lockname,lock);
    if(result!=D3_OK)goto done;
    result=sync_fd(dir); if(result!=D3_OK)goto done;
    /* Never ask SQLite to open a symlink/nonregular DB or sidecar. */
    const char *suffixes[]={"-wal","-shm","-journal"};
    for (size_t i=0;i<sizeof(suffixes)/sizeof(suffixes[0]);i++){
        memcpy(side,name,len); strcpy(side+len,suffixes[i]);
        int r=entry(dir,side,&s);
        if(r!=D3_OK && r!=D3_ABSENT){result=r;goto done;}
    }
    result=entry(dir,name,&s);
    if(result==D3_ABSENT && allow_create==1){
        db=openat(dir,name,O_RDWR|O_CREAT|O_EXCL|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC,0600);
        if(db<0){result=D3_IO;goto done;}
        result=verify_open(dir,name,db);
        if(result!=D3_OK)goto done;
        result=sync_fd(db);if(result!=D3_OK)goto done;
        result=sync_fd(dir);if(result!=D3_OK)goto done;
    } else if(result!=D3_OK)goto done;
    *out=lock;lock=-1;result=D3_OK;
done:
    if(db>=0)close(db);
    if(lock>=0)close(lock);
    close(dir);
    return result;
}

void plasma_d3_close(int32_t fd) { if (fd>=0) close(fd); }

int32_t plasma_d3_sha256(const unsigned char *bytes,size_t n,unsigned char *out,size_t cap) {
    if ((!bytes && n) || n>2097152 || !out || cap!=32) return D3_INVALID;
#ifdef __APPLE__
    return CC_SHA256(bytes,(CC_LONG)n,out) ? D3_OK : D3_CRYPTO;
#else
    unsigned int length=0;
    return EVP_Digest(bytes,n,out,&length,EVP_sha256(),NULL)==1 && length==32 ? D3_OK : D3_CRYPTO;
#endif
}
