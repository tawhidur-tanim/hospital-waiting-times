# Notes

## Forecast and Word summary

You need Python 3.11 to 3.14 and the Microsoft ODBC driver. Run these from the project folder.

```powershell
pip install -r forecast/requirements.txt -r automation/requirements.txt
python forecast/forecast.py
powershell -ExecutionPolicy Bypass -File run-all.ps1 -ForecastOnly
python automation/monthly_summary.py --trust RHM
```

Use `--all` for all 130 trusts, which are the ones with more than 5,000 waits. Here is [one of the summaries](monthly-summary-RHM-2026-09.docx). Run the tests with `python -m pytest forecast` and `python -m pytest automation`.

## How the forecast was tested

I tried a straight trend, exponential smoothing and a machine learning model. A model had to cut the error by at least 5% to replace "no change". None did, so the report shows no change with a range around it. Machine learning got closest, with 4.6% for the share under 18 weeks.

On the last 15 months, "no change" was out by 1.8% of the list one month ahead and 5.7% at six months. All the results are in [backtest.csv](../forecast/output/backtest.csv).

For Southampton in March 2027 the range is 59,200 to 70,300. The ranges should hold 8 times in 10. For the list they held 78% to 82% of the time, but for the share under 18 weeks only 70% to 78%.

If a list jumps by more than 15%, for example after a merger, the forecast ignores the months before. It needs two years of figures, so nine of the 130 trusts don't have one. The errors above leave out results that came after a jump.

## Adding a month

1. Put its link in `data/files.csv`. For a corrected file, change its link and delete that month's zip and CSV first.
2. Raise the number of months in `tests/01_check_figures.sql`. If NHS England corrects one of the months it checks, update Southampton's figures there too.
3. Run `get-data.ps1`, `run-all.ps1 -Update`, `forecast.py`, then `run-all.ps1 -ForecastOnly`.

## Another server

Use `-Server` with `run-all.ps1` and `--server` with the Python scripts. In Power BI it is under Transform data > Edit parameters. Without `-Update` or `-ForecastOnly`, `run-all.ps1` deletes and rebuilds `HospitalWaits` there too. The certificate isn't checked, so only use a server you trust.

## The big table

The same data stored three ways, timed on my laptop:

| Table | One trust | Every trust | Size |
|---|---|---|---|
| Plain | 772 ms | 1,083 ms | 1,716 MB |
| Indexed for one trust | 55 ms | 1,686 ms | 2,293 MB |
| Columnstore, split by month | 145 ms | 222 ms | 341 MB |

I chose the columnstore, which compresses each column separately. The index is quicker for one trust, but much bigger and slower across every trust.

The timings are the median of five runs, from [compare_designs.sql](../performance/compare_designs.sql).

At first the columnstore took 1,457 MB, because each month was split between 12 threads and the parts were too small to compress. Now the load uses four and compresses whatever is left, which brought it down to 341 MB. The full load went from 15 min 46 s to 10 min 26 s.

## Checks

A file is refused if it has the wrong month, repeated rows or totals that don't add up. The tables are in the [data dictionary](data-dictionary.md).

`run-all.ps1` stops if Southampton's figures for five months are wrong or a bad test file gets loaded. `tests/check_from_csv.py` works out the same figures from the CSV files.

I used NHS England's corrected files where I could find them. Recent months may still change. I couldn't find the files for June and July 2026.
