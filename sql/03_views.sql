-- Reporting views for the WFM portfolio project.
-- Static extract, manual refresh. Every page footer reads the text in wfm.meta.footer_text.
-- Plain SQL, run in SQLite by export_views.py (the wfm. prefix is stripped there).

-- Page 1. Daily KPIs, with variances against the service forecast.
DROP VIEW IF EXISTS wfm.v_daily_kpi;
CREATE VIEW wfm.v_daily_kpi AS
SELECT
    d.date,
    d.event_active,
    d.in_reporting_window,
    d.calls_offered,
    d.calls_forecast_service,
    d.calls_offered - d.calls_forecast_service                                  AS volume_variance,
    (d.calls_offered - d.calls_forecast_service) / d.calls_forecast_service     AS volume_variance_pct,
    d.aht_actual_sec,
    d.aht_forecast_service_sec,
    (d.aht_actual_sec - d.aht_forecast_service_sec) / d.aht_forecast_service_sec AS aht_variance_pct,
    d.calls_answered_in_target,
    d.service_level,
    d.handle_hours,
    d.ready_hours,
    d.base_hours,
    d.occupancy,
    d.availability,
    d.shrinkage,
    d.fte_required,
    d.fte_staffed,
    d.fte_over_under
FROM wfm.fact_daily d;

-- Page 2. Two-sided root cause bridge in long format (11 bars).
-- favourable_when_positive: +1 if a positive value is good, -1 if bad. Apply after aggregating dates.
-- Right-side deltas are shown with signs flipped on the chart, as agreed.
DROP VIEW IF EXISTS wfm.v_bridge_long;
CREATE VIEW wfm.v_bridge_long AS
SELECT date, 1 AS bar_order, 'left' AS side, 'Forecast required' AS bar, 'total' AS bar_type, bridge_forecast_required_h AS hours, 0 AS favourable_when_positive FROM wfm.fact_daily
UNION ALL SELECT date, 2, 'left', 'Volume',              'delta', bridge_delta_volume_h,        -1 FROM wfm.fact_daily
UNION ALL SELECT date, 3, 'left', 'AHT',                 'delta', bridge_delta_aht_h,           -1 FROM wfm.fact_daily
UNION ALL SELECT date, 4, 'left', 'Efficiency',          'delta', bridge_delta_efficiency_h,    -1 FROM wfm.fact_daily
UNION ALL SELECT date, 5, 'left', 'Actual required',     'total', bridge_actual_required_h,      0 FROM wfm.fact_daily
UNION ALL SELECT date, 6, 'middle', 'Result gap',        'gap',   bridge_gap_h,                  1 FROM wfm.fact_daily
UNION ALL SELECT date, 7, 'right', 'Actual capacity',    'total', bridge_actual_capacity_h,      0 FROM wfm.fact_daily
UNION ALL SELECT date, 8, 'right', 'Overtime',           'delta', bridge_delta_overtime_h,       1 FROM wfm.fact_daily
UNION ALL SELECT date, 9, 'right', 'Time away',          'delta', bridge_delta_time_away_h,      1 FROM wfm.fact_daily
UNION ALL SELECT date, 10, 'right', 'On-site shrinkage', 'delta', bridge_delta_onsite_shrink_h,  1 FROM wfm.fact_daily
UNION ALL SELECT date, 11, 'right', 'Forecast capacity', 'total', bridge_forecast_capacity_h,    0 FROM wfm.fact_daily;

-- Page 3. Forecast accuracy in long format, so one slicer toggles service and financial.
DROP VIEW IF EXISTS wfm.v_forecast_accuracy;
CREATE VIEW wfm.v_forecast_accuracy AS
SELECT date, in_reporting_window, 'Service' AS forecast_type,
       calls_offered AS calls_actual, calls_forecast_service AS calls_forecast,
       calls_offered - calls_forecast_service AS calls_error,
       ABS(calls_offered - calls_forecast_service) / calls_offered AS calls_abs_pct_error,
       aht_actual_sec, aht_forecast_service_sec AS aht_forecast_sec,
       ABS(aht_actual_sec - aht_forecast_service_sec) / aht_actual_sec AS aht_abs_pct_error,
       service_forecast_beat_financial AS beat_other
