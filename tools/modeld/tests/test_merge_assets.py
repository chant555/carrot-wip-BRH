"""Run from the repository root. Mutate only an isolated index and local refs."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[3]
CHECK = ROOT / 'tools/modeld/check_merge_assets.py'
INSTALL = ROOT / 'tools/modeld/install_merge_checks.sh'
PREFIX = 'openpilot/selfdrive/modeld/models/'
CATALOG = 'openpilot/common/big_model_catalog.py'
POINTER = b'version https://git-lfs.github.com/spec/v1\noid sha256:' + b'a' * 64 + b'\nsize 9876543\n'


class MergeAssets(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    temp = tempfile.TemporaryDirectory()
    cls.addClassCleanup(temp.cleanup)
    cls.repo = Path(temp.name) / 'repo'
    cls.env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    cls.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_ALLOW_PROTOCOL='file')
    subprocess.run(['git', 'clone', '-q', '--shared', '--no-checkout', str(ROOT), str(cls.repo)],
                   env=cls.env, check=True)

  def git(self, *args, data=None):
    return subprocess.check_output(['git', *args], cwd=self.repo, input=data, env=self.env).decode().strip()

  def setUp(self):
    self.git('read-tree', 'HEAD')
    self.branch = os.environ.get('MERGE_CHECK_BRANCH') or self.git('branch', '--show-current')

  def stage(self, name, data, mode='100644'):
    oid = self.git('hash-object', '-w', '--stdin', data=data)
    self.git('update-index', '--add', '--cacheinfo', mode, oid, name)

  def verify(self, *messages):
    tree = self.git('write-tree')
    result = subprocess.run([sys.executable, '-I', str(CHECK), '--branch', self.branch, '--tree', tree],
                            cwd=self.repo, env=self.env, capture_output=True, text=True)
    self.assertEqual(result.returncode, int(bool(messages)), result.stderr)
    for message in messages:
      self.assertIn(message, result.stderr)

  def test_ordinary_small_file_and_pointer_mention(self):
    self.stage('notes', b'Example:\n' + POINTER)
    self.verify()

  def test_unfiltered_pointer_and_legacy_format(self):
    self.stage('nested/a b.bin', POINTER)
    self.stage('nested/second', POINTER.replace(b'git-lfs', b'hawser'))
    self.verify('Git LFS pointer', 'nested/a b.bin', 'nested/second')

  def test_nested_filter_on_real_content(self):
    self.stage('nested/.gitattributes', b'*.dat filter=lfs\n')
    self.stage('nested/x.dat', b'ordinary')
    self.verify('filter=lfs', 'nested/x.dat')

  def test_model_changes_even_when_not_the_default(self):
    for name in ('driving_supercombo.onnx', 'scarab.onnx', 'k-model.onnx'):
      self.stage(PREFIX + name, b'replacement')
    self.verify('driving_supercombo.onnx: SHA-256', 'scarab.onnx: SHA-256', 'k-model.onnx: SHA-256')

  def test_removed_and_symlinked_models(self):
    self.git('update-index', '--force-remove', PREFIX + 'scarab.onnx')
    self.stage(PREFIX + 'k-model.onnx', b'scarab.onnx', '120000')
    self.verify('scarab.onnx: missing', 'k-model.onnx: missing')

  def test_wrong_default_and_slot(self):
    self.stage(CATALOG, b"DEFAULT_INTERNAL = 'unknown'\nINTERNAL = {'cd210': 'CD210'}\n")
    self.verify('DEFAULT_INTERNAL', 'internal model slots')

  def test_installer_preserves_custom_hook(self):
    hook = self.repo / '.git/hooks/pre-push'
    hook.write_text('# custom')
    result = subprocess.run(['bash', str(INSTALL)], cwd=self.repo, env=self.env, capture_output=True)
    self.assertNotEqual(result.returncode, 0)
    self.assertEqual(hook.read_text(), '# custom')
    self.assertFalse((hook.parent / 'pre-commit').exists())


if __name__ == '__main__':
  unittest.main(verbosity=2)
