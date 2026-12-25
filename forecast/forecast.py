"""Forecast each trust's waiting list and % under 18 weeks, 1 to 6 months ahead.

Tries four methods on past months and uses the simplest one unless another was
clearly better. The method is picked on the earlier months (selection period), then
scored on the last 15 (test period).

    python forecast.py --csv trust_month.csv
    python forecast.py --server localhost --trust RHM
"""
import argparse
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from joblib import Parallel, delayed
from sklearn.ensemble import HistGradientBoostingRegressor
from statsmodels.tsa.holtwinters import ExponentialSmoothing

MEASURES = ["waiting", "within_18_pct"]
METHODS = ["no_change", "drift", "smoothing", "machine_learning"]  # simplest first
HORIZONS = range(1, 7)
MIN_WAITING = 5000    # smaller lists are left out
MIN_MONTHS = 24       # history needed before a trust is forecast
MAX_JUMP = 0.15       # a bigger change than this is probably a merger
TEST_MONTHS = 15
MIN_GAIN = 0.05       # how much better a more complex method has to be
WORKERS = 3           # months forecast at the same time
OUTPUT = Path(__file__).parent / "output"

QUERY = """
SELECT month_end, provider_code, specialty_code, waiting, within_18_weeks, new_pathways, treated
FROM report.trust_month
WHERE specialty_code = 'C_999'
"""


def load_history(args):
    if args.csv:
        df = pd.read_csv(args.csv)
        df = df[df["specialty_code"] == "C_999"]
    else:
        import pyodbc
        drivers = [d for d in pyodbc.drivers() if d.startswith("ODBC Driver")]
        if not drivers:
            raise SystemExit("Install the Microsoft ODBC Driver for SQL Server first.")
        connection = pyodbc.connect(
            f"DRIVER={{{drivers[-1]}}};SERVER={args.server};DATABASE={args.database};"
            "Trusted_Connection=yes;TrustServerCertificate=yes"
        )
        cursor = connection.execute(QUERY)
        columns = [c[0] for c in cursor.description]
        df = pd.DataFrame.from_records(cursor.fetchall(), columns=columns)
        connection.close()

    numbers = ["waiting", "within_18_weeks", "new_pathways", "treated"]
    df = df[["month_end", "provider_code"] + numbers].copy()
    df["month_end"] = pd.to_datetime(df["month_end"])
    df[numbers] = df[numbers].astype(float)
    return df[df["waiting"] > 0].reset_index(drop=True)


def split_series(history):
    """Give each unbroken run of months for a trust its own series name.

    A trust starts a new series when it misses a month that other trusts reported,
    or when its list jumps by more than MAX_JUMP.
    """
    df = history.sort_values(["provider_code", "month_end"]).copy()
    trust = df["provider_code"]

    # Number the published months 1, 2, 3... so a month nobody published isn't a gap.
    month_number = df["month_end"].rank(method="dense")
    months_since_last = month_number.groupby(trust).diff()
    change = df["waiting"].groupby(trust).pct_change()

    # The first row of each trust has no month before it, so it counts as missed too.
    missed = months_since_last != 1
    jumped = change.abs() > MAX_JUMP

    # Keep the date on the rows that start a series, then copy it down to the rows after.
    start = df["month_end"].where(missed | jumped)
    start = start.groupby(trust).ffill()
    df["series"] = trust + " " + start.dt.strftime("%Y-%m")
    df["within_18_pct"] = 100 * df["within_18_weeks"] / df["waiting"]
    return df


def to_wide(df, column, fill_gaps=True):
    """One row per calendar month, one column per series."""
    wide = df.pivot(index="month_end", columns="series", values=column)
    all_months = pd.date_range(wide.index.min(), wide.index.max(), freq="ME")
    wide = wide.reindex(all_months)
    if fill_gaps:
        wide = wide.interpolate(limit_area="inside")
    return wide


