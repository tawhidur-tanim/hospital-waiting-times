import pandas as pd
import pytest

from monthly_summary import (OVER_52, UNDER_18, build_document, chart_data, choose_specialties, compare,
                             count_change, forecast_text, jump_text, point_change, range_text,
                             summary_text, tidy_name, worse_text)

MONTH = 202609


def figure(month, code, waiting, within_18, over_52):
    return {
        "month_key": month,
        "month_end": pd.Timestamp(f"{month}01") + pd.offsets.MonthEnd(0),
        "provider_code": "T01",
        "provider_name": "ST MARY'S AND TEST NHS TRUST",
        "specialty_code": code,
        "specialty_name": f"Specialty {code}",
        "waiting": waiting,
        "within_18_weeks": within_18,
        "over_52_weeks": over_52,
    }


def make(specialties, results):
    # code: (this year, last year), each year is (waiting, within 18 weeks, over 52 weeks)
    figures = []
    for code, (this_year, last_year) in specialties.items():
        figures.append(figure(MONTH, code, *this_year))
        figures.append(figure(MONTH - 100, code, *last_year))

    ranges = []
    for code, found in results.items():
        for measure, result in found.items():
            ranges.append({"provider_code": "T01", "specialty_code": code,
                           "measure": measure, "result": result})
    return pd.DataFrame(figures), pd.DataFrame(ranges)


def whole_trust(figures, ranges):
    return compare(figures, ranges, MONTH).loc["C_999"]


TOTAL = {"C_999": ((10000, 6500, 100), (9000, 5400, 150))}
NORMAL = {"C_999": {"Waiting": "No clear change", UNDER_18: "No clear change", OVER_52: "No clear change"}}


