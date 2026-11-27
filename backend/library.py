from pathlib import Path
import hashlib, re, html, json, os
import markdown, bleach, yaml
ROOT=Path(__file__).resolve().parents[1]
def slug(value): return hashlib.sha256(value.encode()).hexdigest()[:16]
def load():
    notes={}
    for path in sorted((ROOT/'notes').rglob('*.md')):
        raw=path.read_text(); title=path.stem; body=raw
        if raw.startswith('---\n'):
            parts=raw.split('---',2)
            if len(parts)==3:
                meta=yaml.safe_load(parts[1]) or {}; title=str(meta.get('title',title)); body=parts[2].lstrip()
        ident=slug(path.relative_to(ROOT/'notes').as_posix())
        notes[ident]={'id':ident,'title':title,'category':path.parent.name,'path':path.relative_to(ROOT/'notes').as_posix(),'body':body}
    return notes
NOTES=load()
LOADED_SOURCE_HASHES={n['path']:hashlib.sha256((ROOT/'notes'/n['path']).read_bytes()).hexdigest() for n in NOTES.values()}
def validate_loaded_sources():
    current={p.relative_to(ROOT/'notes').as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'notes').rglob('*.md')}
    if current!=LOADED_SOURCE_HASHES: raise ValueError('INDEX_SOURCE_MISMATCH: local sources changed; rebuild and restart')
def sections(note):
    out=[]; fenced=False; counts={}; current={'id':'intro','title':note['title'],'level':1,'text':''}
    for line in note['body'].splitlines():
        if line.lstrip().startswith(('```','~~~')): fenced=not fenced
        m=None if fenced else re.match(r'^(#{1,6})\s+(.+?)\s*#*$',line)
        if m:
            if current['text'].strip(): out.append(current)
            title=re.sub(r'<[^>]+>','',html.unescape(m[2])); counts[title]=counts.get(title,0)+1
            current={'id':'s-'+slug(title+':'+str(counts[title])),'title':title,'level':len(m[1]),'text':''}
        else: current['text']+=line+'\n'
    if current['text'].strip(): out.append(current)
    return out
ALIASES={}
for n in NOTES.values():
    for a in [n['path'][:-3],Path(n['path']).stem]: ALIASES.setdefault(a,[]).append(n)
def resolve(target):
    target=target.removesuffix('.md'); matches=ALIASES.get(target) or ALIASES.get(target.rsplit('/',1)[-1],[])
    return matches[0] if len(matches)==1 else None
def render(note):
    body=note['body']
    def wiki(m):
        embedded=m[1]; value=m[2]; target,_,label=value.partition('|'); path,_,anchor=target.partition('#'); label=label or anchor or path
        n=resolve(path) if path else note
        if embedded: return '<span class="missing-resource">[附件未提供：'+html.escape(label)+']</span>'
        if not n: return '<span class="missing-resource">'+html.escape(label)+'（不在当前笔记库）</span>'
        suffix=''
        if anchor:
            sec=next((s for s in sections(n) if s['title']==anchor),None)
            if sec: suffix='#'+sec['id']
            else: return '<span class="missing-resource">'+html.escape(label)+'（章节未找到）</span>'
        return '<a href="/notes/'+n['id']+suffix+'">'+html.escape(label)+'</a>'
    # Escape source HTML before inserting generated safe markup.
    parts=re.split(r'(```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]+`)',body)
    body=''.join(part if i%2 else re.sub(r'(!?)\[\[([^\]]+)\]\]',wiki,html.escape(part,quote=False)) for i,part in enumerate(parts))
    counts={}; fenced=False; lines=[]; toc=[]
    for line in body.splitlines():
        if line.lstrip().startswith(('```','~~~')): fenced=not fenced
        m=None if fenced else re.match(r'^(#{1,6})\s+(.+?)\s*#*$',line)
        if m:
            title=html.unescape(re.sub('<[^>]+>','',m[2])); counts[title]=counts.get(title,0)+1; ident='s-'+slug(title+':'+str(counts[title])); toc.append({'id':ident,'title':title,'level':len(m[1])})
            lines.append('<h%d id="%s">%s</h%d>'%(len(m[1]),ident,m[2],len(m[1])))
        else: lines.append(line)
    maths=[]
    def keep_math(m):
        maths.append(m[0]); return 'MATHPLACEHOLDER'+str(len(maths)-1)+'END'
    math_pattern=r'\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|\$\$[\s\S]+?\$\$|(?<!\$)\$[^$\n]+\$'
    parts=re.split(r'(```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]+`)', '\n'.join(lines))
    mdtext=''.join(part if i%2 else re.sub(math_pattern,keep_math,part) for i,part in enumerate(parts))
    output=markdown.markdown(mdtext,extensions=['fenced_code','tables','sane_lists'])
    for i,value in enumerate(maths): output=output.replace('MATHPLACEHOLDER'+str(i)+'END',value)
    output='<span id="intro"></span>'+output
    output=bleach.clean(output,tags={'p','br','hr','h1','h2','h3','h4','h5','h6','a','span','strong','em','del','ul','ol','li','blockquote','pre','code','table','thead','tbody','tr','td','th'},attributes={'*':['class','id'],'a':['href','title'],'td':['align'],'th':['align']},protocols=['http','https'],strip=True)
    return {k:note[k] for k in ('id','title','category')}|{'html':output,'toc':toc}
