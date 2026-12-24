"""Forecast each trust's waiting list and % under 18 weeks, 1 to 6 months ahead.

Four methods are compared on past data. A more complex method is only used if it
was clearly more accurate than the simpler ones in an earlier selection period.
The scores that count are from a later test period, which played no part in the choice.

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
MAX_JUMP = 0.15       # a bigger change between published months is treated as a merger
TEST_MONTHS = 15      # forecast dates in the final test period
MIN_GAIN = 0.05       # a more complex method must cut the error by at least 5%
WORKERS = 3
OUTPUT = Path(__file__).parent / "output"

QUERY = """
SELECT month_end, provider_code, specialty_code, waiting, within_18_weeks, new_pathways, treated
FROM report.trust_month
WHERE specialty_code = 'C_999'
"""


def load_history(args):
    """All-specialty rows, one per trust and month, from a CSV file or SQL Server."""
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

    A new run starts when a trust misses a month that other trusts reported, or when
    its list changes by more than MAX_JUMP. This only looks backwards.
    """
    df = history.sort_values(["provider_code", "month_end"]).copy()
    month_number = df["month_end"].rank(method="dense")  # counts published months only
    trust = df["provider_code"]
    missed = month_number.groupby(trust).diff() != 1
    jumped = df["waiting"].groupby(trust).pct_change().abs() > MAX_JUMP
    start = df["month_end"].where(missed | jumped).groupby(trust).ffill()
    df["series"] = trust + " " + start.dt.strftime("%Y-%m")
    df["within_18_pct"] = 100 * df["within_18_weeks"] / df["waiting"]
    return df


def to_wide(df, column, fill_gaps=True):
    """One row per calendar month, one column per series."""
    wide = df.pivot(index="month_end", columns="series", values=column)
    wide = wide.reindex(pd.date_range(wide.index.min(), wide.index.max(), freq="ME"))
    return wide.interpolate(limit_area="inside") if fill_gaps else wide


def smoothing_forecast(values):
    """Damped trend, with a yearly pattern once there are three years of data."""
    seasonal = "add" if len(values) >= 36 else None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = ExponentialSmoothing(
            values, trend="add", damped_trend=True, seasonal=seasonal,
            seasonal_periods=12 if seasonal else None, initialization_method="heuristic",
        )
        return model.fit(use_brute=False).forecast(max(HORIZONS))  # skips a slow grid search


def build_features(df, measure):
    """Features for every series and month, each using that month or earlier."""
    y = to_wide(df, measure)
    waiting = to_wide(df, "waiting")
    scale = y if measure == "waiting" else 1  # list changes are a share of the list
    features = {
        "log_waiting": np.log(waiting),
        "within_18_pct": to_wide(df, "within_18_pct"),
        "joined": to_wide(df, "new_pathways").rolling(3).mean() / waiting,
        "treated": to_wide(df, "treated").rolling(3).mean() / waiting,
    }
    for months in (1, 3, 6, 12):
        features[f"change_{months}"] = y.diff(months) / scale
    return y, scale, features


def machine_learning_forecast(df, measure, names):
    """One model for all trusts, predicting the change from the latest value."""
    y, scale, features = build_features(df, measure)
    published = to_wide(df, measure, fill_gaps=False).notna()
    usable = published & (to_wide(df, "waiting") > MIN_WAITING) & y.shift(12).notna()
    stacked = pd.DataFrame({k: v.stack() for k, v in features.items()})
    latest = y.index[-1]

    train, answers, ask = [], [], []
    for h in HORIZONS:
        # Same months a year ago: for h <= 12 this has already happened.
        last_year = (y.shift(12 - h) - y.shift(12)) / scale
        x = stacked.assign(last_year=last_year.stack(), horizon=h)
        x["target_month"] = (x.index.get_level_values(0).month + h - 1) % 12 + 1
        change = (y.shift(-h) - y) / scale
        # shift(-h) runs off the end of the table, so only known outcomes are learnt from.
        known = change.where(usable & published.shift(-h, fill_value=False)).stack().dropna()
        train.append(x.loc[known.index])
        answers.append(known)
        ask.append(x.loc[latest].loc[names])

    model = HistGradientBoostingRegressor(
        loss="absolute_error", learning_rate=0.05, max_iter=200,
        max_leaf_nodes=15, min_samples_leaf=50, random_state=0,
    )
    model.fit(pd.concat(train), pd.concat(answers))
    change = np.array([model.predict(x) for x in ask])
    last = y.loc[latest, names].to_numpy()
    return last + change * (last if measure == "waiting" else 1)


def forecast_from(history, origin):
    """Forecasts by every method, using only months up to the origin."""
    origin = pd.Timestamp(origin)
    df = split_series(history[history["month_end"] <= origin])
    waiting = to_wide(df, "waiting")
    months = waiting.notna().sum()
    now = waiting.loc[origin]
    names = waiting.columns[(now > MIN_WAITING) & (months >= MIN_MONTHS)]

    results = []
    for measure in MEASURES:
        y = to_wide(df, measure)[names]
        last = y.iloc[-1].to_numpy()
        monthly = (last - y.iloc[-13].to_numpy()) / 12
        h = np.array(HORIZONS).reshape(-1, 1)
        forecasts = {
            "no_change": np.repeat([last], len(h), axis=0),
            "drift": last + h * monthly,
            "smoothing": np.column_stack(
                [smoothing_forecast(y[n].dropna().to_numpy()) for n in names]),
            "machine_learning": machine_learning_forecast(df, measure, names),
        }
        for method, values in forecasts.items():
            if measure == "within_18_pct":
                values = np.clip(values, 0, 100)
            table = pd.DataFrame(values, index=pd.Index(HORIZONS, name="horizon"), columns=names)
            long = table.melt(var_name="series", value_name="forecast", ignore_index=False)
            results.append(long.reset_index().assign(measure=measure, method=method))

    out = pd.concat(results, ignore_index=True)
    out["origin"] = origin
    out["month_end"] = out["horizon"].map(lambda h: origin + pd.offsets.MonthEnd(h))
    out["provider_code"] = out["series"].str.split().str[0]
    return out


