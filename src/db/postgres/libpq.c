/*
 * Board D2 libpq boundary. No wire protocol, TLS or SCRAM implementation here.
 * Only trusted SQL from repository/migration code; values parameterized.
 * PGconn is never shared across runtime worker layers. Try-lock guards accidental
 * overlapping operations. Every result is owned by a bounded frame.
 */
#define _POSIX_C_SOURCE 200809L
#include <postgresql/libpq-fe.h>
#include <arpa/inet.h>
#include <errno.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

enum { OK=0, CONNECTION=1, BUSY=2, TIMEOUT=3, UNIQUE=4, FK=5,
       CONSTRAINT=6, SYNTAX=7, DECODE=8, TX=9, USAGE=10, INTERNAL=11 };
enum { MAX_SQL=131072, MAX_PARAMS=1024, D2_MAX_INPUT=4194304,
       MAX_RESULT=8388608, MAX_COLUMNS=128, MAX_ROWS=4096 };
typedef struct {
    PGconn *pg;
    pthread_mutex_t mu;
    uint64_t tx, tx_deadline;
    unsigned statement_ms, tx_ms;
} D2;
typedef struct { unsigned char *p; size_t len, cap; } Frame;
typedef struct {
    const char *v[MAX_PARAMS]; int lens[MAX_PARAMS], fmts[MAX_PARAMS];
    Oid oids[MAX_PARAMS]; char *owned[MAX_PARAMS]; unsigned n;
} Params;

/* Process-wide non-repeating permit identity. Native transaction IDs never
 * leave the process and are not persisted; distinct worker connections must
 * not accidentally issue the same capability ID. */
