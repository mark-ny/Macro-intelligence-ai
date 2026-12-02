import pytest
from app.services.intermediate_service import normalize_cot_records


def report(code="20974+", day="2026-11-24", long="100"):
    return {
        "cftc_contract_market_code": code,
        "report_date_as_yyyy_mm_dd": day + "T00:00:00.000",
        "market_and_exchange_names": "NASDAQ-100 Consolidated",
        "noncomm_positions_long_all": long,
        "noncomm_positions_short_all": "50",
        "comm_positions_long_all": "60",
        "comm_positions_short_all": "80",
    }


def test_deduplicates_exact_contract_and_date():
    rows = normalize_cot_records("NQ", [report(), report(), report("209742"), report(day="2026-11-17")])
    assert len(rows) == 2
    assert [r["report_date"] for r in rows] == ["2026-11-24", "2026-11-17"]
    assert rows[0]["noncommercial_long"] == 100


def test_conflicting_reports_fail_without_guessing():
    with pytest.raises(ValueError, match="Conflicting"):
        normalize_cot_records("NQ", [report(), report(long="200")])


def test_gold_excludes_other_contracts():
    rows = normalize_cot_records("XAUUSD", [report("088691"), report("088LM1")])
    assert len(rows) == 1
    assert rows[0]["asset"] == "XAUUSD"


@pytest.mark.parametrize("value", ["NaN", "-1", "1.5", "Infinity"])
def test_invalid_positions(value):
    with pytest.raises(ValueError, match="Malformed"):
        normalize_cot_records("NQ", [report(long=value)])
