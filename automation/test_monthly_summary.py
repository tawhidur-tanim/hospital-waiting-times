"""Run with: pytest test_monthly_summary.py"""
import pandas as pd
import pytest

from monthly_summary import (OVER_52, UNDER_18, build_document, chart_data, choose_specialties, compare,
                             count_change, forecast_text, jump_text, point_change, range_text,
                             summary_text, tidy_name, worse_text)

MONTH = 202609


def figure(month, code, waiting, within_18, over_52):
    return {"month_key": month, "month_end": pd.Timestamp(f"{month}01") + pd.offsets.MonthEnd(0),
            "provider_code": "T01", "provider_name": "ST MARY'S AND TEST NHS TRUST",
            "specialty_code": code, "specialty_name": f"Specialty {code}",
            "waiting": waiting, "within_18_weeks": within_18, "over_52_weeks": over_52}


def make(specialties, results):
    """Figures for this year and last year, given as code: (now, last year)."""
    figures = [figure(m, code, *numbers) for code, years in specialties.items()
               for m, numbers in zip((MONTH, MONTH - 100), years)]
    ranges = [{"provider_code": "T01", "specialty_code": code, "measure": measure, "result": result}
              for code, found in results.items() for measure, result in found.items()]
    return pd.DataFrame(figures), pd.DataFrame(ranges)


TOTAL = {"C_999": ((10000, 6500, 100), (9000, 5400, 150))}
NORMAL = {"C_999": {"Waiting": "No clear change", UNDER_18: "No clear change", OVER_52: "No clear change"}}


def page_text(doc):
    cells = [c.text for t in doc.tables for r in t.rows for c in r.cells]
    return "\n".join([p.text for p in doc.paragraphs] + cells)


@pytest.mark.parametrize("now, before, text", [
    (1200, 100, "up 1,100"), (100, 1200, "down 1,100"), (100, 100, "no change")])
def test_count_change(now, before, text):
    assert count_change(now, before) == text


@pytest.mark.parametrize("now, before, text", [
    (64.0, 61.0, "up 3.0 points"), (61.0, 64.0, "down 3.0 points"), (61.02, 61.0, "no change")])
def test_point_change(now, before, text):
    assert point_change(now, before) == text


def test_summary_sentences():
    row = compare(*make(TOTAL, NORMAL), MONTH).loc["C_999"]
    assert summary_text(row, MONTH) == [
        "The waiting list had 10,000 waits at the end of September 2026, up 1,000 (11.1%) on September 2025.",
        "Of these, 65.0% were under 18 weeks, up 5.0 percentage points on the year.",
        "The number at 52 weeks or more was 100, down 50 on the year.",
        "The waiting list, the share under 18 weeks and the share at 52 weeks or more are within the usual range."]


def test_no_change_on_last_year():
    same = {"C_999": ((9000, 5400, 150), (9000, 5400, 150))}
    text = " ".join(summary_text(compare(*make(same, NORMAL), MONTH).loc["C_999"], MONTH))
    assert text.count("no change on") == 3
    assert "(0.0%)" not in text


def test_range_says_which_way_is_better():
    row = {"Waiting": "Above usual range", UNDER_18: "Above usual range", OVER_52: "Above usual range"}
    assert range_text(row) == ("The waiting list is bigger than usual, the share under 18 weeks is better than usual, "
                               "and the share at 52 weeks or more is worse than usual.")
    assert "enough history" in range_text({"Waiting": None, UNDER_18: None, OVER_52: None})


def test_missing_last_year_is_not_zero():
    figures, ranges = make(TOTAL, NORMAL)
    figures = figures[figures["month_key"] == MONTH]
    text = " ".join(summary_text(compare(figures, ranges, MONTH).loc["C_999"], MONTH))
    assert "There are no figures for September 2025 to compare with." in text
    assert "nan" not in text and " up " not in text


