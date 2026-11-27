import os,re,json,hashlib
from . import library
from urllib.parse import urlparse
from pathlib import Path
import httpx
from fastapi import FastAPI,HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field
from .library import NOTES,ROOT,render,sections,CHUNKS,validate_loaded_sources,INDEX_MODE
from .ranking import LexicalRanker,load_config,rank_candidates,effective_config_hash
RANKING_CONFIG,RANKING_CONFIG_HASH=load_config(ROOT/os.getenv('APP_RANKING_CONFIG','configs/retrieval-baseline-k10.json'),int(os.environ['DIFY_CANDIDATE_LIMIT']) if os.getenv('DIFY_CANDIDATE_LIMIT') else None)
RANKER=LexicalRanker(CHUNKS)
RANKING_CONFIG_HASH=effective_config_hash(RANKING_CONFIG,RANKER)
app=FastAPI()
def source_identity():
    if INDEX_MODE=='legacy':
        return {'index_mode':'legacy','artifact_id':None,'corpus_sha256':None}
    manifest=library.artifact
    canonical=json.dumps({s['path']:s['sha256'] for s in manifest['sources']},ensure_ascii=False,sort_keys=True).encode()
    return {'index_mode':'artifact','artifact_id':manifest['artifact_id'],'corpus_sha256':hashlib.sha256(canonical).hexdigest()}

class Query(BaseModel):
    query:str=Field(min_length=1,max_length=1000)
def normalize(raw,query=""):
    try: validate_loaded_sources()
    except ValueError as error: raise HTTPException(502,str(error))
    if isinstance(raw,str):
        try: raw=json.loads(raw)
        except ValueError: raise HTTPException(502,'Dify 输出不是有效 JSON')
    if not isinstance(raw,list): raise HTTPException(502,'Dify 输出缺少 results 数组')
    out=[]
    for r in raw:
        if not isinstance(r,dict): raise HTTPException(502,'INDEX_SOURCE_MISMATCH: 检索来源格式无效，请核对知识库索引版本')
        content=r.get('content','')
        if not isinstance(content,str): raise HTTPException(502,'INDEX_SOURCE_MISMATCH: 来源正文无效')
        ident=r.get('note_id'); sid=r.get('section_id')
        if not ident:
            m=re.search(r'NOTE_ID: ([a-f0-9]+)',content); ident=m[1] if m else None
        if not sid:
            m=re.search(r'SECTION_ID: ([\w-]+)',content); sid=m[1] if m else None
        cid=r.get('chunk_id')
        if not cid:
            m=re.search(r'CHUNK_ID: ([a-f0-9]+)',content); cid=m[1] if m else None
        chunk=CHUNKS.get(cid)
        if not chunk or chunk['note_id']!=ident or chunk['section_id']!=sid:
            raise HTTPException(502,'INDEX_SOURCE_MISMATCH: 检索片段来源缺失或已过期，请重新核对导入版本')
        if ident not in NOTES: raise HTTPException(502,'INDEX_SOURCE_MISMATCH: 来源笔记已不存在')
        note=NOTES[ident]; sec=next((s for s in sections(note) if s['id']==sid),None)
        if not sec: raise HTTPException(502,'INDEX_SOURCE_MISMATCH: 来源章节已不存在')
        # Snippet always comes from local verified source, never model output.
        out.append({'_chunk':chunk,'note_id':ident,'title':note['title'],'section_id':sid,'section_title':sec['title'],'chunk_id':cid,'snippet':chunk['text'].strip()[:360],'score':r.get('score') if isinstance(r.get('score'),(int,float)) else None})
    return rank_candidates(query,out,RANKER,RANKING_CONFIG)
@app.get('/api/notes')
def listing(): return {'notes':[{k:n[k] for k in ('id','title','category')} for n in NOTES.values()]}
@app.get('/api/notes/{ident}')
def get_note(ident:str):
    if ident not in NOTES: raise HTTPException(404,'笔记不存在')
    return render(NOTES[ident])
@app.get('/api/health')
def health(): return {'status':'ok',**source_identity(),'ranking_config_hash':RANKING_CONFIG_HASH,'ranking_mode':RANKING_CONFIG['mode'],'candidate_limit':RANKING_CONFIG['candidate_limit'],'note_count':len(NOTES),'dify_configured':bool(os.getenv('DIFY_API_KEY'))}
@app.post('/api/search')
async def search(q:Query):
    if not q.query.strip(): raise HTTPException(422,'请输入问题')
    key=os.getenv('DIFY_API_KEY'); base=os.getenv('DIFY_API_URL','http://127.0.0.1/v1').rstrip('/')
    if not key: raise HTTPException(503,'Dify 尚未配置，请完成本地工作流和 API 密钥配置')
    if urlparse(base).hostname not in ('127.0.0.1','localhost') or urlparse(base).scheme != 'http': raise HTTPException(503,'当前版本仅允许本机 Dify 服务')
    try:
        async with httpx.AsyncClient(timeout=45,trust_env=False) as client:
            resp=await client.post(base+'/workflows/run',headers={'Authorization':'Bearer '+key},json={'inputs':{'query':q.query.strip()},'response_mode':'blocking','user':'local-notes-user'})
        resp.raise_for_status(); payload=resp.json(); data=payload.get('data',{})
        if data.get('status')!='succeeded': raise HTTPException(502,'Dify 工作流执行失败')
        results=normalize(data.get('outputs',{}).get('results'),q.query)
        return {'results':results,**source_identity(),'ranking_config_hash':RANKING_CONFIG_HASH,'ranking_mode':RANKING_CONFIG['mode'],'candidate_limit':RANKING_CONFIG['candidate_limit'],'message':'' if results else ('检索证据不足，当前笔记库没有足够匹配的笔记' if RANKING_CONFIG['mode']=='filter' else '当前笔记库未找到合适结果')}
    except (httpx.HTTPError,ValueError): raise HTTPException(503,'Dify 服务暂不可用，请检查本地服务和工作流配置')
front=ROOT/'frontend'/'dist'
if front.exists():
    if (front/'assets').exists(): app.mount('/assets',StaticFiles(directory=front/'assets'),name='assets')
    @app.get('/')
    @app.get('/notes/{ident}')
    @app.get('/note/{ident}')
    def page(ident:str=''): return FileResponse(front/'index.html')
    app.mount('/static',StaticFiles(directory=front),name='static')
