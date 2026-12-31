# Run notes

Synthetic workforce management data for a four-page Power BI report. Static extract with manual refresh, nothing here is real-time.

## Open the report

Open `Workforce_Management_Report.pbix` in Power BI Desktop. The data is already loaded, so it works without a refresh. To refresh it, go to Transform data > Edit parameters and set `DataFolder` to the full path of your `out` folder, ending in a backslash.

## Check the numbers

```
pip install -r requirements.txt
python check_numbers.py            # recalculates the headline numbers from out/*.csv
python export_views.py             # re-runs the SQL views in SQLite and rewrites out/v_*.csv
```

## Regenerate the data

```
python generate_wfm_data.py --out out_check
```

The CSVs in `out/` are the ones behind the report, so write a new run to a different folder. Calls, staffing and forecasts come out the same. Back-office numbers can differ on another computer even with the same seed. In a test on Linux, open cases on 5 June came out at 2,527 instead of 2,602.

## Using real call patterns

The generator uses `data/bank_calls.csv` when it exists. Export it from R with
`readr::write_csv(fpp3::bank_calls, "data/bank_calls.csv")` and re-run.
Without it the generator uses a synthetic arrival profile and the footer text in `meta.csv` says so.
Dates are re-mapped to Feb to Jun 2026, keeping weekday and week alignment.

## What feeds each page

| Page | Main sources |
|---|---|
| 1 Summary | `v_daily_kpi`, `v_weekly_summary`, `fact_daily` |
| 2 Root cause bridge | `v_bridge_long` (11 bars, favourability flag) |
| 3 Forecast accuracy and planning view | `v_forecast_accuracy`, `fact_interval` |
| 4 Backlog burndown | `fact_backlog_daily`, `fact_plan_snapshot`, `v_backlog_recovery`, `fact_bo_completions`, `v_bo_sla_weekly`, `loan_ledger`, `fact_outbound_daily`, `skills_matrix`, `dim_queue` |

Supporting tables are `dim_date`, `dim_event`, `dim_calltype`, `dim_roster`, `queue_forecast_map`, `dim_assumptions` and `meta`.

## Honesty labels

Every setting in the config block carries a source tag (recalled, recalled approximate, assumed, placeholder or derived). They are all listed in `dim_assumptions.csv`. The loan in `loan_ledger.csv` is an illustrative decision.

## Back-office channels

Back-office work arrives three ways.
- Phone handoffs (call and task outcomes) arrive during the day.
- Post is scanned and indexed by an outsourced provider, linked to the policy or client, then uploaded overnight. It is all in the queue at the start of the next working day (recalled). A supplier delay scenario holds one batch for an extra day, and that batch keeps its original receipt date for SLA purposes (assumed, switchable).
- Online requests arrive during the day, and weekend and bank holiday items land on the next working day.

The SLA clock starts on the working day after receipt (recalled). Work completed on the day of receipt counts as day 1 and stays in the SLA figures (recalled). Open items breach once they are still open at the end of SLA day 5. Handling time depends on the queue, not the channel (assumed).

Modelled FTE (about 256) is above the ~200 recalled desks because the back office was a separate team. Treat it as informational.

## Checks (qa_checks.csv)

Handle ÷ base hours equals occupancy × availability. Both sides of the bridge sum to their totals. Backlog stock and flow reconcile. Completions by age sum to closed cases. `qa_weekday_effect.csv` shows the Monday effect in the arrivals, so no extra Monday multiplier is applied.

## Known simplifications

Erlang C gives a theoretical minimum and ignores abandonment. Service level is an expected value, not a simulation. Shrinkage is applied additively. The roster is one fitted pattern for every weekday. The base staffing model uses a fixed planning occupancy of 82%.
