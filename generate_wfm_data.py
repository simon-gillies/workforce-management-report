#!/usr/bin/env python3
"""
WFM portfolio project - data generator.

Builds a small, fully synthetic workforce management dataset on top of real
call-arrival patterns (fpp3::bank_calls) when a CSV export is supplied, and on a
clearly labelled synthetic arrival profile when it is not.

USAGE
    python generate_wfm_data.py                       # uses data/bank_calls.csv if present
    python generate_wfm_data.py --bank-calls path.csv
    python generate_wfm_data.py --out out_dir

To export bank_calls from R (columns DateTime, Calls):
    readr::write_csv(fpp3::bank_calls, "data/bank_calls.csv")

HONESTY RULES
  * Every setting in CONFIG carries a source tag:
      recalled              - from the author's memory of a real contact centre
      recalled (approximate)- recalled, but uncertain
      assumed               - a modelling choice
      placeholder           - a made-up number to be replaced if better data exists
      derived               - calculated from other settings
  * Arrivals are real only if arrival_source = 'bank_calls'. Everything else is synthetic.
  * This is a static extract. Nothing here is real-time.
  * Erlang C is a theoretical floor. It ignores abandonment and intraday variability
    inside an interval, and service level is an expected value, not a simulation.
"""
import argparse
import math
import os
from collections import deque

import numpy as np
import pandas as pd
from scipy.optimize import nnls

# --------------------------------------------------------------------------------------
# CONFIG BLOCK  (key: (value, unit, source_tag, note))
# --------------------------------------------------------------------------------------
CONFIG = {
    # --- run -------------------------------------------------------------------------
    "seed": (42, "", "assumed", "Random seed so runs are repeatable"),
    "window_start": ("2026-02-02", "date", "assumed", "First Monday of the re-dated window (labelled re-mapped)"),
    "reporting_start": ("2026-03-02", "date", "assumed", "First 4 weeks are warm-up for the service forecast"),
    "bank_holidays": ("2026-04-03,2026-04-06,2026-05-04,2026-05-25", "dates", "assumed", "England and Wales bank holidays, centre closed"),
    "synthetic_weeks": (18, "weeks", "assumed", "Length of the fallback arrival profile"),
    # --- opening hours and intervals -------------------------------------------------
    "open_time": ("08:00", "hh:mm", "recalled (approximate)", "Mon to Fri opening"),
    "close_time": ("17:30", "hh:mm", "recalled (approximate)", "Mon to Fri closing"),
    "saturday_open": (False, "bool", "assumed", "Saturday 8:00 to 12:00 recalled but off for v1"),
    "interval_minutes": (30, "min", "assumed", "Modelling grain, 15 or 30. Rolled up from 5-minute data"),
    # --- site and staffing -----------------------------------------------------------
    "desks": (200, "desks", "recalled (approximate)", "Approximate site scale"),
    "phone_share": (0.50, "share", "assumed", "Share of desks on inbound phones"),
    "outbound_fte": (10, "FTE", "assumed", "Proactive outbound team"),
    "paid_hours_day": (7.0, "hours", "recalled", "35 hour week, 7 paid hours a day"),
    "shift_span_hours": (8.0, "hours", "recalled", "Example shift 8:00 to 16:00"),
    "lunch_minutes": (60, "min", "recalled", "Unpaid lunch"),
    "shift_starts": ("08:00,08:30,09:00,09:30", "hh:mm", "assumed", "Staggered starts, only 8 to 4 is recalled"),
    "lunch_offsets_hours": ("3.0,3.5,4.0,4.5", "hours after start", "assumed", "Each shift's lunches are spread evenly across these slots"),
    # --- shrinkage (share of base hours) ---------------------------------------------
    "breaks_hours_day": (1.0, "hours", "recalled", "Screen and comfort breaks, inside paid hours"),
    "training_hours_week": (2.0, "hours", "placeholder", "Planned training"),
    "meetings_hours_week": (1.0, "hours", "placeholder", "Team meetings"),
    "planned_away_share": (0.10, "share", "placeholder", "Annual leave and planned absence"),
    "unplanned_away_share": (0.04, "share", "placeholder", "Sickness and unplanned absence"),
    "briefing_hours": (0.25, "hours", "recalled", "15 minute huddle on event days"),
    # --- service targets -------------------------------------------------------------
    "target_sl": (0.80, "share", "assumed", "Default service level target"),
    "target_sl_seconds": (30, "sec", "assumed", "Answer within 30 seconds"),
    "tight_sl": (0.95, "share", "recalled (approximate)", "Tight scenario, about 95 percent"),
    "tight_sl_seconds": (15, "sec", "recalled (approximate)", "Within about 15 seconds"),
    "occupancy_floor": (0.70, "share", "placeholder", "Sustainability band floor"),
    "occupancy_ceiling": (0.85, "share", "placeholder", "Sustainability band ceiling"),
    "occupancy_event_allowance": (0.05, "share", "placeholder", "Extra headroom allowed on event days"),
    "planning_occupancy": (0.82, "share", "assumed", "Occupancy used by the rule-of-thumb base staffing model"),
    # --- call types ------------------------------------------------------------------
    "aht_quote": (300, "sec", "placeholder", "Quote calls"),
    "aht_servicing": (370, "sec", "assumed", "Servicing, borrowed from a public Tableau example, not recalled"),
    "aht_manual": (520, "sec", "placeholder", "Manually administered"),
    "mix_quote": (0.30, "share", "placeholder", ""),
    "mix_servicing": (0.55, "share", "placeholder", ""),
    "mix_manual": (0.15, "share", "placeholder", ""),
    "task_prob_quote": (0.10, "prob", "placeholder", "Chance a call creates a back-office task"),
    "task_prob_servicing": (0.20, "prob", "placeholder", ""),
    "task_prob_manual": (0.80, "prob", "placeholder", ""),
    "aht_noise_sd": (0.04, "share", "assumed", "Interval level AHT noise"),
    "target_plan_occupancy": (0.72, "share", "assumed", "Calibrates call volume scale at planned availability"),
    # --- forecasts -------------------------------------------------------------------
    "financial_bias": (0.03, "share", "placeholder", "Long-range forecast bias"),
    "financial_baseline_weeks": (4, "weeks", "assumed", "Long-range forecast uses the first weeks as its baseline"),
    "service_lookback_weeks": (4, "weeks", "assumed", "Short-range forecast uses same weekday, last 4 weeks"),
    # --- overtime --------------------------------------------------------------------
    "overtime_cap_share": (0.05, "share", "placeholder", "Maximum overtime as share of base hours"),
    "overtime_take_up": (0.80, "share", "placeholder", "Share of forecast shortfall covered"),
    # --- back office -----------------------------------------------------------------
    "bo_task_hours_servicing": (0.25, "hours", "placeholder", "Average back-office handling time"),
    "bo_task_hours_manual": (0.50, "hours", "placeholder", ""),
    "bo_occupancy": (0.85, "share", "assumed", "Back-office utilisation"),
    "bo_capacity_ratio": (1.15, "ratio", "assumed", "Capacity as a multiple of average incoming"),
    "bo_sla_days": (5, "working days", "placeholder", "Task SLA"),
    "bo_safe_days": (1.5, "days of work", "assumed", "Safe backlog level"),
    "bo_same_day_share": (0.40, "share", "assumed", "Share of today's arrivals that can be closed today"),
    "bo_oldest_first_share": (0.80, "share", "assumed", "Share of closures taken oldest first, the rest newest first"),
    "bo_sla_clock_start": ("next working day after receipt", "", "recalled", "Day 1 of the SLA is the working day after receipt"),
    "bo_same_day_counts_as_day1": (True, "bool", "recalled", "Work completed on the day of receipt counts as day 1, within SLA"),
    "bo_handling_same_all_channels": (True, "bool", "assumed", "Handling time depends on queue, not channel"),
    # --- post (scanned and indexed by an outsourced provider) --------------------------
    "post_process": ("outsourced scan and index, linked to policy or client", "", "recalled", "Viewable on the system once indexed"),
    "post_lag_working_days": (1, "working days", "recalled", "Indexed today, batch uploaded overnight, in the queue at start of next working day"),
    "post_daily_items": (300, "items", "placeholder", "Post received per working day"),
    "post_monday_factor": (1.30, "x", "placeholder", "Heavier post after the weekend"),
    "post_share_servicing": (0.60, "share", "placeholder", "Rest goes to manual admin"),
    "post_mailer_return_lag_days": (7, "working days", "placeholder", "Returned forms after a mailer"),
    "post_mailer_return_size": (0.60, "share", "placeholder", "Uplift on post at the peak of the return wave"),
    "supplier_delay_receipt_date": ("2026-04-21", "date", "assumed", "One batch held by the scanning supplier for an extra day"),
    "supplier_delay_days": (1, "working days", "assumed", ""),
    "sla_from_original_receipt": (True, "bool", "assumed", "A held batch keeps its original receipt date for SLA"),
    # --- online (email, secure messages, web forms) ------------------------------------
    "online_daily_items": (200, "items", "placeholder", "Online requests per working day"),
    "online_nonworking_day_factor": (0.40, "x", "placeholder", "Weekend and bank holiday volume vs a working day, lands next working day"),
    "online_share_servicing": (0.80, "share", "placeholder", "Rest goes to manual admin"),
    "online_outage_size": (0.50, "x", "placeholder", "Online uplift relative to the unplanned event's call uplift"),
    # --- outbound --------------------------------------------------------------------
    "outbound_aht": (420, "sec", "placeholder", ""),
    "outbound_occupancy": (0.75, "share", "assumed", ""),
    "outbound_deferrable_share": (0.50, "share", "assumed", "Share of outbound hours that can be loaned"),
    # --- loans -----------------------------------------------------------------------
    "loan_from": ("OUTBOUND", "queue", "assumed", "Illustrative decision"),
    "loan_to": ("BO_MANUAL", "queue", "assumed", ""),
    "loan_fte": (5.0, "FTE", "assumed", "Within outbound deferrable cap (10 FTE x 50%)"),
    "loan_start_offset_days": (3, "working days", "assumed", "After the unplanned event starts"),
    "loan_days": (15, "working days", "assumed", ""),
}

