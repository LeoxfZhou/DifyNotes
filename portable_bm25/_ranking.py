"""Note-level BM25/dense aggregation, independent of evaluation questions."""
import math,re,unicodedata
from collections import Counter,defaultdict
STOP={'怎么','怎样','如何','为什么','什么','哪些','哪里','笔记','帮我','请问','一下','找到','有关','相关','介绍','解释','学习','the','a','an','is','are','of','to','in','for','and'}
VERSION='note-ranking-v1'
CONFIG={'version':VERSION,'bm25_k1':1.2,'bm25_b':0.75,'rrf_k':60,'best_weight':0.8,'title_theme_weight':0.15,'support_weight':0.05,'support_sections_limit':2,'max_notes':5,'dense_cosine_min':0.45,'hybrid_requires_dense_cosine_min':True,'bm25_min_exclusive':0,'threshold_status':'fixed_provisional_not_validated','title_signal':'title_only_lexical_bm25_no_category_no_semantic_topic','dense_mode_definition':'dense_candidates_with_lexical_title_weighting','bm25_title_only_recall':True,'title_only_representative':'first_source_chunk_no_body_match_claim'}
def terms(text):
 text=unicodedata.normalize('NFKC',text).lower()
 for word in sorted(STOP,key=len,reverse=True):
  if re.search('[\u4e00-\u9fff]',word):text=text.replace(word,' ')
 out=[]
 for run in re.findall(r'[a-z0-9]+(?:[_.+-][a-z0-9]+)*|[\u4e00-\u9fff]+',text):
  if run in STOP:continue
  if re.fullmatch(r'[\u4e00-\u9fff]+',run):out.extend(run[i:i+2] for i in range(len(run)-1))
  else:out.append(run)
 return out
class BM25:
 def __init__(self,documents,k1=None,b=None):
  k1=CONFIG['bm25_k1'] if k1 is None else k1;b=CONFIG['bm25_b'] if b is None else b
  self.tf={k:Counter(terms(v)) for k,v in documents.items()};self.lengths={k:sum(v.values()) for k,v in self.tf.items()}
  self.avgdl=sum(self.lengths.values())/max(1,len(documents));self.k1=k1;self.b=b
  df=Counter(t for tf in self.tf.values() for t in tf)
  self.idf={t:math.log(1+(len(documents)-n+.5)/(n+.5)) for t,n in df.items()}
 def score(self,query):
  qt=set(terms(query));scores={}
  for key,tf in self.tf.items():
   score=0.0
   for term in sorted(qt):
    f=tf.get(term,0)
    if f:score+=self.idf[term]*f*(self.k1+1)/(f+self.k1*(1-self.b+self.b*self.lengths[key]/(self.avgdl or 1)))
   scores[key]=score
  return scores
def aggregate(chunks,body_scores,title_scores,dense_scores,mode,top_k=5):
 if mode not in {'bm25','dense','hybrid'}:raise ValueError('Unknown note retrieval mode')
 bounded={k:s/(1+s) for k,s in body_scores.items()}
 if mode=='bm25':evidence={k:v for k,v in bounded.items() if body_scores[k]>CONFIG['bm25_min_exclusive']}
 elif mode=='dense':evidence={k:max(0.,min(1.,s)) for k,s in dense_scores.items() if s>=CONFIG['dense_cosine_min']}
 else:
  evidence={}
  for scores,minimum in [(body_scores,CONFIG['bm25_min_exclusive']),(dense_scores,0.0)]:
   eligible=[(k,s) for k,s in scores.items() if s>minimum]
   for rank,(key,_) in enumerate(sorted(eligible,key=lambda x:(-x[1],x[0])),1):evidence[key]=evidence.get(key,0)+1/(CONFIG['rrf_k']+rank)
  evidence={k:v/(2/(CONFIG['rrf_k']+1)) for k,v in evidence.items() if not CONFIG['hybrid_requires_dense_cosine_min'] or dense_scores.get(k,-1)>=CONFIG['dense_cosine_min']}
 groups=defaultdict(list)
 for cid,score in evidence.items():
  if score>0:groups[chunks[cid]['note_id']].append((cid,score))
 if mode=='bm25' and CONFIG['bm25_title_only_recall']:
  for note_id,title_score in title_scores.items():
   if title_score>0 and note_id not in groups:
    representative=next((cid for cid,c in chunks.items() if c['note_id']==note_id),None)
    if representative is not None:groups[note_id].append((representative,0.0))
 result=[]
 for note_id,items in groups.items():
  items.sort(key=lambda x:(-x[1],x[0]));best_id,best=items[0];seen={chunks[best_id]['section_id']};support=[]
  for cid,value in items[1:]:
   if len(support)>=CONFIG['support_sections_limit']:break
   section=chunks[cid]['section_id']
   if section in seen:continue
   seen.add(section);support.append((cid,value))
  # Fixed divisor caps support and avoids an unbounded sum over long notes.
  corroboration=sum(v for _,v in support)/max(1,CONFIG['support_sections_limit'])
  title=title_scores.get(note_id,0);title=title/(1+title)
  score=CONFIG['best_weight']*best+CONFIG['title_theme_weight']*title+CONFIG['support_weight']*corroboration
  result.append({'note_id':note_id,'chunk_id':best_id,'score':score,'note_components':{'best_chunk':best,'title_theme':title,'bounded_support':corroboration,'support_count':len(support),'title_only_candidate':int(mode=='bm25' and best==0)},'supporting_chunks':[cid for cid,_ in support]})
 return sorted(result,key=lambda r:(-r['score'],r['note_id']))[:min(CONFIG['max_notes'],top_k)]

def tokens(text):return set(terms(text))
def snippet(text,query,width=360):
 # Search original offsets using normalization per candidate window, so the
 # returned substring remains exact even when NFKC changes character counts.
 qt=tokens(query)
 if len(text)<=width or not qt:return text[:width]
 starts=set(range(0,max(1,len(text)-width+1),80));starts.add(max(0,len(text)-width))
 start=max(sorted(starts),key=lambda i:len(tokens(text[i:i+width])&qt))
 return text[start:start+width]
