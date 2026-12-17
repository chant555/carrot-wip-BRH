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
                current_path=False, cross_sensor_supported=True, inward_rate=1., reported_inward_rate=.8,
                slow_paired_entry=False, raw_cutin=True, control_eligible=True, entry_withdrawn=False, passing_before_overlap=False,
                curve_alias=False, jittering=False, recent_abs_yaw_max=.01, direction_consistency=1.,
                lateral_net_fraction=.94, time_to_overlap_s=None, horizon_s=2., predecel_risk=False)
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


def paired_entry(side, *, closing, **overrides):
  width = 4.5 if closing else 2.73
  options = dict(d_path=side * width, y=side * width, time_to_overlap_s=1.7 if closing else 1.,
                 inward_rate=1.55 if closing else .82, reported_inward_rate=1.1 if closing else .65,
                 recent_inward_progress=.32, predecel_risk=closing)
  e = candidate(**(options | overrides))
  e.point.d_rel = 12.
  e.point.v_rel = -3. if closing else .2
  return e


@pytest.mark.parametrize("side", [-1., 1.])
@pytest.mark.parametrize("closing", [True, False])
def test_corroborated_entry_only(side, closing):
  assert promote(paired_entry(side, closing=closing))
  for override in (dict(cross_sensor_supported=False), dict(history_s=.2), dict(raw_cutin=False),
                   dict(control_eligible=False), dict(entry_withdrawn=True), dict(passing_before_overlap=True),
                   dict(curve_alias=True), dict(jittering=True), dict(recent_abs_yaw_max=.05),
                   dict(direction_consistency=.7), dict(recent_direction_consistency=.7),
                   dict(lateral_net_fraction=.6), dict(recent_inward_progress=.15),
                   dict(reported_inward_rate=.17), dict(time_to_overlap_s=None), dict(y=-side * 3.),
                   dict(time_to_overlap_s=2.1)):
    assert not promote(paired_entry(side, closing=closing, **override)), override


def test_outer_closing_requires_a_live_risk_and_close_predicted_range():
  assert not promote(paired_entry(1., closing=True, predecel_risk=False))
  for speed in (-7., -1., .1):
    e = paired_entry(-1., closing=True)
    e.point.v_rel = speed
    assert not promote(e)
  assert not promote(paired_entry(1., closing=True, horizon_s=1.5))
  assert not promote(paired_entry(1., closing=False, y=3.))


@pytest.mark.parametrize("side", [-1., 1.])
@pytest.mark.parametrize("distance", [5., 8.])
def test_already_near_side_return_retains_precaution_without_promotion(side, distance):
  e = paired_entry(side, closing=True, d_path=side * 3.8, y=side * 3.8,
                   inward_rate=1.2, reported_inward_rate=.9, time_to_overlap_s=1.6)
  e.point.d_rel = distance
  e.point.v_rel = -1.5
  assert supports_corner_precaution(e)
  assert not promote(e)


@pytest.mark.parametrize("sign", [-1., 1.])
def test_slow_entry_needs_two_closing_sensors_and_long_coherent_motion(sign):
  def slow(front_rel=-1.5, rel=-1.3, **options):
    args = dict(y=sign * 2.74, d_path=sign * 2.74, slow_paired_entry=True,
                history_s=1.4, inward_rate=.21, reported_inward_rate=.11, inward_progress=.16,
                recent_inward_progress=.045, parallel_drift=False, rear_pass=False)
    e = candidate(**(args | options))
    e.point.measured = True
    e.point.d_rel, e.point.v_rel = 4.7, rel
    front = SimpleNamespace(source="frontRadar", measured=True, track_id=10,
                            v_lead=3., d_rel=6.4, v_rel=front_rel, y_rel=sign * 2.)
    return supports_corner_promotion(e, [front])

  assert slow()
  for override in (dict(slow_paired_entry=False), dict(history_s=.5), dict(inward_progress=.09),
                   dict(front_rel=0.), dict(rel=-.1), dict(rel=-6.), dict(front_rel=-9.),
                   dict(cross_sensor_supported=False), dict(recent_inward_progress=.01),
                   dict(reported_inward_rate=.03), dict(recent_abs_yaw_max=.025),
                   dict(parallel_drift=True), dict(rear_pass=True), dict(raw_cutin=False),
                   dict(recent_direction_consistency=.4), dict(y=-sign * 2.74)):
    assert not slow(**override), override