# Events. Sizes are placeholders. Decay is front-loaded (agreed, assumed).
#   shape 'decay': uplift = size * 0.5 ** (k / half_life) for k = 0..tail_days working days after the start
#   shape 'ramp' : uplift builds linearly over lead_days up to the peak date, then falls away
EVENTS = [
    dict(event_id="E1", name="Tax year end", type="seasonal", date="2026-04-02", shape="ramp",
         lead_days=10, tail_days=1, half_life=0, vol=0.25, aht=0.03, task_servicing=0.20, task_manual=0.30,
         mix_to="servicing", mix_amount=0.03, known_financial=1, known_service=1, briefing_offset=-10,
         tag="recalled event type, placeholder sizes"),
    dict(event_id="E2", name="Fund rationalisation mailer", type="planned_mailer", date="2026-03-09", shape="decay",
         lead_days=0, tail_days=14, half_life=3, vol=0.30, aht=0.10, task_servicing=0.60, task_manual=0.10,
         mix_to="servicing", mix_amount=0.10, known_financial=0, known_service=1, briefing_offset=0,
         tag="recalled event type, placeholder sizes"),
    dict(event_id="E3", name="Unplanned system outage", type="unplanned", date="2026-05-12", shape="decay",
         lead_days=0, tail_days=10, half_life=2, vol=0.35, aht=0.08, task_servicing=0.20, task_manual=1.4,
         mix_to="manual", mix_amount=0.05, known_financial=0, known_service=0, briefing_offset=1,
         tag="assumed"),
]

CALL_TYPES = ["quote", "servicing", "manual"]
QUEUES = ["BO_SERVICING", "BO_MANUAL"]
TASK_QUEUE = {"quote": "BO_SERVICING", "servicing": "BO_SERVICING", "manual": "BO_MANUAL"}


def cfg(key):
    return CONFIG[key][0]


# --------------------------------------------------------------------------------------
# Erlang C helpers
# --------------------------------------------------------------------------------------
def erlang_c(n, a):
    if n <= a:
        return 1.0
    b = 1.0
    for k in range(1, int(n) + 1):
        b = a * b / (k + a * b)
    return b / (1.0 - (a / n) * (1.0 - b))


def sl_int(n, a, aht, t):
    if n <= 0 or n <= a:
        return 0.0
    return max(0.0, min(1.0, 1.0 - erlang_c(n, a) * math.exp(-(n - a) * t / aht)))


def sl_frac(n, a, aht, t):
    """Service level for a fractional number of agents, interpolating between integers."""
    if a <= 0:
        return 1.0
    lo = int(math.floor(n))
    w = n - lo
    return (1 - w) * sl_int(lo, a, aht, t) + w * sl_int(lo + 1, a, aht, t)


def need_agents(a, aht, t, target):
    if a <= 0:
        return 0
    n = int(a) + 1
    while sl_int(n, a, aht, t) < target:
        n += 1
    return n


# --------------------------------------------------------------------------------------
# Arrivals
# --------------------------------------------------------------------------------------
def load_arrivals(path, rng):
    """Return (DataFrame[ts, calls] at 5 minutes, source label)."""
    if path and os.path.exists(path):
        raw = pd.read_csv(path)
        cols = {c.lower(): c for c in raw.columns}
        tcol, ccol = cols.get("datetime"), cols.get("calls")
        if tcol is None or ccol is None:
            raise SystemExit("bank_calls.csv needs columns DateTime and Calls")
        df = pd.DataFrame({"ts": pd.to_datetime(raw[tcol]).dt.tz_localize(None), "calls": raw[ccol].astype(float)})
        return df.sort_values("ts").reset_index(drop=True), "bank_calls"

    # Fallback. Synthetic double-peaked weekday profile, labelled as such.
    weeks = int(cfg("synthetic_weeks"))
    start = pd.Timestamp("2003-03-31")  # a Monday
    rows = []
    wk_factor = {0: 1.15, 1: 1.02, 2: 0.98, 3: 0.95, 4: 0.90}
    for d in range(weeks * 7):
        day = start + pd.Timedelta(days=d)
        if day.weekday() > 4:
            continue
        trend = 1.0 + 0.002 * d
        for m in range(8 * 60, 17 * 60 + 30, 5):
            h = m / 60.0
            shape = 0.55 + 0.9 * math.exp(-((h - 10.5) ** 2) / 2.2) + 0.7 * math.exp(-((h - 14.5) ** 2) / 3.0)
            lam = 14.0 * shape * wk_factor[day.weekday()] * trend
            rows.append((day + pd.Timedelta(minutes=m), float(rng.poisson(lam))))
    return pd.DataFrame(rows, columns=["ts", "calls"]), "synthetic_fallback"


