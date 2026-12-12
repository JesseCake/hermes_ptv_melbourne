"""Static timetable: build a small cache for one stop from the PTV GTFS zip, and list its departures.

Standard library only, so the cache can be built from any Python (``hermes ptv-trains refresh``,
or the background refresh the tool starts when the cache is a week old).
"""

from __future__ import annotations

import csv
import difflib
import io
import json
import os
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

MELB = ZoneInfo("Australia/Melbourne")

# The zip's address changes whenever PTV replaces the file, so it is looked up in the portal's
# catalogue (CKAN) on every refresh; GTFS_URL is only the fallback if that lookup fails.
CATALOGUE_URL = "https://opendata.transport.vic.gov.au/api/3/action/package_show?id=gtfs-schedule"
GTFS_URL = ("https://opendata.transport.vic.gov.au/dataset/3f4e292e-7f8a-4ffe-831f-1953be0fe448/"
            "resource/8af7737c-5c9e-4022-aa98-911aa04370a7/download/gtfs.zip")
METRO_TRAIN_FOLDER = "2"  # the PTV zip holds one google_transit.zip per mode; 2 = metro train

# Flinders Street platform stop ids (the feed's own "Flinders Street" stops are added to these): a
# citybound trip's first one after your station is its arrival.
FLINDERS_STOP_IDS = ("11212", "11213", "11214", "11215", "11216", "11217", "11218",
                     "12201", "12202", "12203", "12204", "12205", "22238")

CACHE_VERSION = 3


@dataclass
class Departure:
    trip_id: str
    service_date: str     # YYYYMMDD: the GTFS service day (a 24:30 trip belongs to the day before)
    stop_seq: int
    dest_seq: int
    dep: float            # scheduled departure from your stop (unix time)
    arr: float            # scheduled arrival at Flinders Street (unix time)
    headsign: str
    dep_rt: float | None = None   # live departure, when the feed has the trip
    arr_rt: float | None = None   # live arrival at Flinders Street
    realtime: bool = False
    cancelled: bool = False

    @property
    def when(self) -> float:
        return self.dep_rt if self.dep_rt is not None else self.dep

    @property
    def arrives(self) -> float:
        return self.arr_rt if self.arr_rt is not None else self.arr

    @property
    def delay_s(self) -> float:
        return self.when - self.dep


# ── Building the cache ───────────────────────────────────────────────────────

def download(url: str, dest: Path, timeout: float = 300) -> None:
    """Stream to disk: the zip is ~260 MB and the Jetson's RAM is shared with the model."""
    req = urllib.request.Request(url, headers={"User-Agent": "hermes-ptv-trains"})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)


def current_gtfs_url(catalogue: str = CATALOGUE_URL, timeout: float = 30) -> str:
    """The GTFS Schedule zip's current download address, from the Open Data portal's catalogue."""
    req = urllib.request.Request(catalogue, headers={"User-Agent": "hermes-ptv-trains"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        resources = json.load(r)["result"]["resources"]
    zips = [res for res in resources
            if str(res.get("format", "")).lower() == "zip" or str(res.get("url", "")).lower().endswith(".zip")]
    if not zips:
        raise ValueError("no zip in the GTFS Schedule dataset")
    best = [res for res in zips if "gtfs" in str(res.get("name", "")).lower()] or zips
    best.sort(key=lambda res: str(res.get("last_modified") or res.get("created") or ""), reverse=True)
    return best[0]["url"]


def _rows(zf: zipfile.ZipFile, name: str):
    with zf.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""))


def _secs(hms: str) -> int:
    h, m, s = (int(x) for x in hms.strip().split(":"))
    return h * 3600 + m * 60 + s


def station_key(name: str) -> str:
    """'Anstey Railway Station (Brunswick)', 'Anstey Station', 'anstey' -> 'anstey'."""
    name = re.sub(r"\(.*?\)", " ", name.lower())
    name = re.sub(r"\b(railway station|train station|station|stn|platform \w+)\b", " ", name)
    return " ".join(re.sub(r"[^a-z0-9' ]", " ", name).split())