def smoothing_forecast(values):
    # A yearly pattern needs a few years of data to be worth fitting.
    if len(values) >= 36:
        seasonal, seasonal_periods = "add", 12
    else:
        seasonal, seasonal_periods = None, None

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = ExponentialSmoothing(
            values, trend="add", damped_trend=True, seasonal=seasonal,
            seasonal_periods=seasonal_periods, initialization_method="heuristic",
        )
        fitted = model.fit(use_brute=False)  # the brute force search is slow
        return fitted.forecast(max(HORIZONS))


def build_features(df, measure):
    """What the machine learning model sees for each month. Nothing here looks ahead."""
    y = to_wide(df, measure)
    waiting = to_wide(df, "waiting")
    joined = to_wide(df, "new_pathways").rolling(3).mean()
    treated = to_wide(df, "treated").rolling(3).mean()

    # Changes in the list are a share of its size, so big and small trusts can be compared.
    if measure == "waiting":
        scale = y
    else:
        scale = 1

    features = {
        "log_waiting": np.log(waiting),
        "within_18_pct": to_wide(df, "within_18_pct"),
        "joined": joined / waiting,
        "treated": treated / waiting,
    }
    for months in (1, 3, 6, 12):
        features[f"change_{months}"] = y.diff(months) / scale
    return y, scale, features


def machine_learning_forecast(df, measure, names):
    """One model for all trusts. It predicts the change from the latest month."""
    y, scale, features = build_features(df, measure)
    latest = y.index[-1]

    # Learn only from real published months, on lists big enough, with a year of history.
    published = to_wide(df, measure, fill_gaps=False).notna()
    big_enough = to_wide(df, "waiting") > MIN_WAITING
    has_last_year = y.shift(12).notna()
    usable = published & big_enough & has_last_year

    # stack() turns a month by series table into one long column.
    columns = {}
    for name, table in features.items():
        columns[name] = table.stack()
    stacked = pd.DataFrame(columns)
    month = stacked.index.get_level_values(0).month

    train_rows = []
    train_answers = []
    latest_rows = []
    for h in HORIZONS:
        x = stacked.copy()
        # How the same months went a year ago. h is never over 12, so that is already known.
        last_year = (y.shift(12 - h) - y.shift(12)) / scale
        x["last_year"] = last_year.stack()
        x["horizon"] = h
        x["target_month"] = (month + h - 1) % 12 + 1  # 1 to 12

        # The answer is the change h months later. It is empty near the end of the table,
        # where that month hasn't happened yet, and those rows are dropped.
        change = (y.shift(-h) - y) / scale
        answer_published = published.shift(-h, fill_value=False)
        answers = change.where(usable & answer_published).stack().dropna()

        train_rows.append(x.loc[answers.index])
        train_answers.append(answers)
        latest_rows.append(x.loc[latest].loc[names])

    model = HistGradientBoostingRegressor(
        loss="absolute_error", learning_rate=0.05, max_iter=200,
        max_leaf_nodes=15, min_samples_leaf=50, random_state=0,
    )
    model.fit(pd.concat(train_rows), pd.concat(train_answers))

    last = y.loc[latest, names].to_numpy()
    forecasts = []
    for x in latest_rows:
        change = model.predict(x)
        if measure == "waiting":
            change = change * last  # back from a share to a number of waits
        forecasts.append(last + change)
    return np.array(forecasts)


def forecast_measure(df, measure, names):
    """Each method gives a table with a row per month ahead and a column per series."""
    y = to_wide(df, measure)[names]
    last = y.iloc[-1].to_numpy()
    year_ago = y.iloc[-13].to_numpy()
    monthly_change = (last - year_ago) / 12

    no_change = []
    drift = []
    for h in HORIZONS:
        no_change.append(last)
        drift.append(last + h * monthly_change)

    smoothing = []
    for name in names:
        values = y[name].dropna().to_numpy()
        smoothing.append(smoothing_forecast(values))

    return {
        "no_change": np.array(no_change),
        "drift": np.array(drift),
        "smoothing": np.column_stack(smoothing),
        "machine_learning": machine_learning_forecast(df, measure, names),
    }


