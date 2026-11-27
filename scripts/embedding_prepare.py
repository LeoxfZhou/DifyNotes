"""Token estimate only by default; --build explicitly performs authorized API calls."""
import sys,argparse,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.semantic import SemanticIndex
p=argparse.ArgumentParser();p.add_argument('--artifact',type=Path,required=True);p.add_argument('--storage',type=Path,default=Path('data/semantic-index'));p.add_argument('--build',action='store_true');a=p.parse_args()
index=SemanticIndex(a.artifact,a.storage)
report=index.build() if a.build else index.estimate()
out=Path('data/semantic-preparation');out.mkdir(parents=True,exist_ok=True)
(out/'estimate.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps({k:report[k] for k in ('chunks','total_tokens','uncached_tokens','estimated_uncached_usd','budget')},ensure_ascii=False))
