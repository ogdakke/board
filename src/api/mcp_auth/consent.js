(()=>{'use strict';const key='board-oauth-resume-v1',next=document.querySelector('#oauth-continuation');if(next instanceof HTMLAnchorElement){location.replace(next.href);return}const valid=q=>typeof q==='string'&&q.length>0&&q.length<=16384&&!q.includes('#')&&(()=>{const p=new URLSearchParams(q),keys=[...p.keys()],required=['response_type','client_id','redirect_uri','state','code_challenge','code_challenge_method','resource'];return keys.length<=16&&new Set(keys).size===keys.length&&!p.has('client_secret')&&required.every(k=>p.get(k))&&(!p.has('scope')||!!p.get('scope'))&&p.get('response_type')==='code'&&p.get('code_challenge_method')==='S256'})();if(document.querySelector('#oauth-resume')){let q='';try{const raw=sessionStorage.getItem(key);sessionStorage.removeItem(key);const x=JSON.parse(raw||'null');if(x&&Object.keys(x).length===2&&Number.isFinite(x.expires)&&x.expires>Date.now()&&x.expires<=Date.now()+600000&&valid(x.query))q=x.query}catch(_){}location.replace(q?'/oauth/authorize?'+q:'/board/workspaces');return}const login=document.querySelector('#oauth-signin'),status=document.querySelector('#status');if(login){login.disabled=false;login.addEventListener('click',async()=>{login.disabled=true;try{const query=location.search.slice(1);if(!valid(query))throw new Error();const r=await fetch('/api/session',{credentials:'same-origin',cache:'no-store',redirect:'error'}),s=await r.json();if(!r.ok||typeof s.csrf!=='string')throw new Error();if(s.state==='signedIn'){location.reload();return}if(s.state!=='signedOut')throw new Error();sessionStorage.setItem(key,JSON.stringify({query,expires:Date.now()+600000}));const id=document.getElementById('oauth-provider').value,p=s.providers.find(x=>x.id===id);if(!p||!/^[a-z][a-z0-9-]{0,39}$/.test(id)||p.signInUrl!=='/auth/'+id+'/start')throw new Error();const g=await fetch(p.signInUrl,{method:'POST',credentials:'same-origin',cache:'no-store',redirect:'error',headers:{'Content-Type':'application/json','X-Board-CSRF':s.csrf},body:JSON.stringify({enrollment:'existing',resumeOAuth:true})}),b=await g.json();if(!g.ok||typeof b.authorizationUrl!=='string')throw new Error();const u=new URL(b.authorizationUrl);if(u.protocol!=='https:'||u.origin!==new URL(p.issuer).origin||u.username||u.password||u.hash)throw new Error();location.assign(u.href)}catch(_){try{sessionStorage.removeItem(key)}catch(_){}status.textContent='Sign-in could not be started. Please retry.';login.disabled=false}});return}

// No write takes place while selecting or reviewing. Snapshot the exact sealed
// indexes and masks, then submit that same immutable selection (not DOM labels
// or a newly calculated list). The server still validates the sealed choices,
// current authority, request digest, CSRF, PKCE and mask at final approval.
const RULE_LIMIT=64;
const labels=new Map([[1,'Read'],[2,'Post'],[4,'React'],[8,'Label'],[16,'Sync'],[32,'Register schemas']]);
const effective=(mask,cap)=>((mask&32)?cap:((mask&28)?mask|1:mask))&cap;
const rights=(mask,cap)=>{
  const out=[];
  for(const [bit,name] of labels)if(effective(mask,cap)&bit)out.push(name);
  return out.length?out.join(' · '):'No access';
};
const maskOf=row=>[...row.querySelectorAll('[data-bit]:checked')].reduce((n,b)=>n|Number(b.dataset.bit),0);
const plural=(n,one,many)=>String(n)+' '+(n===1?one:many);
const expiryLabel=new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'long'});
function entrySelected(entry){return !!entry.querySelector('[data-can-selected]:checked')}
function ruleTitle(row){
  return row.dataset.ruleKind==='global'?'All channels':row.dataset.path;
}
function ruleType(row){
  return row.dataset.ruleKind==='global'?'Current and future channels':row.dataset.ruleKind==='subtree'?'Channel and descendants, including future channels':'This channel only';
}
function effectiveChannels(group,rules){
  let granted=0;
  for(const entry of group.querySelectorAll('[data-channel]')){
    const path=entry.dataset.path;
    let best=-1,mask=0;
    for(const r of rules){
      const weight=r.kind==='global'?0:r.kind==='exact'?(r.path===path?4096:-1):((path===r.path||path.startsWith(r.path+'/'))?r.path.length+1:-1);
      if(weight>best){best=weight;mask=effective(r.mask,r.cap)}
    }
    if(mask>0)granted++;
  }
  return granted;
}
for(const f of document.querySelectorAll('form#consent,form#consent-edit')){
  const enroll=f.dataset.enrollment==='true';
  const status=f.querySelector('[role=status]'),approve=f.querySelector('button[value=approve]'),deny=f.querySelector('button[value=deny]');
  const forward=f.querySelector('[data-next]'),back=f.querySelector('[data-back]');
  const pickStep=f.querySelector('[data-select-step]'),reviewStep=f.querySelector('[data-review-step]');
  const steps=[...f.querySelectorAll('[data-step-indicator]')];
  const workspace=f.elements.namedItem('choice'),groups=[...f.querySelectorAll('[data-workspace]')];
  let reviewed=null,busy=false;
  const selected=()=>groups.find(g=>g.dataset.workspace===workspace.value);
  const selectedRows=group=>[...(group?.querySelectorAll('[data-can-selected]:checked')||[])].map(c=>c.closest('[data-can-row]'));
  function capture(){
    const group=selected(),choice=workspace.value,option=workspace.selectedOptions[0];
    if(!option||!choice)return null;
    const rows=enroll?selectedRows(group):[];
    if(enroll&&(!group||rows.length===0||rows.length>RULE_LIMIT))return null;
    const rules=Object.freeze(rows.map(row=>Object.freeze({
      key:row.querySelector('[data-can-selected]').value,path:row.dataset.path,kind:row.dataset.ruleKind,
      title:ruleTitle(row),caption:ruleType(row),mask:maskOf(row),cap:Number(row.dataset.cap)
    })));
    return Object.freeze({choice,workspace:option.textContent,query:location.search.slice(1),rules,
      existing:option.dataset.constraint||'',expires:option.dataset.expiresMs||'',wire:enroll?rules.map(r=>r.key+':'+r.mask).join(','):''});
  }
  function same(a,b){
    return !!a&&!!b&&a.choice===b.choice&&a.query===b.query&&a.wire===b.wire&&a.expires===b.expires;
  }
  function refreshRule(row,active,count){
    const select=row.querySelector('[data-can-selected]'),on=select.checked;
    select.disabled=!active||(!on&&count>=RULE_LIMIT);
    for(const bit of row.querySelectorAll('[data-bit]'))bit.disabled=!active||!on;
    const summary=row.querySelector('[data-rule-summary]');
    summary.textContent=on?rights(maskOf(row),Number(row.dataset.cap)):'No rule';
    summary.classList.toggle('chosen',on);
  }
  function showEditor(entry,on){
    const toggle=entry.querySelector('[data-edit-toggle]');
    toggle.setAttribute('aria-expanded',String(on));
    toggle.textContent=on?'Done':'Configure';
    for(const panel of entry.querySelectorAll('[data-channel-panel]'))panel.hidden=!on;
  }
  function refreshGroup(group){
    const active=group===selected(),count=selectedRows(group).length;
    for(const row of group.querySelectorAll('[data-can-row]'))refreshRule(row,active,count);
    if(!active)return;
    const entries=[...group.querySelectorAll('[data-channel]')];
    const search=group.querySelector('[data-channel-search]'),query=search.value.trim().toLowerCase();
    const filtered=group.querySelector('[data-filter-selected]').getAttribute('aria-pressed')==='true';
    let visible=0,additional=0;
    for(const entry of entries){
      entry.hidden=!(entry.dataset.path.toLowerCase().includes(query)&&(!filtered||entrySelected(entry)));
      const exact=entry.querySelector('[data-rule-kind=exact]'),branch=entry.querySelector('[data-rule-kind=subtree]');
      const exactOn=exact.querySelector('[data-can-selected]').checked,branchOn=branch.querySelector('[data-can-selected]').checked;
      if(branchOn){
        const summary=exact.querySelector('[data-rule-summary]');
        summary.textContent=(exactOn?'This: '+rights(maskOf(exact),Number(exact.dataset.cap))+' / ':'')+'Branch: '+rights(maskOf(branch),Number(branch.dataset.cap));
        summary.classList.add('chosen');
      }
      if(!entry.hidden){visible++;if(!exactOn)additional++}
    }
    group.querySelector('[data-channel-count]').textContent=String(visible)+' of '+String(entries.length);
    group.querySelector('[data-rule-count]').textContent=plural(count,'rule','rules')+' selected · max '+RULE_LIMIT;
    group.querySelector('[data-empty]').hidden=visible!==0;
    const add=group.querySelector('[data-add-visible]');
    add.disabled=!additional||count+additional>RULE_LIMIT;
    add.textContent=additional?'Add '+plural(additional,'visible channel','visible channels'):'Add visible channels';
    group.querySelector('[data-clear]').disabled=!count;
    group.querySelector('[data-limit-note]').hidden=!(count>=RULE_LIMIT||(additional&&count+additional>RULE_LIMIT));
  }
  function update(){
    if(enroll){for(const group of groups)refreshGroup(group)}
    else {
      const current=f.querySelector('[data-existing-preview]');
      if(current)current.textContent=workspace.selectedOptions[0]?.dataset.constraint||'';
    }
    forward.disabled=busy||!capture();
    approve.disabled=busy||!reviewed||reviewStep.hidden;
    deny.disabled=busy;
    back.disabled=busy;
  }
  function openStep(isReview,focus=true){
    pickStep.hidden=isReview;
    pickStep.inert=isReview;
    reviewStep.hidden=!isReview;
    reviewStep.inert=!isReview;
    forward.hidden=isReview;back.hidden=!isReview;approve.hidden=!isReview;
    for(const step of steps){
      if(step.dataset.stepIndicator===(isReview?'review':'select'))step.setAttribute('aria-current','step');
      else step.removeAttribute('aria-current');
    }
    if(focus)(isReview?reviewStep:pickStep).querySelector('h2').focus();
    update();
  }
  if(enroll){
    if(groups.length===1)workspace.value=groups[0].dataset.workspace;
    function changeWorkspace(reset){
      for(const group of groups){
        const active=group===selected();
        group.hidden=!active;
        if(reset){
          for(const input of group.querySelectorAll('[data-can-selected]'))input.checked=false;
          for(const input of group.querySelectorAll('[data-bit]'))input.checked=input.defaultChecked;
          group.querySelector('[data-channel-search]').value='';
          group.querySelector('[data-filter-selected]').setAttribute('aria-pressed','false');
          for(const entry of group.querySelectorAll('[data-channel]'))showEditor(entry,false);
        }
      }
      reviewed=null;
      update();
    }
    workspace.addEventListener('change',()=>changeWorkspace(true));
    for(const group of groups){
      const search=group.querySelector('[data-channel-search]');
      search.addEventListener('input',()=>refreshGroup(group));
      search.addEventListener('keydown',ev=>{if(ev.key==='Enter')ev.preventDefault()});
      group.querySelector('[data-filter-selected]').addEventListener('click',ev=>{
        const b=ev.currentTarget;b.setAttribute('aria-pressed',String(b.getAttribute('aria-pressed')!=='true'));refreshGroup(group);
      });
      group.querySelector('[data-clear]').addEventListener('click',()=>{
        for(const c of group.querySelectorAll('[data-can-selected]'))c.checked=false;
        reviewed=null;update();
      });
      group.querySelector('[data-add-visible]').addEventListener('click',()=>{
        // Bulk selection never selects a wildcard or subtree and preserves
        // existing exact rules. A large search must be narrowed explicitly.
        const items=[...group.querySelectorAll('[data-channel]:not([hidden]) [data-rule-kind=exact] [data-can-selected]:not(:checked)')];
        if(selectedRows(group).length+items.length>RULE_LIMIT)return;
        for(const c of items){c.checked=true;for(const bit of c.closest('[data-can-row]').querySelectorAll('[data-bit]'))bit.checked=bit.defaultChecked}
        reviewed=null;update();
      });
      for(const entry of group.querySelectorAll('[data-channel]')){
        entry.querySelector('[data-edit-toggle]').addEventListener('click',ev=>showEditor(entry,ev.currentTarget.getAttribute('aria-expanded')!=='true'));
      }
      group.addEventListener('change',ev=>{
        if(ev.target.matches('[data-can-selected]')&&ev.target.checked){
          if(selectedRows(group).length>RULE_LIMIT){ev.target.checked=false}
          else if(ev.target.closest('[data-channel]'))showEditor(ev.target.closest('[data-channel]'),true);
        }
        reviewed=null;update();
      });
    }
    changeWorkspace(false);
  }else workspace.addEventListener('change',()=>{reviewed=null;update()});
  forward.addEventListener('click',()=>{
    const draft=capture();if(!draft)return;
    reviewed=draft;
    status.textContent='';
    reviewStep.querySelector('[data-review-workspace]').textContent=draft.workspace;
    const list=reviewStep.querySelector('[data-review-rules]');
    if(enroll){
      list.replaceChildren();
      for(const r of draft.rules){
        const item=document.createElement('li'),left=document.createElement('span'),title=document.createElement('strong'),caption=document.createElement('small'),access=document.createElement('span');
        title.textContent=r.title;caption.textContent=r.caption;access.textContent=rights(r.mask,r.cap);
        left.append(title,caption);item.append(left,access);list.append(item);
      }
      const granted=effectiveChannels(selected(),draft.rules);
      reviewStep.querySelector('[data-review-count]').textContent=plural(draft.rules.length,'rule','rules')+' · '+plural(granted,'current channel','current channels')+' with access';
    }else {
      reviewStep.querySelector('[data-existing-card]').textContent=draft.existing;
      const expiry=reviewStep.querySelector('[data-existing-expiry]');
      expiry.textContent='Access lasts until you revoke it.';
      if(draft.expires){
        const date=new Date(Number(draft.expires));
        expiry.textContent='This existing authorization expires on ';
        const time=document.createElement('time');
        time.dateTime=date.toISOString();
        time.textContent=expiryLabel.format(date);
        expiry.append(time,', unless you revoke it sooner.');
      }
    }
    const details=document.querySelector('.requested');if(details)details.open=true;
    openStep(true);
  });
  back.addEventListener('click',()=>{reviewed=null;status.textContent='';openStep(false)});
  openStep(false,false);
  f.addEventListener('submit',async ev=>{
    ev.preventDefault();
    const decision=ev.submitter?.value;
    if(busy||(decision!=='approve'&&decision!=='deny'))return;
    if(decision==='approve'&&(!reviewed||reviewStep.hidden||!same(reviewed,capture()))){
      reviewed=null;status.textContent='Your selection changed. Review it again before approving.';openStep(false);return;
    }
    const approval=reviewed;busy=true;update();
    try{
      const r=await fetch('/api/session',{credentials:'same-origin',cache:'no-store',redirect:'error'}),s=await r.json();
      if(!r.ok||s.state!=='signedIn'||typeof s.csrf!=='string')throw new Error();
      // Recheck after the asynchronous session request too. A changed
      // selection or navigation is never silently approved.
      if(decision==='approve'&&!same(approval,capture())){
        busy=false;reviewed=null;status.textContent='Your selection changed. Review it again before approving.';openStep(false);return;
      }
      f.elements.namedItem('csrf').value=s.csrf;
      f.elements.namedItem('query').value=decision==='approve'?approval.query:location.search.slice(1);
      f.elements.namedItem('decision').value=decision;
      if(decision==='approve')workspace.value=approval.choice;
      if(enroll){
        f.elements.namedItem('channels').value=decision==='approve'?approval.wire:'-';
        f.elements.namedItem('confirm').value=decision==='approve'?'yes':'no';
        if(decision==='deny')workspace.value='';
      }
      HTMLFormElement.prototype.submit.call(f);
    }catch(_){
      busy=false;status.textContent='Your session could not be verified. Sign in to Plasma and reload this page.';update();
    }
  });
}
})();
