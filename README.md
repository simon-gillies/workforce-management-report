# Workforce management report

A four-page Power BI report I built to show how I'd review service, explain staffing variance, check forecast accuracy and plan a backlog recovery. It runs on synthetic data generated in Python, shaped with SQL views and modelled in DAX.

**Static extract, current through 5 Jun 2026. Manual refresh.** All data is synthetic. It holds no real organisation's data and no real results. Settings tagged *recalled* come from my general memory of contact centre work.

## The short version

A nine-slide deck tells the story in [PowerPoint](deck/WFM_service_review.pptx) or [PDF](deck/WFM_service_review.pdf).

- Service level was 73.5% against an 80% target, even though hours were 2,358 above need.
- The hours were in the wrong half hours. We were short over lunch and at close but 22 agents above need at 15:30.
- After an outage, 2,602 back-office cases are open. Keeping 5 FTE on loan reaches the safe level by 24 July. Ending the loan now moves that to 24 November.

![Agents on phones minus agents needed by half hour](images/deck_half_hours.png)

![Backlog recovery options](images/deck_recovery.png)

## The four pages

Open [the report](Workforce_Management_Report.pbix) in Power BI Desktop or see every page in [the PDF export](Workforce_Management_Report.pdf).

**1. Weekly service review: contact centre KPIs.** Six headline cards (service level, FTE over or under, availability, volume variance, AHT variance and occupancy) with a month tile slicer. Label cards underneath give the context, for example "221,564 offered vs 210,972 forecast" or "Target 80% and -15.5% vs last month". A daily line chart tracks service level against the 80% target and a footer states the extract date.

![Page 1 of the report](images/report_page1.png)

**2. Weekly hours bridge: what moved the staffing need.** An 11-bar bridge that walks from forecast required hours through volume, AHT and efficiency to actual required. The result gap takes it to actual capacity, then overtime, time away and on-site shrinkage walk back to forecast capacity. Red bars add pressure and green bars help. A card names the biggest pressure for the period, for example "Volume (1,346 h)" for Mar to Jun. A table shows the hours, start, end and step behind each bar.

![Page 2 of the report](images/report_page2.png)

**3. Forecast accuracy: calls, AHT and interval staffing.** A table comparing two forecasts on bias, calls MAPE, AHT MAPE and share of days each one won. Below it, calls actual vs forecast by 30-minute interval, then agents on phone minus Erlang C requirement with interval service level on the same axis.

![Page 3 of the report](images/report_page3.png)

**4. Backlog Recovery.** Covers the back-office manual admin queue. Seven cards cover open cases, gap to plan, cases over the 5-day SLA, share completed within SLA, days to the safe level at current pace, days under the chosen scenario and the date that scenario gets there. A burndown shows open cases against the original plan and the plan re-baselined at a staff loan decision, with projected paths at current pace and under the scenario. A jar chart fills from the backlog peak to a safe level, split into cleared by the team, cleared by loaned staff, the next 10 working days and any extra FTE. A band table beside it highlights how far recovery has got (early, recovering, halfway, nearly safe or safe). What-if controls set keep or return the loan, extra FTE (0 to 20) and the productivity of that extra cover (low, medium or high, set at 60%, 80% and 100%). A look-back table shows monthly incoming work against the plan in force.

![Page 4 of the report](images/report_page4.png)

## How it's built

```
generate_wfm_data.py  ->  out/*.csv (facts, dims, assumptions, QA checks)
sql/03_views.sql      ->  reporting views (v_daily_kpi, v_bridge_long, v_forecast_accuracy ...)
export_views.py       ->  runs the views in SQLite and writes them to out/ as CSV
Power BI              ->  Workforce_Management_Report.pbix, loads the CSVs
check_numbers.py      ->  recalculates the headline numbers and fails if any have moved
```

The reporting logic lives in plain SQL views, run in SQLite so there's no database to install. In a team setting Power BI would connect to the team's database on a scheduled or manual refresh.

