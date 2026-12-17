from types import SimpleNamespace

import pytest

from openpilot.selfdrive.carrot.radar_motion.trajectory_cutin import (
  LONG_MOTION_WINDOW_S,
  PAIRED_CLOSE_BODY_HALF_WIDTH_M,
  PATH_OVERLAP_HALF_WIDTH_M,
  supports_corner_promotion,
)


def promote(estimate, speed=10., measured=True, track=10):
  front = SimpleNamespace(source="frontRadar", measured=measured, track_id=track, v_lead=speed)
  return supports_corner_promotion(estimate, [front])


@pytest.mark.parametrize("options", [dict(speed=.5), dict(speed=0.), dict(measured=False), dict(track=20)])
def test_unconfirmed_moving_pair(options):
  assert promote(candidate(), **options)


def candidate(*, source="corner235", y=3.6, **overrides):
  values = dict(point=SimpleNamespace(source=source, y_rel=y, v_lead=10.), cross_sensor_track_id=10, d_path=3.6, vision_supported=False,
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
