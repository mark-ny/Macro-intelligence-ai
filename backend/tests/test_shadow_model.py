from app.services.shadow_model_service import eligible
from app.services.intraday_learning_service import VERSION
def test_review_is_evidence_gated():
    row={"version":VERSION,"forward":None}
    assert not eligible(row)
    row["forward"]={"status":"review_required","steps":120,"valid_steps":120,"gap_exposure_steps":0,"exposed_steps":35,"candidate_mean_pct":.03,"baseline_mean_pct":.01,"candidate_drawdown_pct":2,"baseline_drawdown_pct":3}
    assert eligible(row)
    row["forward"]["candidate_mean_pct"]=-.01
    assert not eligible(row)
