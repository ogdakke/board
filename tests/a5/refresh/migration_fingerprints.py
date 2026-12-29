"""Independent v1/v2 preservation and v3 catalog calculation, disposable only."""
from pathlib import Path
import hashlib,json,sqlite3,struct,sys,re
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'tests/d2'))
from fixture import cluster
import psycopg

V3=[
"CREATE TABLE mcp_oauth_refresh_families(code_digest TEXT PRIMARY KEY NOT NULL REFERENCES mcp_oauth_codes(digest), issuer TEXT NOT NULL, issued_at INTEGER, expires_at INTEGER, current_generation INTEGER NOT NULL DEFAULT 0 CHECK(current_generation>=0 AND current_generation<=1000000), revoked_ms INTEGER CHECK(revoked_ms IS NULL OR revoked_ms>=0), CHECK((issued_at IS NULL AND expires_at IS NULL AND current_generation=0) OR (issued_at IS NOT NULL AND issued_at>=0 AND expires_at IS NOT NULL AND expires_at>issued_at AND expires_at-issued_at<=2592000)))",
"CREATE TABLE mcp_oauth_refresh_tokens(digest TEXT PRIMARY KEY NOT NULL CHECK(length(digest)=64), code_digest TEXT NOT NULL REFERENCES mcp_oauth_refresh_families(code_digest), generation INTEGER NOT NULL CHECK(generation>=0 AND generation<=1000000), issued_at INTEGER NOT NULL CHECK(issued_at>=0), consumed_ms INTEGER CHECK(consumed_ms IS NULL OR consumed_ms>=0), UNIQUE(code_digest,generation))",
"CREATE TABLE mcp_oauth_refresh_access(credential_id TEXT PRIMARY KEY NOT NULL REFERENCES credentials(credential_id), code_digest TEXT NOT NULL, generation INTEGER NOT NULL CHECK(generation>0 AND generation<=1000000), issued_at INTEGER NOT NULL CHECK(issued_at>=0), UNIQUE(code_digest,generation), FOREIGN KEY(code_digest,generation) REFERENCES mcp_oauth_refresh_tokens(code_digest,generation))",
]
def pg_v3():
 return [x.replace(' TEXT',' TEXT COLLATE "C"').replace(' INTEGER',' BIGINT') for x in V3]
def digest(domain,values):
 h=hashlib.sha256(domain.encode()+b"\0")
 for v in values:
  b=v.encode();h.update(struct.pack('>Q',len(b)));h.update(b)
 return h.hexdigest()
def ddl(path):
 return [json.loads(x.strip().rstrip(',')) for x in path.read_text().splitlines() if x.strip().startswith('"')]
def old(driver):
 if driver=='sqlite':
  src=ROOT/'src/db/migrate/migrate.blood';schema=ROOT/'src/db/sqlite/schema.blood';hist='HISTORY'
 else:
  src=ROOT/'src/db/migrate/postgres/runner.blood';schema=ROOT/'src/db/postgres/schema.blood';hist='PG_HISTORY'
 text=src.read_text()
 history=json.loads(re.search(r'priv const '+hist+r'\s*:\s*str\s*=\s*("[^\n]+")',text).group(1))
 block=text.split('version: 2,',1)[1].split('statements:[',1)[1].split('],',1)[0]
 v2=[json.loads(x.strip().rstrip(',')) for x in block.splitlines() if x.strip().startswith('"')]
 return [history]+ddl(schema),v2
def calc_sqlite():
 db=sqlite3.connect(':memory:')
 def cat():
  rows=db.execute("SELECT type,name,tbl_name,COALESCE(sql,'') FROM sqlite_schema WHERE substr(name,1,7)!='sqlite_' ORDER BY type COLLATE BINARY,name COLLATE BINARY,tbl_name COLLATE BINARY").fetchall()
  return digest('board-sqlite-catalog/v1',[x for r in rows for x in r]),len(rows)
 a,b=old('sqlite')
 for q in a:db.execute(q)
 assert cat()[0]=='0499b870e49e51a261d04c7dd4baa74c2f97398075b4fe0373bdd9c7ecdf5869',cat()
 for q in b:db.execute(q)
 assert cat()[0]=='5e7889ffb7355de6b8a86c12c020cd5300baef234b91f85177bf6dc58588857f',cat()
 for q in V3:db.execute(q)
 return digest('board-migration/sqlite/v1',V3),*cat()
def calc_pg(pg_native):
 a,b=old('postgres');v3=pg_v3()
 raw=(ROOT/'src/db/migrate/postgres/catalog.blood').read_text()
 query=json.loads(re.search(r'priv const PG_CATALOG_SQL: str = ("[^\n]+")',raw).group(1))
 with cluster(pg_native) as (cfg,_):
  with psycopg.connect(host=cfg['host'],hostaddr=cfg['hostaddr'],port=cfg['port'],dbname=cfg['database'],user=cfg['user'],password=cfg['password'],sslmode='verify-full',sslrootcert=cfg['ca'],channel_binding='require',autocommit=True) as db:
   def cat():
    rows=db.execute(query).fetchall();return digest('board-postgres18-catalog/v1',[x for r in rows for x in r]),len(rows)
   for q in a:db.execute(q)
   assert cat()[0]=='5019fbe0a5409c3616e218b9cc78afdf6f7c837ed3949b71f79383e9185a2314',cat()
   for q in b:db.execute(q)
   assert cat()[0]=='2e30a19aa6d32dbcf8e448c1607087a6726f853203f14869549a42ac92162998',cat()
   for q in v3:db.execute(q)
   return digest('board-migration/postgres/v1',v3),*cat()
if __name__=='__main__':
 print('sqlite',*calc_sqlite(),flush=True)
 print('postgres',*calc_pg(sys.argv[1]),flush=True)
