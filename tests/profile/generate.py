"""Generate native assertions from actual upstream vectors; no local oracle."""
import json,sys
from pathlib import Path
src,dest=map(Path,sys.argv[1:3])
data=json.loads(src.read_text())
assert data["rev"]=="b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478"
def q(value):
    if all(32<=ord(c)<=126 for c in value) and "${" not in value:
        return json.dumps(value)
    return '(std.text.from_utf8_slice(['+','.join(f'{b}u8' for b in value.encode())+'])??"")'
def opt(value):return '.None' if value is None else '.Some('+q(value)+')'
def b(v):return 'true' if v else 'false'
out=['namespace board.auth.profile', '''
priv fn expect_name(raw:str,valid:bool,canon:Option<str>,above:Option<str>,shown:Option<str>) fails {Error} {
    assert valid_name(raw)==valid
    let got:Option<str>=try canonical_name(raw)
    assert got==canon
    if got is .Some(path) {
        assert profile_above(path)?==above
        assert Option.Some(shown_name(raw)?)==shown
    }
}
priv fn expect_header(raw:str,name:Option<str>,avatar:Option<str>) {
    let v:Option<Header>=try parse_header(raw)
    if name is .Some(n) {
        let .Some(h)=v else {assert false;return}
        assert h.name==n&&h.avatar==avatar
    } else {assert v.is_none()}
}
priv fn selection(principal_id:str,raw:Option<str>)->Selection fails {Error} {
    select_profile(principal_id,"Ada",checked_claim(raw)?)?
}
priv fn expect_selection(principal_id:str,raw:Option<str>,valid:bool,profile:Option<str>,handle:str,name:str,avatar:Option<str>) {
    let got:Option<Selection>=try selection(principal_id,raw)
    if !valid {assert got.is_none();return}
    let .Some(s)=got else {assert false;return}
    assert s.handle==handle&&s.name==name&&s.avatar==avatar
    assert path(s.identity.clone())==profile&&principal(s.identity)==principal_id
}
priv fn expect_ownership(a:str,ap:Option<str>,b:str,bp:Option<str>,owns:bool,exact:bool) fails {Error} {
    let left=identity(a,ap)?
    let right=identity(b,bp)?
    assert wrote_as(left.clone(),right.clone())==owns
    assert same_actor(left.clone(),right.clone())==exact
    assert matches_named_actor(left.clone(),right.clone(),true)==owns
    assert matches_named_actor(left,right,false)==exact
}
priv fn expect_change(a:str,ap:Option<str>,b:str,bp:Option<str>,exists:bool,readable:bool,blind:bool,post:bool,want:ChangeDecision) fails {Error} {
    assert author_change(identity(a,ap)?,identity(b,bp)?,exists,readable,blind,post)==want
}
priv fn expect_listed(principal_id:str,profile:Option<str>,handle_key:str,prefix_key:Option<str>,named:bool,shown:bool,want:bool) fails {Error} {
    assert listed(identity(principal_id,profile)?,handle_key,prefix_key,named,shown)==want
}
priv fn expect_filter(raw:str,name:str,under:bool) {
    let f=name_or_under(raw)
    assert f.name==name&&f.under==under
}
''']
def group(label,lines,chunk=32):
    for i in range(0,len(lines),chunk):
        out.append(f'test "{label} {i//chunk+1}" {{\n'+'\n'.join('    '+s for s in lines[i:i+chunk])+'\n}')
group("upstream profile names",[
    f"expect_name({q(x['name'])},{b(x['valid'])},{opt(x['canonical'])},{opt(x['above'])},{opt(x['shown'])})?" for x in data['names']
])
group("upstream profile header items",[
    f"expect_header({q(x['raw'])},{opt(x['parsed']['name'] if x['parsed'] is not None else None)},{opt(x['parsed']['avatar'] if x['parsed'] is not None else None)})" for x in data['headers']
])
group("upstream profile selection",[
    f"expect_selection({q(x['principal'])},{opt(x['raw'])},{b(x['result'] is not None)},{opt(x['result']['profile'] if x['result'] is not None else None)},{q(x['result']['handle'] if x['result'] is not None else '')},{q(x['result']['name'] if x['result'] is not None else '')},{opt(x['result']['avatar'] if x['result'] is not None else None)})" for x in data['claims']
])
rows=data['rows']
group("upstream profile ownership",[
    f"expect_ownership({q(rows[i]['principal'])},{opt(rows[i]['profile'])},{q(rows[j]['principal'])},{opt(rows[j]['profile'])},{b(owns)},{b(i==j)})?" for i,j,owns in data['owned']
])
decisions={200:'Permit',403:'Forbidden',404:'NotFound'}
group("upstream standard author edit and delete",[
    f"expect_change({q(rows[x['i']]['principal'])},{opt(rows[x['i']]['profile'])},{q(rows[x['j']]['principal'])},{opt(rows[x['j']]['profile'])},{b(x['exists'])},{b(x['read'])},{b(x['blind'])},{b(x['post'])},ChangeDecision.{decisions[x['status']]})?" for x in data['changes']
])
directory=[]
for x in data['directory']:
    for row in rows:
        shown=not x['hide'] or (not row['id'].endswith('/812') and not row['id'].endswith('+claude'))
        directory.append(
            f"expect_listed({q(row['principal'])},{opt(row['profile'])},{q(row['handle'].lower())},{opt(x['prefix'].lower() if x['prefix'] is not None else None)},{b(x['named'])},{b(shown)},{b(row['id'] in x['ids'])})?"
        )
group("upstream profile directory shape",directory)
group("upstream actor name filters",[
    f"expect_filter({q(x['value'])},{q(x['name'])},{b(x['under'])})" for x in data['filters']
])
# Local safety constraints: identity uses explicit verified relations even
# if a historical opaque actor identifier contains an upstream separator.
# These states are not accepted as hosted subjects by the pinned verifier;
# deliberately keep them out of upstream differential claims.
out.append('''
test "opaque principal separators never grant ownership" {
    let root=identity("opaque+child",.None)?
    let other=identity("opaque",.Some("child"))?
    assert !same_actor(root.clone(),other.clone())
    assert !wrote_as(root.clone(),other.clone())
    assert !wrote_as(other,root)
}
test "stored profile paths must already be canonical" {
    let bad:Option<Identity>=try identity("opaque",.Some("Claude/812"))
    assert bad.is_none()
    let malformed:Option<Identity>=try identity("opaque",.Some("claude/812_"))
    assert malformed.is_none()
    let empty:Option<Identity>=try identity("",.None)
    assert empty.is_none()
}
test "depth bypass never bypasses visibility" {
    let child=identity("u",.Some("claude/812"))?
    assert !listed(child.clone(),"u/claude/812",.None,true,false)
    assert listed(child.clone(),"u/claude/812",.None,true,true)
    assert !listed(child,"u/claude/812",.None,false,true)
}
''')
dest.write_text('\n'.join(out)+'\n')
print(f"fixture assertions: names={len(data['names'])} header_items={len(data['headers'])} selections={len(data['claims'])} ownership={len(data['owned'])} author_changes={len(data['changes'])} directory_rows={len(directory)} filters={len(data['filters'])}")
