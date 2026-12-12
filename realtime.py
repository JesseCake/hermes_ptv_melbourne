"""Live delays and cancellations from the PTV GTFS-Realtime metro trip-updates feed."""

from __future__ import annotations

import threading
import time
import urllib.request

RT_URL = ("https://api.opendata.transport.vic.gov.au/opendata/public-transport/gtfs/realtime/v1/"
          "metro/trip-updates")

_FEED_TTL_S = 20  # back-to-back questions ("and the one after?") reuse the last download
_lock = threading.Lock()
_last: tuple[float, str, bytes] | None = None


def fetch(api_key: str, url: str = RT_URL, timeout: float = 8) -> bytes:
    global _last
    with _lock:
        if _last and _last[1] == url and time.monotonic() - _last[0] < _FEED_TTL_S:
            return _last[2]
    req = urllib.request.Request(url, headers={"KeyID": api_key, "User-Agent": "hermes-ptv-trains"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    with _lock:
        _last = (time.monotonic(), url, data)
    return data


def _event_time(stu, kind: str, scheduled: float) -> float | None:
    """The live time of one stop_time_update: departure for your stop, arrival for Flinders,
    falling back to the other event, absolute time before delay."""
    order = ("departure", "arrival") if kind == "dep" else ("arrival", "departure")
    for name in order:
        if stu.HasField(name):
            ev = getattr(stu, name)
            if ev.HasField("time") and ev.time:
                return float(ev.time)
            if ev.HasField("delay"):
                return scheduled + ev.delay
    return None


def _live(updates, stop_ids: set[str], seq: int, scheduled: float, kind: str) -> float | None:
    """Live time at a stop: its own update if there is one, else the delay of the last update before
    it carried forward (how GTFS-RT says a delay propagates)."""
    before = None
    for stu in updates:
        if stu.stop_id in stop_ids or (stu.HasField("stop_sequence") and stu.stop_sequence == seq):
            if stu.schedule_relationship == 1:  # SKIPPED
                return None
            t = _event_time(stu, kind, scheduled)
            if t is not None:
                return t
        elif stu.HasField("stop_sequence") and stu.stop_sequence < seq:
            before = stu
    if before is not None:
        for name in ("departure", "arrival"):
            if before.HasField(name) and getattr(before, name).HasField("delay"):
                return scheduled + getattr(before, name).delay
    return None


def apply(departures, feed: bytes, our_ids, dest_ids) -> None:
    """Overlay the feed onto scheduled departures in place."""
    from google.transit import gtfs_realtime_pb2

    msg = gtfs_realtime_pb2.FeedMessage()
    msg.ParseFromString(feed)
    by_trip: dict[str, list] = {}
    for entity in msg.entity:
        if entity.HasField("trip_update"):
            by_trip.setdefault(entity.trip_update.trip.trip_id, []).append(entity.trip_update)
    our_ids, dest_ids = set(our_ids), set(dest_ids)
    for d in departures:
        tus = by_trip.get(d.trip_id)
        if not tus:
            continue
        tu = next((t for t in tus if not t.trip.start_date or t.trip.start_date == d.service_date), None)
        if tu is None:
            continue
        d.realtime = True
        if tu.trip.schedule_relationship == 3:  # CANCELED
            d.cancelled = True
            continue
        updates = list(tu.stop_time_update)
        dep = _live(updates, our_ids, d.stop_seq, d.dep, "dep")
        if dep is None and any(u.stop_id in our_ids and u.schedule_relationship == 1 for u in updates):
            d.cancelled = True  # skips your station
            continue
        arr = _live(updates, dest_ids, d.dest_seq, d.arr, "arr")
        if dep is not None:
            d.dep_rt = dep
        if arr is not None:
            d.arr_rt = arr
        elif dep is not None:
            d.arr_rt = d.arr + (dep - d.dep)
