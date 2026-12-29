# Hospital waiting times

Are waits for hospital treatment getting shorter? At University Hospital Southampton, my main example, the list is longer than a year ago, but a bigger share has waited under 18 weeks.

SQL Server, Power BI and Python, with 64 monthly files from NHS England and 130 trusts.

![Power BI page on Southampton's waiting list](docs/power-bi-waiting-list.png)

## What I found

- Southampton's list reached 64,802 in September 2026, the longest since my files start in April 2021.
- The share under 18 weeks went from 61.0% to 64.0% in a year. The NHS standard is 92%, and Southampton ranks 87th of the 130 trusts.
- Waits of a year or more went from 0 to 214 in neurology, and from 436 to 91 in oral surgery.

<img src="docs/power-bi-specialties.png" alt="Power BI page comparing Southampton's specialties" width="49%"> <img src="docs/power-bi-other-trusts.png" alt="Power BI page comparing Southampton with 19 trusts of a similar size" width="49%">

Click a picture to see it full size.

## How it works

```mermaid
flowchart LR
    csv[64 monthly files] --> check{Checks}
    check -- bad file --> log[Refused and logged]
    check -- good file --> big[(74 million rows)]
    big --> small[(Monthly totals)]
    small --> bi[Power BI]
    small --> word[Word summary]
    small --> py[Python forecast]
    py --> bi
    py --> word
```

Compressing the big table by column took it from 1,716 MB to 341 MB, and a query across every trust from 1,083 ms to 222 ms. The [notes](docs/notes.md) have the timings, how I tested the forecast and how to run the Python.

## Run it

You need `sqlcmd`, about 10 GB of free disk and SQL Server 2019 or later, able to read the project folder.

```powershell
powershell -ExecutionPolicy Bypass -File get-data.ps1
powershell -ExecutionPolicy Bypass -File run-all.ps1
```

This deletes any database called `HospitalWaits` on `localhost` and builds it again, using your Windows login. Then open `power-bi/HospitalWaits.pbip` and refresh.

## Data

NHS England, [Consultant-led referral to treatment waiting times](https://www.england.nhs.uk/statistics/statistical-work-areas/rtt-waiting-times/). It counts waits, not people, and has no patient records. June and July 2026 are missing. Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