static _Atomic uint64_t tx_sequence=0;
static uint64_t next_tx_id(void){
    uint64_t old=atomic_load_explicit(&tx_sequence,memory_order_relaxed);
    while(old<UINT64_MAX){
        if(atomic_compare_exchange_weak_explicit(&tx_sequence,&old,old+1,memory_order_relaxed,memory_order_relaxed))return old+1;
    }
    return 0;
}
static uint64_t now_ms(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) return 0;
    return (uint64_t)t.tv_sec * 1000 + (uint64_t)t.tv_nsec / 1000000;
}
static uint64_t min64(uint64_t a,uint64_t b){return a<b?a:b;}
static void drop(D2 *c) { if(c->pg) PQfinish(c->pg);c->pg=NULL;c->tx=0;c->tx_deadline=0; }
static void clear_secret(char *p,size_t n){if(p){volatile char *q=p;while(n--)*q++=0;free(p);}}
static char *cstring(const unsigned char *p,size_t n,size_t max) {
    if(!p||!n||n>max||memchr(p,0,n))return NULL;
    char *s=malloc(n+1);if(s){memcpy(s,p,n);s[n]=0;}return s;
}
static char *textparam(const unsigned char *p,size_t n) {
    if(n>D2_MAX_INPUT||(n&&memchr(p,0,n)))return NULL;
    char *s=malloc(n+1);if(s){if(n)memcpy(s,p,n);s[n]=0;}return s;
}
static unsigned read32(const unsigned char *p){
    return (unsigned)p[0]|((unsigned)p[1]<<8)|((unsigned)p[2]<<16)|((unsigned)p[3]<<24);
}
static void put32(unsigned char *p,unsigned v){
    p[0]=v&255;p[1]=(v>>8)&255;p[2]=(v>>16)&255;p[3]=(v>>24)&255;
}
static int append(Frame *f,const void *p,size_t n){
    if(n>MAX_RESULT-f->len)return DECODE;
    if(f->len+n>f->cap){
        size_t cap=f->cap?f->cap:256;
        while(cap<f->len+n)cap*=2;
        if(cap>MAX_RESULT)cap=MAX_RESULT;
        unsigned char *next=realloc(f->p,cap);
        if(!next)return INTERNAL;
        f->p=next;f->cap=cap;
    }
    if(n)memcpy(f->p+f->len,p,n);
    f->len+=n;return OK;
}
static int u32(Frame *f,unsigned v){unsigned char b[4];put32(b,v);return append(f,b,4);}
static int bytes(Frame *f,const void *p,size_t n){
    if(n>MAX_RESULT)return DECODE;
    int e=u32(f,(unsigned)n);return e?e:append(f,p,n);
}
static void params_free(Params *p){
    for(unsigned i=0;i<p->n;i++)if(p->owned[i])clear_secret(p->owned[i],(size_t)p->lens[i]+1);
}
static int params_read(Params *p,const unsigned char *b,size_t n){
    if(n<4||n>D2_MAX_INPUT)return USAGE;
    p->n=read32(b);if(p->n>MAX_PARAMS){p->n=0;return USAGE;}
    size_t off=4;
    for(unsigned i=0;i<p->n;i++){
        if(n-off<5)return USAGE;
        unsigned tag=b[off++],len=read32(b+off);off+=4;
        if(len>n-off||len>INT_MAX)return USAGE;
        p->lens[i]=(int)len;
        if(tag==0){if(len)return USAGE;p->v[i]=NULL;}
        else if(tag==5){
            p->oids[i]=17;p->fmts[i]=1;
            p->v[i]=(const char*)(b+off); /* nonnull for empty bytea */
        }else{
            switch(tag){case 1:p->oids[i]=16;break;case 2:p->oids[i]=20;break;
                case 3:p->oids[i]=701;break;case 4:p->oids[i]=0;break;default:return USAGE;}
            p->owned[i]=textparam(b+off,len);
            if(!p->owned[i])return USAGE;
            p->v[i]=p->owned[i];
        }
        off+=len;
    }
    return off==n?OK:USAGE;
}
/* Application-owned monotonic deadline; libpq's async connect ignores connect_timeout. */
static int wait_fd(PGconn *p,short events,uint64_t deadline){
    int fd=PQsocket(p);if(fd<0)return CONNECTION;
    for(;;){
        uint64_t now=now_ms();if(!now||now>=deadline)return TIMEOUT;
        uint64_t rem=deadline-now;
        struct pollfd f={.fd=fd,.events=events};
        int r=poll(&f,1,(int)min64(rem,INT_MAX));
        if(r==0)return TIMEOUT;
        if(r<0){if(errno==EINTR)continue;return CONNECTION;}
        /* Let libpq read a pending TLS close/error as well. */
        if(f.revents&POLLNVAL)return CONNECTION;
        if(f.revents&(events|POLLERR|POLLHUP))return OK;
    }
}
static int error_code(PGresult *res){
    const char *s=PQresultErrorField(res,PG_DIAG_SQLSTATE);
    if(!s||strlen(s)!=5)return INTERNAL;
    if(!strcmp(s,"23505"))return UNIQUE;
    if(!strcmp(s,"23503"))return FK;
    if(!strcmp(s,"55P03")||!strcmp(s,"40001")||!strcmp(s,"40P01"))return BUSY;
    if(!strcmp(s,"57014")||!strcmp(s,"25P04"))return TIMEOUT;
    if(!strncmp(s,"23",2))return CONSTRAINT;
    if(!strncmp(s,"08",2)||!strncmp(s,"28",2))return CONNECTION;
    if(!strncmp(s,"42",2))return SYNTAX;
    if(!strncmp(s,"25",2))return TX;
    if(!strncmp(s,"22",2))return DECODE;
    return INTERNAL;
}
static int header(Frame *f,PGresult *r,unsigned *cols,size_t *rows_at){
    int nc=PQnfields(r);if(nc<0||nc>MAX_COLUMNS)return DECODE;
    *cols=(unsigned)nc;int e=u32(f,*cols);if(e)return e;
    for(int col=0;col<nc;col++){
        const char *name=PQfname(r,col);if(!name)return DECODE;
        size_t len=strlen(name);if(len>1024)return DECODE;
        if((e=bytes(f,name,len)))return e;
    }
    *rows_at=f->len;return u32(f,0);
}
static int field(Frame *f,PGresult *r,int row,int col){
    unsigned char tag;
    if(PQgetisnull(r,row,col)){tag=0;int e=append(f,&tag,1);return e?e:u32(f,0);}
    const char *v=PQgetvalue(r,row,col);int l=PQgetlength(r,row,col);
    if(l<0||l>MAX_RESULT)return DECODE;
    size_t n=(size_t)l;
    switch(PQftype(r,col)){
        case 16:tag=1;break;
        case 20:case 21:case 23:tag=2;break;
        case 700:case 701:tag=3;break;
        case 19:case 25:case 1042:case 1043:case 114:case 3802:tag=4;break;
        case 17:{
            tag=5;size_t len=0;unsigned char *raw=PQunescapeBytea((const unsigned char*)v,&len);
            if(!raw)return DECODE;
            int e=append(f,&tag,1);if(!e)e=bytes(f,raw,len);PQfreemem(raw);return e;
        }
        default:return DECODE;
    }
    int e=append(f,&tag,1);return e?e:bytes(f,v,n);
}
static int changes(PGresult *r,int64_t *out){
    const char *s=PQcmdTuples(r);if(!s||!*s){*out=0;return OK;}
    uint64_t x=0;
    for(;*s;s++){if(*s<'0'||*s>'9'||x>((uint64_t)INT64_MAX-(unsigned)(*s-'0'))/10)return DECODE;x=x*10+(unsigned)(*s-'0');}
    *out=(int64_t)x;return OK;
}
static int result_rows(Frame *f,PGresult *r,unsigned *count,unsigned *cols,size_t *rows_at){
    int e=OK;
    if(!f->len){e=header(f,r,cols,rows_at);if(e)return e;}
    if(PQnfields(r)!=(int)*cols)return DECODE;
    int rows=PQntuples(r);if(rows<0||(unsigned)rows>MAX_ROWS-*count)return DECODE;
    for(int row=0;row<rows;row++){
        for(unsigned col=0;col<*cols;col++)if((e=field(f,r,row,(int)col)))return e;
        (*count)++;
    }
    return OK;
}
/* kind=0 command, kind=1 rows. Server errors are redacted; ambiguous or
 * deadline-lost operation poisons the physical session rather than retrying. */
