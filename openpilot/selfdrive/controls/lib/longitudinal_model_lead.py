"""Offline first-lead obstacle experiment. All input trajectories remain unchanged."""
import numpy as np
from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA
from openpilot.selfdrive.modeld.constants import ModelConstants


def gate(lead, m):
  if not lead.status or not lead.radar or lead.radarTrackId < 0:
    return 'track'
  if m is None or not len(m.x) or not len(m.v) or len(m.a) < 6:
    return 'missing'
  if not np.isfinite([lead.modelProb, m.prob, lead.dRel, lead.vLead, lead.aLeadK, lead.aLeadTau, m.x[0], m.v[0], *list(m.a)[:6]]).all():
    return 'invalid'
  if min(lead.modelProb, m.prob) <= .5:
    return 'prob'
  if abs(m.x[0] - RADAR_TO_CAMERA - lead.dRel) > 4.:
    return 'distance'
  if abs(m.v[0] - lead.vLead) > 3.:
    return 'speed'
  return 'ok'


def combine(mode, lead, m, radar, obs, v_ego, a0, tau, t, dt, brake, stop, amin):
  reason = gate(lead, m)
  if reason != 'ok' or mode not in (1, 2, 3, 4):
    return obs, {'reason': reason if mode else 'off'}
  model = np.interp(t, ModelConstants.LEAD_T_IDXS, np.clip(list(m.a)[:6], -10., 2.))
  ar = a0 * np.exp(-tau * t**2 / 2.)
  af = np.clip(model + (a0 - model[0]) * np.exp(-t / 2.), -10., np.maximum(ar, 2.))
  v = np.maximum(0., radar[0, 1] + np.cumsum(dt * af))
  x = radar[0, 0] + np.cumsum(dt * v)
  fused = x + v**2 / (2 * brake)
  w = 0.
  if mode in (1, 3):
    chosen = np.minimum(obs, fused)
  else:
    lo, hi = (1.5, 2.5) if mode == 2 else (2.5, 3.5)
    distance = radar[0, 0] + radar[0, 1]**2 / (2 * max(-amin, -a0))
    w = np.interp(distance, [stop + v_ego**2/(2*hi), stop + v_ego**2/(2*lo) + .5], [1., 0.])
    pair = np.column_stack((x, v))
    back = np.where((obs < fused)[:, None], radar, pair)
    mix = (1.-w)*pair + w*back
    chosen = mix[:, 0] + mix[:, 1]**2 / (2*brake)
  diff = fused - obs
  window = diff[(t>=1)&(t<=3)]
  info = dict(reason='ok', zero=diff[0], low=min(window), high=max(window), w=w,
              changed=int(np.count_nonzero(chosen != obs)), closer=int(np.sum(chosen < obs)), tau=tau)
  for i, h in enumerate((2,4),1):
    info['r'+str(h)] = np.interp(h,t,radar[:,1])-radar[0,1]
    info['f'+str(h)] = np.interp(h,t,v)-v[0]
    if len(m.v)>i:
      info['m'+str(h)] = m.v[i]-m.v[0]
  return chosen, info


class FixedFollow:
  def __init__(self, carrot, tf):
    self.carrot, self.tf = carrot, tf

  def __getattr__(self, key):
    return getattr(self.carrot, key)

  def get_T_FOLLOW(self, *args):
    return self.tf


def extra_decel(reference, proposed, last, eligible, dt):
  # Offline only. Do not reduce reference braking or carry another track's adjustment.
  if not eligible or not np.isfinite([reference, proposed, last, dt]).all() or dt <= 0:
    return 0.
  request = min(0.08, max(0., reference - proposed))
  return float(max(0., min(last + 0.4 * dt, max(last - 0.4 * dt, request), reference + 3.5)))