def redate(df):
    """Map original dates to Feb to May 2026 keeping weekday and week alignment (Monday to Monday)."""
    df = df.copy()
    df["orig_date"] = df["ts"].dt.normalize()
    first_monday = df.loc[df["orig_date"].dt.weekday == 0, "orig_date"].min()
    df = df[df["orig_date"] >= first_monday].copy()
    weeks = ((df["orig_date"] - first_monday).dt.days // 7).astype(int)
    new_start = pd.Timestamp(cfg("window_start"))
    df["date"] = new_start + pd.to_timedelta(weeks * 7 + df["orig_date"].dt.weekday, unit="D")
    df["tod_min"] = df["ts"].dt.hour * 60 + df["ts"].dt.minute
    hol = {pd.Timestamp(x) for x in cfg("bank_holidays").split(",")}
    df = df[~df["date"].isin(hol) & (df["date"].dt.weekday <= 4)]
    return df


def hhmm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


# --------------------------------------------------------------------------------------
# Events
# --------------------------------------------------------------------------------------
def event_shapes(dates):
    """Return per-event arrays of shape values on each business day, plus briefing flags."""
    idx = {d: i for i, d in enumerate(dates)}
    n = len(dates)

    def first_on_or_after(dstr):
        d = pd.Timestamp(dstr)
        for dd in dates:
            if dd >= d:
                return idx[dd]
        return n - 1

    out = []
    for ev in EVENTS:
        k0 = first_on_or_after(ev["date"])
        sh = np.zeros(n)
        for i in range(n):
            k = i - k0
            if ev["shape"] == "decay":
                if 0 <= k <= ev["tail_days"]:
                    sh[i] = 0.5 ** (k / ev["half_life"])
            else:
                if -ev["lead_days"] <= k <= 0:
                    sh[i] = (k + ev["lead_days"]) / max(ev["lead_days"], 1)
                elif 0 < k <= ev["tail_days"]:
                    sh[i] = 0.5 ** k
        brief = np.zeros(n)
        kb = k0 + ev["briefing_offset"]
        if 0 <= kb < n:
            brief[kb] = 1
        out.append((ev, sh, brief, k0))
    return out


# --------------------------------------------------------------------------------------
# Main build
# --------------------------------------------------------------------------------------
def build(bank_calls_path, out_dir):
    rng = np.random.default_rng(cfg("seed"))
    os.makedirs(out_dir, exist_ok=True)
    step = int(cfg("interval_minutes"))
    step_h = step / 60.0
    step_s = step * 60.0
    open_m, close_m = hhmm(cfg("open_time")), hhmm(cfg("close_time"))
    paid_h = cfg("paid_hours_day")

    # ---- arrivals -> intervals -----------------------------------------------------
    raw, source = load_arrivals(bank_calls_path, rng)
    df = redate(raw)
    df = df[(df["tod_min"] >= open_m) & (df["tod_min"] < close_m)].copy()
    df["tod_int"] = (df["tod_min"] // step) * step
    base = df.groupby(["date", "tod_int"], as_index=False)["calls"].sum()
    dates = sorted(base["date"].unique())
    dates = [pd.Timestamp(d) for d in dates]
    n_days = len(dates)
    slots = list(range(open_m, close_m, step))
    n_slots = len(slots)
    piv = base.pivot(index="date", columns="tod_int", values="calls").reindex(index=dates, columns=slots).fillna(0.0)
    arr = piv.to_numpy()                       # n_days x n_slots, original scale

    # Weekday effect check (before any multiplier)
    wd = pd.Series(arr.sum(axis=1), index=dates)
    wk_eff = wd.groupby(wd.index.weekday).mean()
    pd.DataFrame({"weekday": ["Mon", "Tue", "Wed", "Thu", "Fri"],
                  "mean_daily_calls_original_scale": wk_eff.reindex(range(5)).values,
                  "index_vs_mean": (wk_eff / wk_eff.mean()).reindex(range(5)).values}
                 ).to_csv(os.path.join(out_dir, "qa_weekday_effect.csv"), index=False)

    # ---- derived settings and scale calibration -----------------------------------
    s_breaks = cfg("breaks_hours_day") / paid_h
    s_train = cfg("training_hours_week") / (5 * paid_h)
    s_meet = cfg("meetings_hours_week") / (5 * paid_h)
    s_plan = s_breaks + s_train + s_meet
    a_plan = cfg("planned_away_share") + cfg("unplanned_away_share")
    avail_plan = 1.0 - s_plan - a_plan
    phone_fte = cfg("desks") * cfg("phone_share")
    base_hours_day = phone_fte * paid_h
    mix = np.array([cfg("mix_quote"), cfg("mix_servicing"), cfg("mix_manual")])
    aht_t = np.array([cfg("aht_quote"), cfg("aht_servicing"), cfg("aht_manual")], dtype=float)
    ptask = np.array([cfg("task_prob_quote"), cfg("task_prob_servicing"), cfg("task_prob_manual")])
    aht_mean = float((mix * aht_t).sum())
    target_handle_h = base_hours_day * avail_plan * cfg("target_plan_occupancy")
    target_calls_day = target_handle_h * 3600.0 / aht_mean
    scale = target_calls_day / arr.sum(axis=1).mean()
    base_arr = arr * scale                      # event-free expected arrivals, site scale

    # ---- events ---------------------------------------------------------------------
    evs = event_shapes(dates)
    vol_act = np.ones(n_days); vol_svc = np.ones(n_days); vol_fin = np.ones(n_days)
    aht_act = np.zeros(n_days); aht_svc = np.zeros(n_days); aht_fin = np.zeros(n_days)
    task_up = {q: np.zeros(n_days) for q in QUEUES}
    task_up_svc = {q: np.zeros(n_days) for q in QUEUES}
    mix_shift = np.zeros((n_days, 3))
    briefing = np.zeros(n_days)
    ev_name = [""] * n_days
    for ev, sh, brief, k0 in evs:
        vol_act += ev["vol"] * sh
        aht_act += ev["aht"] * sh
        task_up["BO_SERVICING"] += ev["task_servicing"] * sh
        task_up["BO_MANUAL"] += ev["task_manual"] * sh
        ti = CALL_TYPES.index(ev["mix_to"])
        mix_shift[:, ti] += ev["mix_amount"] * sh
        briefing += brief
        if ev["known_service"]:
            vol_svc += ev["vol"] * sh; aht_svc += ev["aht"] * sh
            task_up_svc["BO_SERVICING"] += ev["task_servicing"] * sh
            task_up_svc["BO_MANUAL"] += ev["task_manual"] * sh
        if ev["known_financial"]:
            vol_fin += ev["vol"] * sh; aht_fin += ev["aht"] * sh
        for i in range(n_days):
            if sh[i] > 0.05:
                ev_name[i] = (ev_name[i] + "; " if ev_name[i] else "") + ev["name"]

    def day_mix(i):
        m = mix.copy()
        for t in range(3):
            if mix_shift[i, t] > 0:
                add = mix_shift[i, t]
                others = [j for j in range(3) if j != t]
                tot = m[others].sum()
                for j in others:
                    m[j] -= add * m[j] / tot
                m[t] += add
        return m

    # ---- actual arrivals and AHT ----------------------------------------------------
    calls_act = np.rint(base_arr * vol_act[:, None])
    mixes = np.array([day_mix(i) for i in range(n_days)])
    aht_base_day = mixes @ aht_t                                 # mix-weighted AHT, no event uplift
    aht_noise = rng.normal(1.0, cfg("aht_noise_sd"), size=(n_days, n_slots))
    aht_act_int = (aht_base_day * (1 + aht_act))[:, None] * aht_noise
    # clean (event-free) AHT history for the service forecast
    aht_hist_day = (np.full(n_days, aht_mean) * rng.normal(1.0, 0.015, n_days)) * np.where(np.arange(n_days) % 5 == 0, 1.02, 1.0)

    # ---- forecasts ------------------------------------------------------------------
    wk = np.array([d.weekday() for d in dates])
    base_wk_n = int(cfg("financial_baseline_weeks"))
    fin_profile = np.zeros((5, n_slots))
    for w in range(5):
        rows = [i for i in range(n_days) if wk[i] == w][:base_wk_n]
        fin_profile[w] = base_arr[rows].mean(axis=0)
    fc_fin = np.array([fin_profile[wk[i]] * (1 + cfg("financial_bias")) * vol_fin[i] for i in range(n_days)])
    fc_svc = np.zeros_like(fc_fin)
    lb = int(cfg("service_lookback_weeks"))
    aht_fc_svc_day = np.zeros(n_days)
    for i in range(n_days):
        prev = [j for j in range(i) if wk[j] == wk[i]][-lb:]
        if prev:
            fc_svc[i] = base_arr[prev].mean(axis=0) * vol_svc[i]
            aht_fc_svc_day[i] = aht_hist_day[prev].mean() * (1 + aht_svc[i])
        else:
            fc_svc[i] = fc_fin[i] / (1 + cfg("financial_bias")) * vol_svc[i] / vol_fin[i]
            aht_fc_svc_day[i] = aht_mean * (1 + aht_svc[i])
    aht_fc_fin_day = aht_mean * (1 + aht_fin)
    fc_svc = np.rint(fc_svc); fc_fin = np.rint(fc_fin)

    # ---- roster (headcount by shift pattern fitted to the long-range average profile)
    starts = [hhmm(x) for x in cfg("shift_starts").split(",")]
    offsets = [int(float(x) * 60) for x in cfg("lunch_offsets_hours").split(",")]
    span = int(cfg("shift_span_hours") * 60)
    lunch_len = int(cfg("lunch_minutes"))
    cover = np.zeros((len(starts), n_slots))
    for s, st in enumerate(starts):
        for k, sl in enumerate(slots):
            if not (st <= sl < st + span):
                continue
            at_lunch = sum(1 for o in offsets if st + o <= sl < st + o + lunch_len) / len(offsets)
            cover[s, k] = 1.0 - at_lunch
    # average required on-phone agents at 80/30 from the long-range profile
    prof = fin_profile.mean(axis=0)
    req_prof = np.array([need_agents(prof[k] * aht_mean / step_s, aht_mean, cfg("target_sl_seconds"), cfg("target_sl")) for k in range(n_slots)], dtype=float)
    target_sched = req_prof / avail_plan
    coef, _ = nnls(cover.T, target_sched)
    coef = coef / coef.sum() * phone_fte
    sched = (coef[:, None] * cover).sum(axis=0)                  # scheduled agents per interval, all days
    head = pd.DataFrame({"shift_start": cfg("shift_starts").split(","),
                         "shift_end": [f"{(st + span) // 60:02d}:{(st + span) % 60:02d}" for st in starts],
                         "lunch_offsets_hours": cfg("lunch_offsets_hours"), "headcount": np.round(coef, 1)})
    head.to_csv(os.path.join(out_dir, "dim_roster.csv"), index=False)
    base_h_day = float(sched.sum() * step_h)

    # ---- daily shrinkage (plan vs actual) -------------------------------------------
    seasonal_away = np.full(n_days, 0.95)
    for i, d in enumerate(dates):
        if pd.Timestamp("2026-03-30") <= d <= pd.Timestamp("2026-04-10"):
            seasonal_away[i] = 1.5
        if pd.Timestamp("2026-05-26") <= d <= pd.Timestamp("2026-05-29"):
            seasonal_away[i] = 1.35
    pa_act = cfg("planned_away_share") * seasonal_away * rng.normal(1.0, 0.05, n_days)
    ua_act = cfg("unplanned_away_share") * rng.lognormal(0.0, 0.35, n_days) * np.where(wk == 0, 1.25, 1.0)
    ua_act = np.clip(ua_act, 0.0, 0.12)
    br_act = s_breaks * rng.normal(1.0, 0.03, n_days)
    event_load = vol_act - 1.0
    tr_act = np.where(event_load > 0.15, 0.0, s_train)            # training paused when busy
    extra = rng.random(n_days) < 0.10
    tr_act = np.where(extra & (tr_act > 0), s_train * 2, tr_act)
    mt_act = s_meet * rng.normal(1.0, 0.10, n_days)
    bf_act = briefing * cfg("briefing_hours") / paid_h
    a_act = pa_act + ua_act
    s_act = br_act + tr_act + mt_act + bf_act

    # ---- interval engine ------------------------------------------------------------
    t_sec, tgt = cfg("target_sl_seconds"), cfg("target_sl")
    t_tight, tgt_tight = cfg("tight_sl_seconds"), cfg("tight_sl")
    ot_cap = cfg("overtime_cap_share") * base_h_day
    rows = []
    daily = []
    for i, d in enumerate(dates):
        # forecast required agents (service forecast) and planning view
        req_fc = np.array([need_agents(fc_svc[i, k] * aht_fc_svc_day[i] / step_s, aht_fc_svc_day[i], t_sec, tgt) for k in range(n_slots)], dtype=float)
        req_fc_tight = np.array([need_agents(fc_svc[i, k] * aht_fc_svc_day[i] / step_s, aht_fc_svc_day[i], t_tight, tgt_tight) for k in range(n_slots)], dtype=float)
        plan_on_phone = sched * (1 - s_plan - a_plan)
        fc_req_h = float(req_fc.sum() * step_h)
        planned_cap_h = float(plan_on_phone.sum() * step_h)
        shortfall_h = fc_req_h - planned_cap_h
        ot_h = 0.0
        if shortfall_h > 0:
            ot_h = min(shortfall_h * cfg("overtime_take_up") * rng.uniform(0.6, 1.0), ot_cap)
        gap_pos = np.clip(req_fc - plan_on_phone, 0, None)
        w = gap_pos / gap_pos.sum() if gap_pos.sum() > 0 else req_fc / max(req_fc.sum(), 1)
        ot_int = ot_h * w / step_h                                # agent equivalents per interval
        on_phone = sched * (1 - s_act[i] - a_act[i]) + ot_int

        d_calls = d_handle = d_ready = d_over = d_ans = 0.0
        d_req_act_h = 0.0
        d_aht_num = 0.0
        for k, sl in enumerate(slots):
            c = calls_act[i, k]
            aht = aht_act_int[i, k]
            A = c * aht / step_s
            N = on_phone[k]
            slv = sl_frac(N, A, t_sec, 0) if False else sl_frac(N, A, aht, t_sec)
            ans = c * slv
            handle_h = c * aht / 3600.0
            hrs = N * step_h
            ready = max(0.0, hrs - handle_h)
            over = max(0.0, handle_h - hrs)
            req_act = need_agents(A, aht, t_sec, tgt)
            req_act_tight = need_agents(A, aht, t_tight, tgt_tight)
            occ = handle_h / (handle_h + ready) if (handle_h + ready) > 0 else 0.0
            rows.append({
                "date": d.date(), "interval_start": f"{sl // 60:02d}:{sl % 60:02d}",
                "calls_offered": c, "calls_forecast_service": fc_svc[i, k], "calls_forecast_financial": fc_fin[i, k],
                "aht_actual_sec": round(aht, 1), "aht_forecast_service_sec": round(aht_fc_svc_day[i], 1),
                "aht_forecast_financial_sec": round(aht_fc_fin_day[i], 1),
                "scheduled_agents": round(sched[k], 2), "planned_on_phone_agents": round(plan_on_phone[k], 2),
                "overtime_agents": round(ot_int[k], 3), "on_phone_agents": round(N, 2),
                "required_agents_forecast_service": req_fc[k], "required_agents_forecast_tight": req_fc_tight[k],
                "required_agents_actual": req_act, "required_agents_actual_tight": req_act_tight,
                "calls_answered_in_target": round(ans, 2), "service_level": round(slv, 4),
                "handle_hours": round(handle_h, 4), "ready_hours": round(ready, 4), "overrun_hours": round(over, 4),
                "occupancy": round(occ, 4),
            })
            d_calls += c; d_handle += handle_h; d_ready += ready; d_over += over; d_ans += ans
            d_req_act_h += req_act * step_h
            d_aht_num += c * aht
        fc_calls = float(fc_svc[i].sum())
        aht_fc_avg = aht_fc_svc_day[i]
        po = cfg("planning_occupancy")
        fc_workload = fc_calls * aht_fc_avg / 3600.0
        act_workload = d_aht_num / 3600.0
        fc_required_base = fc_workload / po
        d_vol = (d_calls - fc_calls) * aht_fc_avg / 3600.0 / po
        d_aht = d_calls * ((d_aht_num / max(d_calls, 1)) - aht_fc_avg) / 3600.0 / po
        act_required_base = act_workload / po
        d_eff = d_req_act_h - act_required_base
        cap_fc = base_h_day * (1 - s_plan - a_plan)
        d_away = -base_h_day * (a_act[i] - a_plan)
        d_shr = -base_h_day * (s_act[i] - s_plan)
        cap_act = float((on_phone.sum()) * step_h)
        fte_conv = paid_h * avail_plan
        avail_act = (d_handle + d_ready) / base_h_day
        daily.append({
            "date": d.date(), "event_active": ev_name[i],
            "calls_offered": d_calls, "calls_forecast_service": fc_calls, "calls_forecast_financial": float(fc_fin[i].sum()),
            "aht_actual_sec": d_aht_num / max(d_calls, 1), "aht_forecast_service_sec": aht_fc_avg,
            "aht_forecast_financial_sec": aht_fc_fin_day[i],
            "calls_answered_in_target": d_ans, "service_level": d_ans / max(d_calls, 1),
            "handle_hours": d_handle, "ready_hours": d_ready, "overrun_hours": d_over,
            "base_hours": base_h_day, "availability": avail_act, "shrinkage": 1 - avail_act,
            "occupancy": d_handle / max(d_handle + d_ready, 1e-9),
            "breaks_share": br_act[i], "training_share": tr_act[i], "meetings_share": mt_act[i], "briefing_share": bf_act[i],
            "planned_away_share": pa_act[i], "unplanned_away_share": ua_act[i],
            "plan_onsite_shrink_share": s_plan, "plan_away_share": a_plan,
            "overtime_hours": ot_h,
            # left side of the bridge (hours)
            "bridge_forecast_required_h": fc_required_base, "bridge_delta_volume_h": d_vol, "bridge_delta_aht_h": d_aht,
            "bridge_delta_efficiency_h": d_eff, "bridge_actual_required_h": d_req_act_h,
            # right side of the bridge (hours)
            "bridge_forecast_capacity_h": cap_fc, "bridge_delta_overtime_h": ot_h,
            "bridge_delta_time_away_h": d_away, "bridge_delta_onsite_shrink_h": d_shr, "bridge_actual_capacity_h": cap_act,
            "bridge_gap_h": cap_act - d_req_act_h, "fte_hours_conversion": fte_conv,
            "fte_required": d_req_act_h / fte_conv, "fte_staffed": cap_act / fte_conv,
            "fte_over_under": (cap_act - d_req_act_h) / fte_conv,
            "required_hours_tight_scenario": float(sum(r["required_agents_actual_tight"] for r in rows[-n_slots:]) * step_h),
            "in_reporting_window": int(d >= pd.Timestamp(cfg("reporting_start"))),
            "service_forecast_abs_err": abs(d_calls - fc_calls),
            "financial_forecast_abs_err": abs(d_calls - float(fc_fin[i].sum())),
        })
    fact_interval = pd.DataFrame(rows)
    fact_daily = pd.DataFrame(daily)
    fact_daily["service_forecast_beat_financial"] = (fact_daily["service_forecast_abs_err"] < fact_daily["financial_forecast_abs_err"]).astype(int)

    # ---- call-type mix and task outcomes -------------------------------------------
    ct_rows, inc_act = [], {q: np.zeros(n_days) for q in QUEUES}
    inc_plan = {q: np.zeros(n_days) for q in QUEUES}
    for i, d in enumerate(dates):
        total = calls_act[i].sum()
        m_act = mixes[i]
        for t, name in enumerate(CALL_TYPES):
            n_t = int(round(total * m_act[t]))
            tasks_raw = rng.binomial(n_t, ptask[t])
            q = TASK_QUEUE[name]
            inc_act[q][i] += tasks_raw
            ct_rows.append({"date": d.date(), "call_type": name, "calls": n_t, "tasks_created": int(tasks_raw),
                            "one_and_done_calls": n_t - int(tasks_raw)})
        fc_total = fc_svc[i].sum()
        for t, name in enumerate(CALL_TYPES):
            inc_plan[TASK_QUEUE[name]][i] += fc_total * mix[t] * ptask[t]
    fact_calltype = pd.DataFrame(ct_rows)
    for q in QUEUES:
        inc_act[q] = np.rint(inc_act[q] * (1 + task_up[q]))
        inc_plan[q] = np.rint(inc_plan[q] * (1 + task_up_svc[q]))

    # ---- back office ----------------------------------------------------------------
    task_h = {"BO_SERVICING": cfg("bo_task_hours_servicing"), "BO_MANUAL": cfg("bo_task_hours_manual")}
    mean_calls_day = target_calls_day
    phone_rate = {"BO_SERVICING": mean_calls_day * (mix[0] * ptask[0] + mix[1] * ptask[1]),
                  "BO_MANUAL": mean_calls_day * mix[2] * ptask[2]}
    post_split = {"BO_SERVICING": cfg("post_share_servicing"), "BO_MANUAL": 1 - cfg("post_share_servicing")}
    online_split = {"BO_SERVICING": cfg("online_share_servicing"), "BO_MANUAL": 1 - cfg("online_share_servicing")}
    post_mean_day = cfg("post_daily_items") * (4 + cfg("post_monday_factor")) / 5
    online_mean_day = cfg("online_daily_items") * (1 + cfg("online_nonworking_day_factor") * 2 / 5)
    base_task_rate = {q: phone_rate[q] + post_mean_day * post_split[q] + online_mean_day * online_split[q] for q in QUEUES}
    bo_fte = {}
    for q in QUEUES:
        hours_needed = base_task_rate[q] * task_h[q]
        bo_fte[q] = math.ceil(hours_needed / (paid_h * avail_plan * cfg("bo_occupancy")) * cfg("bo_capacity_ratio"))
    outbound_fte = cfg("outbound_fte")

    # event shapes reused for post and online
    sh_by_id = {ev["event_id"]: (ev, sh) for ev, sh, _, _ in evs}
    e2_ev, e2_sh = sh_by_id["E2"]
    e3_ev, e3_sh = sh_by_id["E3"]
    lag_ret = int(cfg("post_mailer_return_lag_days"))
    post_up = np.zeros(n_days)
    post_up[lag_ret:] = cfg("post_mailer_return_size") * e2_sh[:n_days - lag_ret]
    post_up_known = post_up if e2_ev["known_service"] else np.zeros(n_days)
    online_up = cfg("online_outage_size") * e3_ev["vol"] * e3_sh
    online_up_known = online_up if e3_ev["known_service"] else np.zeros(n_days)

    # post receipts by working day and landing day (index of next working day, plus any supplier delay)
    lag = int(cfg("post_lag_working_days"))
    delay_r = None
    if cfg("supplier_delay_receipt_date"):
        dd = pd.Timestamp(cfg("supplier_delay_receipt_date"))
        delay_r = next((k for k, x in enumerate(dates) if x == dd), None)
    gap_days = np.array([0] + [(dates[k] - dates[k - 1]).days - 1 for k in range(1, n_days)])
    after_closure = np.array([1.0] + [cfg("post_monday_factor") if gap_days[k] > 0 else 1.0 for k in range(1, n_days)])
    post_rec_exp = cfg("post_daily_items") * after_closure                  # event-free expected receipts
    post_rec_act = np.rint(post_rec_exp * (1 + post_up) * rng.normal(1.0, 0.06, n_days))
    online_day_exp = cfg("online_daily_items") * np.ones(n_days)
    online_ooh_exp = cfg("online_daily_items") * cfg("online_nonworking_day_factor") * gap_days
    online_day_act = np.rint(online_day_exp * (1 + online_up) * rng.normal(1.0, 0.06, n_days))
    online_ooh_act = np.rint(online_ooh_exp * rng.normal(1.0, 0.06, n_days))

    def post_landing(r, delayed=True):
        k = r + lag + (int(cfg("supplier_delay_days")) if (delayed and r == delay_r) else 0)
        return k if k < n_days else None

    # loan ledger (illustrative decision, assumed)
    e3_start = [e for e in evs if e[0]["event_id"] == "E3"][0][3]
    ls = min(e3_start + int(cfg("loan_start_offset_days")), n_days - 1)
    le = min(ls + int(cfg("loan_days")), n_days)
    loan_in = {q: np.zeros(n_days) for q in QUEUES}
    loan_out = np.zeros(n_days)
    loan_in[cfg("loan_to")][ls:le] = cfg("loan_fte")
    loan_out[ls:le] = cfg("loan_fte")
    ledger = pd.DataFrame([{"loan_id": "L1", "from_queue": cfg("loan_from"), "to_queue": cfg("loan_to"),
                            "fte": cfg("loan_fte"), "start_date": dates[ls].date(), "end_date": dates[le - 1].date(),
                            "reason": "Clear manual-admin backlog after unplanned outage", "source_tag": "assumed"}])

    sla = int(cfg("bo_sla_days"))
    sds = cfg("bo_same_day_share")
    occ_bo = cfg("bo_occupancy")
    ofs = cfg("bo_oldest_first_share")

    def comp_band(age):
        if age <= 1: return "day_1"
        if age <= 3: return "day_2_3"
        if age <= sla: return f"day_4_{sla}"
        if age <= 10: return f"day_{sla + 1}_10"
        return "day_11_plus"

    bo_rows, comp_rows, snap_rows = [], [], []
    for q in QUEUES:
        safe = base_task_rate[q] * cfg("bo_safe_days")
        open0 = base_task_rate[q] * (1 - sds)
        cap_plan_base = bo_fte[q] * paid_h * (1 - s_plan - a_plan) * occ_bo / task_h[q]
        # post landing arrays (actual with supplier delay, plan without)
        post_land_act = np.zeros(n_days); post_land_plan = np.zeros(n_days); post_land_full = np.zeros(n_days)
        post_rcpt_of = {}
        for r in range(n_days):
            k = post_landing(r, True)
            if k is not None:
                post_land_act[k] += post_rec_act[r] * post_split[q]
                post_rcpt_of.setdefault(k, []).append(r)
            k2 = post_landing(r, False)
            if k2 is not None:
                post_land_plan[k2] += post_rec_exp[r] * (1 + post_up_known[r]) * post_split[q]
                post_land_full[k2] += post_rec_exp[r] * (1 + post_up[r]) * post_split[q]
        cohorts = [[-1, "OPENING", open0, open0]]          # receipt index, channel, count, workable today
        open_p = open0
        orig_p = open0                                     # original plan, carried on after any re-baseline
        plan_version = "original"
        for i, d in enumerate(dates):
            if q == cfg("loan_to") and i == ls:
                open_p = sum(c[2] for c in cohorts)
                plan_version = "rebaselined at loan decision"
            rebased = plan_version != "original"
            # ---- original plan snapshot (no unplanned event, no loan) ----
            on_day_o = online_day_exp[i] * (1 + online_up_known[i]) * online_split[q]
            on_ooh_o = online_ooh_exp[i] * online_split[q]
            orig_in = inc_plan[q][i] + post_land_plan[i] + on_day_o + on_ooh_o
            workable_o = orig_p + post_land_plan[i] + on_ooh_o + (inc_plan[q][i] + on_day_o) * sds
            orig_p = orig_p + orig_in - min(cap_plan_base, workable_o)
            snap_rows.append({"date": d.date(), "queue_id": q, "plan_version": "original", "snapshot_date": dates[0].date(),
                              "incoming_forecast": round(orig_in, 1), "capacity_plan": round(cap_plan_base, 1),
                              "plan_open_end": round(orig_p, 1)})
            # ---- plan in force (flight path) ----
            cap_plan = cap_plan_base + (loan_in[q][i] * paid_h * (1 - s_plan - a_plan) * occ_bo / task_h[q] if rebased else 0.0)
            ph_p = (inc_plan[q][i] / (1 + task_up_svc[q][i]) * (1 + task_up[q][i])) if rebased else inc_plan[q][i]
            po_p = post_land_full[i] if rebased else post_land_plan[i]
            on_up_p = online_up[i] if rebased else online_up_known[i]
            on_day_p = online_day_exp[i] * (1 + on_up_p) * online_split[q]
            on_ooh_p = online_ooh_exp[i] * online_split[q]
            plan_in = ph_p + po_p + on_day_p + on_ooh_p
            workable_p = open_p + po_p + on_ooh_p + (ph_p + on_day_p) * sds
            open_p = open_p + plan_in - min(cap_plan, workable_p)
            if rebased:
                snap_rows.append({"date": d.date(), "queue_id": q, "plan_version": plan_version, "snapshot_date": dates[ls].date(),
                                  "incoming_forecast": round(plan_in, 1), "capacity_plan": round(cap_plan, 1),
                                  "plan_open_end": round(open_p, 1)})

            # ---- actual ----
            ph = inc_act[q][i]
            po = post_land_act[i]
            on_day = online_day_act[i] * online_split[q]
            on_ooh = online_ooh_act[i] * online_split[q]
            for r in post_rcpt_of.get(i, []):                  # start of day: post batch (full day workable)
                cnt = post_rec_act[r] * post_split[q]
                rr = r if cfg("sla_from_original_receipt") else i - lag
                cohorts.append([rr, "POST", cnt, cnt])
            if on_ooh > 0:
                cohorts.append([i, "ONLINE", on_ooh, on_ooh])  # out-of-hours items count as received today
            cohorts.append([i, "PHONE", ph, ph * sds])         # intraday arrivals, only part workable today
            cohorts.append([i, "ONLINE", on_day, on_day * sds])
            cohorts.sort(key=lambda c: c[0])
            cap_act = (bo_fte[q] + loan_in[q][i]) * paid_h * (1 - s_act[i] - a_act[i]) * occ_bo / task_h[q]
            cap_act *= rng.normal(1.0, 0.03)
            closed = min(cap_act, sum(c[3] for c in cohorts))
            done = {}

            def take(order, rem):
                for c in order:
                    if rem <= 1e-9: break
                    t = min(rem, c[3])
                    if t <= 0: continue
                    c[2] -= t; c[3] -= t; rem -= t
                    age = max(1, i - c[0]) if cfg("bo_same_day_counts_as_day1") else (i - c[0])
                    key = (c[1], comp_band(age), age <= sla)
                    done[key] = done.get(key, 0.0) + t
                return rem

            take(cohorts, closed * ofs)
            take(list(reversed(cohorts)), closed * (1 - ofs))
            cohorts = [[c[0], c[1], c[2], c[2]] for c in cohorts if c[2] > 1e-9]   # all left is workable tomorrow

            ages = {"0_2": 0.0, "3_4": 0.0, f"{sla}_9": 0.0, "10_plus": 0.0}
            breach = 0.0
            for (r, ch, cnt, _) in cohorts:
                age = i - r                                    # SLA days elapsed at end of today
                if age <= 2: ages["0_2"] += cnt
                elif age < sla: ages["3_4"] += cnt
                elif age <= 9: ages[f"{sla}_9"] += cnt
                else: ages["10_plus"] += cnt
                if age >= sla: breach += cnt
            open_end = sum(c[2] for c in cohorts)
            within = sum(v for (ch, b, ok), v in done.items() if ok)
            for (ch, b, ok), v in done.items():
                comp_rows.append({"date": d.date(), "queue_id": q, "channel": ch, "age_band": b,
                                  "within_sla": int(ok), "completed": round(v, 2)})
            bo_rows.append({
                "date": d.date(), "queue_id": q,
                "incoming": round(ph + po + on_day + on_ooh, 1), "incoming_phone": ph, "incoming_post": round(po, 1),
                "incoming_online": round(on_day + on_ooh, 1), "post_received": round(post_rec_act[i] * post_split[q], 1),
                "incoming_forecast": round(plan_in, 1),
                "capacity_cases": round(cap_act, 1), "closed": round(closed, 1),
                "completed_within_sla": round(within, 1),
                "pct_completed_within_sla": round(within / closed, 4) if closed > 0 else None,
                "open_end": round(open_end, 1), "plan_open_end": round(open_p, 1), "plan_version": plan_version,
                "safe_level": round(safe, 1),
                "open_age_0_2": round(ages["0_2"], 1), "open_age_3_4": round(ages["3_4"], 1),
                f"open_age_{sla}_9": round(ages[f"{sla}_9"], 1), "open_age_10_plus": round(ages["10_plus"], 1),
                "open_breaching_sla": round(breach, 1), "loan_in_fte": loan_in[q][i],
                "supplier_delay_day": int(delay_r is not None and i == post_landing(delay_r, True)),
            })
    fact_backlog = pd.DataFrame(bo_rows)
    fact_plan_snapshot = pd.DataFrame(snap_rows)
    fact_completions = pd.DataFrame(comp_rows).groupby(
        ["date", "queue_id", "channel", "age_band", "within_sla"], as_index=False)["completed"].sum()

    # ---- outbound -------------------------------------------------------------------
    ob = []
    per_fte_contacts = paid_h * cfg("outbound_occupancy") * 3600.0 / cfg("outbound_aht")
    for i, d in enumerate(dates):
        planned = outbound_fte * (1 - s_plan - a_plan) * per_fte_contacts
        capacity = outbound_fte * (1 - s_act[i] - a_act[i]) * per_fte_contacts
        deferred = loan_out[i] * (1 - s_act[i] - a_act[i]) * per_fte_contacts
        ob.append({"date": d.date(), "planned_contacts": round(planned), "capacity_contacts": round(capacity),
                   "deferred_contacts": round(deferred), "made_contacts": round(capacity - deferred),
                   "loan_out_fte": loan_out[i]})
    fact_outbound = pd.DataFrame(ob)

    # ---- dimensions -----------------------------------------------------------------
    dim_date = pd.DataFrame({
        "date": [d.date() for d in dates], "year": [d.year for d in dates], "month": [d.month for d in dates],
        "month_name": [d.strftime("%b") for d in dates],
        "week_start": [(d - pd.Timedelta(days=d.weekday())).date() for d in dates],
        "weekday": [d.strftime("%a") for d in dates], "date_remapped": 1,
        "in_reporting_window": [int(d >= pd.Timestamp(cfg("reporting_start"))) for d in dates],
        "event_active": ev_name,
    })
    dim_event = pd.DataFrame([{k: v for k, v in e.items()} for e in EVENTS])
    dim_calltype = pd.DataFrame({"call_type": CALL_TYPES, "share": mix, "aht_sec": aht_t, "task_probability": ptask,
                                 "one_and_done_probability": 1 - ptask, "task_queue": [TASK_QUEUE[c] for c in CALL_TYPES],
                                 "source_tag": "placeholder"})
    dim_queue = pd.DataFrame([
        {"queue_id": "INBOUND", "area": "Inbound calls", "unit": "calls", "fte": phone_fte, "target": "80% in 30s",
         "task_hours": np.nan, "safe_level": np.nan, "sla_days": np.nan, "cases_per_fte_day": np.nan},
        {"queue_id": "OUTBOUND", "area": "Proactive outbound", "unit": "contacts", "fte": outbound_fte, "target": "",
         "task_hours": np.nan, "safe_level": np.nan, "sla_days": np.nan,
         "cases_per_fte_day": per_fte_contacts * avail_plan},
    ] + [
        {"queue_id": q, "area": "Back office", "unit": "cases", "fte": bo_fte[q], "target": f"{sla} working days",
         "task_hours": task_h[q], "safe_level": round(base_task_rate[q] * cfg("bo_safe_days"), 1), "sla_days": sla,
         "cases_per_fte_day": round(paid_h * avail_plan * cfg("bo_occupancy") / task_h[q], 2)} for q in QUEUES])
    skills = pd.DataFrame([
        ("OUTBOUND", "INBOUND", 1, "assumed", "Protected queue, limited by service level and occupancy ceiling"),
        ("OUTBOUND", "BO_SERVICING", 1, "assumed", ""),
        ("OUTBOUND", "BO_MANUAL", 1, "assumed", "Trained subset only"),
        ("INBOUND", "BO_SERVICING", 1, "assumed", ""),
        ("INBOUND", "BO_MANUAL", 0, "assumed", "Needs back-office skills"),
        ("BO_SERVICING", "INBOUND", 1, "assumed", ""),
        ("BO_MANUAL", "INBOUND", 0, "assumed", ""),
        ("BO_SERVICING", "BO_MANUAL", 0, "assumed", ""),
        ("BO_MANUAL", "BO_SERVICING", 1, "assumed", ""),
        ("INBOUND", "OUTBOUND", 1, "assumed", ""),
        ("BO_SERVICING", "OUTBOUND", 1, "assumed", ""),
        ("BO_MANUAL", "OUTBOUND", 0, "assumed", ""),
    ], columns=["from_queue", "to_queue", "allowed", "source_tag", "note"])
    skills["max_donor_share"] = np.where(skills["from_queue"] == "OUTBOUND", cfg("outbound_deferrable_share"), 0.25)
    qmap = pd.DataFrame({
        "queue_id": ["INBOUND_QUOTE", "INBOUND_SERVICING", "INBOUND_MANUAL", "BO_SERVICING", "BO_MANUAL", "OUTBOUND"],
        "service_forecast_line": ["Inbound quote", "Inbound servicing", "Inbound manual", "BO servicing tasks", "BO manual tasks", "Outbound plan"],
        "financial_forecast_line": ["Inbound total", "Inbound total", "Inbound total", "BO total", "BO total", "Outbound plan"]})
    assumptions = pd.DataFrame([{"key": k, "value": v[0], "unit": v[1], "source_tag": v[2], "note": v[3]} for k, v in CONFIG.items()])
    derived = pd.DataFrame([
        {"key": "scale_factor_to_site", "value": round(scale, 4), "unit": "x", "source_tag": "derived", "note": "bank_calls counts scaled to site size"},
        {"key": "target_calls_per_day", "value": round(target_calls_day, 0), "unit": "calls", "source_tag": "derived", "note": "From phone FTE, planned availability and target occupancy"},
        {"key": "planned_onsite_shrink_share", "value": round(s_plan, 4), "unit": "share", "source_tag": "derived", "note": "Breaks, training, meetings"},
        {"key": "planned_away_total_share", "value": round(a_plan, 4), "unit": "share", "source_tag": "derived", "note": "Planned and unplanned away"},
        {"key": "planned_availability", "value": round(avail_plan, 4), "unit": "share", "source_tag": "derived", "note": ""},
        {"key": "bo_fte_servicing", "value": bo_fte["BO_SERVICING"], "unit": "FTE", "source_tag": "derived", "note": "Sized from capacity ratio"},
        {"key": "bo_fte_manual", "value": bo_fte["BO_MANUAL"], "unit": "FTE", "source_tag": "derived", "note": ""},
        {"key": "fte_total_modelled", "value": phone_fte + outbound_fte + sum(bo_fte.values()), "unit": "FTE", "source_tag": "derived", "note": "Compare with desks"},
        {"key": "one_and_done_share_expected", "value": round(float((mix * (1 - ptask)).sum()), 4), "unit": "share", "source_tag": "derived", "note": "From placeholders"},
    ])
    assumptions = pd.concat([assumptions, derived], ignore_index=True)

    last_date = dates[-1].date()
    footer = ("synthetic assumptions on bank_calls arrivals, static extract to " if source == "bank_calls"
              else "synthetic assumptions and synthetic arrivals (bank_calls not loaded), static extract to ") + str(last_date)
    meta = pd.DataFrame([{"arrival_source": source, "extract_through": last_date, "dates_remapped": 1,
                          "footer_text": footer, "interval_minutes": step, "refresh": "manual"}])

    # ---- write ----------------------------------------------------------------------
    outputs = {"fact_interval": fact_interval, "fact_daily": fact_daily, "fact_calltype": fact_calltype,
               "fact_backlog_daily": fact_backlog, "fact_plan_snapshot": fact_plan_snapshot, "fact_bo_completions": fact_completions, "fact_outbound_daily": fact_outbound, "loan_ledger": ledger,
               "dim_date": dim_date, "dim_event": dim_event, "dim_calltype": dim_calltype, "dim_queue": dim_queue,
               "skills_matrix": skills, "queue_forecast_map": qmap, "dim_assumptions": assumptions, "meta": meta}
    for name, frame in outputs.items():
        frame.to_csv(os.path.join(out_dir, f"{name}.csv"), index=False)

    # ---- QA checks ------------------------------------------------------------------
    chk = []
    fd = fact_daily
    ident = (fd["handle_hours"] / fd["base_hours"] - fd["occupancy"] * fd["availability"]).abs().max()
    chk.append(("handle/base = occupancy x availability (max abs diff)", ident, ident < 1e-9))
    left = (fd["bridge_forecast_required_h"] + fd["bridge_delta_volume_h"] + fd["bridge_delta_aht_h"]
            + fd["bridge_delta_efficiency_h"] - fd["bridge_actual_required_h"]).abs().max()
    chk.append(("bridge left side sums to actual required (max abs diff, h)", left, left < 1e-6))
    right = (fd["bridge_forecast_capacity_h"] + fd["bridge_delta_time_away_h"] + fd["bridge_delta_onsite_shrink_h"]
             + fd["bridge_delta_overtime_h"] - fd["bridge_actual_capacity_h"]).abs().max()
    chk.append(("bridge right side sums to actual capacity (max abs diff, h)", right, right < 1e-6))
    fb = fact_backlog.sort_values(["queue_id", "date"]).copy()
    fb["prev_open"] = fb.groupby("queue_id")["open_end"].shift(1)
    fb = fb.dropna(subset=["prev_open"])
    flow = (fb["prev_open"] + fb["incoming"] - fb["closed"] - fb["open_end"]).abs().max()
    chk.append(("backlog stock-flow: prev open + incoming - closed = open (max abs diff)", flow, flow < 0.5))
    comp_tot = fact_completions.groupby(["date", "queue_id"])["completed"].sum()
    cl = fact_backlog.set_index(["date", "queue_id"])["closed"]
    cdiff = (comp_tot.reindex(cl.index).fillna(0) - cl).abs().max()
    chk.append(("completions by age sum to closed (max abs diff)", cdiff, cdiff < 0.5))
    fbr = fact_backlog[fact_backlog["date"] >= pd.Timestamp(cfg("reporting_start")).date()]
    chk.append(("% completed within SLA, reporting window (informational)",
                fbr["completed_within_sla"].sum() / fbr["closed"].sum(), True))
    chk.append(("modelled FTE vs desks (informational)", phone_fte + outbound_fte + sum(bo_fte.values()), True))
    chk.append(("mean daily service level (reporting window)", fd.loc[fd.in_reporting_window == 1, "service_level"].mean(), True))
    chk.append(("share of days meeting target SL (reporting window)", (fd.loc[fd.in_reporting_window == 1, "service_level"] >= tgt).mean(), True))
    chk.append(("mean daily occupancy", fd["occupancy"].mean(), True))
    chk.append(("mean availability", fd["availability"].mean(), True))
    pd.DataFrame(chk, columns=["check", "value", "pass"]).to_csv(os.path.join(out_dir, "qa_checks.csv"), index=False)
    return outputs, source, chk


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank-calls", default="data/bank_calls.csv")
    ap.add_argument("--out", default="out")
    a = ap.parse_args()
    outs, src, checks = build(a.bank_calls, a.out)
    print(f"arrival_source = {src}")
    for name, frame in outs.items():
        print(f"{name:22s} {len(frame):>7,d} rows")
    print("\nQA")
    for c, v, ok in checks:
        print(f"  [{'ok' if ok else 'FAIL'}] {c}: {v:.4f}" if isinstance(v, float) else f"  [{'ok' if ok else 'FAIL'}] {c}: {v}")
