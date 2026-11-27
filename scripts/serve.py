import os,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
config=root/'.env'
if config.exists():
 for line in config.read_text().splitlines():
  line=line.strip()
  if not line or line.startswith('#') or '=' not in line: continue
  k,v=line.split('=',1)
  if k.strip() in {'DIFY_API_KEY','DIFY_API_URL','APP_LIBRARY_ARTIFACT','APP_RANKING_CONFIG','DIFY_CANDIDATE_LIMIT'}: os.environ.setdefault(k.strip(),v.strip().strip('\"\''))
import uvicorn
uvicorn.run('backend.app:app',host='127.0.0.1',port=18885)
