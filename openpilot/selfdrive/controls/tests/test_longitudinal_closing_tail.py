import pytest

from openpilot.selfdrive.controls.lib.longitudinal_planner import ClosingTail


def drive(tail, tick, relative=-.25, speed=18., reserve=1., target=.06, future=-.05, track=1):
  return tail.trim_for(track, tick * 50_000_000, relative, speed, reserve, target, future)


def armed():
  tail = ClosingTail()
  for i in range(1, 12):
    assert drive(tail, i, relative=.7, target=.4) == 0.
  drive(tail, 12, relative=.0)
  return tail


@pytest.mark.parametrize("overrides", [
  dict(track=2), dict(relative=.1), dict(relative=-.04), dict(speed=4.), dict(reserve=4.),
  dict(target=.4), dict(target=-.05), dict(future=.04), dict(relative=float("nan")),
])
def test_residual_only_after_opening(overrides):
  assert drive(armed(), 13, **overrides) == 0.


def test_stale_or_changed_target_clears_history():
  for tick in (0, 5, 20):
    tail = armed()
    assert drive(tail, tick) == 0.
    assert drive(tail, tick + 1) == 0.
  tail = armed()
  assert drive(tail, 13) > 0.
  assert drive(tail, 14, track=2) == 0.
  assert drive(tail, 15, track=1) == 0.


def test_monotone_ramp_and_brake_priority():
  tail = armed()
  assert drive(tail, 13) == pytest.approx(.0175)
  assert drive(tail, 13) == pytest.approx(.0175)
  for tick in range(14, 90):
    trim = drive(tail, tick)
    assert 0. <= trim <= .06
    if tick >= 16:
      assert trim == .06
  assert drive(tail, 90, target=-.001) == 0.
  assert drive(tail, 91) == 0.


def test_no_new_trim_after_expiry_or_short_opening():
  tail = armed()
  for tick in range(13, 80):
    assert drive(tail, tick, relative=.1) == 0.
  assert drive(tail, 80) == 0.
  tail.reset()
  for tick in range(81, 85):
    drive(tail, tick, relative=1., target=.4)
  assert drive(tail, 85) == 0.


def test_no_late_entry_on_already_closing_lead():
  tail = armed()
  assert drive(tail, 13, relative=-.5) == 0.
  assert drive(tail, 14) == 0.
  tail = armed()
  assert drive(tail, 13, target=.2) == 0.
  assert drive(tail, 14) == 0.
