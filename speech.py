"""Pick the trains and say them in a few short, speakable lines."""

from __future__ import annotations

from datetime import datetime, timedelta

from .timetable import MELB, Departure

# The longest normal wait for a metro train is the overnight one, under 5 hours (last train around
# midnight, first around 5 AM). A longer wait means the line is closed, usually for works.
GAP_S = 6 * 3600


def clock(ts: float, now: float) -> str:
    dt = datetime.fromtimestamp(ts, MELB)
    text = dt.strftime("%I:%M %p").lstrip("0")
    days = (dt.date() - datetime.fromtimestamp(now, MELB).date()).days
    return text + (" tomorrow" if days == 1 else f" on {dt:%A}" if days > 1 else "")


def duration(minutes: int) -> str:
    if minutes <= 0:
        return "less than a minute"
    h, m = divmod(minutes, 60)
    parts = [f"{h} hour{'s' if h != 1 else ''}"] if h else []
    if m or not h:
        parts.append(f"{m} minute{'s' if m != 1 else ''}")
    return " ".join(parts)


def _status(d: Departure) -> str:
    if not d.realtime:
        return "timetabled"
    late = round(d.delay_s / 60)
    if late >= 1:
        return f"{late} minute{'s' if late != 1 else ''} late"
    return "on time"


def _line(d: Departure, now: float, walk: int, spare_to: float | None = None) -> str:
    if d.cancelled:
        return f"{clock(d.dep, now)} cancelled"
    mins = int((d.when - now) // 60)
    parts = [f"{clock(d.when, now)}, in {duration(mins)}", _status(d)]
    if walk and mins < walk:
        parts.append("too soon to walk there")
    arr = f"reaches Flinders Street {clock(d.arrives, now)}"
    if spare_to is not None:
        spare = int((spare_to - d.arrives) // 60)
        arr += ", cutting it fine" if spare < 2 else f", {spare} minutes early"
    parts.append(arr)
    return ", ".join(parts)


def no_trains(stop_name: str, now: float, first: Departure | None) -> str:
    """No train in the next day and a half: usually works on the line, with buses replacing trains."""
    if first is None:
        return (f"No trains from {stop_name} to Flinders Street in the timetable for the next week. "
                "The line may be closed for works, with replacement buses.")
    return (f"No trains from {stop_name} to Flinders Street until {clock(first.dep, now)}. "
            "The line is probably closed for works, with replacement buses.")


def next_trains(deps: list[Departure], now: float, stop_name: str, walk: int, count: int) -> str:
    """The next ``count`` trains you can still walk to, plus any too-soon or cancelled ones before them."""
    picked, ok = [], 0
    for d in sorted(deps, key=lambda d: d.when):
        if d.when < now - 30:
            continue
        makeable = not d.cancelled and (d.when - now) / 60 >= walk
        if not makeable and len(picked) - ok >= 2:
            continue
        picked.append(d)
        ok += makeable
        if ok >= count:
            break
    if not picked:
        return f"No trains from {stop_name} to Flinders Street in the next day."
    head = f"Trains from {stop_name} to Flinders Street" + (f" ({walk} minute walk to the station):" if walk else ":")
    first = next((d for d in picked if not d.cancelled), None)
    if first and first.when - now > GAP_S:
        head = (f"No trains from {stop_name} to Flinders Street until {clock(first.when, now)}. "
                "The line is probably closed for works, with replacement buses.\n" + head)
    return "\n".join([head] + [_line(d, now, walk) for d in picked])


def target_time(hhmm: str, now: float) -> float:
    """``HH:MM`` as the next time it comes round: later today, or tomorrow if it has passed."""
    h, m = (int(x) for x in hhmm.strip().split(":")[:2])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(hhmm)
    base = datetime.fromtimestamp(now, MELB)
    t = base.replace(hour=h, minute=m, second=0, microsecond=0)
    if t.timestamp() <= now:
        t = (base + timedelta(days=1)).replace(hour=h, minute=m, second=0, microsecond=0)
    return t.timestamp()


def arrive_by(deps: list[Departure], now: float, target: float, stop_name: str, walk: int, count: int) -> str:
    """The latest ``count`` trains you can walk to that still reach Flinders Street by ``target``."""
    live = [d for d in deps if not d.cancelled and d.when >= now + walk * 60]
    fits = sorted((d for d in live if d.arrives <= target), key=lambda d: d.when)[-count:]
    by = clock(target, now)
    if not fits:
        after = min((d for d in live if d.arrives > target), key=lambda d: d.arrives, default=None)
        msg = f"No train from {stop_name} gets to Flinders Street by {by}."
        if after:
            msg += f" The first one after that is {_line(after, now, walk)}."
        return msg
    head = f"Trains from {stop_name} reaching Flinders Street by {by}" + (
        f" ({walk} minute walk to the station):" if walk else ":")
    return "\n".join([head] + [_line(d, now, walk, target) for d in fits])