def forecast_from(history, origin):
    """Forecast with every method, using only the months up to origin."""
    origin = pd.Timestamp(origin)
    df = split_series(history[history["month_end"] <= origin])

    waiting = to_wide(df, "waiting")
    big_enough = waiting.loc[origin] > MIN_WAITING
    long_enough = waiting.notna().sum() >= MIN_MONTHS
    names = waiting.columns[big_enough & long_enough]

    results = []
    for measure in MEASURES:
        forecasts = forecast_measure(df, measure, names)
        for method, values in forecasts.items():
            if measure == "within_18_pct":
                values = np.clip(values, 0, 100)
            table = pd.DataFrame(values, index=HORIZONS, columns=names)
            table.index.name = "horizon"
            rows = table.melt(var_name="series", value_name="forecast", ignore_index=False)
            rows = rows.reset_index()
            rows["measure"] = measure
            rows["method"] = method
            results.append(rows)

    out = pd.concat(results, ignore_index=True)
    out["origin"] = origin
    out["month_end"] = out["horizon"].map(lambda h: origin + pd.offsets.MonthEnd(h))
    out["provider_code"] = out["series"].str.split().str[0]  # "RHM 2021-04" to "RHM"
    return out


def add_actuals(forecasts, history):
    """Put the published figure next to each forecast.

    A trust that merged after the forecast has a new series name by then, so those
    rows find no match and are left out.
    """
    actual = split_series(history).melt(
        id_vars=["series", "month_end"], value_vars=MEASURES,
        var_name="measure", value_name="actual")
    df = forecasts.merge(actual, on=["series", "month_end", "measure"])
    is_list = df["measure"] == "waiting"

    # miss is used for the ranges. For the list it is a share of the forecast.
    df["miss"] = df["actual"] - df["forecast"]
    df.loc[is_list, "miss"] /= df["forecast"]

    # error is what gets reported: % of the list, or percentage points for the share.
    df["error"] = (df["actual"] - df["forecast"]).abs()
    df.loc[is_list, "error"] *= 100 / df["actual"]
    return df


def choose_method(selection):
    error = selection.groupby("method")["error"].mean()
    chosen = METHODS[0]
    for method in METHODS[1:]:
        error_to_beat = error[chosen] * (1 - MIN_GAIN)
        if error[method] < error_to_beat:
            chosen = method
    return chosen


def interval_limits(selection, chosen):
    """The range that held the middle 80% of past misses, for each month ahead."""
    is_chosen = selection["method"] == selection["measure"].map(chosen)
    misses = selection[is_chosen].groupby(["measure", "horizon"])["miss"]
    limits = pd.DataFrame({
        "low_miss": misses.quantile(0.1),
        "high_miss": misses.quantile(0.9),
    })
    return limits.reset_index()


def add_interval(df, limits):
    df = df.merge(limits, on=["measure", "horizon"])
    # Misses for the list are a share of the forecast, so turn them back into waits.
    size = df["forecast"].where(df["measure"] == "waiting", 1)
    df["low"] = df["forecast"] + df["low_miss"] * size
    df["high"] = df["forecast"] + df["high_miss"] * size
    return df


def average_errors(scored):
    groups = scored.groupby(["measure", "method", "period", "horizon"])
    table = groups.agg(
        trusts=("provider_code", "nunique"),
        forecasts=("error", "size"),
        error=("error", "mean"),
        coverage=("inside", "mean"),
    )
    return table.reset_index()


def summarise(scored, chosen, trust):
    """Average errors for all trusts, then for the one trust."""
    all_trusts = average_errors(scored)
    all_trusts["scope"] = "all"
    one_trust = average_errors(scored[scored["provider_code"] == trust])
    one_trust["scope"] = trust
    out = pd.concat([all_trusts, one_trust], ignore_index=True)

    is_chosen = out["method"] == out["measure"].map(chosen)
    out["chosen"] = is_chosen.astype(int)
    # The ranges were built from the selection period, so coverage there means nothing.
    out["coverage"] = out["coverage"].where(is_chosen & (out["period"] == "test"))
    return out[["scope", "measure", "method", "period", "horizon", "trusts",
                "forecasts", "error", "coverage", "chosen"]]


