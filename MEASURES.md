# DAX measures

All 78 measures in the report, read from the .pbix and grouped by the table they sit in.

## Page 1. Weekly service review

Table `v_daily_kpi`

### Calls offered

```dax
Calls offered =
SUM ( v_daily_kpi[calls_offered] )
```

### Calls forecast

```dax
Calls forecast =
SUM ( v_daily_kpi[calls_forecast_service] )
```

### Volume variance %

```dax
Volume variance % =
DIVIDE ( [Calls offered] - [Calls forecast], [Calls forecast] )
```

### Service level

```dax
Service level =
DIVIDE ( SUM ( v_daily_kpi[calls_answered_in_target] ), [Calls offered] )
```

### SL target

```dax
SL target =
0.8
```

### AHT actual (s)

```dax
AHT actual (s) =
DIVIDE ( SUMX ( v_daily_kpi, v_daily_kpi[calls_offered] * v_daily_kpi[aht_actual_sec] ), [Calls offered] )
```

### AHT forecast (s)

```dax
AHT forecast (s) =
DIVIDE ( SUMX ( v_daily_kpi, v_daily_kpi[calls_forecast_service] * v_daily_kpi[aht_forecast_service_sec] ), [Calls forecast] )
```

### AHT variance %

```dax
AHT variance % =
DIVIDE ( [AHT actual (s)] - [AHT forecast (s)], [AHT forecast (s)] )
```

### Occupancy %

```dax
Occupancy % =
DIVIDE ( SUM ( v_daily_kpi[handle_hours] ), SUM ( v_daily_kpi[handle_hours] ) + SUM ( v_daily_kpi[ready_hours] ) )
```

### Availability %

```dax
Availability % =
DIVIDE ( SUM ( v_daily_kpi[handle_hours] ) + SUM ( v_daily_kpi[ready_hours] ), SUM ( v_daily_kpi[base_hours] ) )
```

### FTE required

```dax
FTE required =
AVERAGE ( v_daily_kpi[fte_required] )
```

### FTE staffed

```dax
FTE staffed =
AVERAGE ( v_daily_kpi[fte_staffed] )
```

### FTE over/under

```dax
FTE over/under =
[FTE staffed] - [FTE required]
```

### SL last month

```dax
SL last month =
CALCULATE ( [Service level], PREVIOUSMONTH ( 'Calendar'[Date] ) )
```

### SL vs last month (pts)

```dax
SL vs last month (pts) =
VAR _prev = [SL last month] RETURN IF ( NOT ISBLANK ( _prev ), [Service level] - _prev )
```

### Footer

```dax
Footer =
SELECTEDVALUE ( meta[footer_text] )
```

### SL label

```dax
SL label =
VAR _d = [SL vs last month (pts)] RETURN "Target " & FORMAT ( [SL target], "0%" ) & IF ( NOT ISBLANK ( _d ), " and " & FORMAT ( _d, "+0.0%;-0.0%" ) & " vs last month" )
```

### FTE label

```dax
FTE label =
IF ( [FTE over/under] >= 0, "Over by ", "Under by " ) & FORMAT ( ABS ( [FTE over/under] ), "0.0" ) & " FTE a day"
```

### Volume label

```dax
Volume label =
FORMAT ( [Calls offered], "#,0" ) & " offered vs " & FORMAT ( [Calls forecast], "#,0" ) & " forecast"
```

### AHT label

```dax
AHT label =
FORMAT ( [AHT actual (s)], "0" ) & "s actual vs " & FORMAT ( [AHT forecast (s)], "0" ) & "s forecast"
```

## Page 2. Weekly hours bridge

Table `v_bridge_long`

### Bridge Hours

```dax
Bridge Hours =
SUM ( v_bridge_long[hours] )
```

### Bridge Step

```dax
Bridge Step =
VAR t = SELECTEDVALUE ( v_bridge_long[bar_type] )
VAR s = SELECTEDVALUE ( v_bridge_long[side] )
RETURN SWITCH ( TRUE (), t = "total", BLANK (), s = "right", -[Bridge Hours], [Bridge Hours] )
```

