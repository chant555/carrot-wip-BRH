"""decel-3: anticipate a braking radar lead and separate entry from release."""
import math

from openpilot.selfdrive.controls.radar_constants import LEAD_ACCEL_TAU


def _ramp(x):
  x = min(1., max(0., x))
  return x * x * (3. - 2. * x)


def speed_weight(v_ego):
  """Use measured speed in m/s. Apply this once, after filtering the lead."""
  if not math.isfinite(v_ego) or v_ego < 0.:
    return 0.
  return 1. - _ramp((v_ego * 3.6 - 40.) / 10.)


class LeadAnticipation:
  """One filter per radar track and per independent planner solution."""
  def __init__(self):
    self.reset()

  def reset(self):
    self.track_id = None
    self.need = 0.

  def update(self, lead, spare, v_ego, dt, weight):
    if (weight <= 0. or not lead.status or not lead.radar or lead.radarTrackId < 0 or not 0. < dt <= .2
        or not all(math.isfinite(x) for x in (spare, lead.vRel, lead.vLead, lead.aLeadK, v_ego))):
      self.reset()
      return 0.
    if lead.radarTrackId != self.track_id:
      self.track_id = lead.radarTrackId
      self.need = 0.

    # decel-2 prediction: allow three metres of spare gap after one second of closing.
    effective_spare = spare - max(0., -lead.vRel)
    braking = _ramp((-lead.aLeadK - .05) / .25)
    target = _ramp((3. - effective_spare) / 3.) * braking * _ramp((v_ego - 2.) / 3.)
    time_constant = .20 if target > self.need else .80
    self.need += (target - self.need) * (1. - math.exp(-dt / time_constant))
    return self.need * weight


def anticipated_tau(tau, need):
  if need <= 0.:
    return tau
  base = tau if math.isfinite(tau) and tau > 0. else LEAD_ACCEL_TAU
  return base + (min(base, .05) - base) * need


def cost_factors(lead, need, weight, v_ego, a_ego, measured_a, planned_a, spare):
  """Modify existing change and jerk costs only for the stable primary lead."""
  if not all(math.isfinite(x) for x in (lead.vRel, lead.aLeadK, lead.vLead, v_ego, a_ego, measured_a, planned_a, spare)):
    return 1., 1.

  # Keep early action on gentle approaches. Strong closing still uses the prediction.
  entry = need * _ramp((lead.aLeadK + 1.25) / .65) * _ramp((lead.vRel + 1.7) / .9)
  release = 0.
  if lead.vLead > 2. and measured_a < -.10 and a_ego < -.08 and planned_a > a_ego:
    relative_accel = min(2., lead.aLeadK - measured_a)
    easing = _ramp((relative_accel - .08) / .60) * _ramp((lead.aLeadK + .95) / .80)
    opening = _ramp(lead.vRel + .45 * relative_accel + 1.)
    reserve = _ramp((spare + 2.5) / 2.5)
    recovery = _ramp((planned_a - a_ego) / .14)
    base = _ramp((-a_ego - .10) / .65) * _ramp((v_ego - 2.) / 3.) * weight
    release = min(.91, .54 + .58 * need) * base * reserve * easing * recovery * opening

  strength = max(entry, release)
  return 1. - .95 * strength, 1. - .85 * strength
