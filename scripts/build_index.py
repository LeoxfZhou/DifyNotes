import sys,argparse,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.library import export_versioned,SEPARATOR

def write_import_config(destination):
    """Ancillary import contract; never mutates the frozen artifact identity."""
    destination=Path(destination)
    manifest=json.loads((destination/'manifest.json').read_text())
    config={
        'contract_version':'dify-import-v1',
        'artifact_id':manifest['artifact_id'],
        'identity_scope':'Ancillary import settings; not included in existing artifact_id or manifest/chunks hashes.',
        'separator_python_repr':repr(SEPARATOR),
        'segmentation':{'separator':SEPARATOR,'max_tokens':manifest['chunk_policy']['max_block_chars'],'chunk_overlap':0},
        'preprocessing':'Use the explicitly verified target Dify cleaner configuration; this contract does not authorize changing it.',
        'verification_required':'Run the actual Dify cleaner/splitter and verify segment count, ID headers and raw segment lengths before accepting import.'
    }
    target=destination/'import-config.json'
    if target.exists():
        if json.loads(target.read_text())!=config:raise ValueError('Existing import contract differs; do not overwrite')
    else:target.write_text(json.dumps(config,ensure_ascii=False,indent=2)+'\n')
    return target

def main():
    parser=argparse.ArgumentParser(description='Create a new local index artifact and precise import contract; preserve legacy exports.')
    parser.add_argument('--max-block-chars',type=int,default=1024)
    parser.add_argument('--source-manifest',type=Path)
    args=parser.parse_args()
    destination=export_versioned(args.max_block_chars,args.source_manifest)
    write_import_config(destination)
    print('Artifact:',destination)
if __name__=='__main__':main()
