from types import SimpleNamespace as NS
import numpy as np
import pytest
from openpilot.selfdrive.controls.lib.longitudinal_model_lead import combine, gate

def inputs():
  return NS(status=True, radar=True, radarTrackId=1, modelProb=.8,dRel=12.,vLead=10.,aLeadK=0.,aLeadTau=1.), NS(x=[13.52],v=[10.],prob=.9,a=[0.,-1.,-1.,-1.,-1.,-1.])

@pytest.mark.parametrize('key,value', [('modelProb',.5),('prob',.5),('x',[17.521]),('v',[13.01]),('a',[1]*5),('v',[]),('a',[np.nan]*6),('radar',False),('status',False),('radarTrackId',-1)])
def test_reject(key,value):
  l,m=inputs()
  setattr(l if hasattr(l,key) else m,key,value)
  assert gate(l,m)!='ok'

@pytest.mark.parametrize('mode',range(5))
@pytest.mark.parametrize('speed',[0.,11.,30.])
def test_modes(mode,speed):
  l,m=inputs()
  m.v=[13.]
  m.x=[17.52]
  assert gate(l,m)=='ok'
  t=np.arange(11.)
  radar=np.column_stack((12+10*t,np.full(11,10.)))
  obs=radar[:,0]+20.
  new,d=combine(mode,l,m,radar,obs,speed,0.,1.,t,np.diff(t,prepend=0.),2.5,6.,-3.5)
  assert np.array_equal(radar[:,0],12+10*t)
  if mode not in (1, 2):assert new is obs
  else:
    assert np.all(new<=obs) and new[0]==obs[0] and np.any(new<obs)
    if mode == 2:
      assert (d['w']==0 if speed==0 else d['w']==1 if speed==30 else 0<=d['w']<=1)
      m.a=[0.]+[2.]*5
      new,d=combine(mode,l,m,radar,obs,speed,0.,1.,t,np.diff(t,prepend=0.),2.5,6.,-3.5)
      if speed==30:assert np.array_equal(obs,new)
      if speed==0:assert new[-1]>obs[-1]

@pytest.mark.parametrize("base", [-3.6,-3.49,-0.29,0.,0.75])
def test_no_relaxation(base):
  from openpilot.selfdrive.controls.lib.longitudinal_model_lead import extra_decel
  assert extra_decel(base,base+.4,0.,True,.05)==0.
  assert extra_decel(base,base-.4,.05,False,.05)==0.
  assert extra_decel(base,np.nan,.05,True,.05)==0.
  for last in [0.,.02,.08]:
    delta=extra_decel(base,base-.5,last,True,.05)
    assert 0<=delta<=min(.08,last+.020001)
    assert min(base,-3.5)<=base-delta<=base


@pytest.mark.parametrize("choice,expected", [(0, 0), (1, 5), (2, 6), (-1, 0), (3, 0), (4, 0), (5, 0), (6, 0), (None, 0)])
def test_web_choices_only_allow_bounded_predictions(choice, expected):
  from openpilot.selfdrive.controls.lib.longitudinal_planner import read_lead_fusion_mode
  params = NS(get_int=lambda name: {"LeadNeuralPredictFusion": choice}[name])
  assert read_lead_fusion_mode(params) == expected


def test_malformed_fusion_setting_defaults_to_off():
  from openpilot.selfdrive.controls.lib.longitudinal_planner import read_lead_fusion_mode
  assert read_lead_fusion_mode(NS(get_int=lambda name: int("bad"))) == 0
