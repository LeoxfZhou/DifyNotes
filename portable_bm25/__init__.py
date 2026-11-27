"""Standalone, standard-library-only note BM25. No network or model imports."""
import hashlib
import json
import re
from pathlib import Path
from ._ranking import BM25, aggregate, snippet

VERSION = 'portable-bm25-v1'
class StaleIndexError(ValueError): pass

def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()

def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))

def read_unique_json(path):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value: raise StaleIndexError('Duplicate JSON key in artifact')
            value[key] = item
        return value
    return json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=unique)

def sources(notes):
    result = {}
    for note in notes:
        if any(not isinstance(note.get(k), str) for k in ('note_id','title','path','content')) or not note['note_id'] or not note['path']:
            raise ValueError('Every note requires string note_id,title,path,content')
        if note['note_id'] in result or any(n['path']==note['path'] for n in result.values()):
            raise ValueError('Duplicate note ID or path')
        result[note['note_id']] = dict(note_id=note['note_id'],title=note['title'],path=note['path'],sha256=digest(note['content']))
    return result

class Index:
    def __init__(self, source_map, chunks, origin='build'):
        self.sources = source_map
        self.chunks = chunks
        self.origin = origin
        self._body = BM25({cid:c['text'] for cid,c in chunks.items()})
        self._title = BM25({nid:n['title'] for nid,n in source_map.items()})

    @classmethod
    def build(cls, notes, chunk_chars=900):
        notes = list(notes); src = sources(notes)
        if type(chunk_chars) is not int or chunk_chars < 1: raise ValueError('Invalid chunk size')
        chunks = {}
        for note in notes:
            content = note['content']; nid = note['note_id']
            # Fence contents are not headings. Offsets always refer to original content.
            sections=[]; start=0; title=note['title']; counts={}; fence=None; offset=0
            for line in content.splitlines(keepends=True):
                stripped=line.lstrip(); fm=re.match(r'(`{3,}|~{3,})',stripped)
                if fm:
                    token=fm.group(1)
                    if fence is None:fence=token
                    elif token[0]==fence[0] and len(token)>=len(fence):fence=None
                heading=re.match(r'^#{1,6}\s+(.+?)\s*#*\s*$',line) if fence is None and not fm else None
                if heading:
                    if offset>start:sections.append((start,offset,title))
                    start=offset;title=heading.group(1)
                offset+=len(line)
            if len(content)>start:sections.append((start,len(content),title))
            for a,b,title in sections:
                occurrence=counts.get(title,0);counts[title]=occurrence+1
                sid='s-'+digest(canonical([nid,title,occurrence]))[:16]
                for pos in range(a,b,chunk_chars):
                    text=content[pos:min(pos+chunk_chars,b)]
                    cid=digest(canonical([nid,sid,pos-a,text]))[:16]
                    chunks[cid]={'id':cid,'note_id':nid,'section_id':sid,'section_title':title,'text':text,'offset':pos,'content_sha256':digest(text)}
        return cls(src,chunks)

    @classmethod
    def from_artifact(cls, artifact_dir, notes):
        notes=list(notes);src=sources(notes);directory=Path(artifact_dir)
        manifest=read_unique_json(directory/'manifest.json')
        entries=manifest.get('sources')
        if not isinstance(entries,list) or any(not isinstance(n,dict) or not isinstance(n.get('note_id'),str) for n in entries):
            raise StaleIndexError('Invalid artifact sources')
        if len({n['note_id'] for n in entries})!=len(entries):
            raise StaleIndexError('Duplicate artifact source ID')
        expected={n['note_id']:(n.get('local_relative_path',n['path']),n['sha256']) for n in manifest['sources']}
        if {nid:(n['path'],n['sha256']) for nid,n in src.items()}!=expected:
            raise StaleIndexError('Artifact source collection differs')
        raw=read_unique_json(directory/'chunks.json')
        count=manifest.get('chunk_count')
        if type(count) is not int or count<0 or not isinstance(raw,dict) or len(raw)!=count:
            raise StaleIndexError('Artifact chunk count mismatch')
        if any(not isinstance(c,dict) or c.get('id')!=cid for cid,c in raw.items()):
            raise StaleIndexError('Artifact chunk ID mismatch')
        chunks={cid:{k:v for k,v in c.items() if k!='import_text'} for cid,c in raw.items()}
        index=cls(src,chunks,'artifact:'+manifest['artifact_id']);index.validate(notes)
        return index

    def validate(self, notes):
        notes=list(notes)
        if sources(notes)!=self.sources:raise StaleIndexError('Notes added, removed, renamed or modified; rebuild required')
        content={n['note_id']:n['content'] for n in notes}
        for cid,c in self.chunks.items():
            if c['id']!=cid or c['note_id'] not in content or digest(c['text'])!=c['content_sha256'] or c['text'] not in content[c['note_id']]:
                raise StaleIndexError('Invalid chunk source')
        return self

    def save(self,path):
        payload={'version':VERSION,'sources':self.sources,'chunks':self.chunks,'origin':self.origin}
        Path(path).write_text(canonical({'payload':payload,'sha256':digest(canonical(payload))}),encoding='utf-8')

    @classmethod
    def load(cls,path,current_notes):
        saved=json.loads(Path(path).read_text(encoding='utf-8'));p=saved['payload']
        if p['version']!=VERSION or saved['sha256']!=digest(canonical(p)):raise StaleIndexError('Invalid saved index')
        return cls(p['sources'],p['chunks'],p['origin']).validate(current_notes)

    def search(self,query,top_k=5,current_notes=None):
        if not isinstance(query,str) or type(top_k) is not int or not 1<=top_k<=5:raise ValueError('query must be string; top_k must be 1..5')
        if current_notes is not None:self.validate(current_notes)
        if not query.strip():return []
        body=self._body.score(query);titles=self._title.score(query)
        selected=aggregate(self.chunks,body,titles,{},'bm25',top_k)
        rows=[]
        for row in selected:
            c=self.chunks[row['chunk_id']];n=self.sources[row['note_id']]
            rows.append({**row,'path':n['path'],'title':n['title'],'section_id':c['section_id'],'section_title':c['section_title'],'snippet':snippet(c['text'],query),'bm25_score':body[c['id']],'score_kind':'note_bm25_not_probability'})
        return rows
