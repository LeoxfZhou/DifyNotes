"""Local vectors with explicit source validation and budgeted official embeddings."""
import os,json,re,hashlib,math,time,threading
import httpx
from pathlib import Path
from .semantic_budget import Ledger,MODEL,DIMENSIONS
MAX_TOKENS=8191
TEXT_VERSION='title-section-body-no-path-v1'
QUERY_VERSION='empty-title-section-query-v1'
ROOT=Path(__file__).resolve().parents[1]
def sha(text):return hashlib.sha256(text.encode()).hexdigest()
def embedding_text(title,section,body):
 text=title+'\n'+section+'\n'+body
 text=re.sub(r'!?\[\[([^\]]+)\]\]',lambda m:m[1].split('|')[-1].split('/')[-1],text)
 text=re.sub(r'(!?\[[^\]]*\])\([^)]*\)',r'\1',text)
 text=re.sub(r'(?:/Users/|/home/|[A-Za-z]:\\)[^\s`]+','[local path]',text)
 return text
class TokenCounter:
 def __init__(self):
  import tiktoken
  self.encoding=tiktoken.get_encoding('cl100k_base')
 def __call__(self,text):
  count=len(self.encoding.encode(text,disallowed_special=()))
  if not count:raise ValueError('Empty embedding input')
  if count>MAX_TOKENS:raise ValueError('Embedding input exceeds 8191 tokens; no truncation performed')
  return count
class EmbeddingAPIError(RuntimeError):
 """HTTP diagnostics restricted to status and known non-sensitive API enums."""
 SAFE_TYPES={'insufficient_quota','invalid_request_error','authentication_error','rate_limit_error','server_error','permission_error','not_found_error','api_error','billing_error'}
 SAFE_CODES={'credit_balance_exhausted','model_not_found','invalid_api_key','insufficient_quota','rate_limit_exceeded','account_deactivated','organization_deactivated','permission_denied','access_terminated','unsupported_model','unsupported_country_region_territory','billing_hard_limit_reached','billing_not_active','invalid_model','invalid_value','context_length_exceeded'}
 def __init__(self,status_code,error_type=None,error_code=None):
  self.status_code=status_code if type(status_code) is int and 100<=status_code<=599 else None
  self.error_type=self.safe_enum(error_type,self.SAFE_TYPES)
  self.error_code=self.safe_enum(error_code,self.SAFE_CODES)
  super().__init__('Official embedding API failure: status='+str(self.status_code)+' type='+str(self.error_type)+' code='+str(self.error_code)+'; reservation retained')
 @staticmethod
 def safe_enum(value,allowed):
  return value if isinstance(value,str) and len(value)<=64 and re.fullmatch(r'[a-z][a-z0-9_]*',value) and value in allowed else None

class OfficialClient:
 def __init__(self):
  self.key=os.getenv('OPENAI_API_KEY')
  if not self.key:raise RuntimeError('OPENAI_API_KEY is not configured')
 def embed_many(self,texts):return self(texts)
 def __call__(self,text):
  payload={'model':MODEL,'dimensions':DIMENSIONS,'input':text}
  timeout=httpx.Timeout(connect=10.0,read=60.0,write=30.0,pool=10.0)
  try:
   # No explicit proxy, environment proxy, redirect, or automatic retry.
   with httpx.Client(timeout=timeout,trust_env=False,follow_redirects=False) as client:
    response=client.post('https://api.openai.com/v1/embeddings',json=payload,headers={'Authorization':'Bearer '+self.key})
    response.raise_for_status()
    return response.json()
  except httpx.HTTPStatusError as error:
   error_type=error_code=None
   try:
    payload=error.response.json()
    detail=payload.get('error') if isinstance(payload,dict) else None
    if isinstance(detail,dict):error_type,error_code=detail.get('type'),detail.get('code')
   except (ValueError,TypeError):pass
   raise EmbeddingAPIError(error.response.status_code,error_type,error_code) from None
  except httpx.HTTPError as error:
   raise RuntimeError('Official embedding request failed ('+type(error).__name__+'); reservation retained') from None


