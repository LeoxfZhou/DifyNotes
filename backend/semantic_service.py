"""Isolated experiment adapter. No service startup or index build on import."""
import hashlib
import hmac
import json
import os
import math
import time
from pathlib import Path
from functools import lru_cache
from urllib.parse import urlparse, parse_qs
import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field, ConfigDict
from .semantic import EmbeddingAPIError

UPSTREAM_ERROR_STATUSES = {400,401,403,404,408,409,422,429,500,502,503,504}

def embedding_failure_detail(error):
    return {'code':'EMBEDDING_UPSTREAM_FAILED',
            'upstream_status':error.status_code if error.status_code in UPSTREAM_ERROR_STATUSES else None,
            'error_type':error.error_type, 'error_code':error.error_code}

def propagate_embedding_failure(output):
    detail = output.get('detail') if isinstance(output,dict) else None
    if not isinstance(detail,dict) or detail.get('code') != 'EMBEDDING_UPSTREAM_FAILED': return
    if set(detail) != {'code','upstream_status','error_type','error_code'}: raise ValueError('INVALID_UPSTREAM_DIAGNOSTIC')
    status = detail['upstream_status']
    if status is not None and (type(status) is not int or status not in UPSTREAM_ERROR_STATUSES): raise ValueError('INVALID_UPSTREAM_STATUS')
    if detail['error_type'] is not None and detail['error_type'] not in EmbeddingAPIError.SAFE_TYPES: raise ValueError('INVALID_UPSTREAM_TYPE')
    if detail['error_code'] is not None and detail['error_code'] not in EmbeddingAPIError.SAFE_CODES: raise ValueError('INVALID_UPSTREAM_CODE')
    raise HTTPException(503,detail)

class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=1000)
    mode: str = 'semantic'
    cosine_threshold: float = Field(default=0, ge=0, le=1)

class Retrieval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=30, ge=1, le=30)
    mode: str = 'semantic'

class NoteQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=1000)
    mode: str = 'hybrid'

class GateQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=1000)
    gate: str = 'off'

NOTE_MODES = ('bm25', 'dense', 'hybrid')
GATE_MODES = ('off', 'balanced', 'strict')

def gate_config_identity(gate='off'):
    from .relevance_gate import configuration, configuration_hash
    if gate not in GATE_MODES: raise ValueError('INVALID_GATE_MODE')
    identity = note_config_identity('hybrid')
    implementation = dict(identity['implementation'])
    implementation['code_sha256'] = dict(implementation['code_sha256'])
    implementation['code_sha256']['relevance_gate.py'] = hashlib.sha256(Path(__file__).with_name('relevance_gate.py').read_bytes()).hexdigest()
    identity['implementation'] = implementation
    identity['ranking_config_hash'] = hashlib.sha256(json.dumps({'configuration':identity['configuration'], 'implementation':implementation},sort_keys=True).encode()).hexdigest()
    return {**identity, 'gate':gate, 'gate_configuration':configuration(gate), 'gate_config_hash':configuration_hash(gate)}

def note_config_identity(mode='hybrid'):
    from .note_ranking import CONFIG
    if mode not in NOTE_MODES:
        raise ValueError('INVALID_NOTE_MODE')
    identity = config_identity()
    implementation = dict(identity['implementation'])
    implementation['code_sha256'] = dict(implementation['code_sha256'])
    implementation['code_sha256']['note_ranking.py'] = hashlib.sha256(Path(__file__).with_name('note_ranking.py').read_bytes()).hexdigest()
    config = dict(CONFIG, mode=mode)
    return {key: identity[key] for key in ('model', 'dimensions', 'artifact_id', 'corpus_sha256', 'note_count')} | {
        'implementation': implementation, 'configuration': config,
        'ranking_mode': mode, 'output_limit': 5,
        'ranking_config_hash': hashlib.sha256(json.dumps({'configuration': config, 'implementation': implementation}, sort_keys=True).encode()).hexdigest()}

