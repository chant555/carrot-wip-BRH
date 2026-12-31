from types import SimpleNamespace

import pytest

from openpilot.selfdrive.controls.lib.longitudinal_decel3 import LeadAnticipation, anticipated_tau, cost_factors, speed_weight


@pytest.mark.parametrize('kph, weight', [(0, 1.), (39, 1.), (40, 1.), (42.5, .84375), (45, .5), (47.5, .15625),
                                        (50, 0.), (51, 0.), (110, 0.), (float('nan'), 0.)])
def test_speed_weight(kph, weight):
  assert speed_weight(kph / 3.6) == pytest.approx(weight)


def lead(**kwargs):
  return SimpleNamespace(**(dict(status=True, radar=True, radarTrackId=1, vLead=9., aLeadK=-.4, vRel=-.5) | kwargs))


def test_reset_and_independent_tracks():
  state = LeadAnticipation()
  first = state.update(lead(), 0., 10., .05, 1.)
  assert 0. < first < 1.
  assert state.update(lead(), 0., 10., .05, 1.) > first
  assert state.update(lead(radarTrackId=2), 0., 10., .05, .5) == pytest.approx(first/2.)
  assert state.update(lead(), 0., 10., .05, 0.) == 0.
  assert state.track_id is None
  assert state.update(lead(), 5., 10., .05, 1.) == 0.
  assert state.update(lead(), 0., 2., .05, 1.) == 0.
  assert state.update(lead(), 0., 10., .3, 1.) == 0.


def test_prediction_and_cost_change_are_independent():
  assert anticipated_tau(1.5, .5) == pytest.approx(.775)
  assert anticipated_tau(0., 0.) == 0.
  gentle = cost_factors(lead(), .8, 1., 10., 0., 0., 0., 0.)
  assert gentle == pytest.approx((.24, .32))
  for h in (lead(vRel=-2.), lead(aLeadK=-1.5)):
    assert cost_factors(h, .8, 1., 10., 0., 0., 0., 0.) == (1., 1.)


def test_release_requires_easing_and_reserve():
  def costs(weight=1., future=-.5, measured=-1., spare=1.):
    return cost_factors(lead(aLeadK=0., vRel=.2), 0., weight, 10., -1., measured, future, spare)
  assert costs() == pytest.approx((1.-.95*.54, 1.-.85*.54))
  assert costs(weight=.5) == pytest.approx((1.-.95*.27, 1.-.85*.27))
  assert costs(weight=0.) == costs(future=-1.1) == costs(measured=0.) == costs(spare=-3.) == (1., 1.)
