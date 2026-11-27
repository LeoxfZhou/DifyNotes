"""Deterministic local ranking of validated Dify candidates, never retrieval."""
import hashlib,json,math,re,unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path

STOP={'怎么','怎样','如何','为什么','什么','哪些','哪里','笔记','帮我','请问','一下','找到','有关','相关','介绍','解释','学习','the','a','an','is','are','of','to','in','for','and'}
THRESHOLDS={0.15,0.30,0.45}
def normalize(text):return unicodedata.normalize('NFKC',text).lower()
def tokens(text):
 text=normalize(text)
 for word in sorted(STOP,key=len,reverse=True):
  if re.search('[\u4e00-\u9fff]',word):text=text.replace(word,' ')
 result=set()
 for run in re.findall(r'[a-z0-9]+(?:[_.+-][a-z0-9]+)*|[\u4e00-\u9fff]+',text):
  if run in STOP:continue
  if re.fullmatch(r'[\u4e00-\u9fff]+',run):
   result.update(run[i:i+2] for i in range(len(run)-1))
  else:result.add(run)
 return result
class LexicalRanker:
 def __init__(self,chunks):
  self.documents={k:tokens(c['text']) for k,c in chunks.items()}
  df=Counter(t for values in self.documents.values() for t in values)
  self.weights={t:1+math.log((1+len(chunks))/(1+n)) for t,n in df.items()}
  self.unseen_weight=1+math.log(1+len(chunks))
  self.idf_sha256=hashlib.sha256(json.dumps({'weights':self.weights,'unseen_weight':self.unseen_weight},ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 def features(self,query,chunk):
  qt=tokens(query);body=self.documents.get(chunk['id'],tokens(chunk['text']));heading=tokens(chunk['section_title'])
  weights={t:self.weights.get(t,self.unseen_weight) for t in qt};total=sum(weights.values())
  coverage=lambda target:sum(w for t,w in weights.items() if t in target)/total if total else 0.0
  b,s=coverage(body),coverage(heading)
  return {'score':round(.75*b+.25*s,6),'body_coverage':round(b,6),'section_coverage':round(s,6),'matched_tokens':len(qt&body),'query_tokens':len(qt),'matched_terms':sorted(qt&body)}
def snippet(text,query,width=360):
 # Search original offsets using normalization per candidate window, so the
 # returned substring remains exact even when NFKC changes character counts.
 qt=tokens(query)
 if len(text)<=width or not qt:return text[:width]
 starts=set(range(0,max(1,len(text)-width+1),80));starts.add(max(0,len(text)-width))
 start=max(sorted(starts),key=lambda i:len(tokens(text[i:i+width])&qt))
 return text[start:start+width]
def load_config(path,candidate_limit=None):
 config=json.loads(Path(path).read_text())
 candidate_limit=config.get('candidate_limit',10) if candidate_limit is None else candidate_limit
 if config.get('mode') not in {'baseline','rerank','filter'}:raise ValueError('Unknown ranking mode')
 if config.get('threshold') not in THRESHOLDS:raise ValueError('Threshold outside fixed grid')
 if candidate_limit not in {10,30}:raise ValueError('Candidate limit outside fixed grid')
 config={**config,'candidate_limit':candidate_limit,'implementation_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'stopwords':sorted(STOP),'body_weight':0.75,'section_weight':0.25}
 canonical=json.dumps(config,ensure_ascii=False,sort_keys=True,separators=(',',':'))
 return config,hashlib.sha256(canonical.encode()).hexdigest()
def effective_config_hash(config,ranker):
 return hashlib.sha256(json.dumps({'config':config,'idf_sha256':ranker.idf_sha256},ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def rank_candidates(query,candidates,ranker,config):
 """Candidates must already be validated; containing local source chunk in _chunk."""
 scored=[]
 for position,candidate in enumerate(candidates[:config['candidate_limit']]):
  c=dict(candidate);chunk=c.pop('_chunk');features=ranker.features(query,chunk)
  c.update(lexical_score=features['score'],lexical_components=features,score_kind='lexical_coverage_not_probability')
  if config['mode']!='baseline':c['snippet']=snippet(chunk['text'],query)
  if config['mode']=='filter' and features['score']<config['threshold']:continue
  scored.append((position,c))
 if config['mode']!='baseline':scored.sort(key=lambda p:(-p[1]['lexical_score'],p[0]))
 selected=[];seen=set()
 for _,candidate in scored:
  if candidate['note_id'] in seen:continue
  selected.append(candidate);seen.add(candidate['note_id'])
  if len(selected)==3:break
 return selected
