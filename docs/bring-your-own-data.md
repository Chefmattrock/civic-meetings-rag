# Bring your own data

An instance answers questions about whatever you have loaded into it. This page shows how to load a place and its YouTube channel, first with the Massachusetts files that ship in `data/`, then with your own state and channel. It uses no paid service.

## Before you start

You need the quick start from the [README](../README.md) done up to the migrations: Postgres running, the backend virtualenv active, and `alembic upgrade head` applied. The commands below run from `backend/` with the virtualenv active.

You also need `yt-dlp` (`pip install -e ".[ingest]"` provides it). `ffmpeg` and `whisper.cpp` are needed only for videos that have no captions; see "Optional tools" in [configuration](configuration.md).

## The two kinds of file

**Places** (`data/jurisdictions_seed.csv`) list the jurisdictions an instance can know about:

| Column | Meaning |
|---|---|
| `name` | The place's name, for example `Barnstable`. |
| `state` | Two-letter state code. |
| `fips_code` | Optional; a federal place code, for tidiness. |
| `jurisdiction_type` | One of `city`, `town`, `village`, `borough`, `county`, `township`. |
| `population` | Optional. |
| `official_website` | Optional. |

**Channels** (for example `data/ma_channels_manual.csv`) say which YouTube channel carries a place's meetings:

| Column | Meaning |
|---|---|
| `name` | The place, **spelled exactly as in the places file**. This is how a channel is linked to a place. |
| `state` | Two-letter state code, matching the place. |
| `jurisdiction_type` | Kept for readability; the importer takes the type from the places file. |
| `channel_url` | A channel URL: `https://www.youtube.com/@handle` or `https://www.youtube.com/channel/UC...`. |
| `channel_title` | Optional label. Defaults to `name`. |

A channel row whose `name` and `state` match no place is not linked to anything, and the importer then marks that channel rejected, so it is never fetched. If a channel seems to vanish after an import, check the spelling against the places file.

## Example 1: the Massachusetts files, as they are

`data/jurisdictions_seed.csv` holds 524 Massachusetts places. `data/ma_channels_manual.csv` (28 channels) and `data/ma_channels_batch2.csv` (6 more) pair some of them with their channels. They are real public channels, shipped as a ready-made example.

```bash
python -m scripts.import_jurisdictions                    # the TARGET_STATE scope; MA by default
python -m scripts.import_channels                         # data/ma_channels_manual.csv
python -m scripts.import_channels --csv ../data/ma_channels_batch2.csv
```

Each command prints how many rows it loaded. Importing is safe to repeat.

