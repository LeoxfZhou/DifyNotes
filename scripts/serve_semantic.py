"""Manual local-only entrypoint; Docker access requires separately approved networking."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if __name__ == '__main__':
    import uvicorn
    uvicorn.run('backend.semantic_service:app', host='127.0.0.1', port=18886, access_log=False)
