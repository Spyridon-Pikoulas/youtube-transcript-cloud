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
    text = server.transcript(Api([ITEM]), "dQw4w9WgXcQ", timestamps=True)
    assert text == "# T\nC · u\nLanguage: English\n\n[00:00] hi\n[1:02:05] there"


def test_serve_answers_initialize_list_and_call_and_skips_notifications(monkeypatch):
    api = Api([{"videoId": "dQw4w9WgXcQ", "error": "Video unavailable"}])
    monkeypatch.setattr(server, "YouTubeTranscriptApi", lambda: api)
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
             {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
              "params": {"name": "get_youtube_transcript", "arguments": {"video": "dQw4w9WgXcQ", "languages": ["de"]}}},
             {"jsonrpc": "2.0", "id": 4, "method": "resources/list"}]
    out = io.StringIO()
    server.serve(io.StringIO("".join(json.dumps(x) + "\n" for x in lines)), out)
    replies = [json.loads(x) for x in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3, 4]
    assert replies[0]["result"]["protocolVersion"] == "2025-06-18"
    assert replies[1]["result"]["tools"][0]["name"] == "get_youtube_transcript"
    assert replies[2]["result"] == {"content": [{"type": "text", "text": "Video unavailable"}], "isError": True}
    assert api.asked == [(["dQw4w9WgXcQ"], ["de"], False)] and replies[3]["error"]["code"] == -32601


def test_server_json_lists_this_version():
    from pathlib import Path
    from youtube_transcript_cloud import __version__
    listing = json.loads((Path(__file__).parent.parent / "server.json").read_text(encoding="utf-8"))
    assert {listing["version"], listing["packages"][0]["version"]} == {__version__}


class Token:
    token = "t"


