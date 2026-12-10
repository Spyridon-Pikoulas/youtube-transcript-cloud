"""An MCP server on stdio (newline-delimited JSON-RPC), with no SDK so the package stays dependency-free.
Tools: `get_youtube_transcript`, and each speech-to-text Actor's in `SPEECH`."""

from __future__ import annotations

import json
import sys

from . import __version__, runs
from .api import YouTubeTranscriptApi

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
TIMESTAMPS = {"type": "boolean", "description": "Each line with its start time, [mm:ss]"}
MINUTES = {"type": "integer", "description": "Transcribe only the first minutes, and pay only for those"}
YOUTUBE = {
    "name": "get_youtube_transcript",
    "description": "The transcript of a YouTube video (or Short) from its captions, with its title, channel and "
                   "language. Optionally each line with its start time.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "video": {"type": "string", "description": "A YouTube video URL or ID"},
            "languages": {"type": "array", "items": {"type": "string"},
                          "description": "Caption languages to prefer, in order, e.g. [\"de\", \"en\"]. Default: en, "
                                         "else the video's own language"},
            "timestamps": TIMESTAMPS,
        },
        "required": ["video"],
    },
    "annotations": {"readOnlyHint": True, "openWorldHint": True},
}
# Each speech tool: its MCP definition, the Actor it runs, the Actor's input from the tool's arguments, and the
# heading of the transcript from the Actor's item.
SPEECH = {
    "get_tiktok_transcript": (
        "The transcript of a TikTok video from its captions, or by speech-to-text (Whisper) when it has none "
        "and `speech_to_text` is on, with its author, description and language.",
        {"video": {"type": "string", "description": "A TikTok video URL, or a vm.tiktok.com short link"},
         "speech_to_text": {"type": "boolean", "description": "Transcribe the sound of a video without captions "
                                                              "(charged per minute)"},
         "timestamps": TIMESTAMPS},
        "pikoulas~tiktok-transcripts",
        lambda a: {"videos": [a["video"]], "speechToText": bool(a.get("speech_to_text"))},
        lambda i: (f"TikTok video by @{i.get('authorUsername')}", i.get("description"))),
    "get_instagram_transcript": (
        "The transcript of an Instagram Reel or video post by speech-to-text (Whisper), with its author, caption, "
        "hook (the first 3 seconds' line) and language.",
        {"reel": {"type": "string", "description": "A reel or video post URL (instagram.com/reel/...), or its "
                                                   "shortcode"},
         "timestamps": TIMESTAMPS},
        "pikoulas~instagram-transcripts",
        lambda a: {"reels": [a["reel"]]},
        lambda i: (f"Instagram reel by @{i.get('authorUsername')}", i.get("caption"))),
    "transcribe_video": (
        "The transcript of a video or audio page by speech-to-text (Whisper): Loom, TED, SoundCloud, Vimeo, X, "
        "news sites and about 1,000 others, or a direct media file URL, with its title and language.",
        {"url": {"type": "string", "description": "The page of one video or audio, or a media file's URL"},
         "max_minutes": MINUTES, "timestamps": TIMESTAMPS},
        "pikoulas~video-transcriber",
        lambda a: {"urls": [a["url"]], "maxVideosPerUrl": 1, **minutes(a, "maxMinutesPerVideo")},
        lambda i: (i.get("title") or i.get("url"), i.get("uploader"))),
    "get_podcast_transcript": (
        "The transcript of a podcast episode: the publisher's own where the feed has one, else by speech-to-text "
        "(Whisper), with the show, episode title and language. A show's URL gives its newest episode.",
        {"episode": {"type": "string", "description": "An Apple Podcasts episode URL (with ?i=...) or show URL"},
         "max_minutes": MINUTES, "timestamps": TIMESTAMPS},
        "pikoulas~podcast-transcripts",
        lambda a: {"podcasts": [a["episode"]], "maxEpisodes": 1, **minutes(a, "maxMinutesPerEpisode")},
        lambda i: (f"{i.get('podcastTitle')}: {i.get('episodeTitle')}", i.get("publishedAt"))),
}
TOOLS = [YOUTUBE] + [{"name": name, "description": description,
                      "inputSchema": {"type": "object", "properties": properties, "required": [next(iter(properties))]},
                      "annotations": {"readOnlyHint": True, "openWorldHint": True}}
                     for name, (description, properties, *_) in SPEECH.items()]


def minutes(arguments: dict, field: str) -> dict:
    return {field: arguments["max_minutes"]} if arguments.get("max_minutes") else {}


def clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


def page(title: str, byline: list, item: dict, timestamps: bool) -> str:
    head = [f"# {title}", " · ".join(str(x) for x in byline if x), f"Language: {item.get('languageName') or item.get('language')}"]
    body = ("\n".join(f"[{clock(s['start'])}] {s['text']}" for s in item["segments"])
            if timestamps and item.get("segments") else item["text"])
    return "\n".join(head) + "\n\n" + body


def transcript(api: YouTubeTranscriptApi, video: str, languages: list[str] | None = None, timestamps: bool = False) -> str:
    item = api.run([video], languages or ["en"], timestamps)[0]
    if not item.get("text"):
        raise RuntimeError(item.get("error") or "No transcript")
    language = f"{item.get('languageName') or item.get('language')}{' (auto-generated)' if item.get('isAutoGenerated') else ''}"
    return page(item.get("title") or item.get("videoId"), [item.get("channel"), item.get("url")],
                {**item, "languageName": language}, timestamps)


def spoken(api: YouTubeTranscriptApi, name: str, arguments: dict) -> str:
    _, _, actor, body, heading = SPEECH[name]
    timestamps = bool(arguments.get("timestamps"))
    items = runs.call(api.token, actor, {**body(arguments), "includeTimestamps": timestamps, "markdown": False})
    item = next((i for i in items if i.get("text")), items[0] if items else {})
    if not item.get("text"):
        raise RuntimeError(item.get("noTranscriptReason") or "No transcript")
    title, line = heading(item)
    return page(title, [line, item.get("url") or item.get("episodeUrl")], item, timestamps)


def answer(request: dict, api) -> dict | None:
    """The response to one JSON-RPC message; None for a notification."""
    method, rid, params = request.get("method"), request.get("id"), request.get("params") or {}
    if rid is None:
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = {"protocolVersion": asked if asked in VERSIONS else VERSIONS[0], "capabilities": {"tools": {}},
                  "serverInfo": {"name": "youtube-transcript-cloud", "version": __version__}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call" and params.get("name") in {t["name"] for t in TOOLS}:
        name, arguments = params["name"], params.get("arguments") or {}
        try:
            text = transcript(api(), **arguments) if name == YOUTUBE["name"] else spoken(api(), name, arguments)
            result = {"content": [{"type": "text", "text": text}], "isError": False}
        except Exception as e:  # a tool's failure goes back to the model as its result
            result = {"content": [{"type": "text", "text": str(e)}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Unknown method {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def serve(stdin=None, stdout=None) -> int:
    if stdin is None:
        for stream in (sys.stdin, sys.stdout):
            stream.reconfigure(encoding="utf-8")  # MCP is UTF-8; Windows' console default isn't
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    made = []

    def api():  # made at the first call, so a client can list the tools before a token is set
        if not made:
            made.append(YouTubeTranscriptApi())
        return made[0]

    for line in stdin:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            reply = answer(request, api)
        if reply:
            stdout.write(json.dumps(reply) + "\n")
            stdout.flush()
    return 0
