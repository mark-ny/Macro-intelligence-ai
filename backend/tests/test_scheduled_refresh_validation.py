"""Exercise the exact validator shipped to GitHub Actions without network or secrets."""
import json
import os
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


@pytest.fixture
def validate(tmp_path):
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/scheduled-refresh.yml").read_text()
    block = workflow.split('python - "$1" <<\'PY\'\n', 1)[1].split("\n          PY\n", 1)[0]
    script = textwrap.dedent(block)
    summary = tmp_path / "summary"
    def run(data):
        (tmp_path / "response.json").write_text(json.dumps(data))
        result = subprocess.run([sys.executable, "-", "broker-data"], input=script,
                                env={**os.environ,"GITHUB_STEP_SUMMARY":str(summary)}, cwd=tmp_path,
                                capture_output=True, text=True)
        return result.returncode == 0
    return run


ERROR = "HistoryUnavailable503"


def degraded(age=20):
    return {"recovery":{"state":"connected", "history_last_error":ERROR},
            "asset_errors":{"tickerall":ERROR},
            "research_fallback":{"state":"degraded", "source":"sampled_bid", "history_issue":ERROR,
                                 "last_m15":(datetime.now(timezone.utc)-timedelta(minutes=age)).isoformat(),
                                 "real_orders":False, "automatic_promotion":False}}


def test_checked_backup_allows_only_matched_native_history_failure(validate, tmp_path):
    assert validate({"recovery":{"state":"connected"},"asset_errors":{}})
    assert validate(degraded())
    assert "degraded" in (tmp_path / "summary").read_text()
    pending = {**degraded(),"asset_errors":{"tickerall":"HistoryRetryPending"}}
    assert validate({**pending, "bootstrap":[{"asset_errors":pending["asset_errors"]}]})
    assert not validate({**pending, "recovery":{"state":"connected"}})
    assert not validate({**degraded(), "other":{"asset_errors":{"tickerall":ERROR}}})
    assert not validate({**degraded(), "maintenance":{"asset_errors":{"tickerall":"HTTPStatus401"}}})
    assert not validate({**degraded(), "health_history":"persistence_unavailable"})
    assert not validate({"recovery":{"state":"operator_action_required"}})


def test_unverified_backup_fails_closed(validate):
    for age in (-1, 10, 46):
        assert not validate(degraded(age))
    for override in ({"source":"broker"}, {"real_orders":True}, {"automatic_promotion":True},
                     {"history_issue":"HistoryBusy503"}):
        data = degraded()
        data["research_fallback"].update(override)
        assert not validate(data)
    assert not validate({**degraded(), "asset_errors":{"tickerall":"HTTPStatus429"}})
