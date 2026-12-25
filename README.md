# Hospital waiting times

Are waits for hospital treatment getting shorter? I looked at the 130 NHS trusts in England with more than 5,000 waits, with University Hospital Southampton as the main example. The project loads 64 monthly files from NHS England into SQL Server, about 74 million rows, and shows them in a Power BI report. You can switch the report to any of the 130 trusts.

It also forecasts the waiting list six months ahead for 121 of them, and writes a [one-page summary](docs/monthly-summary-RHM-2026-09.docx) in Word for any trust.

![Power BI page on Southampton's waiting list, with the forecast and the share under 18 weeks](docs/power-bi-waiting-list.png)

![Power BI page comparing Southampton's specialties](docs/power-bi-specialties.png)

![Power BI page comparing Southampton with 19 trusts of a similar size](docs/power-bi-other-trusts.png)

## What I found

Southampton's waiting list reached 64,802 in September 2026, the longest in the months I have, which start in April 2021. It was 63,160 a year earlier. The share waiting less than 18 weeks still improved, from 61.0% to 64.0%, though the NHS standard is 92%.

Out of the 130 trusts, Southampton has the 36th longest list. It ranks 87th for the share under 18 weeks. For the share waiting a year or more it ranks 113th, where 1st is the lowest.

The total hides some big differences between specialties. In the year to September 2026:

| Specialty | Waiting list | Under 18 weeks | 52 weeks or more |
|---|---|---|---|
| Neurology | 5,520 to 6,423 | 60.8% to 59.2% | 0 to 214 |
| Ophthalmology | 6,151 to 7,286 | 71.7% to 66.8% | 49 to 121 |
| Oral Surgery | 3,365 to 2,009 | 36.7% to 56.1% | 436 to 91 |
| Urology | 3,347 to 2,127 | 48.6% to 61.3% | 285 to 98 |

Neurology added 1,589 new waits in September 2026 and treated 1,182.

A shorter list doesn't always mean more people were treated. In March 2026 the list fell by 3,024. The trust treated only 840 more than it added, so about 2,184 came off for another reason. The published figures don't say why.

## The forecast

I compared four methods: no change, a straight trend, exponential smoothing and a machine learning model. To be used, a more complex method had to cut the error by at least 5%. I judged this on the earlier months, averaged over all six months ahead. None did, so the report assumes no change and shows a range around it. Machine learning came closest, cutting the error by 4.6% for the share under 18 weeks.

These are the average errors for the waiting list, in months the methods hadn't seen:

| Method | 1 month ahead | 3 months | 6 months |
|---|---|---|---|
| No change | 1.8% | 3.7% | 5.7% |
| Machine learning | 1.8% | 3.5% | 5.7% |
| Smoothing | 2.0% | 4.1% | 6.2% |
| Trend | 1.9% | 4.3% | 7.7% |

For Southampton the range for March 2027 is 59,200 to 70,300. The ranges should be right about 8 times in 10. For the waiting list they were (78% to 82%). For the share under 18 weeks they were a little too narrow (70% to 78%).

## Notes on the data

The figures count waits, not people, because one person can be on more than one list.

June and July 2026 are missing, because I couldn't find links to those files. NHS England also corrects its figures later. I used the corrected file where I could find it, so a few recent months may still change.

Some trusts merge or start sending more data, and their list jumps. After a jump of more than 15%, the forecast ignores the months before it and the Word summary warns the reader. A trust needs two years of figures since then to get a forecast, so nine of the 130 don't have one. The errors above also leave out results that came after a jump.

## Run it

You need SQL Server 2019 or later, `sqlcmd` and about 10 GB of free disk. SQL Server must be able to read the project folder.

```powershell
powershell -ExecutionPolicy Bypass -File get-data.ps1
powershell -ExecutionPolicy Bypass -File run-all.ps1
```

This connects to `localhost` with your Windows login and rebuilds a database called `HospitalWaits`. For another server, add `-Server <name>` to the second command.

To add a month or a corrected file later, download it and run `run-all.ps1 -Update`. This keeps the database and loads only files that are new or have changed. Then make a new forecast.

For the report, open `power-bi/HospitalWaits.pbip` in Power BI Desktop and choose **Refresh**. A local server without a trusted certificate brings up a message about encryption. The server name is under **Transform data > Edit parameters**.

The forecast and the Word summary need Python 3.11 to 3.14 and the Microsoft ODBC driver:

```powershell
pip install -r forecast/requirements.txt -r automation/requirements.txt
python forecast/forecast.py --server localhost
python automation/monthly_summary.py --trust RHM
```

`RHM` is Southampton's code. Use `--all` for every trust, which takes about 20 seconds. For another server, add `--server <name>`. After a new forecast, run `run-all.ps1 -ForecastOnly` to load it.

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

Each file has 121 columns, and 105 of them are counts for each week of waiting. The load turns those into rows. Before a month goes in, it has to be the right month, list nothing twice and match the totals printed in the file. If it fails, it is refused and the old figures stay. A corrected file replaces its month, and the same file is never loaded twice.

The charts show each trust's usual range, and the specialty table colours figures outside it in the latest month. The range is an XmR chart: the average of 12 earlier months, plus and minus 2.66 times the average change from one month to the next.

### Speed

I put the same 74 million rows in three kinds of table and timed two questions. The figures are the middle of five runs on my laptop, which has 6 cores, 16 GB of memory and SQL Server 2019.

| Table | One trust, all months | Every trust, all months | Size |
|---|---|---|---|
| Plain | 772 ms | 1,083 ms | 1,716 MB |
| Indexed for the first question | 55 ms | 1,686 ms | 2,293 MB |
| Columnstore, one partition a month | 145 ms | 222 ms | 341 MB |

The project uses the columnstore table. The index is quicker for one trust, but it has to be made for that question and takes almost seven times the space.

My first version was much slower on the laptop. SQL Server split each month between 12 threads, and the parts were too small to compress, so the columnstore table took up 1,457 MB. I limited the load to four threads and added a check that everything is compressed. Loading all 64 months went from 15 minutes 46 seconds to 10 minutes 26 seconds. The script for the timings is in [`performance`](performance/compare_designs.sql).

### Tables

```mermaid
erDiagram
    dim_month ||--o{ fact_pathways : "month_key"
    dim_provider ||--o{ fact_pathways : "provider_key"
    dim_commissioner ||--o{ fact_pathways : "commissioner_key"
    dim_specialty ||--o{ fact_pathways : "specialty_key"
    dim_pathway_type ||--o{ fact_pathways : "pathway_type_key"
    dim_month ||--o{ trust_month : "month_key"
    dim_provider ||--o{ trust_month : "provider_key"
    dim_specialty ||--o{ trust_month : "specialty_key"
```

| Table | One row for each |
|---|---|
| `dw.fact_pathways` | month, provider, commissioner, specialty, type and week of waiting |
| `dw.trust_month` | NHS trust, specialty and month |
| `dw.forecast` | trust, measure and month ahead |
| `etl.load_file` | file loaded, skipped or refused, with the reason |

The columns are explained in the [data dictionary](docs/data-dictionary.md).

### Checks

`run-all.ps1` stops if a check fails. One script checks Southampton's figures for five months. `tests/check_from_csv.py` works out the same figures separately from the CSV files. The other script tries files with a wrong month, a wrong total and a repeated row, and makes sure each is refused for the right reason.

The Python code has its own tests:

```powershell
python -m pytest forecast
python -m pytest automation
```

## Data source

NHS England, [Consultant-led referral to treatment waiting times](https://www.england.nhs.uk/statistics/statistical-work-areas/rtt-waiting-times/). The files hold totals, with no patient records. Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
