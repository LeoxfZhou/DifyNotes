import unittest,tempfile,json,shutil,subprocess,sys
from pathlib import Path
from portable_bm25 import Index,StaleIndexError
class PortableTests(unittest.TestCase):
 def setUp(self):self.notes=[{'note_id':'n','title':'cache','path':'n.md','content':'# Intro\ncache memory\n## More\ncache storage'}]
 def test_source_mutation_and_rebuild(self):
  index=Index.build(self.notes)
  with tempfile.TemporaryDirectory() as d:
   file=Path(d)/'index.json';index.save(file)
   for changed in [[],self.notes+[{'note_id':'m','title':'x','path':'m.md','content':'other'}],[dict(self.notes[0],content='changed')],[dict(self.notes[0],path='renamed.md')]]:
    with self.assertRaises(StaleIndexError):Index.load(file,changed)
    with self.assertRaises(StaleIndexError):index.search('cache',current_notes=changed)
    self.assertIsInstance(Index.build(changed).search('cache'),list)
   self.assertEqual(Index.load(file,self.notes).search('cache'),index.search('cache'))
 def test_stable_ids_snippet_empty_title_and_limit(self):
  a=Index.build(self.notes);b=Index.build(self.notes)
  self.assertEqual(a.chunks,b.chunks);rows=a.search('cache');self.assertEqual(len(rows),1)
  self.assertIn(rows[0]['snippet'],self.notes[0]['content'])
  self.assertEqual(a.search('xyzunknown'),[]);self.assertEqual(a.search(''),[])
  with self.assertRaises(ValueError):a.search('cache',6)
  with self.assertRaises(ValueError):Index.build(self.notes*2)
  title=Index.build([dict(self.notes[0],content='unrelated')]).search('cache')[0]
  self.assertEqual(title['note_components']['title_only_candidate'],1)
 def test_copy_runs_without_repo_or_site_packages(self):
  with tempfile.TemporaryDirectory() as d:
   shutil.copytree('portable_bm25',Path(d)/'portable_bm25',ignore=shutil.ignore_patterns('__pycache__'))
   output=subprocess.check_output([sys.executable,'-S','-m','portable_bm25','cache'],cwd=d)
   self.assertEqual(json.loads(output)[0]['note_id'],'sample-cache')
 def test_fenced_heading_is_not_section(self):
  notes=[dict(self.notes[0],content='# Actual\n```python\n# code comment\n```\ncache')]
  chunks=Index.build(notes).chunks
  self.assertEqual({c['section_title'] for c in chunks.values()},{'Actual'})
 def test_artifact_count_duplicate_sources_and_chunks(self):
  import hashlib
  with tempfile.TemporaryDirectory() as d:
   directory=Path(d);index=Index.build(self.notes)
   source={'note_id':'n','path':'n.md','sha256':hashlib.sha256(self.notes[0]['content'].encode()).hexdigest()}
   manifest={'sources':[source],'chunk_count':len(index.chunks),'artifact_id':'fixture'}
   mp=directory/'manifest.json';cp=directory/'chunks.json'
   def write(m,c):mp.write_text(json.dumps(m));cp.write_text(json.dumps(c))
   write(manifest,index.chunks)
   self.assertEqual(Index.from_artifact(d,self.notes).search('cache'),index.search('cache'))
   missing=dict(index.chunks);missing.pop(next(iter(missing)))
   for count,chunks in [(manifest['chunk_count'],missing),(manifest['chunk_count'],{}),(True,index.chunks),('2',index.chunks),(-1,index.chunks)]:
    write(dict(manifest,chunk_count=count),chunks)
    with self.assertRaises(StaleIndexError):Index.from_artifact(d,self.notes)
   write(dict(manifest,sources=[source,source]),index.chunks)
   with self.assertRaises(StaleIndexError):Index.from_artifact(d,self.notes)
   write(manifest,index.chunks)
   cid=next(iter(index.chunks));entry=json.dumps(cid)+':'+json.dumps(index.chunks[cid])
   cp.write_text('{'+entry+','+entry+'}')
   with self.assertRaisesRegex(StaleIndexError,'Duplicate JSON'):Index.from_artifact(d,self.notes)
   bad=dict(index.chunks);bad[cid]=dict(bad[cid],id='different')
   write(manifest,bad)
   with self.assertRaises(StaleIndexError):Index.from_artifact(d,self.notes)

 def test_corrupt_index_and_artifact_source_rejected(self):
  index=Index.build(self.notes)
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'i.json';index.save(p);obj=json.loads(p.read_text());obj['payload']['sources']['n']['title']='forged';p.write_text(json.dumps(obj))
   with self.assertRaises(StaleIndexError):Index.load(p,self.notes)
   Path(d,'manifest.json').write_text(json.dumps({'sources':[{'note_id':'n','path':'n.md','sha256':'wrong'}]}))
   with self.assertRaises(StaleIndexError):Index.from_artifact(d,self.notes)
if __name__=='__main__':unittest.main()
