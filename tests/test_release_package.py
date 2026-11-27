import json
import tempfile
import unittest
from pathlib import Path
from scripts.prepare_release import ALLOWLIST, prepare, scan_bytes, sha

class ReleaseTests(unittest.TestCase):
    def fixture(self,root):
        for relative in ALLOWLIST:
            path=root/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('safe example\n')
        (root/'.env.example').write_text('OPENAI_API_KEY=\n')
    def test_exact_allowlist_excludes_private_data_and_manifest_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'source';root.mkdir();self.fixture(root)
            for relative in ('notes/private.md','data/private.json','runtime/secret.env','.env','scripts/local-only.py'):
                path=root/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('PRIVATE_CONTENT_MUST_STAY_LOCAL')
            out=Path(directory)/'review';report=prepare(root,out)
            self.assertFalse(report['findings']);self.assertFalse(report['public_release_authorized'])
            files={p.relative_to(out/'candidate').as_posix() for p in (out/'candidate').rglob('*') if p.is_file()}
            self.assertEqual(files,set(ALLOWLIST)|{'RELEASE_MANIFEST.json'})
            for record in json.loads((out/'manifest.json').read_text())['files']:
                self.assertEqual(sha((out/'candidate'/record['path']).read_bytes()),record['sha256'])
            self.assertFalse(report['git']['is_repository'])
    def test_sensitive_findings_never_echo_content(self):
        secret='sk-'+'x'*30
        findings=scan_bytes('example.py',('value="'+secret+'"\n').encode())
        self.assertEqual(findings,[{'file':'example.py','line':1,'rule':'credential_token'}])
        self.assertNotIn(secret,json.dumps(findings))
        path='/'+'Users'+'/'+'private_person'+'/file'
        self.assertTrue(scan_bytes('example.py',path.encode()))
        self.assertTrue(scan_bytes('.env.example',b'OPENAI_API_KEY=nonempty\n'))
    def test_symlink_and_missing_sources_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'source';root.mkdir();self.fixture(root)
            outside=Path(directory)/'private';outside.write_text('private')
            (root/'README.md').unlink();(root/'README.md').symlink_to(outside)
            (root/'docs/results.md').unlink();out=Path(directory)/'review';report=prepare(root,out)
            self.assertEqual(report['status'],'blocked');self.assertFalse((out/'candidate').exists())
            self.assertEqual({f['rule'] for f in report['findings']},{'symlink_source','missing_allowlisted_source'})
    def test_managed_regeneration_preserves_prior_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'source';root.mkdir();self.fixture(root);out=Path(directory)/'review'
            prepare(root,out);(root/'README.md').write_text('revised safe example\n');prepare(root,out)
            self.assertEqual(len(list(out.glob('candidate-previous-*'))),1)
            self.assertEqual((out/'candidate/README.md').read_text(),'revised safe example\n')
    def test_gitignore_protects_private_roots_and_allows_example(self):
        rules=(Path(__file__).resolve().parents[1]/'.gitignore').read_text().splitlines()
        for entry in ('notes/','.env','.env.*','.agents/','.codex/','.aws/','data/','runtime/'):
            self.assertIn(entry,rules)
        self.assertGreater(rules.index('!.env.example'),rules.index('.env.*'))
        self.assertNotIn('notes/private.md',ALLOWLIST)
        self.assertIn('.env.example',ALLOWLIST)

if __name__=='__main__':unittest.main()
