"""Use ego acceleration predictions only to ease positive cruise commands while following."""
from collections import deque
import math


def _unit(value: float) -> float:
  return max(0., min(1., value))


class EgoPredictionFusion:
  def __init__(self):
    self.time_ns = None
    self.track = None
    self.frame = None
    self.trim = 0.
    self.last_risk_ns = None
    self.turns = deque()
    self.gaps = deque()
    self.direction = 0
    self.last_direction_ns = None
    self.accel = self.duration = self.hold = 0.
    self.confidence = self.release = self.gap_release = 0.

  def _follow(self, now, dt, lead, prediction, frame, valid):
    if self.track != lead.radarTrackId or not lead.status or not 0 < dt <= .1:
      self.accel = self.duration = self.hold = 0.
    else:
      self.accel += dt / (.25 + dt) * (lead.aLeadK - self.accel)
      accelerating = self.accel >= .25 or (self.duration > 0 and self.accel > .1)
      self.duration = self.duration + dt if accelerating else 0.
      if self.duration >= 1.:
        self.hold = .8
      elif self.accel < -.15:
        self.hold = 0.
      else:
        self.hold = max(0., self.hold - dt)

    if not valid:
      self.turns.clear()
      self.direction = 0
      self.last_direction_ns = None
      self.confidence = self.release = 0.
      return

    # Count reversals across a dead band, ignoring near-zero acceleration noise.
    while self.turns and now - self.turns[0] > 8_000_000_000:
      self.turns.popleft()
    direction = 1 if self.accel >= .35 else -1 if self.accel <= -.35 else 0
    if direction:
      if self.direction and direction != self.direction and now - self.last_direction_ns <= 8_000_000_000:
        self.turns.append(now)
      self.direction = direction
      self.last_direction_ns = now
    repetition = _unit((len(self.turns) - 1) / 3)

    # The second prediction point is 2 s ahead. A fast radar tick may reuse a model frame.
    match = (prediction.prob >= .8 and abs(prediction.x[0] - 1.52 - lead.dRel) < max(4., .2 * lead.dRel)
             and abs(prediction.y[0]) < 2.)
    if not match or not self.duration:
      self.confidence = 0.
    elif frame != self.frame:
      dv = prediction.v[1] - prediction.v[0]
      score = _unit((prediction.prob - .8) / .2) * _unit(dv / .12) * _unit(prediction.a[1] / .05)
      self.confidence += min(1., dt / .20) * (score - self.confidence)

    if self.duration > 0:
      evidence = self.confidence * _unit((self.accel - .2) / .35) * _unit(lead.vRel / .35)
      early = _unit((self.duration - .30) / .45) * evidence * (1. - .65 * repetition)
      goal = max(early, _unit((self.duration - .78) / .52))
    else:
      goal = float(self.hold > 0)
    self.release = _unit(self.release + max(-dt * 3., min(dt * 2., goal - self.release)))

  def _gap(self, now, dt, lead, target, valid, eligible):
    spare = lead.dRel - target
    if not valid or target <= 0 or not math.isfinite(target):
      self.gaps.clear()
      self.gap_release = 0.
      return
    self.gaps.append((now, spare, lead.dRel))
    while now - self.gaps[0][0] > 600_000_000:
      self.gaps.popleft()
    if not eligible or spare <= 0 or lead.vRel <= 0 or self.accel <= .1:
      self.gap_release = 0.
      return

    goal = 0.
    first, old_spare, old_distance = self.gaps[0]
    if now - first >= 400_000_000:
      span = (now - first) * 1e-9
      rate = (spare - old_spare) / span
      # A shrinking distance target alone must not trigger acceleration recovery.
      opening = min(lead.vRel, (lead.dRel - old_distance) / span)
      clear = self.last_risk_ns is not None and 500_000_000 <= now - self.last_risk_ns <= 6_000_000_000
      relax = clear and spare >= 3. and rate >= 1. and opening >= 1. and self.duration > 0
      duration = self.duration + (.55 if relax else 0.)
      goal = _unit((spare - 1.5) / 4.) * _unit((rate - .2) / 3.) * _unit((opening - .15) / .55)
      goal *= _unit((duration - .2) / .35) * _unit((duration - .4) / .55) * _unit((self.accel - .1) / .4)
    self.gap_release = _unit(self.gap_release + max(-dt * 3., min(dt * 2.5, goal - self.gap_release)))

  def update(self, sm, carrot, planner, trigger):
    base = float(planner.output_a_target)
    now = sm.logMonoTime[trigger]
    dt = (now - self.time_ns) / 1e9 if self.time_ns is not None else 0.
    age = (now - sm.logMonoTime['modelV2']) / 1e9
    model, radar, car = sm['modelV2'], sm['radarState'], sm['carState']
    lead = radar.leadOne
    risk = radar.leadCutInRisk.status or len(radar.leadsCutIn) > 0
    override = not sm['carControl'].longActive or car.gasPressed or car.brakePressed or car.carrotCruise
    if risk:
      self.last_risk_ns = now
    if override or not 0 < dt <= .1:
      self.last_risk_ns = None

    predicted = float(model.action.desiredAcceleration)
    v = model.leadsV3[0] if len(model.leadsV3) else None
    if (v is None or not len(v.x) or not len(v.y) or len(v.a) < 2 or len(v.v) < 2 or
        not all(math.isfinite(x) for x in (predicted, v.prob, v.x[0], v.y[0], v.a[1], v.v[0], v.v[1],
                                           lead.dRel, lead.aLeadK, lead.vRel))):
      self.__init__()
      return base

    valid = (self.track == lead.radarTrackId and lead.status and lead.radar and 0 < dt <= .1 and 0 <= age <= .1)
    mpc = planner.mpc
    eligible = (valid and base > 0 and car.vEgo > 2 and not override and not risk and not planner.output_should_stop
                and not planner.fcw and not planner.coasting_target and not carrot.lane_change_active
                and not carrot.atc_active and not carrot.prepare_control_active and not sm['controlsState'].forceDecel
                and not mpc.failed and not mpc.solution_status and not planner.fusion_extra and not model.action.shouldStop
                and mpc.mode == 'acc' and mpc.source == 'cruise'
                and sm.all_checks(service_list=['carState', 'controlsState', 'selfdriveState', 'modelV2', 'radarState']))
    self._follow(now, dt, lead, v, model.frameId, valid)
    self._gap(now, dt, lead, float(mpc.desired_distance), valid, eligible)
    self.time_ns, self.track, self.frame = now, lead.radarTrackId, model.frameId
    if not eligible:
      self.trim = 0.
      return base

    # Bound both the reduction and its slew. Never carry a reduction into braking.
    weight = (.40 - .35 * self.release) * (1. - self.gap_release)
    request = weight * max(0., base - max(0., predicted))
    self.trim = min(.40 * base, max(0., self.trim + min(.40 * dt, max(-.40 * dt, request - self.trim))))
    return base - self.trim