In Power BI I built a full DAX Calendar with a working-day flag, linked it one-to-many to each fact table in a single direction and turned off relationship autodetect. All 78 measures are listed with their DAX in [MEASURES.md](MEASURES.md).

To open the report or regenerate the data see [RUN_NOTES.md](RUN_NOTES.md).

## How I tested it

After each page I checked the measures against each other and against the CSVs before moving on. A few things this caught or confirmed.

- **Last-month comparison.** March showed a change where it should be blank and April's "last month" didn't match March. DATEADD was only shifting the working days left in context. I switched to PREVIOUSMONTH and blanked the change when there's no prior month.
- **Bridge.** All 11 bars match the expected hours and the walk lands on actual required and forecast capacity.
- **Backlog.** Cards were checked at 5 Jun (2,602 open, 997 behind plan, 453 past SLA, 88.9% closed within SLA). The what-if was checked at several settings, for example 5 extra FTE at medium productivity gives 59.3% of the pot and 21.7 days to the safe level.
- **Projection fix.** The projected path stopped at 5 Jun because the working-day flag reads 0 after the extract. It now counts weekdays directly.
- **Headline numbers.** `check_numbers.py` recalculates 22 figures from the CSVs and compares them with the ones quoted in the report, this page and the deck.
- **Generator checks** in `out/qa_checks.csv`. Handle ÷ base hours equals occupancy × availability, both sides of the bridge sum to their totals and backlog stock and flow reconcile.

## Assumptions and labels

Every setting carries a source tag (recalled, assumed, placeholder or derived) in `out/dim_assumptions.csv`. Definitions from the project brief and filtering choices are marked as such. The main ones are below.

| Setting | Value | Tag |
|---|---|---|
| Service level target | 80% in 30 seconds | Assumed |
| Service level definition | Answered in 30s ÷ offered | Project brief |
| Opening days | Mon to Fri, bank holidays closed | Recalled (approx) and assumed |
| Reporting window | From 2 Mar (Feb warms up the forecast) | Assumed |
| Service forecast | Same weekday over previous 4 weeks plus known events | Assumed |
| Financial forecast | Early weekday profile with a 3% bias | Assumed and placeholder |
| Planning occupancy | Flat 82% | Assumed |
| Outage task uplift | 140% at peak | Placeholder |
| Staff loan | 5 FTE, 15 May to 5 Jun | Assumed (illustrative) |
| Backlog safe level | 815.5 cases (1.5 days of work) | Assumed |
| Projection pace | 52.2 net cleared a day | Derived |
| Extra cover productivity | 60%, 80% or 100% of BAU | Assumed |

Incoming calls are a synthetic profile. Dates are re-mapped to Feb to Jun 2026 keeping weekday alignment.

## Reading the results

The numbers come from the setup, so they show the method rather than findings. The service forecast beats the financial one on 89% of days because of which events each forecast was told about. The outage is a stress scenario sized to push the back office past its headroom.

## Known simplifications

- Erlang C ignores abandonment, so abandoned calls count as missed. Service level is an expected value, not a simulation.
- Shrinkage is additive and the roster is one fitted pattern for every weekday.
- Work is split at queue, call type and back-office channel level only.
- The bridge Y axis starts at 25,000 hours so the deltas are visible. A cut axis exaggerates bar sizes.

## Extensions I'd make next

- **Sub-categories** such as payments in and out, each with its own AHT and SLA. The forecast and recovery maths stay the same, run per sub-category and rolled up.
- **Productivity from the skills matrix.** Use each person's proficiency and actual cases per hour by tenure to set the productivity of extra cover, then validate after the first week. The current skills matrix only holds lending permissions, so scenario buttons stand in for it.
- **Dated target table** so past months keep the service level target they were measured against.
- **Decision log** recording each plan change (such as the loan), who made it and what the plan looked like before. The plan snapshot table already keeps every plan version per date.
