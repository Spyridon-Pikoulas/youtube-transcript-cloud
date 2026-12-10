import io
import json

import pytest

from youtube_transcript_cloud import server

ITEM = {"videoId": "dQw4w9WgXcQ", "title": "T", "channel": "C", "url": "u", "language": "en", "languageName": "English",
        "text": "hi there", "segments": [{"text": "hi", "start": 0, "duration": 1}, {"text": "there", "start": 3725, "duration": 1}]}


class Api:
    def __init__(self, items):
        self.items, self.asked = items, []

    def run(self, videos, languages, timestamps):
        self.asked.append((videos, languages, timestamps))
        return self.items


def test_transcript_has_a_header_and_timed_lines():
    text = server.transcript(Api([ITEM]), "x", timestamps=True)
    assert text == "# T\nC · u\nLanguage: English\n\n[00:00] hi\n[1:02:05] there"


def test_serve_answers_initialize_list_and_call_and_skips_notifications(monkeypatch):
    api = Api([{"videoId": "x", "error": "Video unavailable"}])
    monkeypatch.setattr(server, "YouTubeTranscriptApi", lambda: api)
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
             {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
              "params": {"name": "get_youtube_transcript", "arguments": {"video": "x", "languages": ["de"]}}},
             {"jsonrpc": "2.0", "id": 4, "method": "resources/list"}]
    out = io.StringIO()
    server.serve(io.StringIO("".join(json.dumps(x) + "\n" for x in lines)), out)
    replies = [json.loads(x) for x in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3, 4]
    assert replies[0]["result"]["protocolVersion"] == "2025-06-18"
    assert replies[1]["result"]["tools"][0]["name"] == "get_youtube_transcript"
    assert replies[2]["result"] == {"content": [{"type": "text", "text": "Video unavailable"}], "isError": True}
    assert api.asked == [(["x"], ["de"], False)] and replies[3]["error"]["code"] == -32601


def test_server_json_lists_this_version():
    from pathlib import Path
    from youtube_transcript_cloud import __version__
    listing = json.loads((Path(__file__).parent.parent / "server.json").read_text(encoding="utf-8"))
    assert {listing["version"], listing["packages"][0]["version"]} == {__version__}


class Token:
    token = "t"


@pytest.mark.parametrize("name, arguments, actor, body, item, head", [
    ("get_tiktok_transcript", {"video": "v", "speech_to_text": True}, "pikoulas~tiktok-transcripts",
     {"videos": ["v"], "speechToText": True}, {"authorUsername": "nasa", "description": "D", "url": "u"},
     "# TikTok video by @nasa\nD · u"),
    ("get_instagram_transcript", {"reel": "r"}, "pikoulas~instagram-transcripts", {"reels": ["r"]},
     {"authorUsername": "a", "caption": "C", "url": "u"}, "# Instagram reel by @a\nC · u"),
    ("transcribe_video", {"url": "w", "max_minutes": 5}, "pikoulas~video-transcriber",
     {"urls": ["w"], "maxVideosPerUrl": 1, "maxMinutesPerVideo": 5}, {"title": "T", "uploader": "U", "url": "u"},
     "# T\nU · u"),
    ("get_podcast_transcript", {"episode": "e"}, "pikoulas~podcast-transcripts", {"podcasts": ["e"], "maxEpisodes": 1},
     {"podcastTitle": "P", "episodeTitle": "E", "publishedAt": "2026-12-01", "episodeUrl": "u"}, "# P: E\n2026-12-01 · u"),
])
def test_a_speech_tool_runs_its_actor_and_heads_its_transcript(monkeypatch, name, arguments, actor, body, item, head):
    calls = []
    monkeypatch.setattr(server.runs, "call", lambda token, a, b: calls.append((a, b)) or [{**item, "language": "en", "text": "hi"}])
    assert server.spoken(Token(), name, arguments) == head + "\nLanguage: en\n\nhi"
    assert calls == [(actor, {**body, "includeTimestamps": False, "markdown": False})]


def test_a_speech_item_without_text_gives_its_reason(monkeypatch):
    monkeypatch.setattr(server.runs, "call", lambda *a: [{"noTranscriptReason": "No speech found."}])
    with pytest.raises(RuntimeError, match="No speech found."):
        server.spoken(Token(), "get_instagram_transcript", {"reel": "r"})
