"""
monitoring/forecast.py

- current_week(): real kWh for each day of the current week (Sunday..Saturday)
- forecast_next_week(): simple, explainable forecast for next Sunday..Saturday

Only days that were really recorded are used. A day with no data (the plug was not
connected, or the readings covered less than 90% of the day) is skipped, it is NOT
counted as zero. A recorded day with 0 kWh (plug connected, nothing used) counts as zero.

Method: average daily kWh of the last 28 recorded days (gaps skipped), adjusted by the average of the
same weekday. A weekday average built from only a few samples is pulled towards the
overall average (SHRINK), so 2 or 3 odd days do not distort it.
"""
from collections import defaultdict
from datetime import timedelta
from statistics import mean, pstdev

from django.utils import timezone

from .models import DailyConsumption

LOOKBACK_DAYS = 28
SHRINK = 4
MIN_COVERAGE = 0.9        # a day counts for the forecast only if readings covered 90% of it


def week_start(day):
    """The Sunday that starts the week containing `day`."""
    return day - timedelta(days=(day.weekday() + 1) % 7)


def _labels(days):
    return [d.strftime("%a") for d in days]


def _rows(user, start=None, end=None):
    qs = DailyConsumption.objects.filter(device__user=user)
    if start:
        qs = qs.filter(day__gte=start)
    if end:
        qs = qs.filter(day__lte=end)
    return qs


def complete_days(user, before):
    """{date: kWh} (summed over devices) for fully recorded days earlier than `before`."""
    totals, best_cover = defaultdict(float), defaultdict(float)
    for r in _rows(user, end=before - timedelta(days=1)):
        totals[r.day] += r.kwh
        best_cover[r.day] = max(best_cover[r.day], r.coverage)
    return {d: totals[d] for d in totals if best_cover[d] >= MIN_COVERAGE}


def current_week(user, today=None):
    today = today or timezone.localdate()
    start = week_start(today)
    days = [start + timedelta(days=i) for i in range(7)]
    totals = defaultdict(float)
    for r in _rows(user, start, days[-1]):
        totals[r.day] += r.kwh
    values = [round(totals[d], 2) if (d <= today and d in totals) else None for d in days]
    known = [v for v in values if v is not None]
    missing = sum(1 for d, v in zip(days, values) if d < today and v is None)
    if not known:
        note = "No data recorded this week (the plug was not connected)."
    else:
        note = f"This week so far: {sum(known):.2f} kWh"
        if missing:
            note += f" ({missing} day(s) without data)"
    return {"labels": _labels(days), "dates": [d.isoformat() for d in days], "values": values,
            "total": round(sum(known), 2), "note": note}


def forecast_next_week(user, today=None):
    today = today or timezone.localdate()
    next_start = week_start(today) + timedelta(days=7)
    days = [next_start + timedelta(days=i) for i in range(7)]
    result = {"labels": _labels(days), "dates": [d.isoformat() for d in days],
              "values": [None] * 7, "total": None, "basis_days": 0, "daily_avg": None,
              "note": "No consumption history yet. Import the eWeLink history to start the forecast."}

    complete = complete_days(user, today)
    active = [d for d, v in complete.items() if v > 0]
    if not active:
        return result
    first_active = min(active)
    # the last 28 RECORDED days (days without data are skipped, not counted as zero)
    history = sorted((d, v) for d, v in complete.items() if d >= first_active)[-LOOKBACK_DAYS:]
    last_day = history[-1][0]
    values = [v for _, v in history]
    n = len(values)
    overall = mean(values)
    spread = pstdev(values) if n > 1 else 0.0
    by_weekday = defaultdict(list)
    for d, v in history:
        by_weekday[d.weekday()].append(v)

    forecast = []
    for d in days:
        samples = by_weekday.get(d.weekday(), [])
        k = len(samples)
        weekday_mean = mean(samples) if k else overall
        weight = k / (k + SHRINK)
        forecast.append(round(weight * weekday_mean + (1 - weight) * overall, 2))

    note = (f"Based on the last {n} recorded days ({history[0][0]:%b %d} to {last_day:%b %d}): "
            f"average {overall:.2f} kWh/day, typical day-to-day variation about {spread:.2f} kWh.")
    skipped = (last_day - history[0][0]).days + 1 - n
    if skipped > 0:
        note += f" {skipped} day(s) in between had no data (plug not recording) and were skipped."
    if (today - last_day).days > 2:
        note += f" No data after {last_day:%b %d}, so later days are not counted."
    if n < 14:
        note += " Early estimate: less than 2 weeks of data."
    result.update(values=forecast, total=round(sum(forecast), 2), basis_days=n,
                  daily_avg=round(overall, 2), note=note)
    return result