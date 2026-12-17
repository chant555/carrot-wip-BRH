from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.carrot.radar_motion.trajectory_cutin import (
  _TrackState, _adjacent_arrival, supports_corner_precaution,
)


def observe(state, t, y, rate, reported, prob=.8, change="off", source="corner235"):
  point = NS(source=source, d_rel=7., y_rel=y, measured=True)
  model = NS(laneLines=[NS(x=[0., 20.], y=[pos, pos]) for pos in (-5., -1.7, 1.7, 5.)],
             laneLineProbs=[prob, .95, .95, prob], meta=NS(laneChangeState=change))
  return _adjacent_arrival(state, point, model, t, y, rate, reported, min(t, 1.5))


@pytest.mark.parametrize("side", [-1., 1.])
def test_outside_arrival_and_continued_crossing(side):
  state = _TrackState(1)
  assert not observe(state, 0., side*5.4, 0., .5)
  assert observe(state, .8, side*4.5, 1., .85)
  assert observe(state, 2., side*3.4, .52, .6)
  assert not observe(state, 2.2, side*3.2, 1.2, 1.1)
  assert not observe(state, 2.4, side*2.6, .4, .4)
  assert not observe(state, 2.6, side*3.1, .25, .25)


@pytest.mark.parametrize("args", [dict(prob=.1), dict(change="laneChangeStarting"), dict(source="frontRadar")])
def test_uncertain_origin_keeps_existing_response(args):
  state = _TrackState(1)
  observe(state, 0., -5.4, .8, .8, **args)
  assert not observe(state, 1., -3.7, .6, .6)


@pytest.mark.parametrize("reset", ["new", "side", "timeout", "change"])
def test_origin_expires(reset):
  state = _TrackState(1)
  observe(state, 0., -5.4, 1., 1.)
  if reset == "new":
    state.reset(2)
  assert not observe(state, 3.1 if reset == "timeout" else 1., 3.5 if reset == "side" else -3.5, .4, .4,
                     change="preLaneChange" if reset == "change" else "off")


def test_vision_or_confirmed_slow_pair_preserves_precaution():
  e = NS(point=NS(source="corner235", d_rel=6., v_lead=10.), adjacent_arrival=True,
         vision_supported=False, current_path=False, slow_paired_entry=False)
  assert not supports_corner_precaution(e)
  e.vision_supported = True
  assert supports_corner_precaution(e)
  e.vision_supported, e.slow_paired_entry = False, True
  assert supports_corner_precaution(e)


def test_slower_motion_at_same_offset_depends_on_earlier_peak():
  steady, slowing = _TrackState(1), _TrackState(2)
  observe(steady, 0., 5.4, .9, .9)
  observe(slowing, 0., 5.4, 1.4, 1.4)
  assert not observe(steady, 2., 3.4, .9, .9)
  assert observe(slowing, 2., 3.4, .9, .9)
  assert not observe(slowing, 2.1, 3.3, .9, 1.5)
