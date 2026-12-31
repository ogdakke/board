#!/usr/bin/env python3
"""Independent in-image runtime checks executed as actual non-root app user."""
import ctypes, hashlib, json, os, re, stat, subprocess, sys
from pathlib import Path
def require(ok,code):
    if not ok:raise SystemExit(code)
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def regular(p,mode):
    s=p.lstat()
    require(stat.S_ISREG(s.st_mode) and not p.is_symlink() and s.st_uid==s.st_gid==0 and stat.S_IMODE(s.st_mode)==mode,'unsafe packaged file')
def webtree(root):
    require(root.is_dir() and not root.is_symlink(),'missing static root')
    files={};total=0
    for p in sorted(root.rglob('*')):
        s=p.lstat();require(s.st_uid==s.st_gid==0 and not p.is_symlink(),'unsafe static owner/type')
        if p.is_dir():
            require(stat.S_IMODE(s.st_mode)==0o755,'unsafe static dir mode')
        else:
            regular(p,0o644);total+=s.st_size
            require(total<=128*1024*1024 and len(files)<100000,'static bound')
            files[p.relative_to(root)]=digest(p)
    names={p.as_posix() for p in files}
    require({'index.html','landing.html','privacy.html','.vite/manifest.json'}<=names and any(x.startswith('assets/') and x.endswith('.js') for x in names),'static web incomplete')
    h=hashlib.sha256()
    for p,d in sorted(files.items()):h.update((p.as_posix()+'\0'+d+'\n').encode())
    return h.hexdigest(),len(files),total
def main():
    require(len(sys.argv) in (4,5),'runtime verification arguments')
    expected_board,expected_lib,ver=sys.argv[1:4]
    expected_web=sys.argv[4] if len(sys.argv)==5 else None
    require(all(re.fullmatch('[0-9a-f]{64}',s) for s in sys.argv[1:3]+sys.argv[4:]) and re.fullmatch('[0-9]{6}',ver),'invalid expected receipt')
    require(os.getuid()==os.getgid()==10001,'expected non-root app identity')
    board=Path('/usr/local/bin/plasma');lib=Path('/opt/board/lib/libpq.so.5')
    regular(board,0o755);regular(lib,0o644)
    require(digest(board)==expected_board and digest(lib)==expected_lib,'native artifact bytes mismatch')
    pq=ctypes.CDLL(str(lib));pq.PQlibVersion.restype=ctypes.c_int
    require(pq.PQlibVersion()==int(ver) and int(ver)>=170000,'libpq runtime version mismatch')
    linked=subprocess.check_output(['ldd',str(board)],text=True)
    require('/opt/board/lib/libpq.so.5' in linked and 'not found' not in linked,'native runtime link mismatch')
    web=Path('/opt/board/web')
    tree,count,total=None,0,0
    if expected_web is None:
        require(not web.exists(),'unexpected static web assets')
    else:
        tree,count,total=webtree(web)
        require(tree==expected_web,'static web tree mismatch')
    for p in ('google','mcp','s3'):
        d=Path('/opt/board/providers')/p
        require(not d.is_symlink() and d.is_dir(),'missing provider')
        for q in d.rglob('*'):
            s=q.lstat()
            require(not q.is_symlink() and s.st_uid==s.st_gid==0 and not (s.st_mode&0o022) and (q.is_file() or q.is_dir()),'unsafe provider bytes')
        regular(d/'helper.py',0o644)
        if p=='mcp':regular(d/'authorization.py',0o644)
        require(os.access(d/'helper.py',os.R_OK),'provider helper unreadable')
        script={'google':'import authlib, joserfc, requests, cryptography','mcp':'import sys; sys.path.insert(0,"/opt/board/providers/mcp"); import authorization,authlib,joserfc,cryptography','s3':'import boto3,botocore'}[p]
        subprocess.run([d/'venv/bin/python','-I','-B','-c',script],check=True)
    data=Path('/var/lib/plasma');ds=data.stat()
    require(ds.st_uid==ds.st_gid==10001 and stat.S_IMODE(ds.st_mode)==0o700,'unsafe app data dir')
    print(json.dumps(dict(boardSha256=expected_board,libpqSha256=expected_lib,libpqVersion=int(ver),webTreeSha256=tree,webFiles=count,webBytes=total,user=10001,providers=3),sort_keys=True))
if __name__=='__main__':main()
