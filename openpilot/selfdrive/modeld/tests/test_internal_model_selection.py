import hashlib
from pathlib import Path

import pytest

from openpilot.common import big_model_catalog as catalog
from openpilot.selfdrive.modeld import internal_model, cheddar_model, cheddar_runtime


def test_internal_default_is_k_model_with_brh_fallback(monkeypatch, tmp_path):
  # C4 local: this branch defaults to K-model Nav and keeps BRH in the 'cd210' fallback slot.
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'first')
  assert catalog.DEFAULT_INTERNAL == 'k-model'
  assert catalog.internal_id(pending=True) == 'k-model'
  # Without this boot's frozen record, the running boot keeps BRH.
  assert catalog.internal_id() == 'cd210'
  (tmp_path / 'boot-selection.json').write_text('{corrupt')
  assert catalog.internal_id() == 'cd210'
  (tmp_path / 'boot-selection.json').unlink()
  catalog.freeze_boot()
  assert catalog.internal_id() == 'k-model'
  catalog.internal_failed()
  assert catalog.internal_id() == 'cd210'
  assert catalog.internal_id(pending=True) == 'k-model'
  assert internal_model.INTERNAL_MODEL_NAME == catalog.INTERNAL['cd210'] == 'BRH'
  path = Path(__file__).parents[1] / 'models/driving_supercombo.onnx'
  with path.open('rb') as stream:
    assert hashlib.file_digest(stream, 'sha256').hexdigest() == '433f85f956837606ad1f1cbee4aa7e2158ad23c768dea914b20436c97232741b'


@pytest.mark.parametrize('saved,expected', [
  ('{"selected":"cd210"}', 'cd210'),
  ('{"selected":"scarab"}', 'scarab'),
  ('{"selected":"k-model"}', 'k-model'),
  ('{"selected":"unknown"}', 'k-model'),
  ('{corrupt', 'k-model'),
])
def test_kmod_first_boot_respects_valid_saved_selection(monkeypatch, tmp_path, saved, expected):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'first')
  selection = tmp_path / 'internal-selection.json'
  selection.write_text(saved)
  assert catalog.internal_id(pending=True) == expected
  catalog.freeze_boot()
  assert catalog.internal_id() == expected
  assert selection.read_text() == saved


def test_internal_selection_is_independent_and_frozen(monkeypatch, tmp_path):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'first')
  catalog.freeze_boot()
  catalog.select_internal('cd210')
  catalog.select('springbock')
  assert catalog.freeze_boot() == 'n16'
  assert catalog.internal_id() == 'k-model'
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'second')
  assert catalog.freeze_boot() == 'springbock'
  assert catalog.internal_id() == 'cd210'
  catalog.select('light-speed-2')
  assert catalog.internal_id(pending=True) == 'cd210'
  with pytest.raises(ValueError):
    catalog.select_internal('../model')
  catalog.select_internal('scarab')
  assert catalog.internal_id() == 'cd210'
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'third')
  assert catalog.freeze_boot() == 'light-speed-2'
  assert catalog.internal_id() == 'scarab'
  monkeypatch.setattr(cheddar_model, 'CheddarModelState', lambda w, h, path, *, model: (w, h, path, model))
  assert internal_model.load(1344, 760, None, enable_shadow=True) == (1344, 760, internal_model.artifact_for('scarab'), 'scarab')
  catalog.select_internal('cd210')
  assert catalog.internal_id() == 'scarab'
  assert catalog.preferences()['selected'] == 'light-speed-2'


@pytest.mark.parametrize('key', ['scarab', 'k-model'])
def test_bad_artifact_uses_cd210_for_rest_of_boot(monkeypatch, tmp_path, key):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  catalog.select('springbock')
  catalog.select_internal(key)
  catalog.freeze_boot()
  monkeypatch.setattr(internal_model, 'artifact_for', lambda model: tmp_path / f'{model}.pkl')
  stamp = internal_model.artifact_for(key).with_suffix('.stamp')
  stamp.touch()

  def broken(*args, **kwargs):
    raise ValueError('bad checkpoint')
  monkeypatch.setattr(cheddar_model, 'CheddarModelState', broken)
  assert internal_model.load(1928, 1208, lambda *args, **kw: (args, kw), enable_shadow=False) == (
    (1928, 1208, False), {'enable_shadow': False})
  assert catalog.freeze_boot() == 'springbock'
  assert not stamp.exists()
  assert catalog.internal_id() == 'cd210'
  assert catalog.internal_id(pending=True) == key


def test_k_model_internal_only(monkeypatch, tmp_path):
  from openpilot.selfdrive.modeld import model_library
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'first')
  catalog.select_internal('scarab')
  catalog.freeze_boot()
  catalog.select_internal('k-model')
  assert catalog.internal_id() == 'scarab'
  assert model_library.status()['internal_noo'] == ['k-model']
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'second')
  assert catalog.freeze_boot() == 'n16'
  monkeypatch.setattr(cheddar_model, 'CheddarModelState', lambda w, h, path, *, model: (path.name, model))
  assert internal_model.load(1928, 1208, None, enable_shadow=False) == ('k-model_tinygrad.pkl', 'k-model')
  assert 'k-model' not in catalog.available()
  with (internal_model.ROOT / 'models/k-model.onnx').open('rb') as stream:
    assert hashlib.file_digest(stream, 'sha256').hexdigest() == cheddar_runtime.K_SHA256


def test_prepare_caches_only_the_selected_artifact(tmp_path, monkeypatch):
  from openpilot.selfdrive.modeld import helpers
  builds = []
  monkeypatch.setattr(internal_model, 'artifact_for', lambda model: tmp_path / f'{model}.pkl')
  monkeypatch.setattr(helpers, 'get_tg_input_devices', lambda *args: {'WARP_DEV': 'QCOM'})
  monkeypatch.setattr(cheddar_runtime, 'ensure_runtime', lambda directory: None)

  def compile_model(args, **kwargs):
    key = args[args.index('--model') + 1]
    assert Path(args[args.index('--onnx') + 1]).name == f'{key}.onnx'
    assert kwargs['env']['DEV'] == 'QCOM'
    Path(args[args.index('--output') + 1]).write_bytes(key.encode())
    builds.append(key)

  monkeypatch.setattr(internal_model.subprocess, 'run', compile_model)
  for selected in ('cd210', 'k-model', 'k-model', 'scarab', 'k-model'):
    monkeypatch.setattr(catalog, 'internal_id', lambda key=selected: key)
    internal_model.prepare()
  assert builds == ['k-model', 'scarab']
  assert (tmp_path / 'k-model.pkl').read_bytes() == b'k-model'


def test_scarab_bytes_match_worker():
  with (internal_model.ROOT / 'models/scarab.onnx').open('rb') as stream:
    assert hashlib.file_digest(stream, 'sha256').hexdigest() == cheddar_runtime.MODEL_SHA256