The places in the seed come from the public dataset [`grammakov/USA-cities-and-states`](https://github.com/grammakov/USA-cities-and-states), which is CC0, plus a hand-kept list of Massachusetts cities and towns.

## Example 2: your own state and channel

Say your state is Rhode Island (`RI`). The steps are the same for any state.

**1. Generate the places for your state.** This downloads a public Census list of places and counties and writes a CSV. Use `--output`, because without it the command replaces the shipped Massachusetts file. For a state other than Massachusetts the list is a rough starting point, not a curated list of governments: it includes unincorporated places, labels every place a `city`, and names a county on its own row (the Rhode Island file has 73 rows, and Providence appears in it as a county). That is fine for this tool, because what matters is that a name is in the file.

```bash
python -m scripts.generate_seed_data --state RI --output ../data/ri_seed.csv
```

**2. Write a channel file.** Find a real public channel that posts the place's meetings. Make a CSV with the header below and one row per channel. A channel is matched to a place by `name` and `state` alone (the `jurisdiction_type` column is not used for matching), so `name` must be exactly a name that appears in the places file you just made. Check with `grep -n "^Providence," ../data/ri_seed.csv`:

```csv
name,state,jurisdiction_type,channel_url,channel_title
Providence,RI,city,https://www.youtube.com/channel/UCiar53Ea-EHr2BPOMrC2uWA,Providence City Council
```

Save it as `data/ri_channels.csv`. That row is a real public channel, so you can follow the steps as written; use your own place and channel for a real instance.

**3. Point the scope at your state** by setting `TARGET_STATE=RI` in the `.env` at the repository root. The importer and the report also take `--state RI`, and the commands below pass it so the example works either way; the transcription worker has no `--state` and reads `TARGET_STATE` (or takes `--all-states`).

**4. Import both files.**

```bash
python -m scripts.import_jurisdictions --csv ../data/ri_seed.csv --state RI
python -m scripts.import_channels --csv ../data/ri_channels.csv
```

**5. Check what you loaded.**

```bash
python -m scripts.coverage_report --state RI
```

The funnel should show your places, and "With a YouTube channel" should be the number of rows you wrote. If it is lower, a name did not match.

## Fetching, transcribing and indexing

Now run the pipeline for one channel. Using `--urls` and `--limit` keeps a first run small. The URL must be the one in your channel file.

```bash
CHANNEL=https://www.youtube.com/channel/UCiar53Ea-EHr2BPOMrC2uWA      # your channel's URL, as in your CSV

python -m workers.fetch_videos --urls "$CHANNEL"
python -m workers.fetch_transcripts --limit 10
python -m workers.embed_chunks
```

- `fetch_videos` lists the channel's newest 100 videos and keeps those from the last year whose titles look like meetings (words such as council, board, committee, commission, hearing, agenda). It prints how many it added. If it adds none, the channel may not title its videos that way; see [architecture](architecture.md) for where the filter lives.
- `fetch_transcripts --limit 10` takes captions for ten pending videos. Each ends as `success` or `no_captions`. Seeing `no_captions` is normal: many channels do not publish captions.
- `embed_chunks` cuts the successful transcripts into searchable chunks.

**If `fetch_transcripts` stops with "YouTube is blocking caption requests".** YouTube refuses caption requests from some networks (cloud servers in particular) and from an address that has made many requests. The worker then stops and exits with an error, and the videos it could not fetch stay `pending`: a block is never recorded as `no_captions`. Wait and run it again later, try a different network, or skip captions and use the whisper.cpp path below, which downloads the audio instead. A failure that is not a block (a dropped connection, say) leaves just that video pending and the run carries on.

### Videos with no captions: the whisper.cpp path

For those, transcribe the audio locally. This needs `yt-dlp`, `ffmpeg`, `whisper-cli` and a model (see [configuration](configuration.md)). It is slow on a CPU, so start with one video, and `--max-minutes` limits how much of each video is transcribed:

```bash
python -m workers.transcribe_whisper_cpp --include-pending --limit 1 --max-minutes 5 \
  --channel-urls "$CHANNEL"
python -m workers.embed_chunks
```

`--include-pending` takes a video that has not been tried yet and skips the caption step, so you can use this path on any video. Without it the worker handles only videos already marked `no_captions`. The worker uses `TARGET_STATE`; add `--all-states` if your channel's state is not the one in `.env`.

## Ask a question

Start the API and the frontend (see the README) and open `http://localhost:3001/chat`, or ask from the command line:

```bash
curl -s http://localhost:8000/api/chat \
  -H 'Content-Type: application/json' \
  -H "X-Anonymous-User-Id: $(python3 -c 'import uuid; print(uuid.uuid4())')" \
  -d '{"message": "What was discussed about parking?"}'
```

The answer comes back with `citations`: for each source video, its title, a link that opens it at the moment in question, and the excerpt. Without an OpenAI key, search is by keyword and the answer is a grouped set of excerpts, not a written summary. Chunks that contain every word of your question rank first; if none does, you get the chunks that contain any of them, best match first. A question about something nobody said can still bring back excerpts that share a common word with it ("board", say), listed after better matches, and finds nothing only when none of its words appears anywhere. Ask about a topic that appears in the transcripts you loaded, and open the citations to check.

## Growing the corpus

- Run `fetch_videos` without `--urls` to fetch every imported channel, and `fetch_transcripts` without `--limit` to take captions for every pending video. All workers pick up where they stopped, so you can interrupt and rerun them.
- Run `transcribe_whisper_cpp` without `--limit` (and, if you like, with `--max-minutes 0` for full-length transcription) to work through the `no_captions` backlog. `scripts/run_asr.sh` wraps it with sensible defaults for a long run and logs to `data/asr_run.log`.
- `python -m scripts.coverage_report` shows how far along you are.
- With an Agent.ai key, `python -m workers.discover_channels` can find channels for places that have none, so you do not write the channel file by hand. Its guesses are scored; low-confidence ones are left for review through the [admin API](operating-safely.md).