def _stations(gtfs: zipfile.ZipFile) -> dict[str, dict]:
    """Every station in the feed: key -> {name, ids (the station and all its platforms)}."""
    rows = list(_rows(gtfs, "stops.txt"))
    by_id = {r["stop_id"]: r for r in rows}
    out: dict[str, dict] = {}
    for r in rows:
        parent = by_id.get(r.get("parent_station") or "")
        top = parent or r
        key = station_key(top["stop_name"])
        if not key:
            continue
        st = out.setdefault(key, {"name": "", "ids": set()})
        if not st["name"] or top is r:
            st["name"] = re.sub(r"\s*\(.*?\)", "", top["stop_name"]).replace("Railway Station", "Station").strip()
        st["ids"].update({r["stop_id"], top["stop_id"]})
    return out


class StationNotFound(ValueError):
    pass


def resolve_station(stations: dict[str, dict], wanted: str) -> tuple[str, dict]:
    key = station_key(wanted)
    if key in stations:
        return key, stations[key]
    starts = [k for k in stations if k.startswith(key)] if key else []
    if len(starts) == 1:
        return starts[0], stations[starts[0]]
    close = starts or difflib.get_close_matches(key, list(stations), n=5, cutoff=0.6)
    names = ", ".join(stations[k]["name"] for k in sorted(close))
    raise StationNotFound(f"No metro station called {wanted!r}." + (f" Did you mean: {names}?" if names else ""))