def checked_vector(response):
 if response.get('model')!=MODEL:raise ValueError('Embedding model mismatch')
 data=response.get('data')
 if not isinstance(data,list) or len(data)!=1:raise ValueError('Embedding result count mismatch')
 vector=data[0].get('embedding')
 if not isinstance(vector,list) or len(vector)!=DIMENSIONS:raise ValueError('Embedding dimensions mismatch')
 if any(isinstance(v,bool) or not isinstance(v,(float,int)) or not math.isfinite(v) for v in vector):raise ValueError('Embedding values invalid')
 if not any(vector):raise ValueError('Embedding zero vector')
 return vector
class SemanticIndex:
 def __init__(self,artifact_dir,storage_dir,counter=None):
  self.artifact=Path(artifact_dir);self.storage=Path(storage_dir);self.storage.mkdir(parents=True,exist_ok=True)
  self.manifest=json.loads((self.artifact/'manifest.json').read_text())
  self.chunks=json.loads((self.artifact/'chunks.json').read_text())
  self.ledger=Ledger(ROOT/'data'/'semantic-budget.sqlite3');self.counter=counter
  self.validate_sources()
  from .library import NOTES
  self.titles={s['note_id']:NOTES[s['note_id']]['title'] for s in self.manifest['sources']}
  self._cache_lock=threading.RLock();self._note_cache=None
  self.texts={cid:embedding_text(self.titles[c['note_id']],c['section_title'],c['text']) for cid,c in self.chunks.items()}
 def validate_sources(self):
  from .library import NOTES,versioned_chunks,validate_artifact_sources,validate_loaded_sources
  validate_loaded_sources();validate_artifact_sources(self.manifest)
  expected={c['id']:c for n in NOTES.values() for c in versioned_chunks(n,self.manifest['chunk_policy']['max_block_chars'])}
  if set(expected)!=set(self.chunks):raise ValueError('Semantic source chunk set mismatch')
  for cid,chunk in self.chunks.items():
   if any(chunk.get(k)!=expected[cid].get(k) for k in ('text','note_id','section_id','section_title','offset')):raise ValueError('Semantic source content mismatch')
 def count(self,text):
  if self.counter is None:self.counter=TokenCounter()
  return self.counter(text)
 def key(self,text):return sha(MODEL+'|'+str(DIMENSIONS)+'|'+text)
 def budget_status(self):return self.ledger.status()
 def estimate(self):
  self.validate_sources();items=[{'chunk_id':cid,'embedding_text_sha256':sha(text),'tokens':self.count(text),'cached':self.ledger.get(self.key(text)) is not None} for cid,text in self.texts.items()]
  missing=sum(x['tokens'] for x in items if not x['cached'])
  return {'artifact_id':self.manifest['artifact_id'],'model':MODEL,'dimensions':DIMENSIONS,'text_processing_version':TEXT_VERSION,'query_processing_version':QUERY_VERSION,'tokenizer':'tiktoken-0.9.0/cl100k_base','price_usd_per_million_tokens':0.02,'chunks':len(items),'total_tokens':sum(x['tokens'] for x in items),'uncached_tokens':missing,'estimated_uncached_usd':missing*0.02/1e6,'budget':self.budget_status(),'items':items}
 def embed(self,text,client=None):
  cached=self.ledger.get(self.key(text))
  if cached is not None:return checked_vector({'model':MODEL,'data':[{'embedding':cached}]})
  count=self.count(text);client=client or OfficialClient() # Missing key consumes no budget.
  reservation=self.ledger.reserve(count,sha(text))
  actual=None;response_received=False;usage_valid=False
  try:
   response=client(text);response_received=True
   usage=response.get('usage',{})
   actual=usage.get('prompt_tokens');total=usage.get('total_tokens')
   usage_valid=type(actual) is int and actual>0 and type(total) is int and total==actual
   if not usage_valid:raise ValueError('Embedding usage missing or invalid')
   vector=checked_vector(response)
  except Exception:
   self.ledger.finish(reservation,actual_tokens=actual if usage_valid else None,halt=response_received and not usage_valid);raise
  self.ledger.finish(reservation,self.key(text),vector,actual_tokens=actual);return vector
 def embed_batch(self,texts,client):
  # Deduplicate before reserving; successful cache entries cost no new call.
  pending=list(dict.fromkeys(text for text in texts if self.ledger.get(self.key(text)) is None))
  if not pending:return
  if not 1<=len(pending)<=32:raise ValueError('Embedding batch must contain 1..32 unique uncached inputs')
  total=sum(self.count(text) for text in pending)
  reservation=self.ledger.reserve(total,sha(json.dumps([sha(t) for t in pending])))
  actual=None;received=False;usage_valid=False
  try:
   response=client.embed_many(pending);received=True
   usage=response.get('usage',{});actual=usage.get('prompt_tokens')
   usage_valid=type(actual) is int and actual>0 and type(usage.get('total_tokens')) is int and usage['total_tokens']==actual
   if not usage_valid:raise ValueError('Batch embedding usage invalid')
   items=response.get('data')
   if not isinstance(items,list) or len(items)!=len(pending):raise ValueError('Batch embedding count mismatch')
   indices=[item.get('index') for item in items]
   if any(type(i) is not int for i in indices) or set(indices)!=set(range(len(pending))):raise ValueError('Batch embedding index mismatch')
   entries=[]
   for item in items:
    vector=checked_vector({'model':response.get('model'),'data':[item]})
    entries.append((self.key(pending[item['index']]),vector))
  except Exception:
   self.ledger.finish(reservation,actual_tokens=actual if usage_valid else None,halt=received and not usage_valid);raise
  self.ledger.finish(reservation,actual_tokens=actual,cache_entries=entries)
 def build(self,client=None):
  estimate=self.estimate()
  if estimate['estimated_uncached_usd']>estimate['budget']['remaining_usd']:raise RuntimeError('Full build exceeds remaining budget')
  pending=list(dict.fromkeys(t for t in self.texts.values() if self.ledger.get(self.key(t)) is None))
  if pending:
   client=client or OfficialClient()
   if hasattr(client,'embed_many'):
    for start in range(0,len(pending),32):self.embed_batch(pending[start:start+32],client)
   else:
    for text in pending:self.embed(text,client)
  self.invalidate_caches()
  return self.estimate()
 def search(self,query,top_k=30,mode='semantic',client=None):
  from .ranking import tokens,snippet
  self.validate_sources()
  if mode not in {'semantic','hybrid','keyword'}:raise ValueError('Unknown retrieval mode')
  if not query.strip():return []
  if not isinstance(top_k,int) or not 1<=top_k<=100:raise ValueError('Invalid top_k')
  qt=tokens(query);lexical={cid:len(tokens(c['text'])&qt)/len(qt) if qt else 0 for cid,c in self.chunks.items()}
  semantic={}
  if mode!='keyword':
   vectors={cid:self.ledger.get(self.key(t)) for cid,t in self.texts.items()}
   if any(v is None for v in vectors.values()):raise RuntimeError('Semantic index incomplete; build explicitly first')
   q=self.embed(embedding_text('','',query),client);qn=math.sqrt(sum(v*v for v in q))
   for cid,v in vectors.items():
    v=checked_vector({'model':MODEL,'data':[{'embedding':v}]});semantic[cid]=sum(a*b for a,b in zip(q,v))/(qn*math.sqrt(sum(x*x for x in v)))
  if mode=='keyword':scores={cid:s for cid,s in lexical.items() if s>0}
  elif mode=='semantic':scores=semantic
  else:
   scores={}
   for values in [semantic,{cid:s for cid,s in lexical.items() if s>0}]:
    for rank,(cid,_) in enumerate(sorted(values.items(),key=lambda x:(-x[1],x[0]))[:30],1):scores[cid]=scores.get(cid,0)+1/(60+rank)
  return [{'note_id':self.chunks[cid]['note_id'],'section_id':self.chunks[cid]['section_id'],'chunk_id':cid,'title':self.titles[self.chunks[cid]['note_id']],'section_title':self.chunks[cid]['section_title'],'snippet':snippet(self.chunks[cid]['text'],query),'score':score,'semantic_cosine':semantic.get(cid),'lexical_coverage':lexical.get(cid),'score_kind':mode+'_not_probability'} for cid,score in sorted(scores.items(),key=lambda x:(-x[1],x[0]))[:top_k]]

 def invalidate_caches(self):
  # Call after a deliberate external cache/index update. Source hash validation
  # remains mandatory on every query, including warm cached queries.
  with self._cache_lock:self._note_cache=None
 def _load_note_cache(self,need_vectors):
  from .note_ranking import BM25
  from .library import NOTES
  with self._cache_lock:
   if self._note_cache is None:
    self._note_cache={'body':BM25({cid:c['text'] for cid,c in self.chunks.items()}),'title':BM25({nid:self.titles[nid] for nid in self.titles}),'vectors':None}
   if need_vectors and self._note_cache['vectors'] is None:
    keys={cid:self.key(text) for cid,text in self.texts.items()};rows=self.ledger.get_many(keys.values())
    if any(key not in rows for key in keys.values()):raise RuntimeError('Semantic index incomplete; build explicitly first')
    vectors={}
    for cid,key in keys.items():
     vector=checked_vector({'model':MODEL,'data':[{'embedding':rows[key]}]})
     norm=math.sqrt(sum(x*x for x in vector));vectors[cid]=(tuple(vector),norm)
    from types import MappingProxyType
    self._note_cache['vectors']=MappingProxyType(vectors)
   return self._note_cache
 def search_notes(self,query,top_k=5,mode='hybrid',client=None,gate='off'):
  from .note_ranking import aggregate,CONFIG
  from .relevance_gate import RelevanceGate,configuration as gate_configuration
  gate_configuration(gate)
  from .ranking import snippet
  if mode not in {'bm25','dense','hybrid'}:raise ValueError('Unknown note mode')
  if type(top_k) is not int or not 1<=top_k<=5:raise ValueError('Note top_k must be 1..5')
  timings={key:0.0 for key in ('source_validation','index_load','bm25','query_embedding','dense_scoring','note_aggregation','total')};start=time.perf_counter();mark=start
  self.validate_sources();timings['source_validation']=(time.perf_counter()-mark)*1000;mark=time.perf_counter()
  if not query.strip():
   timings['total']=(time.perf_counter()-start)*1000
   output={'results':[],'timings_ms':timings,'configuration':dict(CONFIG,mode=mode)}
   if gate!='off':output.update(RelevanceGate({},{}).apply(query,[],gate))
   return output
  cache=self._load_note_cache(mode!='bm25');timings['index_load']=(time.perf_counter()-mark)*1000;mark=time.perf_counter()
  body=cache['body'].score(query);titles=cache['title'].score(query);timings['bm25']=(time.perf_counter()-mark)*1000;mark=time.perf_counter()
  dense={}
  if mode!='bm25':
   q=self.embed(embedding_text('','',query),client);qn=math.sqrt(sum(v*v for v in q))
   timings['query_embedding']=(time.perf_counter()-mark)*1000;mark=time.perf_counter()
   dense={cid:sum(a*b for a,b in zip(q,v))/(qn*norm) for cid,(v,norm) in cache['vectors'].items()}
  timings['dense_scoring']=(time.perf_counter()-mark)*1000;mark=time.perf_counter()
  selected=aggregate(self.chunks,body,titles,dense,mode,top_k);results=[]
  for row in selected:
   chunk=self.chunks[row['chunk_id']]
   results.append({**row,'section_id':chunk['section_id'],'title':self.titles[row['note_id']],'section_title':chunk['section_title'],'snippet':snippet(chunk['text'],query),'semantic_cosine':dense.get(row['chunk_id']),'bm25_score':body.get(row['chunk_id'],0),'lexical_coverage':None,'score_kind':'note_'+mode+'_not_probability'})
  output={'results':results,'timings_ms':timings,'configuration':dict(CONFIG,mode=mode)}
  if gate!='off':
   with self._cache_lock:
    if 'gate' not in cache:cache['gate']=RelevanceGate(self.chunks,self.titles)
   output.update(cache['gate'].apply(query,results,gate))
  timings['note_aggregation']=(time.perf_counter()-mark)*1000;timings['total']=(time.perf_counter()-start)*1000
  return output
