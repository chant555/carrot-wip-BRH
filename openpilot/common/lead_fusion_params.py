from pathlib import Path


def migrate_lead_fusion(params):
  """Copy a valid legacy choice before manager startup removes the old key."""
  key = "LeadNeuralPredictFusion"
  if params.get(key) is not None:
    return
  try:
    previous = Path(params.get_param_path("ModelLeadFusionMode")).read_bytes().strip()
  except FileNotFoundError:
    return
  if previous in (b"0", b"1", b"2"):
    params.put_int(key, int(previous))