static int query(D2 *c,const char *s,Params *p,int kind,uint64_t deadline,Frame *f,int64_t *affected,int commit){
    if(!c->pg)return CONNECTION;
    if(!now_ms()||now_ms()>=deadline){drop(c);return TIMEOUT;}
    if(PQsendQueryParams(c->pg,s,(int)p->n,p->oids,p->v,p->lens,p->fmts,0)!=1){drop(c);return CONNECTION;}
    if(kind==1&&PQsetSingleRowMode(c->pg)!=1){drop(c);return INTERNAL;}
    int e=OK;
    for(;;){
        int pending=PQflush(c->pg);
        if(pending<0){drop(c);return CONNECTION;}
        if(!pending)break;
        if((e=wait_fd(c->pg,POLLOUT,deadline))){drop(c);return e;}
    }
    unsigned count=0,cols=0;size_t rows_at=0;int finals=0,server_error=OK;
    for(;;){
        if(!now_ms()||now_ms()>=deadline){drop(c);return TIMEOUT;}
        while(PQisBusy(c->pg)){
            if((e=wait_fd(c->pg,POLLIN,deadline))){drop(c);return e;}
            if(PQconsumeInput(c->pg)!=1){drop(c);return CONNECTION;}
        }
        PGresult *r=PQgetResult(c->pg);
        if(!r)break;
        ExecStatusType st=PQresultStatus(r);
        int rc=OK;
        if(st==PGRES_SINGLE_TUPLE&&kind==1&&!finals)rc=result_rows(f,r,&count,&cols,&rows_at);
        else if(st==PGRES_TUPLES_OK&&kind==1&&!finals){rc=result_rows(f,r,&count,&cols,&rows_at);finals++;}
        else if(st==PGRES_COMMAND_OK&&kind==0&&!finals){
            if(commit&&strcmp(PQcmdStatus(r),"COMMIT"))rc=TX;
            else rc=changes(r,affected);
            finals++;
        }else if(st==PGRES_FATAL_ERROR||st==PGRES_NONFATAL_ERROR){
            rc=error_code(r);finals++;
        }else rc=USAGE;
        PQclear(r);
        if(rc){ /* bounded malformed/over-limit responses: close to avoid unread data */
            if(st!=PGRES_FATAL_ERROR&&st!=PGRES_NONFATAL_ERROR){drop(c);return rc;}
            server_error=rc;
        }
        if(server_error&&PQstatus(c->pg)!=CONNECTION_OK){drop(c);return server_error;}
        /* Post-result PQisBusy must be evaluated after consuming any already
         * buffered input. PQgetResult is nonblocking after PQisBusy==0. */
    }
    if(server_error)return server_error;
    if(finals!=1){drop(c);return INTERNAL;}
    if(kind==1){if(!f->len||rows_at+4>f->len){drop(c);return DECODE;}put32(f->p+rows_at,count);}
    return OK;
}
static int command(D2 *c,const char *s,uint64_t deadline,int commit){
    Params p={0};Frame f={0};int64_t changes=0;
    int e=query(c,s,&p,0,deadline,&f,&changes,commit);free(f.p);return e;
}
static void no_notice(void *arg,const char *msg){(void)arg;(void)msg;}
/* Require a single verified host + pre-resolved numeric hostaddr, so libpq
 * never performs potentially blocking DNS inside a worker. No URI expansion. */
