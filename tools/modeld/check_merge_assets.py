"""Check the proposed Git tree, never smudged files or the currently booted model."""
import argparse
import ast
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DEFAULTS = {'carrot-wip-brh': 'cd210', 'carrot-wip-SCR': 'scarab', 'carrot-wip-CD21': 'cd210'}
NAMES = {'cd210': 'BRH', 'scarab': 'Scarab', 'k-model': 'K-model Nav'}
CD21_SHA256 = 'f73a9e535523d5e9acb9e642c64e33d631825dc8ba74123757d107cedd047bb5'


def names_for(branch):
  return {**NAMES, 'cd210': 'CD210'} if branch == 'carrot-wip-CD21' else NAMES


CATALOG = 'openpilot/common/big_model_catalog.py'
MODELS = {
  'driving_supercombo.onnx': '433f85f956837606ad1f1cbee4aa7e2158ad23c768dea914b20436c97232741b',
  'scarab.onnx': '586696c9557db8523c1bf47d21e6dcb6bfd7a6076eab39e550dbaa21cf80840c',
  'k-model.onnx': '12d1f814523f55349ea00e45485865c24096b4fc2398c0d088c89e6f06722423',
}
POINTERS = (b'version https://git-lfs.github.com/spec/v1', b'version https://hawser.github.com/spec/v1')


def git(*args, data=None, env=None):
  return subprocess.check_output(['git', *args], input=data, env=env)


def check_catalog(source, branch):
  # Do not import the candidate's Python code.
  try:
    values = {}
    for stmt in ast.parse(source).body:
      if isinstance(stmt, ast.Assign):
        for target in stmt.targets:
          if isinstance(target, ast.Name) and target.id in ('DEFAULT_INTERNAL', 'INTERNAL'):
            values[target.id] = ast.literal_eval(stmt.value)
    if values.get('DEFAULT_INTERNAL') != DEFAULTS[branch]:
      yield f'{CATALOG}: {branch} requires DEFAULT_INTERNAL={DEFAULTS[branch]!r}'
    names = names_for(branch)
    if any(values.get('INTERNAL', {}).get(key) != name for key, name in names.items()):
      yield f'{CATALOG}: expected internal model slots {names}'
  except (SyntaxError, ValueError, AttributeError, TypeError) as exc:
    yield f'{CATALOG}: cannot verify model selection ({exc})'


def check_tree(revision, branch):
  tree = git('rev-parse', '--verify', '--end-of-options', revision + '^{tree}').strip().decode()
  files = {}
  for record in git('ls-tree', '-rlz', tree).split(b'\0'):
    if record:
      meta, path = record.split(b'\t', 1)
      mode, kind, oid, size = meta.split()
      if kind == b'blob':
        files[os.fsdecode(path)] = (mode, oid, int(size))

  # Even LFS pointers without matching attributes must fail. Batch the small
  # blobs, including nested paths and extension pointers, in a single process.
  small = [(path, oid) for path, (_, oid, size) in files.items() if size <= 2048]
  errors = []
  payload = git('cat-file', '--batch', data=b''.join(oid + b'\n' for _, oid in small))
  offset = 0
  for path, oid in small:
    end = payload.index(b'\n', offset)
    actual, kind, size = payload[offset:end].split()
    if actual != oid or kind != b'blob':
      raise ValueError(f'cannot read {path!r}')
    offset = end + 1
    if payload.startswith(POINTERS, offset, offset + int(size)):
      errors.append(f'Git LFS pointer: {path!r}')
    offset += int(size) + 1

  # Evaluate nested attributes for this exact revision without touching the live index.
  with tempfile.TemporaryDirectory() as work:
    env = dict(os.environ, GIT_INDEX_FILE=os.path.join(work, 'index'))
    git('read-tree', tree, env=env)
    attrs = git('check-attr', '--cached', '-z', '--stdin', 'filter', env=env,
                data=b''.join(os.fsencode(path) + b'\0' for path in files)).split(b'\0')
    for path, value in zip(attrs[::3], attrs[2::3]):
      if value == b'lfs':
        errors.append(f'filter=lfs: {os.fsdecode(path)!r}')

  for name, digest in MODELS.items():
    if branch == 'carrot-wip-CD21' and name == 'driving_supercombo.onnx':
      digest = CD21_SHA256
    path = 'openpilot/selfdrive/modeld/models/' + name
    if path not in files or files[path][0] != b'100644':
      errors.append(f'{path}: missing or wrong file mode')
      continue
    with subprocess.Popen(['git', 'cat-file', 'blob', files[path][1]], stdout=subprocess.PIPE) as proc:
      checksum = hashlib.sha256()
      for chunk in iter(lambda: proc.stdout.read(1024 * 1024), b''):
        checksum.update(chunk)
      if proc.wait() or checksum.hexdigest() != digest:
        errors.append(f'{path}: SHA-256 {checksum.hexdigest()} expected {digest}')
  if CATALOG not in files or files[CATALOG][0] != b'100644':
    errors.append(f'{CATALOG}: missing or wrong file mode')
  else:
    errors.extend(check_catalog(git('cat-file', 'blob', files[CATALOG][1]), branch))
  if errors:
    print(f'FAIL {branch} {tree}: {len(errors)} issue(s)', file=sys.stderr)
    for error in errors[:30]:
      print(error, file=sys.stderr)
    return False
  print(f'PASS {branch} {tree}: {len(files)} files, no LFS, 3 pinned models, default {names_for(branch)[DEFAULTS[branch]]}')
  return True


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--branch', choices=DEFAULTS)
  parser.add_argument('--tree', default='HEAD')
  parser.add_argument('--hook', choices=('pre-merge-commit', 'pre-commit', 'pre-push'))
  args = parser.parse_args()
  if args.hook == 'pre-push':
    ok = True
    for line in sys.stdin:
      _, oid, ref, _ = line.split()
      branch = ref.removeprefix('refs/heads/')
      if ref.startswith('refs/heads/') and branch in DEFAULTS and oid.strip('0'):
        if not check_tree(oid, branch):
          ok = False
    return ok
  branch = args.branch or git('branch', '--show-current').decode().strip()
  if branch not in DEFAULTS:
    if args.hook:
      return True
    parser.error('specify the destination with --branch')
  revision = git('write-tree').decode().strip() if args.hook else args.tree
  return check_tree(revision, branch)


if __name__ == '__main__':
  sys.exit(0 if main() else 1)
