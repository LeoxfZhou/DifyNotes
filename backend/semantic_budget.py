"""Shared conservative embedding ledger; integer nano-dollar accounting."""
import sqlite3,time,uuid,json,hashlib
from contextlib import closing
from pathlib import Path
MODEL='text-embedding-3-small'
DIMENSIONS=1536
PRICE_NANODOLLARS_PER_TOKEN=20  # $0.02 / million tokens
LIMIT_NANODOLLARS=5_000_000_000
class BudgetExceeded(RuntimeError):pass
class Ledger:
 def __init__(self,path):
  Path(path).parent.mkdir(parents=True,exist_ok=True);self.path=str(path)
  with closing(self.connect()) as db:
   db.executescript('CREATE TABLE IF NOT EXISTS charges(id TEXT PRIMARY KEY,tokens INTEGER,cost INTEGER,state TEXT,created REAL);CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY,vector TEXT);')
   columns={r[1] for r in db.execute('PRAGMA table_info(charges)')}
   for name,kind in [('actual_tokens','INTEGER'),('text_sha256','TEXT'),('model','TEXT')]:
    if name not in columns:db.execute('ALTER TABLE charges ADD COLUMN '+name+' '+kind)
 def connect(self):return sqlite3.connect(self.path,timeout=30,isolation_level=None)
 def status(self):
  with closing(self.connect()) as db:
   cost=db.execute('SELECT COALESCE(SUM(cost),0) FROM charges').fetchone()[0]
   halted=bool(db.execute("SELECT COUNT(*) FROM charges WHERE state IN ('usage_mismatch','usage_invalid')").fetchone()[0])
   return {'halted':halted,'reserved_or_spent_usd':cost/1e9,'remaining_usd':(LIMIT_NANODOLLARS-cost)/1e9,'limit_usd':LIMIT_NANODOLLARS/1e9}
 def get(self,key):
  with closing(self.connect()) as db:
   row=db.execute('SELECT vector FROM cache WHERE key=?',(key,)).fetchone();return json.loads(row[0]) if row else None
 def get_many(self,keys):
  result={}
  with closing(self.connect()) as db:
   keys=list(dict.fromkeys(keys))
   for start in range(0,len(keys),500):
    batch=keys[start:start+500]
    for key,value in db.execute('SELECT key,vector FROM cache WHERE key IN ('+','.join('?' for _ in batch)+')',batch):result[key]=json.loads(value)
  return result
 def reserve(self,tokens,text_sha256=None):
  if not isinstance(tokens,int) or tokens<=0:raise ValueError('Invalid token reservation')
  ident=uuid.uuid4().hex;cost=tokens*PRICE_NANODOLLARS_PER_TOKEN
  with closing(self.connect()) as db:
   db.execute('BEGIN IMMEDIATE')
   if db.execute("SELECT COUNT(*) FROM charges WHERE state IN ('usage_mismatch','usage_invalid')").fetchone()[0]:db.rollback();raise BudgetExceeded('Ledger halted after token usage mismatch')
   used=db.execute('SELECT COALESCE(SUM(cost),0) FROM charges').fetchone()[0]
   if used+cost>LIMIT_NANODOLLARS:db.rollback();raise BudgetExceeded(f'Embedding cumulative ${LIMIT_NANODOLLARS/1e9:g} budget would be exceeded')
   db.execute('INSERT INTO charges(id,tokens,cost,state,created,text_sha256,model) VALUES(?,?,?,?,?,?,?)',(ident,tokens,cost,'reserved',time.time(),text_sha256,MODEL));db.commit()
  return ident
 def finish(self,ident,key=None,vector=None,actual_tokens=None,halt=False,cache_entries=None):
  with closing(self.connect()) as db:
   db.execute('BEGIN IMMEDIATE')
   reserved=db.execute('SELECT tokens FROM charges WHERE id=?',(ident,)).fetchone()[0]
   mismatch=actual_tokens is not None and actual_tokens!=reserved
   state='usage_invalid' if halt else 'usage_mismatch' if mismatch else 'completed' if vector is not None or cache_entries is not None else 'failed_reserved'
   db.execute('UPDATE charges SET state=?,actual_tokens=?,cost=MAX(cost,?) WHERE id=?',(state,actual_tokens,(actual_tokens or 0)*PRICE_NANODOLLARS_PER_TOKEN,ident))
   if mismatch or halt:
    db.commit();raise BudgetExceeded('Actual embedding tokens differ; ledger halted for review')
   if cache_entries is not None:
    for cache_key,cache_vector in cache_entries:db.execute('INSERT OR REPLACE INTO cache VALUES(?,?)',(cache_key,json.dumps(cache_vector)))
   if vector is not None:db.execute('INSERT OR REPLACE INTO cache VALUES(?,?)',(key,json.dumps(vector)))
   db.commit()