FROM wfm.fact_daily
UNION ALL
SELECT date, in_reporting_window, 'Financial',
       calls_offered, calls_forecast_financial,
       calls_offered - calls_forecast_financial,
       ABS(calls_offered - calls_forecast_financial) / calls_offered,
       aht_actual_sec, aht_forecast_financial_sec,
       ABS(aht_actual_sec - aht_forecast_financial_sec) / aht_actual_sec,
       1 - service_forecast_beat_financial
FROM wfm.fact_daily;

-- Weekly view for the WBR-style commentary (this week vs prior week).
DROP VIEW IF EXISTS wfm.v_weekly_summary;
CREATE VIEW wfm.v_weekly_summary AS
WITH w AS (
    SELECT dd.week_start,
           SUM(f.calls_offered)            AS calls_offered,
           SUM(f.calls_forecast_service)   AS calls_forecast_service,
           SUM(f.calls_answered_in_target) AS answered_in_target,
           SUM(f.handle_hours)             AS handle_hours,
           SUM(f.ready_hours)              AS ready_hours,
           SUM(f.base_hours)               AS base_hours,
           SUM(f.bridge_gap_h)             AS gap_hours,
           COUNT(*)                        AS working_days
    FROM wfm.fact_daily f
    JOIN wfm.dim_date dd ON dd.date = f.date
    GROUP BY dd.week_start
)
SELECT week_start, working_days, calls_offered, calls_forecast_service,
       answered_in_target / calls_offered                    AS service_level,
       handle_hours / (handle_hours + ready_hours)           AS occupancy,
       (handle_hours + ready_hours) / base_hours             AS availability,
       gap_hours,
       LAG(answered_in_target / calls_offered) OVER (ORDER BY week_start) AS service_level_prior_week,
       LAG(calls_offered) OVER (ORDER BY week_start)                      AS calls_prior_week
FROM w;

-- Page 4. Backlog recovery at the latest date, per queue.
-- Days to recover = (open - safe level) / (recent closed - recent incoming). NULL means no recovery at current rates.
DROP VIEW IF EXISTS wfm.v_backlog_recovery;
CREATE VIEW wfm.v_backlog_recovery AS
WITH r AS (
    SELECT b.*,
           AVG(incoming) OVER (PARTITION BY queue_id ORDER BY date ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) AS incoming_10d,
           AVG(closed)   OVER (PARTITION BY queue_id ORDER BY date ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) AS closed_10d,
           ROW_NUMBER()  OVER (PARTITION BY queue_id ORDER BY date DESC) AS rn
    FROM wfm.fact_backlog_daily b
)
SELECT r.queue_id, r.date AS as_of_date, r.open_end, r.plan_open_end, r.plan_version, r.safe_level,
       r.open_breaching_sla, r.incoming_10d, r.closed_10d,
       r.closed_10d - r.incoming_10d AS net_clearance_per_day,
       CASE WHEN r.open_end <= r.safe_level THEN 0
            WHEN r.closed_10d - r.incoming_10d <= 0 THEN NULL
            ELSE (r.open_end - r.safe_level) / (r.closed_10d - r.incoming_10d) END AS working_days_to_recover,
       CASE WHEN r.closed_10d - r.incoming_10d <= 0 THEN NULL
            ELSE (r.open_end - r.plan_open_end) / (r.closed_10d - r.incoming_10d) END AS flight_path_slip_days,
       q.cases_per_fte_day, q.fte
FROM r
JOIN wfm.dim_queue q ON q.queue_id = r.queue_id
WHERE r.rn = 1;

-- Page 4. Back-office SLA completion by week, queue and channel.
-- Same-day completions count as day 1 and stay in the denominator. SLA clock starts the working day after receipt.
DROP VIEW IF EXISTS wfm.v_bo_sla_weekly;
CREATE VIEW wfm.v_bo_sla_weekly AS
SELECT dd.week_start, c.queue_id, c.channel,
       SUM(c.completed)                                          AS completed,
       SUM(CASE WHEN c.within_sla = 1 THEN c.completed ELSE 0 END) AS completed_within_sla,
       SUM(CASE WHEN c.within_sla = 1 THEN c.completed ELSE 0 END) / SUM(c.completed) AS pct_within_sla
FROM wfm.fact_bo_completions c
JOIN wfm.dim_date dd ON dd.date = c.date
GROUP BY dd.week_start, c.queue_id, c.channel;