int32_t plasma_d2_open(const unsigned char *host,size_t hn,const unsigned char *addr,size_t an,
    uint32_t port,const unsigned char *db,size_t dn,const unsigned char *user,size_t un,
    const unsigned char *password,size_t pn,const unsigned char *ca,size_t cn,
    uint32_t connect_ms,uint32_t statement_ms,uint32_t lock_ms,uint32_t tx_ms,uint64_t *out){
    *out=0;
    if(port==0||port>65535||connect_ms<100||connect_ms>30000||statement_ms<100||
       statement_ms>30000||lock_ms<1||lock_ms>statement_ms||tx_ms<statement_ms||tx_ms>120000||
       PQlibVersion()<170000)return USAGE;
    char *h=cstring(host,hn,253),*a=cstring(addr,an,64),*d=cstring(db,dn,63),
         *u=cstring(user,un,63),*pw=cstring(password,pn,1024),*root=cstring(ca,cn,4096);
    int rc=USAGE;PGconn *pg=NULL;
    unsigned char binary_addr[16];
    if(!h||!a||!d||!u||!pw||!root||root[0]!='/'||
        (inet_pton(AF_INET,a,binary_addr)!=1&&inet_pton(AF_INET6,a,binary_addr)!=1)||
        strchr(h,',')||strchr(h,'/')||strchr(h,' '))goto done;
    // Explicit policy-bearing values; don't allow libpq service/environment
    // indirection or inherited client cert credentials.
    if(getenv("PGSERVICE")||getenv("PGSERVICEFILE")||getenv("PGSSLCERT")||getenv("PGSSLKEY"))goto done;
    char portbuf[8],opts[512];snprintf(portbuf,sizeof(portbuf),"%u",port);
    int k=snprintf(opts,sizeof(opts),"-c statement_timeout=%u -c lock_timeout=%u -c idle_in_transaction_session_timeout=%u -c transaction_timeout=%u -c synchronous_commit=on -c search_path=public",statement_ms,lock_ms,tx_ms,tx_ms);
    if(k<0||(size_t)k>=sizeof(opts))goto done;
    const char *keys[]={"host","hostaddr","port","dbname","user","password","sslmode","sslrootcert",
        "ssl_min_protocol_version","gssencmode","channel_binding","require_auth","passfile",
        "sslcert","sslkey","client_encoding","options","application_name","target_session_attrs",NULL};
    const char *vals[]={h,a,portbuf,d,u,pw,"verify-full",root,"TLSv1.2","disable","require",
        "scram-sha-256","/dev/null","/nonexistent/board-client.crt","/nonexistent/board-client.key","UTF8",opts,"board","read-write",NULL};
    uint64_t start=now_ms(),deadline=start+connect_ms;
    if(!start){rc=INTERNAL;goto done;}
    pg=PQconnectStartParams(keys,vals,0);
    if(!pg){rc=CONNECTION;goto done;}
    if(PQstatus(pg)==CONNECTION_BAD){rc=CONNECTION;goto done;}
    PQsetNoticeProcessor(pg,no_notice,NULL);
    for(;;){
        if(now_ms()>=deadline){rc=TIMEOUT;goto done;}
        PostgresPollingStatusType st=PQconnectPoll(pg);
        if(st==PGRES_POLLING_OK)break;
        if(st==PGRES_POLLING_FAILED){rc=CONNECTION;goto done;}
        if(st==PGRES_POLLING_READING)rc=wait_fd(pg,POLLIN,deadline);
        else if(st==PGRES_POLLING_WRITING)rc=wait_fd(pg,POLLOUT,deadline);
        else {rc=CONNECTION;goto done;}
        if(rc)goto done;
    }
    if(PQstatus(pg)!=CONNECTION_OK||!PQsslInUse(pg)||PQserverVersion(pg)<170000||PQsetnonblocking(pg,1)!=0||
       (!PQparameterStatus(pg,"client_encoding")||strcmp(PQparameterStatus(pg,"client_encoding"),"UTF8"))||
       (!PQparameterStatus(pg,"server_encoding")||strcmp(PQparameterStatus(pg,"server_encoding"),"UTF8"))){rc=CONNECTION;goto done;}
    D2 *c=calloc(1,sizeof(*c));
    if(!c){rc=INTERNAL;goto done;}
    if(pthread_mutex_init(&c->mu,NULL)){free(c);rc=INTERNAL;goto done;}
    c->pg=pg;c->statement_ms=statement_ms;c->tx_ms=tx_ms;pg=NULL;
    *out=(uint64_t)(uintptr_t)c;rc=OK;
done:
    if(pg)PQfinish(pg);
    clear_secret(pw,pn+1);free(h);free(a);free(d);free(u);free(root);return rc;
}
void plasma_d2_close(uint64_t handle){
    D2 *c=(D2*)(uintptr_t)handle;if(!c)return;
    pthread_mutex_lock(&c->mu);drop(c);pthread_mutex_unlock(&c->mu);
    pthread_mutex_destroy(&c->mu);free(c);
}
static uint64_t op_deadline(D2 *c){
    uint64_t end=now_ms()+c->statement_ms;
    return c->tx?min64(end,c->tx_deadline):end;
}
int32_t plasma_d2_begin(uint64_t handle,int32_t mode,uint64_t *out){
    *out=0;D2 *c=(D2*)(uintptr_t)handle;if(!c)return USAGE;
    if(pthread_mutex_trylock(&c->mu))return BUSY;
    int e=USAGE;
    if(c->pg&&!c->tx&&PQtransactionStatus(c->pg)==PQTRANS_IDLE){
        const char *s=mode==0?"BEGIN ISOLATION LEVEL READ COMMITTED READ WRITE":mode==1?"BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY":NULL;
        if(s){
            uint64_t id=next_tx_id();
            if(!id){pthread_mutex_unlock(&c->mu);return INTERNAL;}
            uint64_t d=now_ms()+c->tx_ms;
            e=command(c,s,min64(d,now_ms()+c->statement_ms),0);
            if(!e){if(!c->pg||PQtransactionStatus(c->pg)!=PQTRANS_INTRANS){drop(c);e=TX;}
                else {c->tx=id;c->tx_deadline=d;*out=c->tx;}}
        }
    }else if(!c->pg)e=CONNECTION;
    pthread_mutex_unlock(&c->mu);return e;
}
int32_t plasma_d2_end(uint64_t handle,uint64_t id,int32_t commit){
    D2 *c=(D2*)(uintptr_t)handle;if(!c||!id)return USAGE;
    if(pthread_mutex_trylock(&c->mu))return BUSY;
    int e=TX;
    if(!c->pg)e=CONNECTION;
    else if(c->tx==id){
        // Rollback gets a fresh bounded deadline even after the application's
        // transaction deadline. A lost commit reply is never retried.
        uint64_t d=commit?op_deadline(c):now_ms()+c->statement_ms;
        e=command(c,commit?"COMMIT":"ROLLBACK",d,commit);
        if(e||!c->pg||PQtransactionStatus(c->pg)!=PQTRANS_IDLE){if(!e)e=TX;drop(c);}
        else {c->tx=0;c->tx_deadline=0;}
    }
    pthread_mutex_unlock(&c->mu);return e;
}
/* Db.run accepts static repository/migration statement kinds. Never let a
 * generic row call commit or open a transaction ahead of the scoped API.
 * Extended protocol also rejects multiple statements. */