@pytest.mark.parametrize("name, arguments, actor, body, item, head", [
    ("get_tiktok_transcript", {"video": "7456789012345678901", "speech_to_text": True}, "pikoulas~tiktok-transcripts",
     {"videos": ["7456789012345678901"], "speechToText": True}, {"authorUsername": "nasa", "description": "D", "url": "u"},
     "# TikTok video by @nasa\nD · u"),
    ("get_instagram_transcript", {"reel": "C9xyX2_abcd"}, "pikoulas~instagram-transcripts", {"reels": ["C9xyX2_abcd"]},
     {"authorUsername": "a", "caption": "C", "url": "u"}, "# Instagram reel by @a\nC · u"),
    ("transcribe_video", {"url": "https://media.example/video.mp4", "max_minutes": 5}, "pikoulas~video-transcriber",
     {"urls": ["https://media.example/video.mp4"], "maxVideosPerUrl": 1, "maxMinutesPerVideo": 5}, {"title": "T", "uploader": "U", "url": "u"},
     "# T\nU · u"),
    ("get_podcast_transcript", {"episode": "https://podcasts.apple.com/us/podcast/example/id123?i=456"}, "pikoulas~podcast-transcripts", {"podcasts": ["https://podcasts.apple.com/us/podcast/example/id123?i=456"], "maxEpisodes": 1},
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
        server.spoken(Token(), "get_instagram_transcript", {"reel": "C9xyX2_abcd"})


@pytest.mark.parametrize("value", [
    "https://www.tiktok.com/@nasa/video/7456789012345678901?lang=en",
    "https://m.tiktok.com/v/7456789012345678901.html",
    "tiktok.com/%40test/photo/7456789012345678901/",
    "7456789012345678901",
])
def test_tiktok_single_video_id(value):
    assert server.tiktok(value) == "7456789012345678901"


@pytest.mark.parametrize("url", [
    "https://vm.tiktok.com/ZMxyz123/", "https://vt.tiktok.com/ZMxyz123/?t=12",
    "https://www.tiktok.com/t/ZMxyz123/",
])
def test_tiktok_short_links(url):
    assert server.tiktok(url) == url


@pytest.mark.parametrize("code", ["Abc-de_fg", "C9xyX2_abcd", "0123456789ABCD"])
@pytest.mark.parametrize("prefix", ["", "instagram.com/reels/", "https://instagram.com/alex/p/",
                                   "https://www.instagram.com/reel/", "https://instagram.com/tv/"])
def test_instagram_post_links_and_shortcodes(prefix, code):
    assert server.instagram(prefix + code + ("/?igsh=1" if prefix else "")) == code


@pytest.mark.parametrize("name,arguments", [
    ("get_tiktok_transcript", {"video": "https://www.tiktok.com/@nasa"}),
    ("get_tiktok_transcript", {"video": "https://www.tiktok.com/tag/space"}),
    ("get_tiktok_transcript", {"video": "https://www.tiktok.com/search?q=space"}),
    ("get_tiktok_transcript", {"video": "https://tiktok.com.invalid/@nasa/video/7456789012345678901"}),
    ("get_tiktok_transcript", {"video": "https://vm.tiktok.com/@nasa"}),
    ("get_tiktok_transcript", {"video": "@nasa"}),
    ("get_tiktok_transcript", {"video": "7456789012345678901", "speech_to_text": "false"}),
    ("get_tiktok_transcript", {"video": "7456789012345678901", "profiles": ["@nasa"]}),
    ("get_instagram_transcript", {"reel": "https://instagram.com/nasa/"}),
    ("get_instagram_transcript", {"reel": "https://www.instagram.com/longusername/reels/"}),
    ("get_instagram_transcript", {"reel": "https://www.instagram.com/alex/reel/bad/"}),
    ("get_instagram_transcript", {"reel": "https://www.instagram.com/explore/tags/travel/"}),
    ("get_instagram_transcript", {"reel": "https://www.instagram.com/tag/?next=/reel/AbcDeFgHijK/"}),
    ("get_instagram_transcript", {"reel": "@longusername"}),
    ("get_instagram_transcript", {"reel": {"url": "https://instagram.com/alex/"}}),
    ("get_youtube_transcript", {"video": "https://www.youtube.com/@nasa"}),
    ("get_youtube_transcript", {"video": "https://www.youtube.com/playlist?list=PLabc"}),
    ("get_youtube_transcript", {"video": "https://other.example/watch?v=dQw4w9WgXcQ"}),
    ("get_youtube_transcript", {"video": "https://youtube.com/watch?v=dQw4w9WgXcQ&v=aaaaaaaaaaa"}),
    ("transcribe_video", {"url": "https://www.tiktok.com/tag/space"}),
    ("transcribe_video", {"url": "https://www.instagram.com/nasa/"}),
    ("transcribe_video", {"url": "https://youtube.com/playlist?list=PLABC"}),
    ("transcribe_video", {"url": "https://example.org/a.wav", "max_minutes": 0}),
    ("get_podcast_transcript", {"episode": "https://podcasts.apple.com/us/podcast/name/id123?i=abc"}),
    ("get_podcast_transcript", {"episode": "https://podcasts.apple.com/us/podcast/name/id123", "max_minutes": False}),
])
def test_invalid_mcp_request_never_starts_an_actor(monkeypatch, name, arguments):
    api = Api([])
    api.token = "secret"
    calls = []
    monkeypatch.setattr(server.runs, "call", lambda *args: calls.append(args))
    reply = server.answer({"id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}, lambda: api)
    assert reply["result"]["isError"] and not api.asked and not calls


def test_watch_link_in_playlist_becomes_only_the_video():
    api = Api([ITEM])
    server.transcript(api, "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLabc")
    assert api.asked == [(["dQw4w9WgXcQ"], ["en"], False)]


def test_empty_mcp_result_explains_where_to_check():
    with pytest.raises(RuntimeError, match="Apify Console"):
        server.transcript(Api([]), ITEM["videoId"])


@pytest.mark.parametrize("url", [
    "https://feeds.megaphone.fm/ABC123456789",
    "https://feeds.simplecast.com/abcdef12",
    "https://podcast.example.com/shows/123?format=audio",
    "https://podcasts.apple.com/us/podcast/show/id123",
    "https://cdn.example.com/recording.mp3",
])
def test_feed_and_audio_links_still_only_request_one_episode(monkeypatch, url):
    calls = []
    monkeypatch.setattr(server.runs, "call", lambda token, actor, body: calls.append(body) or [{"text": "spoken"}])
    server.spoken(Token(), "get_podcast_transcript", {"episode": url, "max_minutes": 5})
    assert calls == [{"podcasts": [url], "maxEpisodes": 1, "maxMinutesPerEpisode": 5,
                      "includeTimestamps": False, "markdown": False}]


@pytest.mark.parametrize("name,arguments", [
    ("get_podcast_transcript", {"episode": "https://feeds.simplecast.com/abcdef12"}),
    ("transcribe_video", {"url": "https://cdn.example.com/file.wav"}),
])
@pytest.mark.parametrize("timestamps", [True, False])
def test_partial_mcp_text_preserves_stop_reason_and_billing_warning(monkeypatch, name, arguments, timestamps):
    item = {**ITEM, "isComplete": False, "stoppedBecause": "Stopped near the timeout.",
            "billingStatus": "unconfirmed", "unconfirmedEvent": "audio-minute-base"}
    monkeypatch.setattr(server.runs, "call", lambda *args: [item])
    text = server.spoken(Token(), name, {**arguments, "timestamps": timestamps})
    assert "Partial transcript" in text and item["stoppedBecause"] in text
    assert "unconfirmed" in text and "audio-minute-base" in text
    assert ("[1:02:05] there" if timestamps else item["text"]) in text
    item.update(isComplete=True, stoppedBecause=None, billingStatus="incomplete", unconfirmedEvent=None)
    text = server.spoken(Token(), name, arguments)
    assert "Partial transcript" not in text and "incomplete" in text and item["text"] in text


def test_instagram_hook_appears_above_the_transcript(monkeypatch):
    monkeypatch.setattr(server.runs, "call", lambda *args: [{**ITEM, "hook": "First spoken line"}])
    text = server.spoken(Token(), "get_instagram_transcript", {"reel": "C9xyX2_abcd"})
    assert "First spoken line" in text and text.endswith(ITEM["text"])


def test_billing_warning_from_run_status_and_result_survives_mcp_formatting(monkeypatch):
    run_id = "abc123def456ghi78"
    responses = [{"data": {"id": run_id, "status": "SUCCEEDED", "defaultDatasetId": "AbCdEfGhIjKlMnOpQ",
                           "statusMessage": "Billing incomplete. Check your run charges before retrying."}},
                 [{**ITEM, "billingWarning": "Unconfirmed proxy charge."}]]
    monkeypatch.setattr(server.runs, "request", lambda *args: responses.pop(0))
    text = server.spoken(Token(), "transcribe_video", {"url": "https://cdn.example.com/file.wav"})
    assert "Billing incomplete" in text and "Unconfirmed proxy charge" in text
    assert run_id in text and text.endswith(ITEM["text"])


EXAMPLES = {
    "get_youtube_transcript": {"video": ITEM["videoId"], "languages": ["es", "en"]},
    "get_instagram_transcript": {"reel": "C9xyX2_abcd"},
    "get_tiktok_transcript": {"video": "7456789012345678901", "speech_to_text": True},
    "transcribe_video": {"url": "https://cdn.example.com/file.wav", "max_minutes": 3},
    "get_podcast_transcript": {"episode": "https://feeds.simplecast.com/abcdef12"},
}


def tool(name, **options):
    request = {"method": "tools/call", "id": 1, "params": {"name": name, "arguments": {**EXAMPLES[name], **options}}}
    result = server.answer(request, lambda: server.YouTubeTranscriptApi("token"))["result"]
    return result["isError"], result["content"][0]["text"]


def test_single_recording_tools_advertise_optional_positive_usd_limit():
    assert {t["name"] for t in server.TOOLS} == EXAMPLES.keys() | server.CHANNEL_TOOLS.keys()
    for spec in server.TOOLS:
        if spec["name"] not in EXAMPLES:
            continue
        schema = spec["inputSchema"]
        limit = schema["properties"]["max_total_charge_usd"]
        assert limit["type"] == "number" and limit["exclusiveMinimum"] == 0
        assert "max_total_charge_usd" not in schema["required"]


@pytest.mark.parametrize("name", EXAMPLES)
def test_one_capped_start_then_read_only_gets_with_cutoff_warning(monkeypatch, name):
    run_id, note = "abc123def456ghi78", "Stopped at the spending limit."
    answers = [{"data": {"id": run_id, "status": "RUNNING"}},
               {"data": {"id": run_id, "status": "SUCCEEDED", "statusMessage": note, "defaultDatasetId": "out"}},
               [ITEM]]
    calls = []

    def open_url(request, timeout):
        calls.append((request.get_method(), request.full_url, json.loads(request.data) if request.data else None))
        return io.BytesIO(json.dumps(answers.pop(0)).encode())

    monkeypatch.setattr("urllib.request.urlopen", open_url)
    failed, text = tool(name, timestamps=True, max_total_charge_usd=.01)
    assert not failed and "[00:00] hi" in text and note in text and run_id in text
    assert [method for method, *_ in calls] == ["POST", "GET", "GET"]
    _, url, body = calls[0]
    assert url.endswith("/runs?waitForFinish=60&maxTotalChargeUsd=0.01")
    assert not {"max_total_charge_usd", "maxTotalChargeUsd"} & body.keys()
    assert body["includeTimestamps"]
    if name == "get_youtube_transcript":
        assert body["videos"] == ["https://www.youtube.com/watch?v=dQw4w9WgXcQ"]
        assert body["languages"] == ["es", "en"] and not body["speechToText"]
    assert calls[1][1].endswith(f"/actor-runs/{run_id}?waitForFinish=60")
    assert calls[2][1].endswith("/datasets/out/items?clean=1")


@pytest.mark.parametrize("name", EXAMPLES)
def test_reject_invalid_or_misspelled_mcp_limits_before_network(monkeypatch, name):
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: pytest.fail("unexpected paid run"))
    for bad in (None, 0, False, True, -1, "0.1", float("inf"), float("nan"), 10 ** 400):
        failed, text = tool(name, max_total_charge_usd=bad)
        assert failed and "max_total_charge_usd" in text
    assert tool(name, maxTotalChargeUsd=.01)[0]


@pytest.mark.parametrize("name", EXAMPLES)
def test_capped_start_timeout_never_resubmits(monkeypatch, name):
    calls = []

    def timeout_start(request, timeout):
        calls.append(request.full_url)
        raise TimeoutError()

    monkeypatch.setattr("urllib.request.urlopen", timeout_start)
    failed, text = tool(name, max_total_charge_usd=.00005)
    assert failed and "Check Apify Console" in text
    assert len(calls) == 1 and calls[0].endswith("&maxTotalChargeUsd=0.00005")


@pytest.mark.parametrize("rows", [[], [{"error": "Insufficient budget."}]])
def test_cutoff_without_text_keeps_run_link_and_reason(monkeypatch, rows):
    run_id = "abc123def456ghi78"
    answers = [{"data": {"id": run_id, "status": "SUCCEEDED", "defaultDatasetId": "out",
                         "statusMessage": "Spending limit reached."}}, rows]
    monkeypatch.setattr(server.runs, "request", lambda *a: answers.pop(0))
    failed, text = tool("get_youtube_transcript", max_total_charge_usd=.00005)
    assert failed and "Spending limit reached." in text and f"https://console.apify.com/actors/runs/{run_id}" in text
