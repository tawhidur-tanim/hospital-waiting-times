# Hospital waiting times

Are waits for hospital treatment getting shorter? I loaded 64 monthly files from NHS England (about 74 million rows) into SQL Server and built a Power BI report on the 130 NHS trusts in England with more than 5,000 waits. University Hospital Southampton is the main example.

There's also a six-month forecast for 121 of the trusts, and a script that writes a [one-page Word summary](docs/monthly-summary-RHM-2026-09.docx).

![Power BI page on Southampton's waiting list, with the forecast and the share under 18 weeks](docs/power-bi-waiting-list.png)

![Power BI page comparing Southampton's specialties](docs/power-bi-specialties.png)

![Power BI page comparing Southampton with 19 trusts of a similar size](docs/power-bi-other-trusts.png)

## What I found

Southampton's list reached 64,802 in September 2026, up from 63,160 a year earlier and the longest in my files, which go back to April 2021. The share waiting less than 18 weeks still improved, from 61.0% to 64.0%. The NHS standard is 92%.

Of the 130 trusts it has the 36th longest list. It ranks 87th for the share under 18 weeks and 113th for the share waiting a year or more (1st is the lowest).

By specialty, September 2025 to September 2026:

| Specialty | Waiting list | Under 18 weeks | 52 weeks or more |
|---|---|---|---|
| Neurology | 5,520 to 6,423 | 60.8% to 59.2% | 0 to 214 |
| Ophthalmology | 6,151 to 7,286 | 71.7% to 66.8% | 49 to 121 |
| Oral Surgery | 3,365 to 2,009 | 36.7% to 56.1% | 436 to 91 |
| Urology | 3,347 to 2,127 | 48.6% to 61.3% | 285 to 98 |

In March 2026 the list fell by 3,024, but the trust treated only 840 more than it added. The published figures don't say why the other 2,184 came off.

## Forecast

I tried no change, a straight trend, exponential smoothing and a machine learning model. Anything more complex than no change had to cut the error by at least 5% on the earlier months. Machine learning got closest, with 4.6% for the share under 18 weeks, so the report uses no change with a range around it.

On the last 15 months, assuming no change was out by 1.8% of the list one month ahead and 5.7% at six months ([all results](forecast/output/backtest.csv)).

Southampton's range for March 2027 is 59,200 to 70,300. The ranges should hold 8 times in 10. Across all trusts they held 78% to 82% of the time for the list, but only 70% to 78% for the share under 18 weeks.

## Data

NHS England, [Consultant-led referral to treatment waiting times](https://www.england.nhs.uk/statistics/statistical-work-areas/rtt-waiting-times/). Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).

- The files count waits, not people. There are no patient records.
- I couldn't find links to the June and July 2026 files, so those months are missing.
- I used NHS England's corrected files where I could find them. Recent months may still change.
- If a list jumps by more than 15%, for example after a merger, the forecast ignores the months before. It needs two years of figures, so nine trusts don't have one. The errors above leave out results that came after a jump.

## Run it

You need SQL Server 2019 or later (able to read the project folder), `sqlcmd` and about 10 GB of free disk. This rebuilds a database called `HospitalWaits` on `localhost`, using your Windows login:

```powershell
powershell -ExecutionPolicy Bypass -File get-data.ps1
powershell -ExecutionPolicy Bypass -File run-all.ps1
```

Then open `power-bi/HospitalWaits.pbip` in Power BI Desktop and refresh. A local server without a trusted certificate brings up an encryption message.

The forecast and Word summary need Python 3.11 to 3.14 and the Microsoft ODBC driver:

```powershell
pip install -r forecast/requirements.txt -r automation/requirements.txt
python forecast/forecast.py
python automation/monthly_summary.py --trust RHM   # or --all
```

To add a month, put its link in `data/files.csv` and run `get-data.ps1`, `run-all.ps1 -Update`, `forecast.py`, then `run-all.ps1 -ForecastOnly`. Also raise the number of months in `tests/01_check_figures.sql`, and update Southampton's figures there if NHS England corrects one of the months it checks.

For another server, use `-Server` with `run-all.ps1` and `--server` with the Python scripts. In Power BI it's under Transform data > Edit parameters. The scripts don't check the server's certificate, so only use a server you trust.

## How it works

```mermaid
flowchart LR
    A[64 monthly CSV files] --> B[staging.rtt_file]
    B -->|checks| C[dw.fact_pathways<br>74 million rows]
    C --> D[dw.trust_month<br>170,000 rows]
    D --> E[report views]
    E --> F[Power BI report]
    E --> G[Word summary]
    E --> H[Python forecast]
    H --> F
    H --> G
```

A file is refused if it has the wrong month, repeated rows or totals that don't add up. The tables and measures are in the [data dictionary](docs/data-dictionary.md).

Timings for the big table stored three ways, median of five runs on my laptop ([script](performance/compare_designs.sql)):

| Table | One trust, all months | Every trust, all months | Size |
|---|---|---|---|
| Plain | 772 ms | 1,083 ms | 1,716 MB |
| Indexed for the one-trust query | 55 ms | 1,686 ms | 2,293 MB |
| Columnstore, one partition a month | 145 ms | 222 ms | 341 MB |

I went with columnstore, although the index is quicker for one trust. At first it took 1,457 MB, because each month was split between 12 threads and the parts were too small to compress. Now the load uses four and compresses whatever is left. The full load went from 15 min 46 s to 10 min 26 s.

`run-all.ps1` stops if Southampton's figures for five months are wrong or a bad test file gets loaded. `tests/check_from_csv.py` works out the same figures from the CSV files. Run the Python tests with `python -m pytest forecast` and `python -m pytest automation`.