### Bridge End

```dax
Bridge End =
VAR n = MAX ( v_bridge_long[bar_order] )
VAR isTotal = SELECTEDVALUE ( v_bridge_long[bar_type] ) = "total"
VAR forecastReq =
    CALCULATE ( [Bridge Hours],
        REMOVEFILTERS ( v_bridge_long[bar], v_bridge_long[bar_order], v_bridge_long[side], v_bridge_long[bar_type], v_bridge_long[favourable_when_positive] ),
        v_bridge_long[bar_order] = 1 )
VAR stepsSoFar =
    CALCULATE ( SUMX ( VALUES ( v_bridge_long[bar_order] ), [Bridge Step] ),
        REMOVEFILTERS ( v_bridge_long[bar], v_bridge_long[bar_order], v_bridge_long[side], v_bridge_long[bar_type], v_bridge_long[favourable_when_positive] ),
        v_bridge_long[bar_order] <= n,
        v_bridge_long[bar_type] <> "total" )
RETURN IF ( isTotal, [Bridge Hours], forecastReq + stepsSoFar )
```

### Bridge Start

```dax
Bridge Start =
IF ( SELECTEDVALUE ( v_bridge_long[bar_type] ) = "total", 0, [Bridge End] - [Bridge Step] )
```

### Chart Base

```dax
Chart Base =
MIN ( [Bridge Start], [Bridge End] )
```

### Chart Total

```dax
Chart Total =
IF ( SELECTEDVALUE ( v_bridge_long[bar_type] ) = "total", [Bridge Hours] )
```

### Chart Worse

```dax
Chart Worse =
VAR f = SELECTEDVALUE ( v_bridge_long[favourable_when_positive] )
RETURN IF ( SELECTEDVALUE ( v_bridge_long[bar_type] ) <> "total" && [Bridge Hours] * f < 0, ABS ( [Bridge Step] ) )
```

### Chart Better

```dax
Chart Better =
VAR f = SELECTEDVALUE ( v_bridge_long[favourable_when_positive] )
RETURN IF ( SELECTEDVALUE ( v_bridge_long[bar_type] ) <> "total" && [Bridge Hours] * f > 0, ABS ( [Bridge Step] ) )
```

### Bridge Top Pressure

```dax
Bridge Top Pressure =
VAR tbl =
    CALCULATETABLE (
        ADDCOLUMNS (
            SUMMARIZE ( v_bridge_long, v_bridge_long[bar], v_bridge_long[favourable_when_positive] ),
            "@cost", - [Bridge Hours] * v_bridge_long[favourable_when_positive] ),
        REMOVEFILTERS ( v_bridge_long[bar], v_bridge_long[bar_order], v_bridge_long[side], v_bridge_long[bar_type], v_bridge_long[favourable_when_positive] ),
        v_bridge_long[bar_type] = "delta" )
VAR topRow = TOPN ( 1, tbl, [@cost], DESC )
VAR h = MAXX ( topRow, [@cost] )
RETURN IF ( h > 0, MAXX ( topRow, v_bridge_long[bar] ) & " (" & FORMAT ( h, "#,0" ) & " h)", "None" )
```

## Page 3. Forecast accuracy

Table `v_forecast_accuracy`

### FA Calls Actual

```dax
FA Calls Actual =
SUM ( v_forecast_accuracy[calls_actual] )
```

### FA Calls Forecast

```dax
FA Calls Forecast =
SUM ( v_forecast_accuracy[calls_forecast] )
```

### FA Bias %

```dax
FA Bias % =
DIVIDE ( [FA Calls Forecast] - [FA Calls Actual], [FA Calls Actual] )
```

### FA Calls MAPE %

```dax
FA Calls MAPE % =
AVERAGE ( v_forecast_accuracy[calls_abs_pct_error] )
```

### FA Days More Accurate %

```dax
FA Days More Accurate % =
AVERAGE ( v_forecast_accuracy[beat_other] )
```

