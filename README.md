# youtube-transcript-cloud

YouTube transcripts from Python, the command line or an AI agent that keep working on AWS, GCP,
Azure, Vercel and other cloud servers, where YouTube blocks most direct requests (`RequestBlocked`,
`IpBlocked`). The interface is compatible with
[youtube-transcript-api](https://github.com/jdepoix/youtube-transcript-api)'s, so moving over is
an import line. The transcripts are read by the
[YouTube Transcript Scraper](https://apify.com/pikoulas/youtube-transcripts) on Apify, with your
Apify API token. No proxy to buy or manage.

<!-- mcp-name: io.github.Spyridon-Pikoulas/youtube-transcript-cloud -->

## Install

```bash
pip install youtube-transcript-cloud
# or from GitHub
pip install git+https://github.com/Spyridon-Pikoulas/youtube-transcript-cloud
```

No dependencies beyond the standard library, Python 3.9 and newer. Get a token at
[apify.com](https://apify.com) (free sign-up), under **Settings → API & Integrations**, and set it
as `APIFY_TOKEN`.

## Python

```python
from youtube_transcript_cloud import YouTubeTranscriptApi

ytt_api = YouTubeTranscriptApi()  # or YouTubeTranscriptApi(apify_token="...")
transcript = ytt_api.fetch("dQw4w9WgXcQ", languages=["de", "en"])

for snippet in transcript:
    print(snippet.start, snippet.text)

transcript.language_code, transcript.is_generated
transcript.to_raw_data()  # [{"text": "...", "start": 0.0, "duration": 1.54}, ...]
```

Moving from youtube-transcript-api:

```python
# from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_cloud import YouTubeTranscriptApi
```

Many videos in one call, read in a single run:

```python
results = ytt_api.fetch_all(["dQw4w9WgXcQ", "https://youtu.be/jNQXAC9IVRw"])
# {video_id: FetchedTranscript, or the error it raised}
```

The caption tracks a video has:

```python
for t in ytt_api.list("dQw4w9WgXcQ"):
    print(t.language_code, t.language, t.is_generated)
```

`find_transcript`, `find_manually_created_transcript` and `find_generated_transcript` work as you
know them. Formatters too: `JSONFormatter`, `PrettyPrintFormatter`, `TextFormatter`, `SRTFormatter`
and `WebVTTFormatter` from `youtube_transcript_cloud.formatters`. The errors have the same names:
`NoTranscriptFound`, `TranscriptsDisabled`, `VideoUnavailable`, `RequestBlocked`, all subclasses of
`CouldNotRetrieveTranscript`. `ApifyError` means Apify refused the call (a wrong token, no credit).

`ytt_api.run(videos)` gives the Actor's own items: title, channel, publish date, views, duration,
language and text with each video.

## Command line

```bash
youtube-transcript-cloud dQw4w9WgXcQ https://youtu.be/jNQXAC9IVRw --languages de en --format json > transcripts.json
youtube-transcript-cloud --list-transcripts dQw4w9WgXcQ
```

Formats: `pretty` (default), `json`, `text`, `srt`, `webvtt`.

## AI agents (MCP)

`youtube-transcript-cloud mcp` is an MCP server on stdio. Its tools, each run on Apify with your
token and each optionally with timestamps:

- `get_youtube_transcript`: a YouTube video URL or ID, preferred languages.
- `get_tiktok_transcript`: a TikTok video URL; its captions, or speech-to-text when it has none
  and `speech_to_text` is on ([TikTok Transcript Scraper](https://apify.com/pikoulas/tiktok-transcripts)).
- `get_instagram_transcript`: a Reel or video post URL, by speech-to-text, with its hook
  ([Instagram Transcript](https://apify.com/pikoulas/instagram-transcripts)).
- `transcribe_video`: the page of a video or audio on Loom, TED, SoundCloud, Vimeo, X and about
  1,000 other sites, or a media file URL, by speech-to-text
  ([Video Transcriber](https://apify.com/pikoulas/video-transcriber)).
- `get_podcast_transcript`: an Apple Podcasts episode or show URL (a show gives its newest
  episode); the publisher's transcript where the feed has one, else speech-to-text
  ([Podcast Transcripts](https://apify.com/pikoulas/podcast-transcripts)).

`transcribe_video` and `get_podcast_transcript` take `max_minutes` to transcribe, and pay for, only
the start. For Claude Desktop, Cursor and other MCP clients:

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

## What it costs

The Actor charges $0.001 per transcript ($1 per 1,000) to your Apify account. Videos without
captions and failed reads are free. When YouTube blocks a run, it switches to Apify's residential
proxy and its traffic is charged too, about $0.0002 a transcript. Apify's free plan includes
monthly credit that covers a few thousand transcripts.

The other tools' Actors charge their own prices, on each Actor's page: speech-to-text (Whisper base)
is $0.003 a minute, and a TikTok transcript from its captions $0.001.

## Differences from youtube-transcript-api

- Video URLs (watch, youtu.be, Shorts, embed, live) work wherever a video ID does.
- A language matches its regional variants: `en` finds `en-GB`.
- `translate()` raises `NotTranslatable`: translated captions aren't offered.
- `list()` reads one transcript to see the tracks, so it costs one; `fetch()` on that track then
  costs nothing more.
- There are no proxy or cookie options: the requests go out from Apify.
- `preserve_formatting` is accepted and has no effect.

This project is not affiliated with youtube-transcript-api, YouTube, TikTok, Instagram or Apple.

## License

MIT