def add_actuals(forecasts, history):
    """Match forecasts to published figures. A list that later merged has no match."""
    actual = split_series(history).melt(
        id_vars=["series", "month_end"], value_vars=MEASURES,
        var_name="measure", value_name="actual")
    df = forecasts.merge(actual, on=["series", "month_end", "measure"])
    df["miss"] = df["actual"] - df["forecast"]
    is_list = df["measure"] == "waiting"
    df.loc[is_list, "miss"] /= df["forecast"]                   # used for the intervals
    df["error"] = (df["actual"] - df["forecast"]).abs()         # percentage points
    df.loc[is_list, "error"] *= 100 / df["actual"]              # % of the actual list
    return df


def choose_method(selection):
    """Start with the simplest and move up only for a clear gain (MIN_GAIN)."""
    error = selection.groupby("method")["error"].mean()
    chosen = METHODS[0]
    for method in METHODS[1:]:
        if error[method] < error[chosen] * (1 - MIN_GAIN):
            chosen = method
    return chosen


def interval_limits(scored, chosen):
    """10th and 90th percentile of past misses, by measure and horizon."""
    rows = scored[scored["method"] == scored["measure"].map(chosen)]
    limits = rows.groupby(["measure", "horizon"])["miss"].quantile([0.1, 0.9]).unstack()
    return limits.set_axis(["low_miss", "high_miss"], axis=1).reset_index()


def add_interval(df, limits):
    df = df.merge(limits, on=["measure", "horizon"])
    size = df["forecast"].where(df["measure"] == "waiting", 1)
    df["low"] = df["forecast"] + df["low_miss"] * size
    df["high"] = df["forecast"] + df["high_miss"] * size
    return df


def summarise(scored, chosen, trust):
    """Average error by method, period and horizon, for all trusts and for one."""
    parts = []
    for scope, rows in [("all", scored), (trust, scored[scored["provider_code"] == trust])]:
        table = rows.groupby(["measure", "method", "period", "horizon"]).agg(
            trusts=("provider_code", "nunique"), forecasts=("error", "size"),
            error=("error", "mean"), coverage=("inside", "mean")).reset_index()
        parts.append(table.assign(scope=scope))
    out = pd.concat(parts, ignore_index=True)
    out["chosen"] = (out["method"] == out["measure"].map(chosen)).astype(int)
    # Intervals are built from the selection period, so they are only checked on the test.
    out["coverage"] = out["coverage"].where((out["chosen"] == 1) & (out["period"] == "test"))
    return out[["scope", "measure", "method", "period", "horizon", "trusts",
                "forecasts", "error", "coverage", "chosen"]]


def run(history, trust="RHM"):
    months = sorted(history["month_end"].unique())
    latest = pd.Timestamp(months[-1])
    first_origin = pd.Timestamp(months[0]) + pd.offsets.MonthEnd(MIN_MONTHS - 1)
    test_start = latest - pd.offsets.MonthEnd(TEST_MONTHS)
    origins = [m for m in months if m >= first_origin]

    everything = pd.concat(Parallel(n_jobs=WORKERS)(
        delayed(forecast_from)(history, origin) for origin in origins), ignore_index=True)
    scored = add_actuals(everything, history)

    # Selection forecasts must also have been checked before the test period starts.
    scored["period"] = np.select(
        [scored["origin"] >= test_start, scored["month_end"] <= test_start],
        ["test", "selection"], default="neither")
    scored = scored[scored["period"] != "neither"]
    selection = scored[scored["period"] == "selection"]

    chosen = {m: choose_method(selection[selection["measure"] == m]) for m in MEASURES}
    limits = interval_limits(selection, chosen)
    scored = add_interval(scored, limits)
    scored["inside"] = scored["actual"].between(scored["low"], scored["high"])
    backtest = summarise(scored, chosen, trust)

    future = everything[(everything["origin"] == latest)
                        & (everything["method"] == everything["measure"].map(chosen))]
    future = add_interval(future, limits).sort_values(["provider_code", "measure", "month_end"])
    is_pct = future["measure"] == "within_18_pct"
    future.loc[is_pct, ["low", "high"]] = future.loc[is_pct, ["low", "high"]].clip(0, 100)
    future = future[["provider_code", "measure", "month_end", "forecast", "low", "high", "method"]]
    return future, backtest, scored


def print_summary(forecast, backtest, trust):
    print("Average error (waiting: % of the list, within_18_pct: percentage points)")
    table = backtest[backtest["horizon"].isin([1, 3, 6])].pivot(
        index=["measure", "scope", "period", "method"], columns="horizon", values="error")
    print(table.round(2).to_string())
    print("\nChosen:", backtest[backtest["chosen"] == 1].groupby("measure")["method"].first().to_dict())
    print("\nShare of test results inside the 80% interval")
    print(backtest.dropna(subset=["coverage"]).pivot(
        index=["measure", "scope"], columns="horizon", values="coverage").round(2).to_string())
    print(f"\nForecast for {trust}")
    rows = forecast[forecast["provider_code"] == trust]
    print(rows.round(1).to_string(index=False) if len(rows) else "Not enough unbroken history.")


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
