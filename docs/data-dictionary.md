# Data dictionary

The source is NHS England's "Full CSV data file" for referral to treatment (RTT) waiting times. The NHS calls each wait a pathway. It starts with the referral and stops when treatment starts, or when treatment isn't needed.

## Tables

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

## Measures

These are in `report.trust_month`, one row per NHS trust, specialty and month.

| Name | Where it comes from | Meaning |
|---|---|---|
| `waiting` | Part_2 | Waits still open at the end of the month |
| `within_18_weeks` | Part_2, weeks 0 to 17 | Open waits of less than 18 weeks. The NHS standard is 92% of the list |
| `over_52_weeks` | Part_2, weeks 52 and over | Open waits of 52 weeks or more |
| `over_65_weeks` | Part_2, weeks 65 and over | Open waits of 65 weeks or more |
| `median_weeks` | Calculated | Half of the open waits are shorter than this |
| `p92_weeks` | Calculated | 92 in 100 open waits are shorter than this |
| `new_pathways` | Part_3 | Waits that started in the month |
| `treated` | Part_1A and Part_1B | Waits that ended in the month, with or without a hospital admission |
| `left_another_way` | Calculated | Last month's list, plus new, minus treated, minus this month's list. Empty if the month before is missing. Negative if more waits were added than reported, for example late entries or a merger |

## Codes

| Name | Meaning |
|---|---|
| `provider_code` | NHS organisation code, for example `RHM` for University Hospital Southampton. Codes of three characters starting with R are counted as NHS trusts |
| `commissioner_code` | The NHS body that pays for the care |
| `specialty_code` | Treatment function group. `C_999` is all specialties together, and codes starting with X group the smaller ones |

## Pathway types

| Key | Code in the file | Meaning |
|---|---|---|
| 1 | Part_2 | Waiting |
| 2 | Part_2A | Waiting, with a decision to admit. Already counted in type 1 |
| 3 | Part_1A | Treated, admitted to hospital |
| 4 | Part_1B | Treated, not admitted |
| 5 | Part_3 | New |

`weeks_waited` is in full weeks, so 17 means 17 weeks but not yet 18. 104 means 104 or more.

## Usual range

`report.monthly_change` compares each month with the usual range (an XmR chart). The range comes from 12 earlier months and leaves out the latest six.

| Result | Meaning |
|---|---|
| Above usual range, Below usual range | Outside the average plus or minus 2.66 times the average monthly change |
| Higher for six months, Lower for six months | Inside the range, but the last six published months are all on one side of the average |
| No clear change | None of these |
