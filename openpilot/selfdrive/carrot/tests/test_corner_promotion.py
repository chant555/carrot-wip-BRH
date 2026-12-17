from types import SimpleNamespace

import pytest

from openpilot.selfdrive.carrot.radar_motion.trajectory_cutin import (
  LONG_MOTION_WINDOW_S,
  PAIRED_CLOSE_BODY_HALF_WIDTH_M,
  PATH_OVERLAP_HALF_WIDTH_M,
  supports_corner_promotion,
  supports_corner_precaution,
)


def promote(estimate, speed=10., measured=True, track=10):
  front = SimpleNamespace(source="frontRadar", measured=measured, track_id=track, v_lead=speed)
  return supports_corner_promotion(estimate, [front])


@pytest.mark.parametrize("options", [dict(speed=.5), dict(speed=0.), dict(measured=False), dict(track=20)])
def test_unconfirmed_moving_pair(options):
  assert promote(candidate(), **options)


def candidate(*, source="corner235", y=3.6, **overrides):
  values = dict(point=SimpleNamespace(source=source, y_rel=y, v_lead=10., d_rel=15., v_rel=-1.),
                cross_sensor_track_id=10, d_path=3.6, vision_supported=False, history_s=1.,
                recent_direction_consistency=1., recent_inward_progress=.16,
                current_path=False, cross_sensor_supported=True, inward_rate=1., reported_inward_rate=.8)
  return SimpleNamespace(**(values | overrides))


@pytest.mark.parametrize("sign", [-1., 1.])
def test_paired_side_return(sign):
  edge = sign * PAIRED_CLOSE_BODY_HALF_WIDTH_M
  assert not promote(candidate(d_path=sign * 3.6, y=sign * 3.6))
  assert promote(candidate(d_path=edge))
  assert promote(candidate(y=edge))
  assert not promote(candidate(d_path=edge + sign * .001, reported_inward_rate=.1))


@pytest.mark.parametrize("overrides", [
  dict(source="frontRadar"), dict(vision_supported=True), dict(current_path=True),
])
def test_preserve_other_evidence(overrides):
  assert promote(candidate(**overrides))


@pytest.mark.parametrize("sign", [-1., 1.])
def test_approach(sign):
  rate = (3.6 - PATH_OVERLAP_HALF_WIDTH_M) / LONG_MOTION_WINDOW_S
  assert promote(candidate(d_path=sign * 3.6, inward_rate=rate+.01, reported_inward_rate=rate+.01))
  for weak in (-1., 0., rate-.01):
    assert not promote(candidate(inward_rate=weak, reported_inward_rate=rate+.01))
    assert not promote(candidate(reported_inward_rate=weak, inward_rate=rate+.01))


def test_unpaired_corner_needs_geometry_too():
  assert not supports_corner_promotion(candidate(cross_sensor_supported=False), [])
  assert supports_corner_promotion(candidate(cross_sensor_supported=False, d_path=2.), [])
  assert supports_corner_promotion(candidate(cross_sensor_supported=False, inward_rate=3., reported_inward_rate=3.), [])



@pytest.mark.parametrize("side", [-1., 1.])
def test_near_paired_entry_and_weak_motion(side):
  def near(**overrides):
    args = dict(d_path=side * 2.75, y=side * 2.74, inward_rate=.60, reported_inward_rate=.49)
    e = candidate(**(args | overrides))
    e.point.d_rel = 5.1
    return e

  assert promote(near())
  assert not promote(near(cross_sensor_supported=False))
  assert not promote(near(history_s=.2))
  assert not promote(near(recent_direction_consistency=.4))
  assert not promote(near(recent_inward_progress=.09))
  assert not promote(near(reported_inward_rate=.18))
  assert not promote(near(d_path=side * 2.90))
  assert supports_corner_precaution(near(cross_sensor_supported=False))


@pytest.mark.parametrize("side", [-1., 1.])
@pytest.mark.parametrize("paired", [True, False])
def test_outer_precaution_requires_agreement(side, paired):
  e = candidate(d_path=side * 3.6, y=side * 3.6, cross_sensor_supported=paired,
                inward_rate=1., reported_inward_rate=.45)
  assert not supports_corner_precaution(e)
  e.reported_inward_rate = 1.
  assert supports_corner_precaution(e)
  assert not promote(e)
  e.inward_rate = -.1
  assert not supports_corner_precaution(e)
  e.point.v_rel = -6.
  assert supports_corner_precaution(e)


@pytest.mark.parametrize("overrides", [
  dict(source="frontRadar"), dict(vision_supported=True), dict(current_path=True), dict(d_path=2.6),
])
def test_urgent_or_supported_precaution_survives(overrides):
  assert supports_corner_precaution(candidate(**overrides))



@pytest.mark.parametrize("side", [-1., 1.])
def test_preserve_precaution_when_entry_rate_dips(side):
  e = candidate(d_path=side * 2.73, y=side * 2.75, inward_rate=.417, reported_inward_rate=.414)
  assert not promote(e)
  assert supports_corner_precaution(e)