def run(history, trust="RHM"):
    months = sorted(history["month_end"].unique())
    latest = pd.Timestamp(months[-1])
    first_origin = pd.Timestamp(months[0]) + pd.offsets.MonthEnd(MIN_MONTHS - 1)
    test_start = latest - pd.offsets.MonthEnd(TEST_MONTHS)

    # Go back to each past month and forecast from there, as if it were the latest one.
    jobs = []
    for month in months:
        if month >= first_origin:
            jobs.append(delayed(forecast_from)(history, month))
    results = Parallel(n_jobs=WORKERS)(jobs)
    everything = pd.concat(results, ignore_index=True)
    scored = add_actuals(everything, history)

    # Forecasts made before the test period for a month inside it are in neither period.
    in_test = scored["origin"] >= test_start
    in_selection = scored["month_end"] <= test_start
    scored["period"] = "neither"
    scored.loc[in_selection, "period"] = "selection"
    scored.loc[in_test, "period"] = "test"
    scored = scored[scored["period"] != "neither"]
    selection = scored[scored["period"] == "selection"]

    chosen = {}
    for measure in MEASURES:
        chosen[measure] = choose_method(selection[selection["measure"] == measure])

    limits = interval_limits(selection, chosen)
    scored = add_interval(scored, limits)
    scored["inside"] = scored["actual"].between(scored["low"], scored["high"])
    backtest = summarise(scored, chosen, trust)

    is_latest = everything["origin"] == latest
    is_chosen = everything["method"] == everything["measure"].map(chosen)
    future = add_interval(everything[is_latest & is_chosen], limits)
    future = future.sort_values(["provider_code", "measure", "month_end"])
    is_pct = future["measure"] == "within_18_pct"
    future.loc[is_pct, ["low", "high"]] = future.loc[is_pct, ["low", "high"]].clip(0, 100)
    future = future[["provider_code", "measure", "month_end", "forecast", "low", "high", "method"]]
    return future, backtest, scored


def print_summary(forecast, backtest, trust):
    print("Average error (waiting: % of the list, within_18_pct: percentage points)")
    some_months = backtest[backtest["horizon"].isin([1, 3, 6])]
    errors = some_months.pivot(
        index=["measure", "scope", "period", "method"], columns="horizon", values="error")
    print(errors.round(2).to_string())

    chosen = backtest[backtest["chosen"] == 1].groupby("measure")["method"].first()
    print("\nChosen:", chosen.to_dict())

    print("\nShare of test results inside the 80% interval")
    coverage = backtest.dropna(subset=["coverage"]).pivot(
        index=["measure", "scope"], columns="horizon", values="coverage")
    print(coverage.round(2).to_string())

    print(f"\nForecast for {trust}")
    rows = forecast[forecast["provider_code"] == trust]
    if len(rows) > 0:
        print(rows.round(1).to_string(index=False))
    else:
        print("Not enough unbroken history.")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--csv", help="CSV file to read instead of SQL Server")
    parser.add_argument("--server", default="localhost")
    parser.add_argument("--database", default="HospitalWaits")
    parser.add_argument("--trust", default="RHM", help="trust to print a summary for")
    args = parser.parse_args()

    forecast, backtest, _ = run(load_history(args), args.trust)
    OUTPUT.mkdir(exist_ok=True)
    forecast.round(2).to_csv(OUTPUT / "forecast.csv", index=False, lineterminator="\n")
    backtest.round(4).to_csv(OUTPUT / "backtest.csv", index=False, lineterminator="\n")
    print_summary(forecast, backtest, args.trust)


if __name__ == "__main__":
    main()
