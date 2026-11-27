"""Fixed, explainable post-ranking gate. No model calls or evaluation inputs."""
import hashlib
import json
import math
import re
import unicodedata
from collections import Counter

VERSION = 'relevance-gate-v1'
TOKEN_PATTERN = r'[a-z0-9]+(?:[_.+-][a-z0-9]+)*|[\u4e00-\u9fff]+'
# Only generic retrieval phrasing: no subject-specific synonyms or answer mappings.
SEARCH_PHRASES = ('学习资料', '相关资料', '我想', '想找', '想知道', '想了解', '资料', '帮我找一下', '帮我找到', '帮我找', '我想找到', '我想找', '在哪里', '哪一篇', '哪篇', '哪个笔记', '相关笔记', '学习笔记', '这方面', '有关', '关于', '搜索', '查找', '找到', '笔记', '请问', '一下')
STOP_WORDS = ('a', 'an', 'the', 'is', 'are', 'of', 'to', 'for', 'in', 'on', 'and', 'or', 'i', 'me', 'my', 'please', 'find', 'search', 'note', 'notes', 'about', 'where', 'which')
THRESHOLDS = {
    'balanced': {'body_min': .55, 'title_min': .75, 'semantic_min': .68, 'semantic_body_min': .12, 'semantic_alone_min': .78},
    'strict': {'body_min': .75, 'title_min': .9, 'semantic_min': .75, 'semantic_body_min': .20, 'semantic_alone_min': .85},
}

def configuration(mode):
    if mode not in ('off', 'balanced', 'strict'):
        raise ValueError('Unknown relevance gate')
    return {'version': VERSION, 'mode': mode, 'token_pattern': TOKEN_PATTERN,
            'normalization': 'NFKC_lower_unique_english_words_and_contiguous_chinese_bigrams',
            'lexical_limitations': 'heuristic_bigrams_not_word_segmentation; connectors_may_remain; single_chinese_characters_omitted',
            'search_phrases': list(SEARCH_PHRASES), 'stop_words': list(STOP_WORDS),
            'idf': 'ln((N+1)/(df+1))+1; note-level title+all_body; OOV df=0',
            'body_evidence': 'best_chunk_and_existing_supporting_chunks',
            'title_evidence': 'title_only', 'min_body_matched_terms': 2,
            'single_core_term_body_exception': True, 'body_min_cosine': .45,
            'missing_cosine_policy': 'lexical_only_for_bm25_no_model_call',
            'semantic_evidence': 'selected_best_chunk_cosine_or_null; no_extra_embedding',
            'empty_core_policy': 'semantic_alone_only',
            'candidate_policy': 'filter_existing_top5_preserve_order_no_refill',
            'threshold_status': 'fixed_provisional_not_validated',
            'thresholds': dict(THRESHOLDS.get(mode, {}))}

def configuration_hash(mode):
    return hashlib.sha256(json.dumps(configuration(mode), sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()

def core_terms(text):
    text = unicodedata.normalize('NFKC', text).lower()
    for phrase in sorted(SEARCH_PHRASES, key=len, reverse=True):
        text = text.replace(phrase, ' ')
    out = set()
    for run in re.findall(TOKEN_PATTERN, text):
        if run in STOP_WORDS:
            continue
        if re.fullmatch(r'[\u4e00-\u9fff]+', run):
            out.update(run[i:i+2] for i in range(len(run)-1))
        else:
            out.add(run)
    return out

class RelevanceGate:
    def __init__(self, chunks, titles):
        self.chunks = chunks
        self.titles = titles
        self.chunk_terms = {cid: core_terms(c['text']) for cid, c in chunks.items()}
        self.title_terms = {nid: core_terms(title) for nid, title in titles.items()}
        docs = {nid: set(ts) for nid, ts in self.title_terms.items()}
        for cid, chunk in chunks.items():
            docs.setdefault(chunk['note_id'], set()).update(self.chunk_terms[cid])
        self.df = Counter(term for terms in docs.values() for term in terms)
        self.n = len(docs)

    def apply(self, query, candidates, mode):
        config = configuration(mode)
        qt = core_terms(query)
        weights = {t: math.log((self.n+1)/(self.df.get(t, 0)+1))+1 for t in sorted(qt)}
        denominator = sum(weights.values())
        decisions, kept = [], []
        for row in candidates:
            nid = row['note_id']
            ids = [row['chunk_id'], *row.get('supporting_chunks', [])]
            body = set()
            for cid in ids:
                if self.chunks[cid]['note_id'] != nid:
                    raise ValueError('Gate candidate source mismatch')
                body.update(self.chunk_terms[cid])
            body_hits = qt & body
            title_hits = qt & self.title_terms[nid]
            coverage = lambda hits: sum(weights[t] for t in sorted(hits))/denominator if denominator else 0.
            bc, tc = coverage(body_hits), coverage(title_hits)
            cosine = row.get('semantic_cosine')
            if cosine is not None and (isinstance(cosine, bool) or not isinstance(cosine, (int, float)) or not math.isfinite(cosine) or not -1.000001 <= cosine <= 1.000001):
                raise ValueError('Invalid gate cosine')
            reason = 'insufficient_evidence'
            if mode == 'off':
                reason = 'gate_off'
            else:
                t = config['thresholds']
                enough_terms = len(body_hits) >= config['min_body_matched_terms'] or (config['single_core_term_body_exception'] and len(qt) == 1 and len(body_hits) == 1)
                if qt and enough_terms and bc >= t['body_min'] and (cosine is None or cosine >= config['body_min_cosine']):
                    reason = 'core_body_coverage'
                elif qt and tc >= t['title_min']:
                    reason = 'core_title_coverage'
                elif cosine is not None and cosine >= t['semantic_alone_min']:
                    reason = 'strong_semantic'
                elif cosine is not None and cosine >= t['semantic_min'] and bc >= t['semantic_body_min']:
                    reason = 'semantic_with_core_evidence'
            accepted = reason != 'insufficient_evidence'
            decisions.append({'note_id': nid, 'accepted': accepted, 'reason': reason,
                'features': {'core_term_count': len(qt), 'oov_term_count': sum(t not in self.df for t in qt),
                             'body_coverage': bc, 'title_coverage': tc, 'body_matched_terms': len(body_hits),
                             'semantic_cosine': cosine}})
            if accepted:
                kept.append(row)
        return {'results': kept, 'original_candidates': list(candidates), 'gate_decisions': decisions,
                'gate_configuration': config, 'gate_config_hash': configuration_hash(mode)}
