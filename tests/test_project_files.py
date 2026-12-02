import json,os,shutil,stat,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from ai_data_memory.models import ROOT
from ai_data_memory.project_files import ProjectFiles,MAX_BYTES
class ProjectFilesTests(unittest.TestCase):
 def setUp(self):
  folder=ROOT/'.build';folder.mkdir(exist_ok=True);self.temp=Path(tempfile.mkdtemp(prefix='project files-',dir=folder));self.documents=self.temp/'documents';self.documents.mkdir();self.store=ProjectFiles(self.temp/'store');self.fixture_links=[]
 def tearDown(self):
  # Never recurse over a fixture whose link removal or target check failed.
  for link,target,expected in reversed(self.fixture_links):self._remove_fixture_link(link,target,expected)
  shutil.rmtree(self.temp)

 def _link_fixture(self):
  outside=self.temp/'outside';outside.mkdir();expected=b'KVASIR boundary fixture: outside-only'
  (outside/'notes.md').write_bytes(expected)
  inside=self.documents/'inside-notes.md';inside.write_text('inside positive control',encoding='utf-8')
  self.store.connect('p',self.documents);link=self.documents/'linked'
  self.fixture_links.append((link,outside,expected))
  return link,outside,inside,expected

 def _remove_fixture_link(self,link,target,expected):
  fixture=Path(os.path.abspath(self.temp));lexical=Path(os.path.abspath(link))
  self.assertNotEqual(lexical,fixture);self.assertTrue(lexical.is_relative_to(fixture))
  self.assertTrue(lexical.parent.resolve().is_relative_to(fixture.resolve()))
  try:info=lexical.lstat()
  except FileNotFoundError:pass
  else:
   if lexical.is_symlink():lexical.unlink()
   else:
    self.assertTrue(getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024))
    self.assertEqual(getattr(info,'st_reparse_tag',None),getattr(stat,'IO_REPARSE_TAG_MOUNT_POINT',0xA0000003))
    os.rmdir(lexical)  # Nonrecursive: removes the junction entry only.
  self.assertFalse(os.path.lexists(lexical));self.assertTrue(target.is_dir())
  self.assertEqual((target/'notes.md').read_bytes(),expected)

 def _create_directory_symlink(self,link,target):
  try:link.symlink_to(target,target_is_directory=True)
  except OSError as exc:
   if os.name=='nt' and getattr(exc,'winerror',None)==1314:
    self.skipTest(f'Windows symlink privilege unavailable (winerror=1314): {exc!r}')
   raise

 def _assert_link_boundary(self,link,outside,inside):
  message=r'^Symbolic links and junctions are not allowed in project paths\.$'
  self.assertEqual(self.store.read('p',inside)['text'],'inside positive control')
  before=self.store.connections('p');original_open=Path.open
  blocked={Path(os.path.abspath(link/'notes.md')),outside/'notes.md'}
  def guarded_open(path,*args,**kwargs):
   if Path(os.path.abspath(path)) in blocked:raise AssertionError('Outside fixture file was opened before boundary rejection')
   return original_open(path,*args,**kwargs)
  with patch.object(Path,'open',guarded_open):
   with self.assertRaisesRegex(ValueError,message):self.store.read('p',link/'notes.md')
   with self.assertRaisesRegex(ValueError,message):self.store.connect('p',link)
   for query in ('','notes'):
    rows=self.store.find('p',query)
    self.assertEqual({Path(row['path']) for row in rows},{inside.resolve()})
    self.assertEqual({row['relative_path'] for row in rows},{'inside-notes.md'})
    for row in rows:self.assertEqual(self.store.read('p',row['path'])['text'],'inside positive control')
   self.assertEqual(self.store.find('p','linked'),[])
  self.assertEqual(self.store.connections('p'),before)
  self.assertEqual(self.store.read('p',inside)['text'],'inside positive control')
 def test_connection_requires_explicit_scope_and_survives_restart(self):
  self.assertEqual(self.store.connections('p'),[]);(self.documents/'notes.md').write_text('original note',encoding='utf-8')
  with self.assertRaises(ValueError):self.store.read('p',self.documents/'notes.md')
  first=self.store.connect('p',self.documents);self.assertEqual(self.store.connect('p',self.documents),first);self.assertEqual(ProjectFiles(self.temp/'store').connections('p'),[first]);self.assertEqual(self.store.connections('other'),[]);self.assertEqual(self.store.read('p',self.documents/'notes.md')['text'],'original note')
 def test_search_ignores_binary_sensitive_hidden_and_oversized(self):
  self.store.connect('p',self.documents)
  for name in ['notes.md','secret.json','.env','image.png','credentials.txt']:(self.documents/name).write_text('text',encoding='utf-8')
  hidden=self.documents/'.git';hidden.mkdir();(hidden/'notes.md').write_text('hidden');(self.documents/'huge.txt').write_bytes(b'x'*(MAX_BYTES+1));self.assertEqual([Path(x['path']).name for x in self.store.find('p','notes')],['notes.md']);self.assertEqual([Path(x['path']).name for x in self.store.find('p')],['notes.md'])
 def test_read_returns_immutable_hash_and_bound(self):
  self.store.connect('p',self.documents);p=self.documents/'notes.txt';p.write_text('abcdef',encoding='utf-8');a=self.store.read('p',p,max_chars=3);self.assertEqual(a['text'],'abc');self.assertTrue(a['truncated']);p.write_text('changed',encoding='utf-8');b=self.store.read('p',p);self.assertNotEqual(a['source_version_id'],b['source_version_id']);self.assertEqual(a['source_id'],b['source_id'])
 def test_read_rejects_escape_unsupported_binary_and_parent_traversal(self):
  self.store.connect('p',self.documents);p=self.documents/'bad.txt';p.write_bytes(b'abc\x00def')
  with self.assertRaises(ValueError):self.store.read('p',p)
  for p in [self.temp/'other.txt',self.documents/'x.pdf',self.documents/'..'/'other.txt']:
   with self.assertRaises(ValueError):self.store.read('p',p)
 def test_draft_is_verified_and_preserves_original(self):
  original=self.documents/'notes.md';original.write_text('original',encoding='utf-8');self.store.connect('p',self.documents);source=self.store.read('p',original);draft=self.store.save_draft('p','Project update','Draft content',sources=[source]);self.assertTrue(draft['verified']);self.assertIn('Draft content',Path(draft['path']).read_text(encoding='utf-8'));self.assertEqual(original.read_text(),'original');self.assertEqual(json.loads(Path(draft['path']).with_suffix('.json').read_text())['sources'][0]['source_version_id'],source['source_version_id'])
  with self.assertRaises(ValueError):self.store.save_draft('q','Wrong scope','content',sources=[source])
 def test_directory_symlink_cannot_escape(self):
  link,outside,inside,expected=self._link_fixture()
  try:
   self._create_directory_symlink(link,outside)
   self.assertTrue(link.is_symlink());self._assert_link_boundary(link,outside,inside)
  finally:self._remove_fixture_link(link,outside,expected)

 @unittest.skipUnless(os.name=='nt','Windows directory junction coverage')
 def test_windows_junction_cannot_escape(self):
  link,outside,inside,expected=self._link_fixture()
  try:
   for path in (link,outside):
    self.assertTrue(path.is_absolute());self.assertTrue(path.is_relative_to(self.temp))
    self.assertFalse(any(char in str(path) for char in ('"','\r','\n')))
   environment={**os.environ,'KVASIR_TEST_JUNCTION':str(link),'KVASIR_TEST_TARGET':str(outside)}
   command='cmd.exe /d /v:off /c mklink /J "%KVASIR_TEST_JUNCTION%" "%KVASIR_TEST_TARGET%"'
   result=subprocess.run(command,executable=str(Path(os.environ['SystemRoot'])/'System32/cmd.exe'),env=environment,shell=False,capture_output=True,text=True,timeout=10)
   self.assertEqual(result.returncode,0,f'Junction creation failed ({result.returncode}): stdout={result.stdout!r}; stderr={result.stderr!r}')
   info=link.lstat()
   self.assertTrue(info.st_file_attributes&stat.FILE_ATTRIBUTE_REPARSE_POINT)
   self.assertEqual(info.st_reparse_tag,getattr(stat,'IO_REPARSE_TAG_MOUNT_POINT',0xA0000003))
   self.assertEqual(link.resolve(strict=True),outside.resolve(strict=True))
   self._assert_link_boundary(link,outside,inside)
  finally:self._remove_fixture_link(link,outside,expected)

 def test_symlink_skip_only_for_windows_privilege_error(self):
  error=OSError('fixture privilege error');error.winerror=1314
  expected=unittest.SkipTest if os.name=='nt' else OSError
  with patch.object(Path,'symlink_to',side_effect=error) as create:
   with self.assertRaises(expected) as caught:self._create_directory_symlink(self.documents/'linked',self.temp/'outside')
  create.assert_called_once_with(self.temp/'outside',target_is_directory=True)
  if os.name=='nt':
   self.assertIn('1314',str(caught.exception));self.assertIn(repr(error),str(caught.exception))
  else:self.assertIs(caught.exception,error)

 def test_unexpected_symlink_creation_errors_are_not_skipped(self):
  for code in (5,183,None):
   error=OSError('fixture unexpected creation error')
   if code is not None:error.winerror=code
   with self.subTest(winerror=code),patch.object(Path,'symlink_to',side_effect=error):
    with self.assertRaises(OSError) as caught:self._create_directory_symlink(self.documents/'linked',self.temp/'outside')
    self.assertIs(caught.exception,error)
 def test_metadata_failure_does_not_leave_unreported_draft(self):
  with patch('ai_data_memory.project_files._atomic',side_effect=OSError('metadata failed')):
   with self.assertRaises(OSError):self.store.save_draft('p','Draft','content')
  self.assertFalse(list((self.store._folder('p')/'drafts').glob('*')))
