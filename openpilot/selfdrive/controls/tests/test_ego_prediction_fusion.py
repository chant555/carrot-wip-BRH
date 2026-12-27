from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.controls.lib.ego_prediction_fusion import EgoPredictionFusion


class Inputs(dict):
  def all_checks(self, service_list):
    return True


@pytest.fixture
def drive():
  lead = NS(radarTrackId=1, radar=True, status=True, dRel=24., vRel=0., aLeadK=0.)
  pred = NS(prob=.95, x=[25.52], y=[0.], v=[15., 15.], a=[0., 0.])
  sm = Inputs(radarState=NS(leadOne=lead, leadCutInRisk=NS(status=False), leadsCutIn=[]),
              modelV2=NS(action=NS(desiredAcceleration=-1., shouldStop=False), frameId=0, leadsV3=[pred]),
              carState=NS(vEgo=15., gasPressed=False, brakePressed=False, carrotCruise=False),
              carControl=NS(longActive=True), controlsState=NS(forceDecel=False))
  sm.logMonoTime = {'modelV2': 0, 'liveTracks': 0}
  carrot = NS(lane_change_active=False, atc_active=False, prepare_control_active=False)
  planner = NS(output_a_target=1., output_should_stop=False, fcw=False, coasting_target=False, fusion_extra=0.,
               mpc=NS(failed=False, solution_status=0, mode='acc', source='cruise', desired_distance=20.))
  fusion = EgoPredictionFusion()

  def tick(fresh=True):
    sm.logMonoTime['liveTracks'] += 50_000_000
    if fresh:
      sm.logMonoTime['modelV2'] = sm.logMonoTime['liveTracks']
      sm['modelV2'].frameId += 1
    return fusion.update(sm, carrot, planner, 'liveTracks')

  return sm, planner, carrot, tick


@pytest.mark.parametrize('condition', ['risk', 'candidate', 'gas', 'brake', 'carrot', 'track', 'stop', 'failed',
                                       'coast', 'lane_change', 'missing', 'nan', 'short', 'force', 'lead', 'inactive'])
def test_immediate_bypass(drive, condition):
  sm, planner, carrot, tick = drive
  assert tick() == 1.
  assert tick() < 1.
  radar, model = sm['radarState'], sm['modelV2']
  changes = {
    'risk': (radar.leadCutInRisk, 'status', True), 'candidate': (radar, 'leadsCutIn', [1]),
    'gas': (sm['carState'], 'gasPressed', True), 'brake': (sm['carState'], 'brakePressed', True),
    'carrot': (sm['carState'], 'carrotCruise', True), 'track': (radar.leadOne, 'radarTrackId', 2),
    'stop': (model.action, 'shouldStop', True), 'failed': (planner.mpc, 'failed', True),
    'coast': (planner, 'coasting_target', True), 'lane_change': (carrot, 'lane_change_active', True),
    'missing': (model, 'leadsV3', []), 'nan': (model.action, 'desiredAcceleration', float('nan')),
    'short': (model.leadsV3[0], 'v', []), 'force': (sm['controlsState'], 'forceDecel', True),
    'lead': (planner.mpc, 'source', 'lead0'), 'inactive': (sm['carControl'], 'longActive', False),
  }
  setattr(*changes[condition])
  assert tick() == 1.


def test_bounds_and_braking(drive):
  sm, planner, _, tick = drive
  assert min(tick() for _ in range(40)) == pytest.approx(.60)
  for a in (-3., -.1, 0.):
    planner.output_a_target = a
    assert tick() == a
  planner.output_a_target = 1.
  sm['modelV2'].action.desiredAcceleration = 2.
  assert tick() == 1.


def test_stale_model(drive):
  _, _, _, tick = drive
  tick()
  assert tick(False) < 1.
  assert tick(False) < 1.
  assert tick(False) == 1.


@pytest.mark.parametrize('opening,expected_release', [(False, False), (True, True)])
def test_post_cutin_requires_actual_opening(drive, opening, expected_release):
  sm, planner, _, tick = drive
  radar = sm['radarState']
  for _ in range(20):
    tick()
  radar.leadCutInRisk.status = True
  assert tick() == 1.
  radar.leadCutInRisk.status = False
  for i in range(15):
    if opening:
      radar.leadOne.dRel += .1
    else:
      planner.mpc.desired_distance -= .1
    radar.leadOne.vRel = 2.
    radar.leadOne.aLeadK = 1. if i >= 9 else 0.
    result = tick()
  assert (result > .73) == expected_release
  radar.leadCutInRisk.status = True
  assert tick() == 1.
