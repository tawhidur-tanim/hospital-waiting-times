import numpy as np
import pandas as pd
import pytest

from forecast import add_actuals, forecast_from, split_series

ORIGIN = pd.Timestamp("2024-12-31")


@pytest.fixture
def history():
    """Made-up figures for 30 trusts, with two months nobody published."""
    rng = np.random.default_rng(1)
    months = pd.date_range("2021-04-30", periods=54, freq="ME")
    tables = []
    for i in range(30):
        monthly_growth = rng.normal(0.003, 0.015, len(months))
        waiting = 20000 * np.exp(np.cumsum(monthly_growth))
        tables.append(pd.DataFrame({
            "month_end": months,
            "provider_code": f"T{i:02d}",
            "waiting": waiting,
            "within_18_weeks": waiting * rng.uniform(0.55, 0.65, len(months)),
            "new_pathways": waiting * 0.25,
            "treated": waiting * 0.2,
        }))
    df = pd.concat(tables, ignore_index=True)
    not_published = pd.to_datetime(["2024-06-30", "2025-02-28"])
    return df[~df["month_end"].isin(not_published)]


def test_no_lookahead(history):
    later = history["month_end"] > ORIGIN
    numbers = ["waiting", "within_18_weeks", "new_pathways", "treated"]
    changed = history.copy()
    changed.loc[later, numbers] *= np.random.default_rng(2).uniform(0.2, 5, (later.sum(), 4))
    removed = history[~later]

    before = forecast_from(history, ORIGIN)
    pd.testing.assert_frame_equal(before, forecast_from(changed, ORIGIN))
    pd.testing.assert_frame_equal(before, forecast_from(removed, ORIGIN))


def test_latest_month_affects_every_method(history):
    changed = history.copy()
    changed.loc[changed["month_end"] == ORIGIN, "waiting"] *= 1.05
    before = forecast_from(history, ORIGIN)
    after = forecast_from(changed, ORIGIN)

    before["moved"] = before["forecast"] != after["forecast"]
    moved = before.groupby(["measure", "method"])["moved"].any()
    assert len(moved) == 8
    assert moved.all()


def test_unpublished_months_are_not_scored(history):
    scored = add_actuals(forecast_from(history, ORIGIN), history)
    assert pd.Timestamp("2025-02-28") not in set(scored["month_end"])
    assert pd.Timestamp("2025-03-31") in set(scored["month_end"])


def test_merger_starts_new_series(history):
    merged = history.copy()
    after = (merged["provider_code"] == "T00") & (merged["month_end"] >= "2025-04-30")
    merged.loc[after, ["waiting", "within_18_weeks"]] *= 1.5

    series = split_series(merged)
    assert series[series["provider_code"] == "T00"]["series"].nunique() == 2

    scored = add_actuals(forecast_from(merged, ORIGIN), merged)
    scored = scored[scored["provider_code"] == "T00"]
    assert scored["month_end"].max() == pd.Timestamp("2025-03-31")
