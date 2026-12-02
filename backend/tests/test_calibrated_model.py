import numpy as np
from app.services.calibrated_model_service import feature,samples,fit_evaluate,nonoverlap,calibrated
def test_causal_features_and_purged_windows():
    x=100+np.arange(1500)*.04+3*np.sin(np.arange(1500)/13)
    changed=x.copy();changed[600:]*=2
    assert np.array_equal(feature(x,599),feature(changed,599))
    rows=nonoverlap(samples(x))
    assert all(a[1]<=b[0] for a,b in zip(rows,rows[1:]))
def test_calibration_chronology_and_bounds():
    x=100+np.arange(1600)*.03+4*np.sin(np.arange(1600)/13)
    r=fit_evaluate(x)
    assert 0<=r["probability"]<=1
    assert r["metrics"]["test_samples"]>=25 and r["metrics"]["calibration_samples"]>=25
    assert r["parameters"]["training_cutoff_index"]<r["parameters"]["calibration_cutoff_index"]
    assert 0<=r["metrics"]["brier"]<=1
    if not r["metrics"]["calibration_eligible"]:assert r["forecast"]=="neutral"
def test_calibration_numerical_bounds():
    assert 0<calibrated(0,[0,1])<calibrated(1,[0,1])<1