### FA AHT MAPE %

```dax
FA AHT MAPE % =
AVERAGE ( v_forecast_accuracy[aht_abs_pct_error] )
```

## Page 3. Half-hour staffing

Table `fact_interval`

### INT Calls Actual Avg

```dax
INT Calls Actual Avg =
AVERAGE ( fact_interval[calls_offered] )
```

### INT Calls Forecast Avg

```dax
INT Calls Forecast Avg =
AVERAGE ( fact_interval[calls_forecast_service] )
```

### INT Bias %

```dax
INT Bias % =
DIVIDE ( SUM ( fact_interval[calls_forecast_service] ) - SUM ( fact_interval[calls_offered] ), SUM ( fact_interval[calls_offered] ) )
```

### INT Agents Required Avg

```dax
INT Agents Required Avg =
AVERAGE ( fact_interval[required_agents_actual] )
```

### INT Agents On Phone Avg

```dax
INT Agents On Phone Avg =
AVERAGE ( fact_interval[on_phone_agents] )
```

### INT Staffing Gap

```dax
INT Staffing Gap =
[INT Agents On Phone Avg] - [INT Agents Required Avg]
```

### INT SL %

```dax
INT SL % =
DIVIDE ( SUM ( fact_interval[calls_answered_in_target] ), SUM ( fact_interval[calls_offered] ) )
```

## Page 4. Backlog Recovery

Table `fact_backlog_daily`

### BL Open Cases

```dax
BL Open Cases =
VAR d = CALCULATE ( MAX ( fact_backlog_daily[date] ) )
RETURN CALCULATE ( SUM ( fact_backlog_daily[open_end] ), fact_backlog_daily[date] = d )
```

### BL Plan Open

```dax
BL Plan Open =
VAR d = CALCULATE ( MAX ( fact_backlog_daily[date] ) )
RETURN CALCULATE ( SUM ( fact_backlog_daily[plan_open_end] ), fact_backlog_daily[date] = d )
```

### BL Gap to Plan

```dax
BL Gap to Plan =
[BL Open Cases] - [BL Plan Open]
```

### BL Breaching SLA

```dax
BL Breaching SLA =
VAR d = CALCULATE ( MAX ( fact_backlog_daily[date] ) )
RETURN CALCULATE ( SUM ( fact_backlog_daily[open_breaching_sla] ), fact_backlog_daily[date] = d )
```

### BL Peak Open

```dax
BL Peak Open =
MAXX ( VALUES ( fact_backlog_daily[date] ), CALCULATE ( SUM ( fact_backlog_daily[open_end] ) ) )
```

### BL Within SLA %

```dax
BL Within SLA % =
DIVIDE ( SUM ( fact_backlog_daily[completed_within_sla] ), SUM ( fact_backlog_daily[closed] ) )
```

### BL Days to Recover

```dax
BL Days to Recover =
SUM ( v_backlog_recovery[working_days_to_recover] )
```

### BL Open Cases Label

```dax
BL Open Cases Label =
FORMAT ( [BL Open Cases], "#,0" )
```

### BL Extract Date

```dax
BL Extract Date =
"Static extract current through " & FORMAT ( CALCULATE ( MAX ( fact_backlog_daily[date] ), ALL ( 'Calendar' ) ), "d mmm yyyy" )
```

### BL Plan Original

```dax
BL Plan Original =
CALCULATE ( SUM ( fact_plan_snapshot[plan_open_end] ), fact_plan_snapshot[plan_version] = "original" )
```

### BL Plan Rebaselined

```dax
BL Plan Rebaselined =
CALCULATE ( SUM ( fact_plan_snapshot[plan_open_end] ), fact_plan_snapshot[plan_version] = "rebaselined at loan decision" )
```

### BL Projected Path

