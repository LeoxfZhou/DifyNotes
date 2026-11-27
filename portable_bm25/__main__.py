import json,sys
from pathlib import Path
from . import Index
notes=json.loads(Path(__file__).with_name('sample_notes.json').read_text(encoding='utf-8'))
print(json.dumps(Index.build(notes).search(' '.join(sys.argv[1:]) or 'cache'),ensure_ascii=False,indent=2))
