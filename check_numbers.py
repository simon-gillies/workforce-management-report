#!/usr/bin/env python3
"""
Recalculates the headline numbers in the report, README and deck from the CSVs in out/
and stops with an error if any of them no longer match.

    python check_numbers.py
"""
import pandas as pd

OUT = "out/"
START = "2026-03-02"                      # reporting window starts after the forecast warm-up


def load(name):
    df = pd.read_csv(OUT + name + ".csv")
    return df[df["date"] >= START] if "date" in df else df


kpi, bridge, fa = load("v_daily_kpi"), load("v_bridge_long"), load("v_forecast_accuracy")
itv, bl = load("fact_interval"), load("fact_backlog_daily")
snap = load("fact_plan_snapshot")
bl = bl[bl.queue_id == "BO_MANUAL"].sort_values("date")
rec = load("v_backlog_recovery").set_index("queue_id").loc["BO_MANUAL"]
bars = bridge.groupby("bar").hours.sum()
mape = fa.groupby("forecast_type").calls_abs_pct_error.mean() * 100
won = fa.groupby("forecast_type").beat_other.mean() * 100
g = itv.groupby("interval_start")
gap = g.on_phone_agents.mean() - g.required_agents_actual.mean()
last = bl.iloc[-1]
excess = rec.open_end - rec.safe_level
loan_pace, extra_pace = 5 * rec.cases_per_fte_day, 5 * rec.cases_per_fte_day * 0.8
in_force = bl[bl.plan_version != "original"].set_index("date").plan_open_end
rebased = snap[(snap.queue_id == "BO_MANUAL") & (snap.plan_version != "original")].set_index("date").plan_open_end

checks = [
    ("calls offered", kpi.calls_offered.sum(), 221564, 0),
    ("calls forecast", kpi.calls_forecast_service.sum(), 210972, 0),
    ("service level %", 100 * kpi.calls_answered_in_target.sum() / kpi.calls_offered.sum(), 73.5, 1),
    ("bridge: actual required h", bars["Actual required"], 26835, 0),
    ("bridge: actual capacity h", bars["Actual capacity"], 29193, 0),
    ("bridge: gap h", bars["Result gap"], 2358, 0),
    ("bridge: volume h", bars["Volume"], 1346, 0),
    ("bridge: left side walks to actual required",
     bars["Forecast required"] + bars["Volume"] + bars["AHT"] + bars["Efficiency"] - bars["Actual required"], 0, 3),
    ("service forecast MAPE %", mape["Service"], 4.8, 1),
    ("financial forecast MAPE %", mape["Financial"], 11.4, 1),
    ("service forecast closer, % of days", won["Service"], 89.4, 1),
    ("agents vs need at 13:00", gap["13:00"], -3.4, 1),
    ("agents vs need at 15:30", gap["15:30"], 21.5, 1),
    ("open cases", last.open_end, 2601.5, 1),
    ("peak open cases", bl.open_end.max(), 3181.4, 1),
    ("cases behind plan", last.open_end - last.plan_open_end, 996.7, 1),
    ("cases past SLA", last.open_breaching_sla, 452.9, 1),
    ("closed within SLA %", 100 * bl.completed_within_sla.sum() / bl.closed.sum(), 88.9, 1),
    ("days to safe level, loan kept", excess / rec.net_clearance_per_day, 34.2, 1),
    ("days to safe level, loan returned", excess / (rec.net_clearance_per_day - loan_pace), 121.9, 1),
    ("days to safe level, loan kept and 5 extra FTE at 80%", excess / (rec.net_clearance_per_day + extra_pace), 21.7, 1),
    ("plan snapshot matches the plan in force", (in_force - rebased).abs().max(), 0, 1),
]

failed = 0
for name, value, expected, dp in checks:
    ok = abs(value - expected) <= 0.5 * 10 ** -dp + 1e-6
    failed += not ok
    print(f"[{'ok' if ok else 'FAIL'}] {name}: {value:,.{max(dp, 1)}f} (expected {expected:,})")
raise SystemExit(f"{failed} of {len(checks)} checks failed" if failed else 0)