```dax
BL Projected Path =
VAR lastD = CALCULATE ( MAX ( fact_backlog_daily[date] ), ALL ( 'Calendar' ) )
VAR d = MAX ( 'Calendar'[Date] )
VAR startOpen = CALCULATE ( SUM ( fact_backlog_daily[open_end] ), ALL ( 'Calendar' ), fact_backlog_daily[date] = lastD )
VAR safe = CALCULATE ( MAX ( fact_backlog_daily[safe_level] ), ALL ( 'Calendar' ) )
VAR wd = CALCULATE ( COUNTROWS ( 'Calendar' ), ALL ( 'Calendar' ),
    'Calendar'[Date] > lastD, 'Calendar'[Date] <= d, WEEKDAY ( 'Calendar'[Date], 2 ) <= 5)
VAR net = SUM ( v_backlog_recovery[net_clearance_per_day] )
RETURN IF ( d < lastD, BLANK (), MAX ( safe, startOpen - net * wd ) )
```

### BL Excess at Peak

```dax
BL Excess at Peak =
CALCULATE ( [BL Peak Open], ALL ( 'Calendar' ) ) - MAX ( fact_backlog_daily[safe_level] )
```

### BL Band Colour

```dax
BL Band Colour =
VAR t = [BL Jar Total %]
RETURN IF ( t >= MAX ( 'Recovery Band'[Low] ) && t < MAX ( 'Recovery Band'[High] ), "#FFE3DF", "#FFFFFF" )
```

### BL Jar BAU

```dax
BL Jar BAU =
[BL Jar Cleared] - [BL Jar Loan]
```

### BL Jar Cleared

```dax
BL Jar Cleared =
MAX ( 0, CALCULATE ( [BL Peak Open], ALL ( 'Calendar' ) ) - [BL Open Cases] )
```

### BL Jar Loan

```dax
BL Jar Loan =
VAR pk = CALCULATE ( [BL Peak Open], ALL ( 'Calendar' ) )
VAR pkDate = CALCULATE ( MAX ( fact_backlog_daily[date] ), ALL ( 'Calendar' ), fact_backlog_daily[open_end] = pk )
VAR d = CALCULATE ( MAX ( fact_backlog_daily[date] ) )
VAR rate = MAX ( v_backlog_recovery[cases_per_fte_day] )
VAR loanCases =
    CALCULATE ( SUM ( fact_backlog_daily[loan_in_fte] ), ALL ( 'Calendar' ),
        fact_backlog_daily[date] > pkDate, fact_backlog_daily[date] <= d ) * rate
RETURN MIN ( [BL Jar Cleared], loanCases )
```

### BL Jar Projected

```dax
BL Jar Projected =
VAR room = [BL Excess at Peak] - [BL Jar Cleared]
RETURN MAX ( 0, MIN ( room, 10 * [BL Base Pace] ) )
```

### BL Jar Total %

```dax
BL Jar Total % =
DIVIDE ( [BL Jar Cleared] + [BL Jar Projected] + [BL Jar Extra FTE], [BL Excess at Peak] )
```

### BL Jar Extra FTE

```dax
BL Jar Extra FTE =
VAR room = [BL Excess at Peak] - [BL Jar Cleared] - [BL Jar Projected]
RETURN MAX ( 0, MIN ( room, 10 * [BL Extra Pace] ) )
```

### BL Projected Days

```dax
BL Projected Days =
VAR excess = [BL Open Cases] - MAX ( fact_backlog_daily[safe_level] )
RETURN IF ( excess <= 0, 0, DIVIDE ( excess, [BL Base Pace] + [BL Extra Pace] ) )
```

### BL Projected Path Scenario

```dax
BL Projected Path Scenario =
VAR lastD = CALCULATE ( MAX ( fact_backlog_daily[date] ), ALL ( 'Calendar' ) )
VAR d = MAX ( 'Calendar'[Date] )
VAR startOpen = CALCULATE ( SUM ( fact_backlog_daily[open_end] ), ALL ( 'Calendar' ), fact_backlog_daily[date] = lastD )
VAR safe = CALCULATE ( MAX ( fact_backlog_daily[safe_level] ), ALL ( 'Calendar' ) )
VAR wd = CALCULATE ( COUNTROWS ( 'Calendar' ), ALL ( 'Calendar' ),
    'Calendar'[Date] > lastD, 'Calendar'[Date] <= d, WEEKDAY ( 'Calendar'[Date], 2 ) <= 5 )
VAR net = [BL Base Pace] + [BL Extra Pace]
RETURN IF ( d < lastD, BLANK (), MAX ( safe, startOpen - net * wd ) )
```

