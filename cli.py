"""``hermes ptv-trains refresh|status|stations|test``."""

from __future__ import annotations

import json
import time


def setup(parser) -> None:
    subs = parser.add_subparsers(dest="ptv_command")
    subs.add_parser("refresh", help="Download the PTV timetable now and rebuild the cache (~1 minute)")
    subs.add_parser("status", help="Show your station, the cache's age and whether live data is set up")
    st = subs.add_parser("stations", help="List metro station names, or search them")
    st.add_argument("search", nargs="?", default="")
    test = subs.add_parser("test", help="Run the tool once and print what the agent would get")
    test.add_argument("--arrive-by", help="HH:MM, 24-hour")
    test.add_argument("--count", type=int, default=2)
    parser.set_defaults(func=dispatch)


def _any_cache(s) -> dict | None:
    """Station names come with any cache, even one built for another station."""
    from . import cache_path

    for f in sorted(cache_path(s).parent.glob("cache-*.json")):
        try:
            return json.loads(f.read_text())
        except ValueError:
            continue
    return None


def dispatch(args) -> int:
    from . import api_key, answer, cache_path, refresh_now, settings
    from .timetable import StationNotFound, last_service_date, load_cache, station_key

    s = settings()
    cmd = getattr(args, "ptv_command", None)
    if cmd == "refresh":
        print("Downloading the PTV timetable (about 260 MB)...")
        try:
            cache = refresh_now(s)
        except FileExistsError:
            print("A refresh is already running.")
            return 1
        except StationNotFound as e:
            print(e)
            print("Set it with: hermes config set plugins.entries.ptv-trains.settings.station \"<name>\"")
            return 1
        print(f"{cache['station_name']}: {len(cache['trips'])} citybound trips a week, saved to {cache_path(s)}")
        return 0
    if cmd == "status":
        cache = load_cache(cache_path(s), s["station"], s["stop_ids"])
        name = s["stop_name"] or (cache or {}).get("station_name") or s["station"]
        print(f"Station: {name}" + (f" (stop ids {', '.join(s['stop_ids'])})" if s["stop_ids"] else "")
              + f", walk {s['walk_minutes']} min")
        print(f"Cache: {cache_path(s)}")
        if cache:
            age = (time.time() - cache["built"]) / 86400
            print(f"  built {age:.1f} days ago, {len(cache['trips'])} trips, "
                  f"timetable runs to {last_service_date(cache)}")
        else:
            print("  not built yet for this station: run `hermes ptv-trains refresh`")
        print(f"Live data: {'PTV_API_KEY set' if api_key() else 'PTV_API_KEY missing (timetable only)'}")
        return 0
    if cmd == "stations":
        cache = _any_cache(s)
        if not cache:
            print("No timetable downloaded yet: run `hermes ptv-trains refresh` first.")
            return 1
        key = station_key(args.search)
        names = [n for n in cache["all_stations"] if key in station_key(n)]
        print("\n".join(names) if names else f"No metro station matches {args.search!r}.")
        return 0
    if cmd == "test":
        out = json.loads(answer({"arrive_by": args.arrive_by, "count": args.count}, s))
        print(out.get("result") or out.get("error"))
        return 0
    print("Usage: hermes ptv-trains {refresh,status,stations,test}")
    return 1
