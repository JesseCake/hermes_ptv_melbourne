# PTV trains for Hermes

A [Hermes Agent](https://github.com/NousResearch/hermes-agent) plugin for Melbourne commuters: ask
when the next train is, or which train gets you into the city in time, and get an answer from the
live timetable, with delays and cancellations. It adds one small tool, `train_departures`, and is
written to be read aloud, so it suits a voice agent on smart speakers as well as chat.

> "When's the next train?"
>
> Trains from Anstey Station to Flinders Street (7 minute walk to the station):
> 8:10 AM, in 5 minutes, on time, too soon to walk there, reaches Flinders Street 8:30 AM
> 8:28 AM, in 23 minutes, 3 minutes late, reaches Flinders Street 8:48 AM
> 8:40 AM cancelled
> 8:55 AM, in 50 minutes, on time, reaches Flinders Street 9:15 AM

> "I need to be in the city by ten to nine."
>
> Trains from Anstey Station reaching Flinders Street by 8:50 AM (7 minute walk to the station):
> 8:25 AM, in 20 minutes, on time, reaches Flinders Street 8:45 AM, 5 minutes early

It uses Transport Victoria's free open data: the GTFS Schedule timetable, downloaded weekly and
trimmed to your station, and the GTFS-Realtime metro feed for live delays. Without an API key it
still works, from the timetable alone.

**What it covers:** Melbourne **metro trains**, from **one station of your choice to Flinders
Street** (citybound). Not V/Line, trams or buses, and not trips in other directions.

## Where this comes from

[Supernova](https://github.com/JesseCake/supernova) was a home-grown household voice assistant whose
tools included PTV departures. [Hermes Agent](https://github.com/NousResearch/hermes-agent) now does
the agent part far better than one person's project could, so Supernova's household features are
being ported to Hermes as plugins, alongside
[Supernova's speakers](https://github.com/JesseCake/hermes_supernova_speaker_plugin) and
[memory](https://github.com/JesseCake/hermes_supernova_memory). This one was rewritten along the way
(see [Changes from Supernova](#changes-from-supernova)).

## Install

Five steps, about five minutes. Hermes keeps each agent (profile) separate: the default agent lives
in `~/.hermes`, and a named one such as `voice` in `~/.hermes/profiles/voice`, with its own plugins,
settings and keys. Do steps 2-4 for each agent that should know about trains.

### 1. Get the code

Keep it outside Hermes' folders, so updating is a `git pull`:

```bash
git clone https://github.com/JesseCake/hermes_ptv_melbourne ~/hermes_ptv_melbourne
```

### 2. Link it into the agent and enable it

```bash
# default agent
mkdir -p ~/.hermes/plugins
ln -s ~/hermes_ptv_melbourne ~/.hermes/plugins/ptv_trains
hermes plugins enable ptv-trains                  # also installs its one dependency

# a named agent, e.g. "voice"
mkdir -p ~/.hermes/profiles/voice/plugins
ln -s ~/hermes_ptv_melbourne ~/.hermes/profiles/voice/plugins/ptv_trains
hermes -p voice plugins enable ptv-trains
```

Use `~` or a full path in the link: a relative one is resolved from inside `plugins/` and breaks.
Every link points at the same folder, so there is still only one copy to update. The one dependency,
`gtfs-realtime-bindings` (for reading the live feed), is installed into Hermes' own environment by
`plugins enable`; there's nothing to `pip install`.

### 3. Add an API key (optional, for live delays)

1. Sign up at the [Transport Victoria Open Data portal](https://opendata.transport.vic.gov.au/)
   (free).
2. In your account, create or copy your **API key**.
3. Add it to each agent's `.env` (each agent reads only its own):

```bash
echo 'PTV_API_KEY=your-key-here' >> ~/.hermes/.env                    # default agent
echo 'PTV_API_KEY=your-key-here' >> ~/.hermes/profiles/voice/.env     # voice agent
chmod 600 ~/.hermes/.env ~/.hermes/profiles/voice/.env
```

### 4. Set your station and walk time

By name, the way you'd say it. Case, "Station" and "Railway Station" don't matter, and the start of
a name is enough if it's unique. Settings are per agent (`hermes -p voice config set ...` for a named
one):

```bash
hermes config set plugins.entries.ptv-trains.settings.station "Coburg"
hermes config set plugins.entries.ptv-trains.settings.walk_minutes 5
```

### 5. Download the timetable and try it

```bash
hermes ptv-trains refresh           # about 260 MB, a minute or so; a typo gets "Did you mean ...?"
hermes ptv-trains status            # station, cache age, whether the key is found
hermes ptv-trains test              # exactly what the agent would get right now
hermes ptv-trains test --arrive-by 09:00
hermes gateway restart              # if you run the gateway, so it loads the plugin
```

Then just ask: "when's the next train?", "can I make the 8:30?", "I need to be in the city by 9".
From here on the timetable keeps itself up to date.

**Updating:** `cd ~/hermes_ptv_melbourne && git pull`, then `hermes gateway restart`.

### On smart speakers

With [Supernova's speakers](https://github.com/JesseCake/hermes_supernova_speaker_plugin), the
answer is already short and speakable. If you've trimmed the voice agent's tools, turn this toolset
on for the speakers, and optionally give it a spoken cue while it looks things up:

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

All under `plugins.entries.ptv-trains.settings` in each agent's `config.yaml`, or
`hermes config set plugins.entries.ptv-trains.settings.<name> <value>`:

| Setting | Default | |
|---|---|---|
| `station` | `Anstey` | Your station's name. Every platform of it is used; only trains that go on to Flinders Street count, so you never pick a platform or direction. `hermes ptv-trains stations <part of a name>` lists matches |
| `walk_minutes` | `7` | How long it takes you to get to the platform. Sooner trains are flagged "too soon to walk there", and arrive-by skips them |
| `stop_name` | the timetable's name | What to call the station in answers, e.g. "home" |
| `refresh_days` | `7` | Rebuild the timetable cache in the background once it's older than this |
| `stop_ids` | none | Only if the name lookup ever picks the wrong stops: GTFS stop ids to use instead (comma-separated) |
| `cache_file` | `~/.hermes/ptv-trains/cache-<station>.json` | Where the trimmed timetable is kept; shared by all agents |
| `gtfs_url` | looked up | Pin the timetable zip's address. Normally looked up on every refresh, because it changes whenever PTV replaces the file |
| `gtfs_folder` | `2` | Which mode's timetable inside PTV's zip (2 = metro train) |
| `realtime_url` | PTV's metro trip-updates feed | The live feed's address |

Changing the station rebuilds the cache in the background on the next question (or run
`hermes ptv-trains refresh`).

## How it works

### The tool

`train_departures` takes two optional arguments: `count` (how many trains, default 2, at most 5)
and `arrive_by` (`HH:MM`, 24-hour). Its schema is short and fixed, so it costs a voice agent about
120 tokens and never changes the prompt.

- **Next trains** (no `arrive_by`): the next `count` trains you can still walk to, plus up to two
  that leave too soon or are cancelled before them, so you hear about the one you've just missed.
- **Arrive by:** the *latest* `count` trains you can walk to that still reach Flinders Street by
  then, and how early each gets there ("cutting it fine" under 2 minutes). If none makes it, the
  first one after. A time that has already passed today means tomorrow.
- **No trains:** if the next train is more than 6 hours away (the longest normal wait, overnight,
  is under 5), it says when the next train is and that the line is probably closed for works, with
  replacement buses.

The answer is the finished sentence, not raw data, so a small local model only has to read it out.

### The timetable cache

PTV publishes the whole state's timetable as one GTFS zip of about 260 MB, with one
`google_transit.zip` per mode inside. `hermes ptv-trains refresh` (and the automatic refresh):

1. Looks up the zip's current address in the Open Data portal's catalogue, falling back to the last
   known one.
2. Streams it to disk (never into memory; small boards share RAM with the model).
3. Opens the metro train timetable inside it, finds your station by name (all its platforms), and
   keeps only the trips that stop there and **later** reach a Flinders Street platform. That's what
   makes them citybound.
4. Saves those trips with their service calendar (which days each runs, plus exceptions such as
   public holidays and works) to a cache of about 80 KB, then deletes the zip.

The tool only ever reads this cache, so it answers in well under a second even on a Pi or Jetson.
The cache is rebuilt in the background, in the gateway, when it's older than `refresh_days` or when
the timetable it holds runs out within two days. A lock file stops two rebuilds running at once.
After a misspelt station name it waits 6 hours before downloading again.

Times follow GTFS rules: a trip at "24:30" belongs to the previous day's service, and days are
counted from noon minus 12 hours so daylight-saving changeovers come out right. Yesterday's
after-midnight trips and tomorrow's trains are both included.

### Live data

With a key, each question fetches the GTFS-Realtime metro trip-updates feed (a small download, reused
for 20 seconds so follow-up questions are instant) and lays it over the timetable:

- **Delays:** the live departure from your station and arrival at Flinders Street. If the feed has no
  update for your stop, the delay from the last stop before it is carried forward, as GTFS-Realtime
  intends.
- **Cancellations:** cancelled trips, and trips that skip your station, are reported as cancelled.
- Trains the feed knows about say "on time" or "N minutes late"; others say "timetabled".

If the feed is down, the answer falls back to the timetable and says so.

## Troubleshooting

Start with `hermes ptv-trains status` and `hermes ptv-trains test` (add `-p <agent>` for a named
agent). Errors are logged with `ptv-trains:` in the agent's `logs/agent.log`.

| You see | Why | Fix |
|---|---|---|
| "The train timetable is downloading for the first time" | No cache yet; a background download started | Wait a minute or two, or run `hermes ptv-trains refresh` and watch it |
| "No metro station called 'Ansty'. Did you mean: Anstey Station?" | The station name doesn't match | Fix `station`; `hermes ptv-trains stations ans` searches names |
| "(No live data: PTV_API_KEY is not set.)" | No key in *this agent's* `.env` | Add it (step 3) and restart the gateway |
| "(Live data unavailable, timetable times only.)" | The live feed failed: network, or a wrong key | Check the key; the log has the error. Timetable times are still right |
| "No trains ... The line is probably closed for works" | The published timetable has no trains for over 6 hours, usually planned works with replacement buses | Nothing to fix; check PTV for the bus timetable |
| "A refresh is already running" | Another refresh holds the lock | Wait; a lock older than an hour is cleared automatically |
| `plugins enable` fails, or `ptv-trains` isn't a command | The link points at the wrong folder | The link must point at the folder holding `plugin.yaml`; `ls -l ~/.hermes/plugins/` |
| The agent never uses the tool | The toolset is off for that platform | `hermes tools enable ptv --platform <platform>` |

To keep the 260 MB download out of the gateway entirely, run the refresh from cron instead and set
`refresh_days` to `14` so the gateway rarely does it:

```
15 3 * * 1  /full/path/to/hermes ptv-trains refresh >/dev/null 2>&1    # path from `which hermes`
```

## Changes from Supernova

| Supernova | Here |
|---|---|
| Two tools (next departures, departures by arrival) | One tool with an optional `arrive_by`; a short fixed schema keeps the voice prompt stable |
| Instructions to the model inside the result ("tell the user...") | The result already says it: "too soon to walk there", "cutting it fine", "cancelled" |
| Arrive-by returned the *earliest* trains from now | The *latest* trains that still get you there |
| Any trip calling at both stops | Citybound only (Flinders Street after your stop) |
| Today's services only | Also after-midnight trips and tomorrow's |
| Delay only from your stop's own update | Absolute times, delays carried forward, live arrival time, cancelled trips and skipped stations |
| Live feed down = error | Falls back to the timetable and says so |
| 213 MB zip held in memory | Streamed to disk; the cache keeps only your trips |
| Weekly cron job | Refreshes itself in the background |
| API key in a YAML file | `PTV_API_KEY` in the agent's `.env` |
| A GTFS stop id | A station name |

**Why not PTV's Timetable API v3?** It answers departures in one call with no cache, but needs a
separate developer id and signed requests (applied for by email), and Transport Victoria now
publishes through the Open Data portal. GTFS plus GTFS-Realtime is the current, free route.

## Files

| File | What |
|---|---|
| `__init__.py` | The `train_departures` tool, settings, key lookup, background refresh |
| `timetable.py` | Finds the station, builds the cache from the PTV zip, lists scheduled departures (standard library only) |
| `realtime.py` | Fetches the live feed and applies delays and cancellations |
| `speech.py` | Picks the trains and writes the spoken lines |
| `cli.py` | `hermes ptv-trains refresh / status / stations / test` |

## Licence

MIT: see [LICENSE](LICENSE).

This covers the plugin's own code. The timetable and live data come from the Transport Victoria
open data portal at run time and are subject to that portal's terms.
