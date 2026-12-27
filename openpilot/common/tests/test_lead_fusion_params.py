from types import SimpleNamespace

import pytest

from openpilot.common.lead_fusion_params import migrate_lead_fusion


@pytest.mark.parametrize("previous, expected", [(None, None), (b"", None), (b"0", 0), (b"1", 1), (b"2", 2),
                                                (b"3", None), (b"bad", None), (b"-1", None)])
def test_first_boot(tmp_path, previous, expected):
  values = {}
  params = SimpleNamespace(get=values.get, get_param_path=lambda key: tmp_path / key, put_int=values.__setitem__)
  if previous is not None:
    (tmp_path / "ModelLeadFusionMode").write_bytes(previous)
  migrate_lead_fusion(params)
  assert values == ({} if expected is None else {"LeadNeuralPredictFusion": expected})


@pytest.mark.parametrize("choice", [0, 1, 2])
def test_existing_choice_wins(tmp_path, choice):
  values = {"LeadNeuralPredictFusion": choice}
  params = SimpleNamespace(get=values.get, get_param_path=lambda key: tmp_path / key, put_int=values.__setitem__)
  (tmp_path / "ModelLeadFusionMode").write_bytes(str((choice + 1) % 3).encode())
  migrate_lead_fusion(params)
  assert values == {"LeadNeuralPredictFusion": choice}