static int allowed_sql(const char *s,uint64_t id){
    while(*s==' '||*s=='\t'||*s=='\r'||*s=='\n')s++;
    static const char *allowed[]={"SELECT","INSERT","UPDATE","DELETE","CREATE","ALTER","DROP","TRUNCATE","WITH","EXPLAIN","SHOW",NULL};
    for(size_t i=0;allowed[i];i++){
        size_t n=strlen(allowed[i]);
        if(!strncmp(s,allowed[i],n)&&(s[n]==' '||s[n]=='\t'||s[n]=='\r'||s[n]=='\n'||s[n]=='('))return 1;
    }
    // sql.InTx managed savepoint names are only sp_<nonzero decimal>.
    if(id){
        const char *prefixes[]={"SAVEPOINT sp_","RELEASE SAVEPOINT sp_","ROLLBACK TO SAVEPOINT sp_",NULL};
        for(size_t i=0;prefixes[i];i++){
            size_t n=strlen(prefixes[i]);
            if(!strncmp(s,prefixes[i],n)){
                const char *q=s+n;if(*q<'1'||*q>'9')return 0;
                while(*q>='0'&&*q<='9')q++;
                return *q==0;
            }
        }
    }
    return 0;
}
int32_t plasma_d2_run(uint64_t handle,uint64_t id,int32_t kind,const unsigned char *sql,size_t sn,
    const unsigned char *parameters,size_t pn,int64_t *affected,uint64_t *frame,uint64_t *frame_len){
    *affected=0;*frame=0;*frame_len=0;
    D2 *c=(D2*)(uintptr_t)handle;if(!c||kind<0||kind>1)return USAGE;
    if(pthread_mutex_trylock(&c->mu))return BUSY;
    int e=USAGE;Params p={0};Frame f={0};char *s=NULL;
    if(!c->pg){e=CONNECTION;goto done;}
    if(c->tx!=id){e=TX;goto done;}
    s=cstring(sql,sn,MAX_SQL);if(!s||!allowed_sql(s,id))goto done;
    e=params_read(&p,parameters,pn);if(e)goto done;
    e=query(c,s,&p,kind,op_deadline(c),&f,affected,0);
    if(e)goto done;
    // Reject raw transaction control through the generic SQL path. On Auto it
    // may not leave a transaction open; in an active tx, never permit a raw
    // COMMIT to return success. Only trusted repository SQL may enter here.
    if((!id&&PQtransactionStatus(c->pg)!=PQTRANS_IDLE)||
       (id&&PQtransactionStatus(c->pg)!=PQTRANS_INTRANS&&PQtransactionStatus(c->pg)!=PQTRANS_INERROR)){
        drop(c);e=TX;goto done;
    }
    if(kind){*frame=(uint64_t)(uintptr_t)f.p;*frame_len=f.len;f.p=NULL;}
done:
    params_free(&p);free(f.p);free(s);pthread_mutex_unlock(&c->mu);return e;
}
int32_t plasma_d2_frame_copy(uint64_t handle,uint64_t size,unsigned char *out,size_t cap){
    if(!handle||size!=cap||size>MAX_RESULT)return USAGE;
    memcpy(out,(const void*)(uintptr_t)handle,cap);return OK;
}
void plasma_d2_frame_free(uint64_t handle){free((void*)(uintptr_t)handle);}