def chunks_for(note):
    chunks=[]
    for sec in sections(note):
        for start in range(0,len(sec['text']),1200):
            text=sec['text'][start:start+1200]
            chunks.append({'id':slug(note['id']+sec['id']+str(start)+text),'note_id':note['id'],'section_id':sec['id'],'section_title':sec['title'],'text':text})
    return chunks
CHUNKS={chunk['id']:chunk for note in NOTES.values() for chunk in chunks_for(note)}
def export():
    dest=ROOT/'data'/'dify-import'; dest.mkdir(parents=True,exist_ok=True)
    manifest=[]
    for n in NOTES.values():
        chunks=[]
        for chunk in chunks_for(n):
            chunks.append('NOTE_ID: '+n['id']+'\nSECTION_ID: '+chunk['section_id']+'\nCHUNK_ID: '+chunk['id']+'\nTITLE: '+n['title']+'\nSECTION: '+chunk['section_title']+'\n'+chunk['text'])
        (dest/(n['id']+'.txt')).write_text('\n\n<<<SECTION>>>\n\n'.join(chunks))
        manifest.append({k:n[k] for k in ('id','title','category','path')})
    (ROOT/'data'/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
    (ROOT/'data'/'chunks.json').write_text(json.dumps(CHUNKS,ensure_ascii=False,indent=2))
    return len(manifest)

TRANSFORM_VERSION = 'section-block-v2'
DEFAULT_MAX_BLOCK_CHARS = 1024
SEPARATOR = '\n\n<<<SECTION>>>\n\n'

def block_header(note, section, chunk_id):
    return ('NOTE_ID: '+note['id']+'\nSECTION_ID: '+section['id']+
            '\nCHUNK_ID: '+chunk_id+'\nTITLE: '+note['title']+
            '\nSECTION: '+section['title']+'\n')

def versioned_chunks(note, max_block_chars=DEFAULT_MAX_BLOCK_CHARS):
    """Budget includes every metadata character; zero overlap, no data loss."""
    result=[]
    for section in sections(note):
        budget=max_block_chars-len(block_header(note,section,'0'*16))
        if budget < 64:
            raise ValueError('Block limit cannot fit metadata plus 64 body characters')
        text=section['text']; start=0
        while start<len(text):
            end=min(start+budget,len(text))
            if end<len(text):
                line_end=text.rfind('\n',start,end)
                if line_end>=start+budget//2:end=line_end+1
            body=text[start:end]
            ident=slug(TRANSFORM_VERSION+note['id']+section['id']+str(start)+body)
            chunk={'id':ident,'note_id':note['id'],'section_id':section['id'],
                   'section_title':section['title'],'text':body,'offset':start,
                   'content_sha256':hashlib.sha256(body.encode()).hexdigest(),
                   'transform_version':TRANSFORM_VERSION}
            chunk['import_text']=block_header(note,section,ident)+body
            assert len(chunk['import_text'])<=max_block_chars
            result.append(chunk);start=end
    return result

def export_versioned(max_block_chars=DEFAULT_MAX_BLOCK_CHARS, source_manifest=None):
    sources=[{'note_id':n['id'],'path':n['path'],
              'sha256':hashlib.sha256((ROOT/'notes'/n['path']).read_bytes()).hexdigest()}
             for n in NOTES.values()]
    source_commit=None
    if source_manifest:
        audit=json.loads(Path(source_manifest).read_text())
        baseline={item['local_relative_path']:item for item in audit['baseline']}
        if set(baseline)!={item['path'] for item in sources}: raise ValueError('Source audit scope mismatch')
        source_commit=audit['commit']
        for item in sources:
            entry=baseline[item['path']]
            raw=(ROOT/'notes'/item['path']).read_bytes()
            blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
            if item['sha256']!=entry['local_sha256'] or blob!=entry['remote_blob_sha'] or not entry['remote_bytes_match']:
                raise ValueError('Source audit bytes mismatch: '+item['path'])
            item.update(local_relative_path=item['path'],repo_path=entry['remote_path'],blob_sha=blob,source_commit=source_commit)
    config={'max_block_chars':max_block_chars,'overlap':0,'separator':'<<<SECTION>>>'}
    manifest={'schema_version':2,'transform_version':TRANSFORM_VERSION,
              'source_commit':source_commit,'source_commit_binding':'verified_git_blob' if source_commit else 'local_only',
              'sources':sources,'chunk_policy':config}
    snapshot=hashlib.sha256(json.dumps(manifest,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    manifest['artifact_id']=snapshot
    dest=ROOT/'data'/'artifacts'/snapshot[:24]
    if dest.exists():
        if not (dest/'manifest.json').exists():raise ValueError('Incomplete artifact exists; preserve and inspect it')
        return dest
    chunks={c['id']:c for n in NOTES.values() for c in versioned_chunks(n,max_block_chars)}
    dest.mkdir(parents=True); (dest/'dify-import').mkdir()
    for n in NOTES.values():
        blocks=[c['import_text'] for c in chunks.values() if c['note_id']==n['id']]
        (dest/'dify-import'/(n['id']+'.txt')).write_text(SEPARATOR.join(blocks))
    (dest/'chunks.json').write_text(json.dumps(chunks,ensure_ascii=False,indent=2))
    manifest['chunk_count']=len(chunks)
    manifest['max_observed_block_chars']=max(len(c['import_text']) for c in chunks.values())
    (dest/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
    return dest

def validate_artifact_sources(manifest, notes=None):
    notes=NOTES if notes is None else notes
    current={n['id']:hashlib.sha256((ROOT/'notes'/n['path']).read_bytes()).hexdigest() for n in notes.values()}
    recorded={item['note_id']:item['sha256'] for item in manifest['sources']}
    if current!=recorded: raise ValueError('INDEX_SOURCE_MISMATCH: artifact source set or bytes changed')

ACTIVE_ARTIFACT = os.getenv('APP_LIBRARY_ARTIFACT')
INDEX_MODE='artifact' if ACTIVE_ARTIFACT else 'legacy'
if ACTIVE_ARTIFACT:
    ACTIVE_ARTIFACT=str((ROOT/ACTIVE_ARTIFACT).resolve())
    artifact=json.loads((Path(ACTIVE_ARTIFACT)/'manifest.json').read_text())
    validate_artifact_sources(artifact)
    if artifact.get('transform_version')!=TRANSFORM_VERSION: raise ValueError('Unsupported artifact transform')
    limit=artifact['chunk_policy']['max_block_chars']
    CHUNKS={c['id']:c for n in NOTES.values() for c in versioned_chunks(n,limit)}
