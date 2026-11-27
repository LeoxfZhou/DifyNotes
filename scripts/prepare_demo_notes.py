"""Copy bundled synthetic examples into an empty directory, never existing notes."""
import argparse,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SAMPLES=ROOT/'portable_bm25/sample_notes.json'

def prepare(output_dir):
    output_dir=Path(output_dir)
    if output_dir.is_symlink() or (output_dir.exists() and (not output_dir.is_dir() or any(output_dir.iterdir()))):
        raise ValueError('Destination must be absent or an empty non-symlink directory; existing notes are preserved.')
    samples=json.loads(SAMPLES.read_text(encoding='utf-8'));prepared=[];seen=set()
    for note in samples:
        relative=Path(note['path'])
        if relative.is_absolute() or '..' in relative.parts or relative.suffix!='.md' or relative in seen:
            raise ValueError('Invalid or duplicate synthetic sample path')
        if not isinstance(note['title'],str) or not isinstance(note['content'],str):
            raise ValueError('Invalid synthetic sample text')
        seen.add(relative)
        text='---\ntitle: '+json.dumps(note['title'],ensure_ascii=False)+'\n---\n\n'+note['content'].rstrip()+'\n'
        prepared.append((relative,text))
    if not prepared:raise ValueError('No synthetic examples')
    output_dir.mkdir(parents=True,exist_ok=True)
    for relative,text in prepared:
        target=output_dir/relative;target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('x',encoding='utf-8') as f:f.write(text)
    return len(prepared)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output-dir',type=Path,default=ROOT/'notes',help='Must be absent or empty; build_index reads project-root notes only.')
    args=p.parse_args()
    try:count=prepare(args.output_dir)
    except (ValueError,OSError) as error:p.exit(1,str(error)+'\n')
    print(f'Prepared {count} synthetic Markdown notes. No network calls or real notes copied.')