@lru_cache(maxsize=1)
def implementation_identity():
    from .semantic import TEXT_VERSION, QUERY_VERSION
    import tiktoken
    cache = Path(os.environ.get('TIKTOKEN_CACHE_DIR', 'runtime/tiktoken-cache'))
    dictionary = cache/'9b5ad71b2ce5302211f9c61530b329a4922fc6a4'
    if not dictionary.is_file() or hashlib.sha256(dictionary.read_bytes()).hexdigest() != '223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7':
        raise RuntimeError('TOKENIZER_CACHE_NOT_VERIFIED')
    os.environ['TIKTOKEN_CACHE_DIR'] = str(cache.resolve())
    encoding = tiktoken.get_encoding('cl100k_base')
    digest = hashlib.sha256()
    for token, rank in sorted(encoding._mergeable_ranks.items(), key=lambda pair: pair[1]):
        digest.update(str(rank).encode()+b':'+token.hex().encode()+b'\n')
    digest.update(json.dumps(encoding._special_tokens, sort_keys=True).encode())
    return {'code_sha256': {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                           for name in ('semantic_service.py','semantic.py','semantic_budget.py','ranking.py')},
            'text_version': TEXT_VERSION, 'query_version': QUERY_VERSION,
            'tokenizer_version': tiktoken.__version__, 'vocabulary_sha256': digest.hexdigest(),
            'pattern_sha256': hashlib.sha256(encoding._pat_str.encode()).hexdigest()}

def config_identity(mode="semantic", threshold=0):
    from . import library
    manifest = library.artifact
    canonical = json.dumps({s['path']: s['sha256'] for s in manifest['sources']}, ensure_ascii=False, sort_keys=True)
    config = {'mode': mode, 'candidate_limit': 30, 'model': 'text-embedding-3-small', 'dimensions': 1536, 'rrf_k': 60, 'dedup': 'note-first', 'output_limit': 3, 'cosine_threshold': float(threshold), 'implementation': implementation_identity()}
    return {'model': config['model'], 'dimensions': config['dimensions'], 'rrf_k': 60, 'implementation': config['implementation'], 'artifact_id': manifest['artifact_id'], 'corpus_sha256': hashlib.sha256(canonical.encode()).hexdigest(),
            'ranking_config_hash': hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest(),
            'ranking_mode': mode, 'cosine_threshold': float(threshold), 'candidate_limit': 30, 'note_count': len(library.NOTES)}