def build_cache(zip_path: Path, station: str, cache_file: Path, folder: str = METRO_TRAIN_FOLDER,
                stop_ids: list[str] | None = None) -> dict:
    """Read the PTV GTFS zip (outer zip with ``<folder>/google_transit.zip`` inside, or a plain GTFS
    zip) and write a cache with only the trips that call at the station and then Flinders Street.
    ``station`` is a name ("Anstey"); ``stop_ids`` overrides the lookup."""
    with tempfile.TemporaryDirectory(dir=cache_file.parent) as tmp:
        with zipfile.ZipFile(zip_path) as outer:
            inner_name = f"{folder}/google_transit.zip"
            if inner_name in outer.namelist():
                inner_path = Path(tmp) / "google_transit.zip"
                with outer.open(inner_name) as src, open(inner_path, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
            else:
                inner_path = Path(zip_path)
        with zipfile.ZipFile(inner_path) as gtfs:
            stations = _stations(gtfs)
            if stop_ids:
                ours_ids, name = set(stop_ids), station
            else:
                _, st = resolve_station(stations, station)
                ours_ids, name = st["ids"], st["name"]
            dest_ids = set(FLINDERS_STOP_IDS) | stations.get("flinders street", {}).get("ids", set())
            ours: dict[str, tuple[int, int]] = {}
            dests: dict[str, list[tuple[int, int]]] = {}
            for row in _rows(gtfs, "stop_times.txt"):
                sid = row["stop_id"]
                if sid in ours_ids:
                    ours.setdefault(row["trip_id"], (int(row["stop_sequence"]), _secs(row["departure_time"])))
                elif sid in dest_ids:
                    dests.setdefault(row["trip_id"], []).append(
                        (int(row["stop_sequence"]), _secs(row["arrival_time"])))
            legs: dict[str, tuple[int, int, int, int]] = {}
            for tid, (seq, dep) in ours.items():
                later = [d for d in dests.get(tid, ()) if d[0] > seq]  # citybound only
                if later:
                    dseq, arr = min(later)
                    legs[tid] = (seq, dep, dseq, arr)

            trips = []
            services: set[str] = set()
            for row in _rows(gtfs, "trips.txt"):
                leg = legs.get(row["trip_id"])
                if leg:
                    services.add(row["service_id"])
                    trips.append([row["trip_id"], row["service_id"], *leg, row.get("trip_headsign", "")])
            trips.sort(key=lambda t: t[3])

            calendar = {}
            if "calendar.txt" in gtfs.namelist():
                for row in _rows(gtfs, "calendar.txt"):
                    if row["service_id"] in services:
                        days = "".join(row[d] for d in ("monday", "tuesday", "wednesday", "thursday",
                                                        "friday", "saturday", "sunday"))
                        calendar[row["service_id"]] = [days, row["start_date"], row["end_date"]]
            exceptions: dict[str, dict[str, int]] = {}
            if "calendar_dates.txt" in gtfs.namelist():
                for row in _rows(gtfs, "calendar_dates.txt"):
                    if row["service_id"] in services:
                        exceptions.setdefault(row["date"], {})[row["service_id"]] = int(row["exception_type"])

    cache = {"version": CACHE_VERSION, "built": time.time(), "station": station_key(station),
             "stop_ids": sorted(stop_ids or []), "station_name": name, "our_ids": sorted(ours_ids),
             "dest_ids": sorted(dest_ids), "all_stations": sorted(st["name"] for st in stations.values()),
             "calendar": calendar, "exceptions": exceptions,
             "trips": trips}  # [trip_id, service_id, stop_seq, dep_s, dest_seq, arr_s, headsign]
    tmp_file = cache_file.with_suffix(".tmp")
    tmp_file.write_text(json.dumps(cache, separators=(",", ":")))
    os.replace(tmp_file, cache_file)
    return cache


def refresh(station: str, cache_file: Path, url: str = "", folder: str = METRO_TRAIN_FOLDER,
            stop_ids: list[str] | None = None) -> dict:
    """Download the timetable and rebuild the cache. With no ``url``, the current address is looked up
    in the portal's catalogue, falling back to the last known one."""
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    urls = [url] if url else []
    if not url:
        try:
            urls.append(current_gtfs_url())
        except Exception:
            pass
        if GTFS_URL not in urls:
            urls.append(GTFS_URL)
    with tempfile.TemporaryDirectory(dir=cache_file.parent) as tmp:
        zip_path = Path(tmp) / "gtfs.zip"
        for i, u in enumerate(urls):
            try:
                download(u, zip_path)
                break
            except urllib.error.HTTPError:
                if i == len(urls) - 1:
                    raise
        return build_cache(zip_path, station, cache_file, folder, stop_ids)


def load_cache(cache_file: Path, station: str, stop_ids: list[str] | None = None) -> dict | None:
    """The cache, or None if it is missing, from an older version, or for another station."""
    try:
        cache = json.loads(Path(cache_file).read_text())
    except (FileNotFoundError, ValueError):
        return None
    if (cache.get("version") != CACHE_VERSION or cache.get("station") != station_key(station)
            or cache.get("stop_ids") != sorted(stop_ids or [])):
        return None
    return cache


def last_service_date(cache: dict) -> str:
    ends = [c[2] for c in cache["calendar"].values()]
    ends += [d for d, svc in cache["exceptions"].items() if 1 in svc.values()]
    return max(ends, default="")


# ── Querying ─────────────────────────────────────────────────────────────────

def services_on(cache: dict, day: date) -> set[str]:
    ds = day.strftime("%Y%m%d")
    dow = day.weekday()
    active = {sid for sid, (days, start, end) in cache["calendar"].items()
              if days[dow] == "1" and start <= ds <= end}
    for sid, kind in cache["exceptions"].get(ds, {}).items():
        if kind == 1:
            active.add(sid)
        elif kind == 2:
            active.discard(sid)
    return active


def _day_origin(day: date) -> float:
    """GTFS times count from noon minus 12 hours, which is not midnight on daylight-saving days."""
    return (datetime(day.year, day.month, day.day, 12, tzinfo=MELB) - timedelta(hours=12)).timestamp()


def scheduled(cache: dict, start: float, end: float) -> list[Departure]:
    """Every scheduled departure from the stop between two unix times, earliest first. Looks at the
    previous service day too, for trips past midnight."""
    out = []
    day = datetime.fromtimestamp(start, MELB).date() - timedelta(days=1)
    last = datetime.fromtimestamp(end, MELB).date()
    while day <= last:
        active = services_on(cache, day)
        origin = _day_origin(day)
        ds = day.strftime("%Y%m%d")
        for tid, sid, seq, dep_s, dseq, arr_s, headsign in cache["trips"]:
            if sid in active and start <= origin + dep_s <= end:
                out.append(Departure(tid, ds, seq, dseq, origin + dep_s, origin + arr_s, headsign))
        day += timedelta(days=1)
    out.sort(key=lambda d: d.dep)
    return out
