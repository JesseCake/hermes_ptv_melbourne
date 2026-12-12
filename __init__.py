"""PTV train departures for Hermes: next trains from your station to the city, with live delays.

One tool, ``train_departures``. Supernova's two tools (next departures, departures by arrival time)
are one here, with an optional ``arrive_by``, so the tool list stays short for the voice agent.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

TOOLSET = "ptv"
KEY_ENV = "PTV_API_KEY"

# Said by Supernova speakers while a tool runs (any plugin may define this; nothing else reads it).
SPOKEN_CUES = {"train_departures": "Checking the trains."}

DEFAULTS = {
    "station": "Anstey",         # any metro station name, as you'd say it
    "stop_name": "",             # how it is said; default: the timetable's name ("Anstey Station")
    "stop_ids": "",              # rarely needed: GTFS stop ids to use instead of looking up the name
    "walk_minutes": 7,
    "refresh_days": 7,           # rebuild the timetable cache in the background when older
    "cache_file": "",            # default: <hermes root>/ptv-trains/cache-<station>.json, shared by every agent
    "gtfs_url": "",
    "gtfs_folder": "2",
    "realtime_url": "",
}

DESCRIPTION = ("Live train times. Use for any question about trains, the next train, catching a train or "
               "getting into the city: gives the next trains from the user's station to Flinders Street, "
               "with delays. Set arrive_by to get trains that reach Flinders Street by that time.")

SCHEMA = {
    "name": "train_departures",
    "description": DESCRIPTION,
    "parameters": {
        "type": "object",
        "properties": {
            "arrive_by": {"type": "string",
                          "description": "Optional latest arrival at Flinders Street, 24-hour HH:MM."},
            "count": {"type": "integer", "description": "How many trains (default 2)."},
        },
        "required": [],
        "additionalProperties": False,
    },
}

_ctx = None
_bad_station: dict[str, tuple[float, str]] = {}  # cache path -> (when, "No metro station called ...")


def settings() -> dict[str, Any]:
    s = dict(DEFAULTS)
    if _ctx is not None:
        for key in DEFAULTS:
            try:
                value = _ctx.get_config(key, None)
            except Exception:
                value = None
            if value not in (None, ""):
                s[key] = value
    s["station"] = str(s["station"]).strip()
    ids = s["stop_ids"]
    s["stop_ids"] = sorted(str(i).strip() for i in (ids if isinstance(ids, list) else str(ids).split(",")) if str(i).strip())
    s["walk_minutes"] = int(s["walk_minutes"] or 0)
    return s


def cache_path(s: dict) -> Path:
    if s["cache_file"]:
        return Path(os.path.expanduser(str(s["cache_file"])))
    try:
        from hermes_constants import get_default_hermes_root
        root = Path(get_default_hermes_root())
    except Exception:
        root = Path.home() / ".hermes"
    from .timetable import station_key

    slug = "-".join(s["stop_ids"]) or station_key(s["station"]).replace(" ", "-").replace("'", "")
    return root / "ptv-trains" / f"cache-{slug}.json"


def api_key() -> str:
    try:
        from gateway.platforms._shared import get_scoped_secret
        value = get_scoped_secret(KEY_ENV, None)
    except Exception:
        value = None
    return str(value or os.getenv(KEY_ENV) or "").strip()


# ── Cache refresh ────────────────────────────────────────────────────────────

def refresh_now(s: dict) -> dict:
    from . import timetable

    path = cache_path(s)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix(".lock")
    try:
        if time.time() - lock.stat().st_mtime > 3600:
            lock.unlink()  # left behind by a run that died
    except FileNotFoundError:
        pass
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)  # FileExistsError: another refresh is running
    os.close(fd)
    try:
        cache = timetable.refresh(s["station"], path, s["gtfs_url"], str(s["gtfs_folder"]),
                                  s["stop_ids"])
        _bad_station.pop(str(path), None)
        return cache
    except timetable.StationNotFound as e:
        _bad_station[str(path)] = (time.time(), str(e))
        raise
    finally:
        lock.unlink(missing_ok=True)


def _refresh_in_background(s: dict) -> None:
    def run():
        try:
            cache = refresh_now(s)
            logger.info("ptv-trains: timetable cache rebuilt (%d trips)", len(cache["trips"]))
        except FileExistsError:
            pass
        except Exception as e:
            if type(e).__name__ == "StationNotFound":
                logger.warning("ptv-trains: %s", e)
                return
            logger.warning("ptv-trains: timetable refresh failed", exc_info=True)

    threading.Thread(target=run, name="ptv-trains-refresh", daemon=True).start()


def _needs_refresh(cache: dict | None, s: dict, now: float) -> bool:
    from .timetable import MELB, last_service_date
    from datetime import datetime, timedelta

    if cache is None:
        bad = _bad_station.get(str(cache_path(s)))
        return not (bad and now - bad[0] < 6 * 3600)  # don't download 260 MB again for a misspelt name
    if now - cache.get("built", 0) > float(s["refresh_days"]) * 86400:
        return True
    soon = (datetime.fromtimestamp(now, MELB) + timedelta(days=2)).strftime("%Y%m%d")
    return last_service_date(cache) < soon


# ── The tool ─────────────────────────────────────────────────────────────────

def _err(msg: str) -> str:
    return json.dumps({"error": msg})


def answer(args: dict, s: dict, now: float | None = None) -> str:
    from . import realtime, speech as say, timetable

    now = time.time() if now is None else now
    cache = timetable.load_cache(cache_path(s), s["station"], s["stop_ids"])
    if _needs_refresh(cache, s, now):
        _refresh_in_background(s)
    bad = _bad_station.get(str(cache_path(s)))
    if cache is None and bad:
        return _err(bad[1] + " Set plugins.entries.ptv-trains.settings.station in config.yaml.")
    if cache is None:
        return _err("The train timetable is downloading for the first time. Tell the user to try again "
                    "in a minute or two.")
    try:
        count = max(1, min(5, int(args.get("count") or 2)))
    except (TypeError, ValueError):
        count = 2
    target = None
    if args.get("arrive_by"):
        try:
            target = say.target_time(str(args["arrive_by"]), now)
        except ValueError:
            return _err("arrive_by must be a 24-hour time like 08:45.")
    end = target + 3 * 3600 if target else now + 36 * 3600
    deps = timetable.scheduled(cache, now - 30 * 60, end)  # from 30 min ago: late trains still count

    note = ""
    key = api_key()
    if not key:
        note = "\n(No live data: PTV_API_KEY is not set.)"
    else:
        try:
            feed = realtime.fetch(key, s["realtime_url"] or realtime.RT_URL)
            realtime.apply(deps, feed, cache["our_ids"], cache["dest_ids"])
        except Exception as e:
            logger.warning("ptv-trains: live feed failed: %s", e)
            note = "\n(Live data unavailable, timetable times only.)"
    if target:
        text = say.arrive_by(deps, now, target, s["stop_name"] or cache["station_name"], s["walk_minutes"], count)
    elif not any(d.when >= now for d in deps):
        later = timetable.scheduled(cache, end, now + 8 * 86400)
        text = say.no_trains(s["stop_name"] or cache["station_name"], now, later[0] if later else None)
    else:
        text = say.next_trains(deps, now, s["stop_name"] or cache["station_name"], s["walk_minutes"], count)
    return json.dumps({"result": text + note})


def train_departures(args: dict | None = None, **_: Any) -> str:
    try:
        return answer(args or {}, settings())
    except Exception as e:
        logger.warning("ptv-trains: train_departures failed", exc_info=True)
        return _err(f"Couldn't get train times: {e}")


def register(ctx) -> None:
    global _ctx
    _ctx = ctx
    ctx.register_tool(name="train_departures", toolset=TOOLSET, schema=SCHEMA, handler=train_departures,
                      description=DESCRIPTION, emoji="\U0001f686")
    try:
        from . import cli
        ctx.register_cli_command(name="ptv-trains", help="Train timetable cache and a test lookup",
                                 setup_fn=cli.setup, handler_fn=cli.dispatch)
    except Exception:
        logger.warning("ptv-trains: failed to register the ptv-trains command", exc_info=True)
