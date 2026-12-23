# youtube-transcript-cloud

Read YouTube captions from Python, your shell or an MCP client. Check a watchlist
for new uploads, supply individual links, or process existing Apify datasets in
batches of up to 1,000 rows.
Python 3.9+ with no runtime dependencies.

The [YouTube Transcript Scraper](https://apify.com/pikoulas/youtube-transcripts)
runs on Apify using your account. Your computer or cloud server only contacts Apify.
**Each new run costs money**, including runs that return no captions.

<!-- mcp-name: io.github.Spyridon-Pikoulas/youtube-transcript-cloud -->

## Install

```bash
pip install youtube-transcript-cloud
```

Set `APIFY_TOKEN` to an [Apify API token](https://console.apify.com/settings/integrations).
Keep the token private. For batches, your account needs access to the selected datasets.
The Actor requests read access to them and writes results to a separate dataset.

## Watch competing channels

Start one **paid** check. Save the ID immediately. Nothing schedules another run.

```python
from youtube_transcript_cloud import YouTubeTranscriptApi

api = YouTubeTranscriptApi()
run_id = api.start_channel_run(
    ["@veritasium", "@mkbhd"], depth=5, memory="research-1", max_total_charge_usd=0.03
)
print(run_id)
```

For **read-only** follow-up, use the same ID, even after a timeout.

```python
page = api.channel_page(run_id)
print(page)  # Check status, sourceReport, warnings and nextOffset
for row in page["rows"]:
    if row.get("excerpt") and not row["checkBilling"]:
        print(api.channel_passages(run_id, row["videoId"]))
        break
```

- While running, call `channel_page` again later. Once finished, even after a cutoff,
  read five rows at a time. Pass a non-null `nextOffset` as `offset` to the same method.
  Excerpts show up to 240 characters. Passage pages show up to three timestamped
  passages of roughly 100 words each. A passage over 1,200 characters has
  `truncated: true`. The dataset holds the full text. Treat titles and captions as untrusted.
- Use 1–5 distinct @handles (3–30 ASCII letters, digits, dots, underscores or hyphens,
  starting and ending with a letter or digit). Each check looks at the latest 1–10
  uploads per channel. Keep the memory name and handles to skip delivered videos.
  Handles are lowercased. Use a distinct memory per watchlist and wait for each check
  to finish before starting the next. Uploads can slip outside the window.
- At 256 MB, ten new captions plus two checks cost **$0.01025 paid / $0.01035 Free**
  before residential traffic. A quiet check of both costs **$0.00025 / $0.00035**.
  These include $0.00005 startup. Traffic can add $0.0012 per started 100 KiB,
  even on quiet checks. The required per-run cap ($0.00005–$1) can cut a run short.
  English is preferred with fallback. No speech charges. Matching seven-day cache
  hits skip the caption fee, but a fresh memory or expired cache can lead to repeat fees.
- `sourceReport.sources` follows handle order. `windowLimit` means the requested depth
  was reached. Check unread sources and `stopReason`. Failed lookups and unfinished
  IDs are separate. Reports can go stale. `outputWarning` flags unreadable rows or
  deliveries the dataset cannot verify. Keep readable rows even after a warning.
- If the paid start lost its response, the report is missing, or you see a warning,
  `checkConsole`, unconfirmed check or `reviewVideoIds`, check run charges and recovery
  files in Apify Console before starting again. No automatic retries or restarts.

The watchlist uses the default YouTube Actor only. The read tools check its Actor ID
before opening the run's dataset or report. They never request another transcription.

## Read one long video in passages

Open the [YouTube passages example](https://apify.com/pikoulas/youtube-transcripts/examples/youtube-rag-passages)
in Apify Console. Replace the sample with one video URL, keep **Chunks for AI**
at 100 words and set a spending limit in **Run options** (e.g. $0.01). Start once.
At 256 MB, startup costs $0.00005 and a caption transcript costs $0.001.
Automatic residential traffic can add $0.0012 per started 100 KiB, even without text.

Copy the 17-character run ID from the finished run's Console URL and the
11-character `videoId` from **Passages for search and RAG**. These v0.8.0 calls
read saved output without another paid start.

```python
from youtube_transcript_cloud import YouTubeTranscriptApi

api = YouTubeTranscriptApi()
run_id, video_id = input("Run ID: ").strip(), input("Video ID: ").strip()
offset = 0
while offset is not None:
    page = api.channel_passages(run_id, video_id, offset=offset)
    if page["checkBilling"]:
        print("Check billing in Apify Console.")
    print(page["passages"])
    offset = page["nextOffset"]
```

In MCP, call `get_youtube_channel_passages` with `run_id` and `video_id`.
Pass each `nextOffset` as `offset` until it is null. `get_youtube_transcript`
starts a new paid full-text run. For `truncated: true`, read the full passage
in the dataset. Export before the [run and dataset expire](https://docs.apify.com/storage#data-retention).

## Process a YouTube dataset

Replace the example ID with a completed scraper run's `defaultDatasetId`.
This first batch scans up to 100 source rows with a **$0.12 run limit**.
Start **once** and save the returned run ID.

```python
from youtube_transcript_cloud import YouTubeTranscriptApi

api = YouTubeTranscriptApi()
run_id = api.start_dataset_run(
    ["AbCdEfGhIjKlMnOpQ"],
    max_rows=100,
    max_total_charge_usd=0.12,
    max_video_duration_seconds=600,
    batch_report=True,
    languages=["en", "es"],
    reuse_days=7,
)
print(run_id, flush=True)
```

Use the **run ID** to check progress or retrieve results later. Every call to
`dataset_results` uses only GET requests, so you can repeat this step after a timeout
or a lost connection without starting another paid run.

```python
batch = api.dataset_results(run_id, timeout=60)
print(batch.status, batch.status_message)
if not batch.done:
    print("Still running. Check this run ID again later.")

for video_id, row in batch.videos.items():
    if row.get("text"):
        print(video_id, row["language"], row["text"])

for row in batch.errors:
    print(row.get("videoId") or row.get("source"), row.get("error", "Missing caption text"))
```

- Supply 1–10 dataset IDs, each 17 letters or digits. `max_rows` is required and
  counts **every row scanned across the datasets in order**, including skipped
  rows and duplicates. Its range is 1–1,000. Repeated dataset IDs are read once.
- Use video rows from [YouTube Scraper by Pikoulas](https://apify.com/pikoulas/youtube)
  or [YouTube Scraper by Streamers](https://apify.com/streamers/youtube-scraper).
  By default each row needs a YouTube video link in `url` or `videoUrl`, or an 11-character
  `videoId`. The Actor skips ambiguous identifiers, comments, playlists and channels.
  It processes each distinct video once per run.
- **Mixed exports.** If `url` points to a product and `recordingUrl` holds its demo,
  add `dataset_url_field="recordingUrl"` to each batch. This selects the exact
  top-level column in every dataset. Only one YouTube video URL per cell qualifies.
  Blank cells, bare IDs and joined links are skipped without trying other columns.
  Comment and non-video rows stay excluded. Names are case-sensitive, 1–128 ASCII
  letters, digits, underscores or hyphens, starting with a letter or underscore.
- Batches request captions and timestamps. By default they can return a fallback
  language. Use `strict_languages=True` to skip unmatched captions. Set
  `caption_type="manual"` or `"auto"` to require one type. See [caption selection](#caption-selection).
- `max_video_duration_seconds=600` keeps whole videos up to and including ten
  minutes. Longer videos and unknown lengths still count toward the scan but
  have no transcript fee, even on a cache hit. Omit for any length. Startup and
  proxy traffic can still cost money.
- `reuse_days` defaults to zero. Choose 1–30 days to cache matching results in your
  Apify account. Keep the same ordered languages, strict setting and caption type.
  Switching modes can incur a new charge. Rows marked `cached` have no transcript fee.
- `timeout` controls how long to wait for the run, in seconds. The default is
  1,800. Use zero for a snapshot. Reading the output takes additional time.
  The run continues when you stop waiting.
- `batch.done` includes failed, aborted and timed-out runs. Check `batch.status`
  for `SUCCEEDED` and inspect the message and errors even then. `batch.items` holds
  all output rows so far, including import errors. `batch.videos` maps each returned
  video ID to its raw row, with `segments` for timestamped captions.
  Skipped inputs and videos left unread at a cutoff may have no output row.
- Each snapshot includes earlier results. Update your records by video ID to avoid
  duplicates. If the **start** request fails before you get an ID, check Apify
  Console for an existing run before trying again.

### Reconcile a batch after a cutoff

With `batch_report=True` the Actor saves `BATCH-REPORT.json` at no extra event
charge. Read it by run ID after the run ends, including after a failure.

```python
from youtube_transcript_cloud import ApifyError

try:
    report = api.batch_report(run_id)
except ApifyError as exc:
    print(exc)  # Keep the run ID and inspect the existing output.
else:
    print(report["datasets"], report["stopReason"])
    for row in report["rows"]:
        print(row["datasetNumber"], row["rowOffset"], row["videoId"], row["outcome"])
    print("Review first", report["reviewVideoIds"])
    print("Unfinished", report["unprocessedVideoIds"])
```

Dataset numbers start at 1 in selection order after deduplication. Offsets are
absolute and zero-based. Repeated IDs share one outcome. Check read errors and
unvisited datasets separately. Only scanned positions appear.

Check `reviewVideoIds` against charges and any `recoveryKey` in the run's key-value
store. If `stopReason` is `billing`, check charges even with an empty review list.
`unprocessedVideoIds` lists unfinished IDs once with no recorded transcript charge.
It excludes review cases, failed lookups, exclusions and partial transcripts.
The method uses only GET requests and never retries paid work. A running job,
missing report, unreadable store or invalid report raises `ApifyError`. Keep the
same ID for `dataset_results` and check Console before starting another run.

### Continue with a later batch

After you check the first batch, start a **new paid run** for source rows
101–200. Keep the source dataset unchanged.

```python
next_id = api.start_dataset_run(
    ["AbCdEfGhIjKlMnOpQ"],
    dataset_offset=100,
    max_rows=100,
    max_total_charge_usd=0.12,
    max_video_duration_seconds=600,
    batch_report=True,
    languages=["en", "es"],
    reuse_days=7,
)
print(next_id, flush=True)
```

- `dataset_offset` skips that many source rows, starting at zero. Supply
  exactly one dataset ID with this option. Omit it for multiple datasets.
  For batches of 100, use offsets 0, 100, 200 and so on. If 100 scanned rows
  yield 80 videos after skips and duplicates, the next offset is still 100.
- `max_total_charge_usd` sets [Apify's total run limit](https://docs.apify.com/api/v2/actors-runs-post)
  in positive USD, including startup and residential proxy traffic. Omit it
  to leave Apify's usual limits in place. Two $0.12 runs have separate limits
  and can cost up to $0.24 together.
- A run can scan the whole batch and stop before delivering all transcripts.
  If polling times out, read the **existing ID** again. If the run ended early,
  check the status message, recovery files and missing video IDs before moving
  on. Starting the same batch again or encountering the same video in another
  batch can incur another charge. Use matching languages and `reuse_days` from
  the first run for cache hits. Every new run still incurs startup.

## Individual videos

```python
from youtube_transcript_cloud import YouTubeTranscriptApi

api = YouTubeTranscriptApi()
transcript = api.fetch("dQw4w9WgXcQ", languages=["de", "en"])
for snippet in transcript:
    print(snippet.start, snippet.text)

# One run for a list of IDs or video URLs
results = api.fetch_all(["dQw4w9WgXcQ", "https://youtu.be/jNQXAC9IVRw"])
for video_id, result in results.items():
    if isinstance(result, Exception):
        print(video_id, result)
    else:
        print(video_id, result.to_raw_data())
```

`fetch`, `fetch_all`, `list` and `run` each start a synchronous run. Use the
dataset workflow for jobs that may outlast the five-minute synchronous endpoint.
`api.run(videos)` returns the raw rows, including titles, channels, publication dates
and available languages. Watch links with playlist parameters select just the video.

### Caption selection

On the default Actor, `fetch` and `fetch_all` request only your language families in
preference order. The CLI uses the same policy. Both `en` and `en-GB` accept other English
variants. The first matching language wins, with manual captions preferred within it.
If no family matches, `fetch` raises `NoTranscriptFound` and `fetch_all` returns the
exception for that video. No captions at all gives `TranscriptsDisabled`.

For an exact regional tag, use `run` or `start_dataset_run` with `strict_languages=True`.
This example requests only manually written Brazilian Portuguese captions.

```python
rows = api.run(
    ["dQw4w9WgXcQ"],
    languages=["pt-BR"],
    strict_languages=True,
    caption_type="manual",
)
for row in rows:
    if row.get("error"):
        print(row["error"], row.get("availableLanguages"))
    else:
        print(row["language"], row["text"])
```

- A bare code like `pt` accepts regional variants. A tag like `pt-BR` or `zh-Hant`
  requires the exact tag in strict mode. Use hyphens. Codes ignore case.
  The default language list is `["en"]`. Caption type defaults to `"any"`.
- In strict mode, a missing match has no caption fee. Startup and any residential
  traffic still cost money. A match in this one-video example costs $0.00105 at
  default memory before proxy fees. A miss costs $0.00005 before proxy fees.
- Raw `run`, dataset imports and the YouTube MCP tool keep language fallback by
  default. A returned fallback can be billed. Custom Actors keep the original
  request format unless you opt into new settings. They may charge for captions
  that the compatibility methods reject.

### Moving from youtube-transcript-api

Use `from youtube_transcript_cloud import YouTubeTranscriptApi` for the
common [youtube-transcript-api](https://github.com/jdepoix/youtube-transcript-api)
workflows. The constructor accepts `apify_token` or uses the environment.

- `api.list(video_id)` reads one English-first transcript and can incur a caption
  charge. Its matching track's `fetch()` reuses that result. Use `find_transcript`,
  `find_manually_created_transcript` or `find_generated_transcript` on the list.
- Fetching another track normally starts a run for its language and type. With the
  default Actor, if manual `en-US` precedes manual `en`, requesting the listed
  manual `en` would select `en-US`. In that case `track.fetch()` raises
  `NoTranscriptFound` before a new run. If tracks change between listing and
  fetching, the client can reject a mismatch only after delivery and a caption
  fee may still apply.
- `FetchedTranscript` exposes `language_code`, `is_generated` and `to_raw_data()`.
  The `formatters` module provides `JSONFormatter`, `PrettyPrintFormatter`,
  `TextFormatter`, `SRTFormatter` and `WebVTTFormatter`.
- `CouldNotRetrieveTranscript` covers missing rows, `NoTranscriptFound`,
  `TranscriptsDisabled`, `VideoUnavailable` and `RequestBlocked`. `ApifyError`
  covers run or API failures. `translate()` raises `NotTranslatable`.
  `preserve_formatting` has no effect. There are no proxy or cookie options.

## Command line

```bash
youtube-transcript-cloud dQw4w9WgXcQ https://youtu.be/jNQXAC9IVRw --languages de en --format json > transcripts.json
youtube-transcript-cloud --list-transcripts dQw4w9WgXcQ
```

Choose `pretty` (default), `json`, `text`, `srt` or `webvtt`. Missing results
go to standard error and set a nonzero exit code.

## MCP for AI agents

Run `youtube-transcript-cloud mcp` over stdio. Use the Python API for dataset imports.

```json
{
  "mcpServers": {
    "youtube-transcripts": {
      "command": "uvx",
      "args": ["youtube-transcript-cloud", "mcp"],
      "env": {"APIFY_TOKEN": "YOUR_APIFY_TOKEN"}
    }
  }
}
```

For [channel monitoring](#watch-competing-channels), call **`start_youtube_channel_run`**
once with the user's explicit `channels`, `depth`, `memory` and `max_total_charge_usd`.
This incurs fees. Use **`get_youtube_channel_page`** with `run_id` and
**`get_youtube_channel_passages`** with `run_id` and `video_id` for read-only follow-up.
Both accept `offset`. Never restart a paid check to page through results.

These five **single-recording tools** each start a paid run and accept `timestamps`.

| Tool | Input |
| --- | --- |
| `get_youtube_transcript` | One YouTube video ID or link, optionally `languages` in preference order |
| [`get_tiktok_transcript`](https://apify.com/pikoulas/tiktok-transcripts) | One numeric video ID, video URL or short link. Set `speech_to_text` to true for Whisper fallback if captions are absent. |
| [`get_instagram_transcript`](https://apify.com/pikoulas/instagram-transcripts) | A Reel or video post link, or its 9–14 character shortcode. Includes the first spoken line if it starts in the first three seconds. |
| [`transcribe_video`](https://apify.com/pikoulas/video-transcriber) | One recorded media URL or supported page such as Loom, TED or SoundCloud. Live streams, X and Vimeo pages are unsupported. |
| [`get_podcast_transcript`](https://apify.com/pikoulas/podcast-transcripts) | Apple Podcasts episode or show link, RSS feed or audio file. A show or feed selects one recent episode. Uses a timed publisher transcript when available, otherwise Whisper. |

Profile, hashtag and playlist links are outside the single-video tools' scope.
Generic media pages are limited to one recording. For video transcription and podcasts,
`max_minutes` limits the preview to a positive whole number of minutes.
Podcast feeds can use extensionless URLs such as `https://feeds.simplecast.com/abcdef12`.

**Limit spending per call.** All five single-recording tools accept `max_total_charge_usd` as a
positive number. For example, call `transcribe_video` with these arguments.

```json
{"url": "https://example.org/talk.mp3", "max_minutes": 2, "max_total_charge_usd": 0.02}
```

Replace the URL with a public recording. Two Whisper minutes cost $0.010
including the $0.004 start at 8 GB. Proxy traffic also counts toward the $0.02
limit. A tight budget can leave partial text or no result. Omit the dollar
limit to keep Apify's usual limits.

The single-recording tools show reported interruptions and billing warnings above the available
text. Check the run link when provided, or look in Apify Console if the connection
failed before you got a run ID. Each repeat starts another paid run with its own limit.

## What you pay

One YouTube run that delivers 80 new captions from 100 scanned rows costs
**$0.08005** at default memory before residential traffic. Three billed proxy units
add $0.0036, for **$0.08365**. There is no separate dataset import fee.
The row cap bounds the scan. Proxy use can still vary.

| Actor | Default run start | Delivered result |
| --- | ---: | --- |
| YouTube | $0.00005 at 256 MB | $0.001 per new caption transcript |
| TikTok | $0.0005 at 256 MB, $0.002 at 4 GB with speech fallback enabled | $0.001 per caption transcript or $0.003 per started Whisper minute |
| Instagram | $0.002 at 4 GB | $0.003 per started Whisper minute |
| Video Transcriber | $0.004 at 8 GB | $0.003 per started Whisper minute |
| Podcast Transcripts | $0.0004 at 8 GB before the scheduled change below | $0.003 per started Whisper minute. Publisher transcripts have no separate fee before the change. |

Podcast pricing is scheduled to change on **24 December 2026 at 21:35:40.911 UTC**.
From then, the default 8 GB start is $0.004 and each timed publisher transcript
costs $0.005 flat, even for a short preview. The Whisper base rate stays the same.

YouTube starts cost $0.00005 per GB. The other tools cost $0.0005 per GB,
except Podcast Transcripts at $0.00005 per GB until the change. One unit minimum.
Whisper uses the base model and rounds up each recording separately.
Residential traffic, when used, costs $0.0012 per billed 100 KB unit.
Video Transcriber requests at least five units when it uses residential proxy.
Missing captions and failed reads can still incur startup and proxy charges.
Check each linked Actor for current rates and source restrictions.

This project is not affiliated with youtube-transcript-api, YouTube, TikTok, Instagram or Apple.

## License

MIT
