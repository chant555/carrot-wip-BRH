import hashlib
from pathlib import Path

import pytest

from openpilot.common import big_model_catalog as catalog
from openpilot.selfdrive.modeld import internal_model, cheddar_model, cheddar_runtime


def test_internal_default_is_scarab_with_brh_fallback(monkeypatch, tmp_path):
  # C4 local: this branch defaults to Scarab and keeps BRH in the 'cd210' fallback slot.
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'first')
  assert catalog.DEFAULT_INTERNAL == 'scarab'
  assert catalog.internal_id(pending=True) == 'scarab'
  # Without this boot's frozen record, the running boot keeps BRH.
  assert catalog.internal_id() == 'cd210'
  (tmp_path / 'boot-selection.json').write_text('{corrupt')
  assert catalog.internal_id() == 'cd210'
  (tmp_path / 'boot-selection.json').unlink()
  catalog.freeze_boot()
  assert catalog.internal_id() == 'scarab'
  catalog.internal_failed()
  assert catalog.internal_id() == 'cd210'
  assert catalog.internal_id(pending=True) == 'scarab'
  assert internal_model.INTERNAL_MODEL_NAME == catalog.INTERNAL['cd210'] == 'BRH'
  path = Path(__file__).parents[1] / 'models/driving_supercombo.onnx'
  with path.open('rb') as stream:
    assert hashlib.file_digest(stream, 'sha256').hexdigest() == '433f85f956837606ad1f1cbee4aa7e2158ad23c768dea914b20436c97232741b'


def test_internal_selection_is_independent_and_frozen(monkeypatch, tmp_path):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'first')
  catalog.freeze_boot()
  catalog.select_internal('cd210')
  catalog.select('springbock')
  assert catalog.freeze_boot() == 'n16'
  assert catalog.internal_id() == 'scarab'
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
  monkeypatch.setattr(cheddar_model, 'CheddarModelState', lambda w, h, path: (w, h, path))
  assert internal_model.load(1344, 760, None, enable_shadow=True) == (1344, 760, internal_model.ARTIFACT)
  assert catalog.preferences()['selected'] == 'light-speed-2'


def test_bad_scarab_artifact_uses_cd210_for_rest_of_boot(monkeypatch, tmp_path):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  catalog.select('springbock')
  catalog.select_internal('scarab')
  catalog.freeze_boot()
  monkeypatch.setattr(internal_model, 'ARTIFACT', tmp_path / 'model.pkl')
  stamp = internal_model.ARTIFACT.with_suffix('.stamp')
  stamp.touch()

  def broken(*args):
    raise ValueError('bad checkpoint')
  monkeypatch.setattr(cheddar_model, 'CheddarModelState', broken)
  assert internal_model.load(1928, 1208, lambda *args, **kw: (args, kw), enable_shadow=False) == (
    (1928, 1208, False), {'enable_shadow': False})
  assert catalog.freeze_boot() == 'springbock'
  assert not stamp.exists()
  assert catalog.internal_id() == 'cd210'
  assert catalog.internal_id(pending=True) == 'scarab'


def test_scarab_bytes_match_worker():
  with (internal_model.ROOT / 'models/scarab.onnx').open('rb') as stream:
    assert hashlib.file_digest(stream, 'sha256').hexdigest() == cheddar_runtime.MODEL_SHA256
