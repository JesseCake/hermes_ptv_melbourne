# PTV trains for Hermes

A [Hermes Agent](https://github.com/NousResearch/hermes-agent) plugin for Melbourne commuters: the next
metro trains from your station to Flinders Street, with live delays and cancellations. It adds one
small tool, `train_departures`, and works for any agent, including a voice agent on smart speakers.

> "When's the next train?"
> **Trains from Anstey Station to Flinders Street (7 minute walk to the station):**
> 8:10 AM, in 5 minutes, on time, too soon to walk there, reaches Flinders Street 8:30 AM
> 8:28 AM, in 23 minutes, 3 minutes late, reaches Flinders Street 8:48 AM
> 8:40 AM cancelled
> 8:55 AM, in 50 minutes, on time, reaches Flinders Street 9:15 AM

> "I need to be in the city by ten to nine."
> **Trains from Anstey Station reaching Flinders Street by 8:50 AM (7 minute walk to the station):**
> 8:25 AM, in 20 minutes, on time, reaches Flinders Street 8:45 AM, 5 minutes early

It uses Transport Victoria's open data: the GTFS Schedule timetable (downloaded weekly, trimmed to
your station) and the GTFS-Realtime metro trip-updates feed for live delays. Without an API key it
still works from the timetable alone.

## Install

### 1. Clone it somewhere of your own

Keep the code outside Hermes' folders, so updating is a `git pull` and nothing is lost when Hermes
updates:

```bash
git clone https://github.com/JesseCake/hermes-ptv-trains ~/src/hermes-ptv-trains
```

(Or unzip a copy there.)

### 2. Link it into each agent that should have it

Hermes looks for plugins in the `plugins/` folder of the agent that is running: `~/.hermes/plugins`
for the default agent, and `~/.hermes/profiles/<name>/plugins` for a named agent (profile). Agents
don't see each other's plugins, so link the plugin into each one you want it in. Every link points
at the same clone, so there is still only one copy to update.

Link the inner `ptv_trains/` folder (the one with `plugin.yaml`), and use absolute paths or `~`: a
relative target is resolved from inside `plugins/` and ends up broken.

```bash
# default agent
mkdir -p ~/.hermes/plugins
ln -s ~/src/hermes-ptv-trains/ptv_trains ~/.hermes/plugins/ptv_trains
hermes plugins enable ptv-trains          # also installs gtfs-realtime-bindings

# a named agent, e.g. "voice" (run it as `hermes -p voice`, or its alias)
mkdir -p ~/.hermes/profiles/voice/plugins
ln -s ~/src/hermes-ptv-trains/ptv_trains ~/.hermes/profiles/voice/plugins/ptv_trains
hermes -p voice plugins enable ptv-trains
```

### 3. Add your API key (optional, for live delays)