def create_app(index=None):
    app = FastAPI()
    def get_index():
        nonlocal index
        if index is None:
            from .semantic import SemanticIndex
            if not os.getenv('SEMANTIC_ARTIFACT_DIR') or not os.getenv('SEMANTIC_STORAGE_DIR'):
                raise HTTPException(503, 'SEMANTIC_NOT_CONFIGURED')
            index = SemanticIndex(os.environ['SEMANTIC_ARTIFACT_DIR'], os.environ['SEMANTIC_STORAGE_DIR'])
        from . import library
        if index.manifest != library.artifact:
            raise ValueError("ARTIFACT_IDENTITY_MISMATCH")
        return index

    def validate_rows(rows, mode):
        from .library import CHUNKS, NOTES, validate_loaded_sources
        validate_loaded_sources()
        if not isinstance(rows, list): raise ValueError()
        for row in rows:
            if not isinstance(row, dict): raise ValueError()
            chunk = CHUNKS.get(row.get('chunk_id'))
            if not chunk or row.get('note_id') != chunk['note_id'] or row.get('section_id') != chunk['section_id']: raise ValueError()
            if row['note_id'] not in NOTES or not isinstance(row.get('snippet'), str) or not row['snippet'] or row['snippet'] not in chunk['text']: raise ValueError()
            if row.get('title') != NOTES[row['note_id']]['title'] or row.get('section_title') != chunk['section_title']: raise ValueError()
            for key in ('score', 'semantic_cosine', 'lexical_coverage'):
                value = row.get(key)
                if value is None and key == 'semantic_cosine' and mode == 'keyword': continue
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value): raise ValueError()
        return rows

    def validate_note_output(output, mode):
        from .library import CHUNKS, NOTES, validate_loaded_sources
        validate_loaded_sources()
        expected = note_config_identity(mode)
        config = expected['configuration']
        if not isinstance(output, dict) or output.get('configuration') != expected['configuration']:
            raise ValueError('NOTE_CONFIGURATION_MISMATCH')
        rows = output.get('results')
        if not isinstance(rows, list) or len(rows) > config['max_notes']:
            raise ValueError('INVALID_NOTE_RESULTS')
        def finite(value):
            return type(value) in (int, float) and math.isfinite(value)
        def source(row, note_id=None):
            if not isinstance(row, dict): raise ValueError('INVALID_NOTE_SOURCE')
            chunk = CHUNKS.get(row.get('chunk_id'))
            if not chunk or any(row.get(key) != chunk[key] for key in ('note_id','section_id','section_title')):
                raise ValueError('INVALID_NOTE_SOURCE')
            if note_id is not None and row['note_id'] != note_id: raise ValueError('CROSS_NOTE_SUPPORT')
            if row.get('title') != NOTES[row['note_id']]['title']: raise ValueError('INVALID_NOTE_TITLE')
            if not isinstance(row.get('snippet'), str) or not row['snippet'] or row['snippet'] not in chunk['text']:
                raise ValueError('INVALID_NOTE_SNIPPET')
        seen = set()
        for row in rows:
            source(row)
            if row['note_id'] in seen: raise ValueError('DUPLICATE_NOTE')
            seen.add(row['note_id'])
            if not finite(row.get('score')): raise ValueError('INVALID_NOTE_SCORE')
            if row.get('score_kind') != 'note_'+mode+'_not_probability': raise ValueError('INVALID_SCORE_KIND')
            if mode != 'bm25' and not finite(row.get('semantic_cosine')): raise ValueError('INVALID_NOTE_COSINE')
            if not finite(row.get('bm25_score')): raise ValueError('INVALID_BM25_SCORE')
            components = row.get('note_components')
            component_keys = {'best_chunk','title_theme','bounded_support','support_count','title_only_candidate'}
            if not isinstance(components, dict) or set(components) != component_keys or not all(finite(v) for v in components.values()):
                raise ValueError('INVALID_NOTE_COMPONENTS')
            if any(not 0 <= components[key] <= 1 for key in component_keys-{'support_count'}):
                raise ValueError('INVALID_NOTE_COMPONENT_RANGE')
            if type(components['title_only_candidate']) is not int or components['title_only_candidate'] not in (0,1):
                raise ValueError('INVALID_TITLE_ONLY_CANDIDATE')
            if components['title_only_candidate'] and (mode != 'bm25' or components['best_chunk'] != 0 or row['bm25_score'] != 0):
                raise ValueError('INVALID_TITLE_ONLY_EVIDENCE')
            support = row.get('supporting_chunks')
            if not isinstance(support, list) or len(support)>config['support_sections_limit']: raise ValueError('INVALID_NOTE_SUPPORT')
            if type(components['support_count']) is not int or components['support_count'] != len(support):
                raise ValueError('INVALID_NOTE_SUPPORT_COUNT')
            calculated_score = sum(config[weight]*components[value] for weight,value in (
                ('best_weight','best_chunk'),('title_theme_weight','title_theme'),('support_weight','bounded_support')))
            if not math.isclose(row['score'],calculated_score,rel_tol=1e-12,abs_tol=1e-12):
                raise ValueError('INVALID_NOTE_SCORE_COMPONENTS')
            support_ids = {row['chunk_id']}
            support_sections = {row['section_id']}
            for supporting in support:
                if not isinstance(supporting, str) or supporting not in CHUNKS: raise ValueError('INVALID_NOTE_SUPPORT')
                chunk = CHUNKS[supporting]
                if chunk['note_id'] != row['note_id']: raise ValueError('CROSS_NOTE_SUPPORT')
                if supporting in support_ids or chunk['section_id'] in support_sections: raise ValueError('DUPLICATE_NOTE_SUPPORT')
                support_ids.add(supporting); support_sections.add(chunk['section_id'])
        timings = output.get('timings_ms')
        timing_keys = {'source_validation','index_load','bm25','query_embedding','dense_scoring','note_aggregation','total'}
        if not isinstance(timings, dict) or set(timings) != timing_keys or not all(finite(v) and v >= 0 for v in timings.values()):
            raise ValueError('INVALID_NOTE_TIMINGS')
        return rows

    @lru_cache(maxsize=1)
    def gate_engine():
        from .relevance_gate import RelevanceGate
        from .library import CHUNKS, NOTES
        # Every use follows validate_note_output's current source hash checks.
        # A source revision requires rebuilding/restarting the loaded library.
        return RelevanceGate(CHUNKS, {nid:note['title'] for nid,note in NOTES.items()})

    def validate_gate_output(output, query, gate):
        if not isinstance(output, dict): raise ValueError('INVALID_GATE_OUTPUT')
        candidates = output.get('original_candidates')
        validate_note_output({**output, 'results':candidates}, 'hybrid')
        expected = gate_engine().apply(query, candidates, gate)
        for key in ('results','original_candidates','gate_decisions','gate_configuration','gate_config_hash'):
            actual_json = json.dumps(output.get(key),sort_keys=True,separators=(',',':'),allow_nan=False)
            expected_json = json.dumps(expected[key],sort_keys=True,separators=(',',':'),allow_nan=False)
            if actual_json != expected_json: raise ValueError('GATE_DECISION_MISMATCH')
        return output['results']

    @app.get('/api/health')
    def health():
        return {'status': 'ok', 'dify_configured': bool(os.getenv('SEMANTIC_DIFY_API_KEY')),
                'experiment': 'semantic', 'fallback': False, **config_identity()}

    @app.get('/api/notes/health')
    def note_health(mode: str = 'hybrid'):
        if mode not in NOTE_MODES: raise HTTPException(422, 'INVALID_NOTE_MODE')
        return {'status':'ok', 'dify_configured':bool(os.getenv('SEMANTIC_DIFY_API_KEY')),
                'experiment':'note-v2', 'fallback':False, **note_config_identity(mode)}

    @app.get('/api/gate/health')
    def gate_health(gate: str = 'off'):
        if gate not in GATE_MODES: raise HTTPException(422, 'INVALID_GATE_MODE')
        return {'status':'ok', 'dify_configured':bool(os.getenv('SEMANTIC_DIFY_API_KEY')),
                'experiment':'gate-v1', 'fallback':False, **gate_config_identity(gate)}

    def retrieval(q: Retrieval, authorization: str = Header(default='')):
        secret = os.getenv('SEMANTIC_SERVICE_TOKEN', '')
        if not secret or not hmac.compare_digest(authorization, 'Bearer '+secret):
            raise HTTPException(401, 'UNAUTHORIZED')
        if q.mode not in ('semantic', 'hybrid', 'keyword') + tuple('note_'+m for m in NOTE_MODES) + tuple('gate_'+g for g in GATE_MODES) or not q.query.strip():
            raise HTTPException(422, 'INVALID_QUERY')
        try:
            if q.mode.startswith('gate_'):
                gate = q.mode.removeprefix('gate_')
                output = get_index().search_notes(q.query.strip(), top_k=5, mode='hybrid', gate=gate)
                if gate == 'off':
                    candidates = validate_note_output(output, 'hybrid')
                    output.update(gate_engine().apply(q.query.strip(), candidates, gate))
                validate_gate_output(output, q.query.strip(), gate)
                return {**output, 'mode':q.mode, 'fallback':False, **gate_config_identity(gate)}
            if q.mode.startswith('note_'):
                mode = q.mode.removeprefix('note_')
                output = get_index().search_notes(q.query.strip(), top_k=5, mode=mode)
                validate_note_output(output, mode)
                return {**output, 'mode':q.mode, 'fallback':False, **note_config_identity(mode)}
            results = get_index().search(q.query.strip(), top_k=q.top_k, mode=q.mode)
            validate_rows(results, q.mode)
            return {'results': results, 'mode': q.mode, 'fallback': False, **config_identity(q.mode)}
        except EmbeddingAPIError as error:
            raise HTTPException(503,embedding_failure_detail(error)) from None
        except (RuntimeError, ValueError, KeyError, TypeError):
            raise HTTPException(503, 'SEMANTIC_RETRIEVAL_FAILED') from None

    @app.post('/retrieval')
    async def retrieval_http(request: Request, authorization: str = Header(default='')):
        from starlette.concurrency import run_in_threadpool
        from pydantic import ValidationError
        try:
            if request.headers.get('content-type', '').startswith('application/x-www-form-urlencoded'):
                parsed = parse_qs((await request.body()).decode(), strict_parsing=True)
                if any(len(v) != 1 for v in parsed.values()): raise ValueError()
                payload = {k: v[0] for k, v in parsed.items()}
            else:
                payload = await request.json()
            q = Retrieval(**payload)
        except (ValidationError, ValueError, TypeError):
            raise HTTPException(422, 'INVALID_QUERY') from None
        return await run_in_threadpool(retrieval, q, authorization)

    @app.post('/api/search')
    async def search(q: Query):
        if q.mode not in ('semantic', 'hybrid', 'keyword') or not q.query.strip():
            raise HTTPException(422, 'INVALID_QUERY')
        if q.mode == 'keyword' and q.cosine_threshold != 0:
            raise HTTPException(422, 'KEYWORD_THRESHOLD_NOT_APPLICABLE')
        key = os.getenv('SEMANTIC_DIFY_API_KEY', '')
        base = os.getenv('SEMANTIC_DIFY_API_URL', 'http://127.0.0.1:15001/v1').rstrip('/')
        if not key or urlparse(base).hostname not in ('127.0.0.1', 'localhost', 'api') or urlparse(base).scheme != 'http':
            raise HTTPException(503, 'EXPERIMENT_DIFY_NOT_CONFIGURED')
        try:
            async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
                response = await client.post(base+'/workflows/run', headers={'Authorization': 'Bearer '+key}, json={
                    'inputs': {'query': q.query.strip(), 'mode': q.mode}, 'response_mode': 'blocking', 'user': 'local-semantic-experiment'})
            response.raise_for_status()
            data = response.json()['data']
            if data['status'] != 'succeeded': raise ValueError()
            output = data['outputs']['results']
            if isinstance(output, str): output = json.loads(output)
            propagate_embedding_failure(output)
            if not isinstance(output, dict) or output.get('fallback') is not False: raise ValueError()
            retrieval_identity = config_identity(q.mode)
            expected = config_identity(q.mode, q.cosine_threshold)
            if any(output.get(k) != retrieval_identity[k] for k in ('artifact_id', 'corpus_sha256', 'ranking_config_hash')): raise ValueError()
            if output.get('mode') != expected['ranking_mode']: raise ValueError()
            rows = validate_rows(output['results'], q.mode)
            selected = []; seen = set()
            for row in rows:
                if q.mode != 'keyword' and (not isinstance(row.get('semantic_cosine'), (int, float)) or row['semantic_cosine'] < q.cosine_threshold):
                    continue
                if row['note_id'] not in seen:
                    selected.append(row); seen.add(row['note_id'])
            return {'results': selected[:3], 'raw_candidates': rows, 'fallback': False, 'mode': output['mode'],
                    'workflow_run_id': data.get('id'), **expected}
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise HTTPException(502, 'EXPERIMENT_WORKFLOW_FAILED') from None
    @app.post('/api/notes/search')
    async def note_search(q: NoteQuery):
        started = time.perf_counter()
        if q.mode not in NOTE_MODES or not q.query.strip():
            raise HTTPException(422, 'INVALID_NOTE_QUERY')
        key = os.getenv('SEMANTIC_DIFY_API_KEY', '')
        base = os.getenv('SEMANTIC_DIFY_API_URL', 'http://127.0.0.1:15001/v1').rstrip('/')
        url = urlparse(base)
        if not key or url.hostname not in ('127.0.0.1','localhost','api') or url.scheme != 'http' or url.username or url.password or url.query or url.fragment:
            raise HTTPException(503, 'EXPERIMENT_DIFY_NOT_CONFIGURED')
        try:
            expected = note_config_identity(q.mode)
            async with httpx.AsyncClient(timeout=120, trust_env=False, follow_redirects=False) as client:
                response = await client.post(base+'/workflows/run', headers={'Authorization':'Bearer '+key}, json={
                    'inputs':{'query':q.query.strip(), 'mode':'note_'+q.mode},
                    'response_mode':'blocking', 'user':'local-note-experiment'})
            response.raise_for_status()
            data = response.json()['data']
            if data['status'] != 'succeeded' or not isinstance(data.get('id'),str) or not data['id']:
                raise ValueError('INVALID_WORKFLOW_RUN')
            output = data['outputs']['results']
            if isinstance(output, str): output = json.loads(output)
            propagate_embedding_failure(output)
            if not isinstance(output, dict) or output.get('fallback') is not False or output.get('mode') != 'note_'+q.mode:
                raise ValueError('INVALID_WORKFLOW_OUTPUT')
            if any(output.get(key) != value for key,value in expected.items()):
                raise ValueError('NOTE_IDENTITY_MISMATCH')
            rows = validate_note_output(output, q.mode)
            timings = dict(output['timings_ms'])
            timings['api_total'] = round((time.perf_counter()-started)*1000,3)
            return {'results':rows, 'timings_ms':timings, 'mode':q.mode, 'fallback':False,
                    'workflow_run_id':data['id'], **expected}
        except (httpx.HTTPError, RuntimeError, ValueError, KeyError, TypeError):
            raise HTTPException(502, 'NOTE_WORKFLOW_FAILED') from None
    @app.post('/api/gate/search')
    async def gate_search(q: GateQuery):
        started = time.perf_counter()
        if q.gate not in GATE_MODES or not q.query.strip():
            raise HTTPException(422, 'INVALID_GATE_QUERY')
        key = os.getenv('SEMANTIC_DIFY_API_KEY', '')
        base = os.getenv('SEMANTIC_DIFY_API_URL', 'http://127.0.0.1:15001/v1').rstrip('/')
        url = urlparse(base)
        if not key or url.hostname not in ('127.0.0.1','localhost','api') or url.scheme != 'http' or url.username or url.password or url.query or url.fragment:
            raise HTTPException(503, 'EXPERIMENT_DIFY_NOT_CONFIGURED')
        try:
            expected = gate_config_identity(q.gate)
            async with httpx.AsyncClient(timeout=120, trust_env=False, follow_redirects=False) as client:
                response = await client.post(base+'/workflows/run', headers={'Authorization':'Bearer '+key}, json={
                    'inputs':{'query':q.query.strip(), 'mode':'gate_'+q.gate},
                    'response_mode':'blocking', 'user':'local-gate-experiment'})
            response.raise_for_status()
            data = response.json()['data']
            if data['status'] != 'succeeded' or not isinstance(data.get('id'),str) or not data['id']:
                raise ValueError('INVALID_WORKFLOW_RUN')
            output = data['outputs']['results']
            if isinstance(output,str): output = json.loads(output)
            propagate_embedding_failure(output)
            if not isinstance(output,dict) or output.get('fallback') is not False or output.get('mode') != 'gate_'+q.gate:
                raise ValueError('INVALID_WORKFLOW_OUTPUT')
            if any(output.get(k) != v for k,v in expected.items()): raise ValueError('GATE_IDENTITY_MISMATCH')
            rows = validate_gate_output(output, q.query.strip(), q.gate)
            timings = dict(output['timings_ms']); timings['api_total'] = round((time.perf_counter()-started)*1000,3)
            return {'results':rows, 'original_candidates':output['original_candidates'], 'gate_decisions':output['gate_decisions'],
                    'timings_ms':timings, 'mode':'hybrid', 'fallback':False, 'workflow_run_id':data['id'], **expected}
        except (httpx.HTTPError, RuntimeError, ValueError, KeyError, TypeError):
            raise HTTPException(502, 'GATE_WORKFLOW_FAILED') from None
    return app

app = create_app()
