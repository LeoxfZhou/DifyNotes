"""Build a local allowlisted review candidate; never publish or initialize Git."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWLIST = (
    'README.md', '.gitignore', '.env.example', 'requirements.txt',
    'backend/requirements.lock.txt', 'backend/library.py', 'backend/app.py',
    'backend/ranking.py', 'backend/note_ranking.py', 'backend/relevance_gate.py',
    'backend/semantic.py', 'backend/semantic_budget.py', 'backend/semantic_service.py',
    'scripts/build_index.py', 'scripts/prepare_demo_notes.py', 'scripts/embedding_prepare.py',
    'scripts/serve.py', 'scripts/serve_semantic.py', 'scripts/workflow.yml',
    'scripts/public_semantic_workflow.yml', 'scripts/prepare_release.py',
    'portable_bm25/__init__.py', 'portable_bm25/_ranking.py', 'portable_bm25/__main__.py',
    'portable_bm25/README.md', 'portable_bm25/provenance.json', 'portable_bm25/sample_notes.json',
    'tests/test_portable_bm25.py', 'tests/test_release_package.py',
    'configs/retrieval-baseline-k10.json', 'configs/demo-hybrid.json', 'configs/web-bm25.json',
    'docs/results.md', 'docs/demo.md', 'package.json', 'package-lock.json',
    'frontend/index.html', 'frontend/build.mjs', 'frontend/src/app.js', 'frontend/src/style.css',
)
EXCLUDED_ROOTS = {
    'notes': 'Real notes are not approved public samples.',
    'data': 'Original text, vectors, ledgers and runtime experiment evidence stay local.',
    'runtime': 'Private runtime state, credentials and logs stay local.',
    '.git': 'Git history is not copied; separate history review is required when present.',
    '.env': 'Real environment credentials are never copied.',
    '.venv': 'Local virtual environment is not a source artifact.',
    'node_modules': 'Installed dependencies are not copied.',
    'frontend/dist': 'Generated frontend bundles are excluded.',
    '__pycache__': 'Generated Python caches are excluded.',
    '.agents': 'Local agent configuration is excluded.',
    '.codex': 'Local agent configuration is excluded.',
    '.aws': 'Account configuration is excluded.',
}
RULES = {
    'credential_token': re.compile(r'\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}\b'),
    'github_token': re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b'),
    'url_embedded_credential': re.compile(r'https?://[^\s/]+:[^\s/@]+@'),
    'jwt': re.compile(r'\beyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\b'),
    'private_key': re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
    'personal_absolute_path': re.compile(r'(?:/Users/|/home/)[A-Za-z0-9_.-]+/|[A-Za-z]:\\Users\\[A-Za-z0-9_.-]+\\'),
    'bound_application_id': re.compile(r'''(?i)(?:app_id|dataset_id|tenant_id|workflow_id)\s*[:=]\s*["'][0-9a-f-]{32,}["']'''),
    'credential_assignment': re.compile(r'''(?i)(?:api[_-]?key|secret|password|access_token)\s*[:=]\s*["'][A-Za-z0-9_-]{24,}["']'''),
}

def sha(data): return hashlib.sha256(data).hexdigest()

def scan_bytes(path, data):
    try: text = data.decode('utf-8')
    except UnicodeDecodeError: return [{'file':path,'line':0,'rule':'unexpected_binary'}]
    findings=[]
    for number,line in enumerate(text.splitlines(),1):
        for rule,pattern in RULES.items():
            if pattern.search(line): findings.append({'file':path,'line':number,'rule':rule})
    if path == '.env.example':
        for number,line in enumerate(text.splitlines(),1):
            if not line.strip() or line.lstrip().startswith('#') or '=' not in line: continue
            key,value=line.split('=',1)
            if re.search(r'KEY|TOKEN|PASSWORD|SECRET',key) and value.strip():
                findings.append({'file':path,'line':number,'rule':'nonempty_example_credential'})
    return findings

def git_boundary(root):
    result=subprocess.run(['git','rev-parse','--is-inside-work-tree'],cwd=root,capture_output=True,text=True)
    if result.returncode: return {'is_repository':False,'history_review':'unavailable_no_git_repository','history_clean_claim':False}
    count=subprocess.run(['git','rev-list','--count','HEAD'],cwd=root,capture_output=True,text=True)
    return {'is_repository':True,'commit_count':int(count.stdout.strip()) if count.returncode==0 and count.stdout.strip().isdigit() else None,
            'history_review':'not_performed_by_candidate_scanner','history_clean_claim':False}

def inventory_exclusions(root):
    exclusions=[{'path':p,'reason':reason} for p,reason in EXCLUDED_ROOTS.items() if (root/p).exists()]
    for current,dirs,files in os.walk(root,followlinks=False):
        rel=Path(current).relative_to(root)
        dirs[:]=[d for d in dirs if (rel/d).as_posix() not in EXCLUDED_ROOTS and d!='__pycache__' and not (Path(current)/d).is_symlink()]
        for name in files:
            path=(rel/name).as_posix()
            if path not in ALLOWLIST and path not in EXCLUDED_ROOTS:
                exclusions.append({'path':path,'reason':'Not on the exact public-source allowlist.'})
    return exclusions

def prepare(root=ROOT, output=None):
    root=Path(root).resolve();output=Path(output or root/'data/release-review').resolve()
    if output==root or root in output.parents and output.relative_to(root).parts[:2] != ('data','release-review'):
        raise ValueError('Candidate output must be outside source or under data/release-review')
    output.mkdir(parents=True,exist_ok=True)
    findings=[];files=[]
    for relative in ALLOWLIST:
        source=root/relative
        if source.is_symlink() or any(p.is_symlink() for p in source.parents if p!=root and root in p.parents):
            findings.append({'file':relative,'line':0,'rule':'symlink_source'});continue
        if not source.is_file():
            findings.append({'file':relative,'line':0,'rule':'missing_allowlisted_source'});continue
        data=source.read_bytes();findings.extend(scan_bytes(relative,data));files.append((relative,data))
    report={'status':'blocked' if findings else 'candidate_ready_for_manual_review','scope':'exact allowlist current files only; heuristic scan, not a guarantee of secret absence',
            'public_release_authorized':False,'real_notes_included':False,'vectors_included':False,'git':git_boundary(root),
            'findings':findings,'exclusions':inventory_exclusions(root),'manual_review_remaining':['Content and licensing review','Review any future Git history before publication','Explicit user approval before public release']}
    (output/'audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    if findings: return report
    staging=Path(tempfile.mkdtemp(prefix='candidate-staging-',dir=output))
    try:
        records=[]
        for relative,data in files:
            target=staging/relative;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
            records.append({'path':relative,'sha256':sha(data),'bytes':len(data)})
        manifest={'format':'difynotes-release-candidate-v1','status':'manual_review_only_not_published',
                  'manifest_self_excluded':True,'files':records,'synthetic_samples':['portable_bm25/sample_notes.json'],
                  'excluded_sensitive_roots':list(EXCLUDED_ROOTS)}
        (staging/'RELEASE_MANIFEST.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
        target=output/'candidate'
        if target.exists():
            if target.is_symlink() or not (target/'RELEASE_MANIFEST.json').is_file():raise ValueError('Refuse replacing unmanaged candidate')
            target.rename(output/('candidate-previous-'+uuid.uuid4().hex[:8]))
        staging.rename(target)
        (output/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
        return report
    finally:
        if staging.exists():shutil.rmtree(staging)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--source',type=Path,default=ROOT);parser.add_argument('--output',type=Path)
    args=parser.parse_args();report=prepare(args.source,args.output)
    print(json.dumps({'status':report['status'],'findings':report['findings'],'git':report['git']},ensure_ascii=False,indent=2))
    raise SystemExit(1 if report['findings'] else 0)
