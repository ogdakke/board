#!/usr/bin/env python3
"""Internal synthetic HTTP client inside clean-install Docker fixture.
Only its named private fixture-state volume contains synthetic cookies.
"""
import http.client,json,os,re,sys
from pathlib import Path
from urllib.parse import urlsplit,parse_qs,urlencode,quote
ROOT=Path('/fixture-state');STATE=ROOT/'state.json';ORIGIN='https://plasma-oci.test'
class Browser:
    def __init__(self):self.cookies={};self.csrf=None
    def request(self,path,method='GET',body=None,auth=True,unsafe=False):
        assert path.startswith('/')
        hdr={'Host':'plasma-oci.test'}
        if auth and self.cookies:hdr['Cookie']='; '.join(k+'='+v for k,v in self.cookies.items())
        if unsafe:hdr.update({'Origin':ORIGIN,'X-Board-CSRF':self.csrf or '','Content-Type':'application/json'})
        if isinstance(body,dict):body=json.dumps(body).encode()
        conn=http.client.HTTPConnection('plasma-app',8080,timeout=30)
        try:
            conn.request(method,path,body=body,headers=hdr);resp=conn.getresponse();data=resp.read(2*1024*1024+1);assert len(data)<=2*1024*1024
            fields=resp.getheaders()
            for k,v in fields:
                if k.lower()=='set-cookie':
                    n,value=v.split(';',1)[0].split('=',1)
                    assert n.startswith('__Host-board-') and '; secure' in v.lower() and '; path=/' in v.lower() and '; domain=' not in v.lower()
                    if value:self.cookies[n]=value
                    else:self.cookies.pop(n,None)
            return resp.status,data,fields
        finally:conn.close()
    def js(self,path,method='GET',body=None):
        code,data,_=self.request(path,method,body,unsafe=method!='GET')
        assert code in (200,201),'unexpected HTTP status '+str(code)
        return json.loads(data)
    def static_health(self):
        code,raw,_=self.request('/health/ready',auth=False);assert code==200
        code,raw,hdr=self.request('/board/sign-in',auth=False);assert code==200 and b'/board/assets/' in raw
        asset=re.search(rb'(/board/assets/[^"\']+\.js)',raw)
        assert asset is not None
        code,js,_=self.request(asset.group(1).decode(),auth=False);assert code==200 and len(js)>100
    def login(self,proof):
        ses=self.js('/api/session');assert ses['state']=='signedOut';self.csrf=ses['csrf']
        r=self.js('/auth/google/start','POST',{'enrollment':'bootstrap','token':proof})
        url=urlsplit(r['authorizationUrl']);assert url.scheme=='https' and url.hostname=='accounts.google.com'
        state=parse_qs(url.query)['state'][0]
        code,_,hdr=self.request('/auth/google/callback?'+urlencode({'state':state,'code':'owner'}))
        assert code==303 and any(k.lower()=='location' and v=='/board/workspaces' for k,v in hdr)
        ses=self.js('/api/session');assert ses['state']=='signedIn' and len(ses['workspaces'])==1
        self.csrf=ses['csrf'];base=ses['workspaces'][0]['apiBase'];assert re.fullmatch(r'/workspaces/[A-Za-z0-9_-]{1,128}',base)
        return base,ses['actor']
def first():
    b=Browser();b.static_health();proof=sys.stdin.read(8192).strip();assert proof and len(proof)<1024
    base,actor=b.login(proof)
    assert b.js(base+'/channels','POST',{'path':'oci-proof'})['channel']['path']=='oci-proof'
    m=b.js(base+'/messages','POST',{'channel':'oci-proof','text':'Synthetic OCI persistent root','id':'oci-root'})['message'];mid=m['id']
    b.js(base+'/messages','POST',{'re':mid,'text':'Synthetic OCI persistent reply','id':'oci-reply'})
    task=b.js(base+'/tasks','POST',{'channel':'oci-proof','text':'Synthetic OCI task','id':'oci-task','claim':True,'lease':60})
    tid=task['task']['id'];claim=task['claim']
    b.js(base+'/tasks/'+tid+'/complete','POST',{'epoch':claim['epoch'],'token':claim['token'],'result':'synthetic OCI done'})
    assert b.request(base+'/messages/'+quote(mid,safe=''),auth=False)[0]==401
    os.umask(0o077)
    with STATE.open('x') as out:json.dump(dict(base=base,actor=actor,mid=mid,tid=tid,cookies=b.cookies,csrf=b.csrf),out)
    STATE.chmod(0o600)
    print('ACTUAL_CLEAN_CONTAINER_SIGNED_LOGIN_STATIC_THREAD_TASK_AND_UNAUTHORIZED_DENIAL_PASS',flush=True)
def verify():
    s=json.loads(STATE.read_text());b=Browser();b.static_health();b.cookies=s['cookies'];b.csrf=s['csrf']
    ses=b.js('/api/session');assert ses['state']=='signedIn' and ses['actor']==s['actor'] and ses['workspaces'][0]['apiBase']==s['base']
    m=b.js(s['base']+'/messages/'+s['mid']);assert m['message']['text']=='Synthetic OCI persistent root' and any(x['text']=='Synthetic OCI persistent reply' for x in m['replies'])
    assert b.js(s['base']+'/messages/'+s['tid'])['message']['task']['state']=='completed'
    print('ACTUAL_CLEAN_CONTAINER_AFTER_RESTART_PERSISTED_SIGNED_SESSION_THREAD_REPLY_TASK_PASS',flush=True)
if __name__=='__main__':
    if sys.argv[1]=='first':first()
    elif sys.argv[1]=='verify':verify()
    else:raise SystemExit(2)