### BL Arrivals

```dax
BL Arrivals =
SUM ( fact_backlog_daily[incoming] )
```

### BL Forecast In Force

```dax
BL Forecast In Force =
SUM ( fact_backlog_daily[incoming_forecast] )
```

### BL Incoming Var %

```dax
BL Incoming Var % =
DIVIDE ( [BL Arrivals] - [BL Forecast In Force], [BL Forecast In Force] )
```

### BL Var vs Original %

```dax
BL Var vs Original % =
VAR orig = CALCULATE ( SUM ( fact_plan_snapshot[incoming_forecast] ), fact_plan_snapshot[plan_version] = "original" )
RETURN DIVIDE ( [BL Arrivals] - orig, orig )
```

### BL Gap to Plan Label

```dax
BL Gap to Plan Label =
FORMAT ( [BL Gap to Plan], "+#,0;-#,0;0" )
```

### BL Plan Version

```dax
BL Plan Version =
VAR n = DISTINCTCOUNT ( fact_backlog_daily[plan_version] )
VAR lastOrig = CALCULATE ( MAX ( fact_backlog_daily[date] ), fact_backlog_daily[plan_version] = "original" )
VAR firstReb = CALCULATE ( MIN ( fact_backlog_daily[date] ), fact_backlog_daily[plan_version] = "rebaselined at loan decision" )
RETURN SWITCH ( TRUE (),
    n > 1, "Original to " & FORMAT ( lastOrig, "d mmm" ) & ", re-baselined from " & FORMAT ( firstReb, "d mmm" ),
    SELECTEDVALUE ( fact_backlog_daily[plan_version] ) = "original", "Original",
    "Re-baselined" )
```

### BL Loan On

```dax
BL Loan On =
IF ( SELECTEDVALUE ( 'Loan Option'[Keep loan], "Yes" ) = "Yes", 1, 0 )
```

### BL Productivity

```dax
BL Productivity =
SWITCH ( SELECTEDVALUE ( 'Productivity'[Level], "Med" ), "Low", 0.6, "High", 1.0, 0.8 )
```

### BL Base Pace

```dax
BL Base Pace =
SUM ( v_backlog_recovery[net_clearance_per_day] )
    - ( 1 - [BL Loan On] ) * MAX ( loan_ledger[fte] ) * MAX ( v_backlog_recovery[cases_per_fte_day] )
```

### BL Extra Pace

```dax
BL Extra Pace =
[Extra FTE Value] * MAX ( v_backlog_recovery[cases_per_fte_day] ) * [BL Productivity]
```

### BL Loan Title

```dax
BL Loan Title =
"Keep loaned staff after " & FORMAT ( CALCULATE ( MAX ( fact_backlog_daily[date] ), ALL ( 'Calendar' ) ), "d mmm" )
```

### BL Safe Date

```dax
BL Safe Date =
VAR lastD = CALCULATE ( MAX ( fact_backlog_daily[date] ), ALL ( 'Calendar' ) )
VAR n = ROUNDUP ( [BL Projected Days], 0 )
VAR wd = WEEKDAY ( lastD, 2 )
RETURN lastD + n + 2 * INT ( ( wd - 1 + n ) / 5 )
```

### BL Safe Date Label

```dax
BL Safe Date Label =
FORMAT ( [BL Safe Date], "d mmm yyyy" )
```

## Page 4. What-if control

Table `Extra FTE`

### Extra FTE Value

```dax
Extra FTE Value =
SELECTEDVALUE('Extra FTE'[Extra FTE], 0)
```