def page_text(doc):
    lines = [paragraph.text for paragraph in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                lines.append(cell.text)
    return "\n".join(lines)


@pytest.mark.parametrize("now, before, text", [
    (1200, 100, "up 1,100"), (100, 1200, "down 1,100"), (100, 100, "no change")])
def test_count_change(now, before, text):
    assert count_change(now, before) == text


@pytest.mark.parametrize("now, before, text", [
    (64.0, 61.0, "up 3.0 points"), (61.0, 64.0, "down 3.0 points"), (61.02, 61.0, "no change")])
def test_point_change(now, before, text):
    assert point_change(now, before) == text


def test_summary_sentences():
    figures, ranges = make(TOTAL, NORMAL)
    row = whole_trust(figures, ranges)
    assert summary_text(row, MONTH) == [
        "The waiting list had 10,000 waits at the end of September 2026, up 1,000 (11.1%) on September 2025.",
        "Of these, 65.0% were under 18 weeks, up 5.0 percentage points on the year.",
        "The number at 52 weeks or more was 100, down 50 on the year.",
        "The waiting list, the share under 18 weeks and the share at 52 weeks or more are within the usual range."]


def test_no_change_on_last_year():
    same = {"C_999": ((9000, 5400, 150), (9000, 5400, 150))}
    figures, ranges = make(same, NORMAL)
    text = " ".join(summary_text(whole_trust(figures, ranges), MONTH))
    assert text.count("no change on") == 3
    assert "(0.0%)" not in text


def test_range_wording():
    row = {"Waiting": "Above usual range", UNDER_18: "Above usual range", OVER_52: "Above usual range"}
    assert range_text(row) == ("The waiting list is bigger than usual, the share under 18 weeks is better than usual, "
                               "and the share at 52 weeks or more is worse than usual.")
    assert "enough history" in range_text({"Waiting": None, UNDER_18: None, OVER_52: None})


def test_missing_last_year_is_not_zero():
    figures, ranges = make(TOTAL, NORMAL)
    figures = figures[figures["month_key"] == MONTH]
    text = " ".join(summary_text(whole_trust(figures, ranges), MONTH))
    assert "There are no figures for September 2025 to compare with." in text
    assert "nan" not in text
    assert " up " not in text


def test_missing_months_break_the_chart():
    ranges = make(TOTAL, NORMAL)[1]
    rows = []
    for month in pd.date_range("2024-10-01", "2026-09-01", freq="MS"):
        key = month.year * 100 + month.month
        if key not in (202606, 202607):
            rows.append(figure(key, "C_999", 9000, 5400, 150))
    figures = pd.DataFrame(rows)

    waiting = chart_data(figures, MONTH)
    missing = waiting.index[waiting.isna()]
    assert len(waiting) == 24
    assert list(missing.strftime("%Y-%m")) == ["2026-06", "2026-07"]
    text = page_text(build_document(figures, ranges, MONTH))
    assert "There are no figures for June 2026 and July 2026" in text


def test_choice_of_specialties():
    last_year = (1000, 600, 20)
    specialties = {
        "C_999": TOTAL["C_999"],
        "SMALL": ((499, 100, 300), last_year),
        "BOTH": ((1000, 700, 65), last_year),   # one share better, one worse
        "BEST": ((1000, 700, 1), last_year),
        "GOOD": ((1000, 700, 10), last_year),
        "DOWN": ((1000, 590, 5), last_year),    # better range result, but under 18 weeks fell
        "SAME": (last_year, last_year),
    }
    results = {
        "C_999": NORMAL["C_999"],
        "SMALL": {OVER_52: "Above usual range"},
        "BOTH": {UNDER_18: "Above usual range", OVER_52: "Above usual range"},
        "BEST": {UNDER_18: "Above usual range"},
        "GOOD": {OVER_52: "Below usual range"},
        "DOWN": {OVER_52: "Below usual range"},
        "SAME": {UNDER_18: "Lower for six months"},
    }
    for i in range(1, 7):
        specialties[f"W{i}"] = ((1000, 500, i * 10), last_year)
        results[f"W{i}"] = {UNDER_18: "Below usual range"}

    figures, ranges = make(specialties, results)
    worse, better = choose_specialties(compare(figures, ranges, MONTH))
    assert list(worse.index) == ["BOTH", "W6", "W5", "W4", "W3", "W2", "W1"]
    assert list(better.index) == ["BEST", "GOOD"]

    doc = build_document(figures, ranges, MONTH)
    worse_table, better_table = doc.tables
    assert len(worse_table.rows) == 1 + 5
    assert len(better_table.rows) == 1 + 2
    assert "7 specialties" in worse_text(7)
    assert "These 5" in worse_text(7)


def test_bigger_list_first_when_level():
    specialties = {"C_999": TOTAL["C_999"]}
    results = {"C_999": NORMAL["C_999"]}
    for size in (700, 900, 600, 800):
        specialties[f"S{size}"] = ((size, 500, 0), (size, 400, 0))
        results[f"S{size}"] = {UNDER_18: "Above usual range"}
    figures, ranges = make(specialties, results)
    better = choose_specialties(compare(figures, ranges, MONTH))[1]
    assert list(better.index) == ["S900", "S800", "S700"]


def test_trust_with_nothing_worse():
    specialties = {
        "C_999": TOTAL["C_999"],
        "A": ((1000, 600, 10), (1000, 590, 12)),
        "B": ((900, 500, 8), (950, 540, 8)),
    }
    figures, ranges = make(specialties, NORMAL)
    doc = build_document(figures, ranges, MONTH)
    text = page_text(doc)
    assert doc.tables == []
    assert "No specialty with 500 or more waits is worse than its usual range this month." in text
    assert "No specialty with 500 or more waits is clearly better this month." in text


def test_no_history_leaves_out_specialties():
    specialties = {"C_999": TOTAL["C_999"], "A": ((1000, 100, 300), (1000, 900, 0))}
    figures, ranges = make(specialties, NORMAL)
    text = page_text(build_document(figures, ranges.head(0), MONTH))
    assert "There isn't enough history yet" in text
    assert "No specialty" not in text


def test_title_note_and_author():
    figures, ranges = make(TOTAL, NORMAL)
    doc = build_document(figures, ranges, MONTH)
    text = page_text(doc)
    assert text.startswith("St Mary's and Test NHS Trust\nWaiting list summary, September 2026")
    assert "waits, not people" in text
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
    text = forecast_text(forecast, "T01", MONTH)
    assert "By November 2026" in text
    assert "between 9,000 and 10,200 waits" in text
    assert forecast_text(forecast, "T01", 202608) is None
    assert forecast_text(forecast, "T02", MONTH) is None
    assert forecast_text(None, "T01", MONTH) is None