def test_missing_months_break_the_chart():
    months = [k for k in [*range(202410, 202413), *range(202501, 202513), *range(202601, 202610)]
              if k not in (202606, 202607)]
    figures = pd.DataFrame([figure(m, "C_999", 9000, 5400, 150) for m in months])
    waiting = chart_data(figures, MONTH)
    assert len(waiting) == 24
    assert [f"{m:%Y-%m}" for m in waiting.index[waiting.isna()]] == ["2026-06", "2026-07"]
    text = page_text(build_document(figures, make(TOTAL, NORMAL)[1], MONTH))
    assert "There are no figures for June 2026 and July 2026" in text


def test_choice_of_specialties():
    last_year = (1000, 600, 20)
    specialties = TOTAL | {f"W{i}": ((1000, 500, i * 10), last_year) for i in range(1, 7)} | {
        "SMALL": ((499, 100, 300), last_year),
        "BOTH": ((1000, 700, 65), last_year),
        "BEST": ((1000, 700, 1), last_year),
        "GOOD": ((1000, 700, 10), last_year),
        "DOWN": ((1000, 590, 5), last_year),
        "SAME": (last_year, last_year)}
    results = NORMAL | {f"W{i}": {UNDER_18: "Below usual range"} for i in range(1, 7)} | {
        "SMALL": {OVER_52: "Above usual range"},
        "BOTH": {UNDER_18: "Above usual range", OVER_52: "Above usual range"},
        "BEST": {UNDER_18: "Above usual range"},
        "GOOD": {OVER_52: "Below usual range"},
        "DOWN": {OVER_52: "Below usual range"},
        "SAME": {UNDER_18: "Lower for six months"}}
    figures, ranges = make(specialties, results)
    worse, better = choose_specialties(compare(figures, ranges, MONTH))
    assert list(worse.index) == ["BOTH", "W6", "W5", "W4", "W3", "W2", "W1"]
    assert list(better.index) == ["BEST", "GOOD"]
    doc = build_document(figures, ranges, MONTH)
    assert [len(t.rows) - 1 for t in doc.tables] == [5, 2]
    assert "7 specialties" in worse_text(7) and "These 5" in worse_text(7)


def test_trust_with_nothing_worse():
    steady = {"A": ((1000, 600, 10), (1000, 590, 12)), "B": ((900, 500, 8), (950, 540, 8))}
    doc = build_document(*make(TOTAL | steady, NORMAL), MONTH)
    text = page_text(doc)
    assert doc.tables == []
    assert "No specialty with 500 or more waits is worse than its usual range this month." in text
    assert "No specialty with 500 or more waits is clearly better this month." in text


def test_wording_and_author():
    doc = build_document(*make(TOTAL, NORMAL), MONTH)
    text = page_text(doc)
    assert text.startswith("St Mary's and Test NHS Trust\nWaiting list summary, September 2026")
    assert text.count("people waiting") == 1
    assert "patients" not in text and "\u2014" not in text and "\u2013" not in text
    assert doc.core_properties.author == "Tawhidur Rahman Tanim"
    assert doc.core_properties.comments == ""


def test_tidy_name():
    assert tidy_name("GUY'S AND ST THOMAS' NHS TRUST") == "Guy's and St Thomas' NHS Trust"


def test_big_jump_gets_a_warning():
    total = pd.DataFrame({"month_key": [202509, 202603, 202604, 202609], "waiting": [100, 100, 150, 150]})
    assert jump_text(total, MONTH).startswith("The list went up by 50% between March 2026 and April 2026.")
    assert jump_text(total.assign(waiting=100), MONTH) is None


def test_forecast_must_start_from_the_same_month():
    forecast = pd.DataFrame({"provider_code": "T01", "measure": "waiting",
                             "month_end": ["2026-10-31", "2026-11-30"], "low": [9010, 8960], "high": [10100, 10240]})
    assert "By November 2026" in forecast_text(forecast, "T01", MONTH)
    assert "between 9,000 and 10,200 waits" in forecast_text(forecast, "T01", MONTH)
    assert forecast_text(forecast, "T01", 202608) is None
    assert forecast_text(forecast, "T02", MONTH) is None
    assert forecast_text(None, "T01", MONTH) is None