Get a free key from the [Transport Victoria Open Data portal](https://opendata.transport.vic.gov.au/)
(sign up, then copy your API key). Each agent reads secrets only from its own `.env`, so add it to
every agent that has the plugin:

```bash
for f in ~/.hermes/.env ~/.hermes/profiles/voice/.env; do
  echo 'PTV_API_KEY=your-key-here' >> "$f"; chmod 600 "$f"
done
```

### 4. Set your station and walk time

By name, the way you'd say it (the default is Anstey). Case, "Station" and "Railway Station" don't matter. Settings are per
agent, so set them in each one (`hermes -p voice config set ...` for a named agent):

```bash
hermes config set plugins.entries.ptv-trains.settings.station "Coburg"
hermes config set plugins.entries.ptv-trains.settings.walk_minutes 5
```

### 5. Download the timetable and try it

```bash
hermes ptv-trains refresh                 # ~260 MB download, about a minute; a typo gets "Did you mean ...?"
hermes ptv-trains stations cob            # search station names if you're not sure
hermes ptv-trains status
hermes ptv-trains test                    # what the agent would get right now
hermes ptv-trains test --arrive-by 09:00
hermes gateway restart                    # if you run the gateway, so it loads the plugin
```

After this the timetable rebuilds itself in the background once a week. The cache lives in
`~/.hermes/ptv-trains/` and is shared by every agent.

### Updating

```bash
cd ~/src/hermes-ptv-trains && git pull
hermes gateway restart
```

### Voice agents (Supernova satellites)

If you've trimmed the voice agent's tools, turn the toolset on for the speakers, and optionally give
it a spoken cue while it looks things up:

```bash
hermes -p voice tools enable ptv --platform supernova_satellite
```

```yaml
# ~/.hermes/profiles/voice/config.yaml
platforms:
  supernova_satellite:
    extra:
      tool_cues:
        ptv: "Checking the trains."
```

## Settings

All under `plugins.entries.ptv-trains.settings` in each agent's `config.yaml` (or `hermes config set
plugins.entries.ptv-trains.settings.<name> <value>`). Changing the station rebuilds the cache in the
background on the next question, or run `hermes ptv-trains refresh`.

| Setting | Default | |
|---|---|---|
| `station` | `Anstey` | Your station's name. Case, "Station" and "Railway Station" don't matter, and a unique start ("Anst") is enough. Every platform of the station is used; only trains that then reach Flinders Street count, so you never pick a platform or direction |
| `stop_name` | the timetable's name | How it is said, if you want something else ("home") |
| `stop_ids` | none | Only if the name lookup ever picks the wrong stops: GTFS stop ids to use instead |
| `walk_minutes` | `7` | Trains leaving sooner are flagged "too soon to walk there"; arrive-by skips them |
| `refresh_days` | `7` | Rebuild the cache in the background when it is older than this |
| `cache_file` | `~/.hermes/ptv-trains/cache-<station>.json` | One cache shared by both agents |
| `gtfs_url`, `gtfs_folder`, `realtime_url` | looked up / folder `2` (metro train) / PTV's feed | The timetable zip's address is looked up in the Open Data catalogue on every refresh, because it changes when PTV replaces the file; set `gtfs_url` only to pin one |

The tool only reads the cache and the live feed (one small download, reused for 20 seconds), so it
answers in well under a second, even on a small board like a Jetson or Pi. The background rebuild downloads the ~260 MB zip in a
separate thread of the gateway; to keep that off the gateway, add a weekly cron line instead and
set `refresh_days` to `14`:

```
15 3 * * 1  /full/path/to/hermes ptv-trains refresh >/dev/null 2>&1    # path from `which hermes`
```

## Tests

```bash
pip install pytest gtfs-realtime-bindings
pytest
```

The tests build a small fake PTV zip (station names in both the old "Railway Station (Suburb)" and new forms, weekday and Sunday timetables, a public holiday, an
after-midnight trip, an outbound trip) and fake live feeds (delays, cancellations, a delay carried
from an earlier stop). `hermes plugins doctor` and `hermes plugins validate` pass against the current
hermes-agent. `hermes ptv-trains test` is the quick end-to-end check of your key and the live feed.

## Layout

| File | What |
|---|---|
| `ptv_trains/__init__.py` | The `train_departures` tool, settings, key lookup, background refresh |
| `ptv_trains/timetable.py` | Finds the station by name, builds its cache from the PTV GTFS zip, lists scheduled departures (stdlib only) |
| `ptv_trains/realtime.py` | Fetches and applies the GTFS-Realtime metro trip-updates feed |
| `ptv_trains/speech.py` | Picks the trains and writes the short spoken lines |
| `ptv_trains/cli.py` | `hermes ptv-trains refresh / status / stations / test` |

## Coming from Supernova

This is a port of the Supernova `ptv_departures` tool. What changed:

| Supernova | Here |
|---|---|
| Two tools (`get_next_train_departures`, `get_train_departures_by_arrival`) | One tool, `train_departures`, with an optional `arrive_by`. About 120 tokens of schema, fixed text, so the voice prompt stays byte-stable |
| Instructions to the model inside the result ("tell the user...") | The result already says it: "too soon to walk there", "cutting it fine", "cancelled" |
| Arrive-by returned the *earliest* trains from now | It returns the *latest* trains that still get you there (asking at 7 AM for a 5 PM arrival gave 7 AM trains) |
| Any trip calling at both stops | Citybound only (Flinders Street must come after your stop) |
| Today's services only | Also yesterday's after-midnight trips (24:30 times), and tomorrow's: "first train tomorrow" and an arrive-by time that has passed today both work |
| Delay only from your stop's own update | Absolute times, a delay carried forward from an earlier stop, the live arrival at Flinders Street, cancelled trips and skipped stations |
| Live feed down = error | Falls back to the timetable and says so |
| 213 MB zip held in memory | Streamed to disk; the cache keeps only your stop's trips (a few hundred KB) |
| Weekly cron to rebuild the cache | Rebuilt automatically in the background when it is a week old, or when the timetable is about to run out. No cron or timer needed |
| API key in a YAML file | `PTV_API_KEY` in the agent's `.env` |
| `stop_id: "14312"` (the citybound platform's GTFS id) | `station: Anstey`. The stop ids are looked up in the timetable, all platforms included, and the direction comes from Flinders Street being later in the trip |

**Why not the PTV Timetable API v3?** It would give departures for a stop in one call with no
cache, but it needs a separate developer id and HMAC-signed requests (requested by email), and
PTV has been moving its data to the Open Data portal. The GTFS timetable
plus the GTFS-Realtime feed is what Transport Victoria publishes now, so this stays on it.
