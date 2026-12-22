import json

from youtube_transcript_cloud import api as m
from youtube_transcript_cloud.cli import main

VID = "dQw4w9WgXcQ"
ITEM = {"videoId": VID, "title": "T", "language": "en", "text": "hi",
        "segments": [{"text": "hi", "start": 0, "duration": 1}], "availableLanguages": []}


def test_prints_the_format_and_fails_on_a_missing_one(monkeypatch, capsys):
    other = "-bcdefghijk"
    monkeypatch.setattr(m.YouTubeTranscriptApi, "run", lambda self, v, l=("en",), t=True, **options:
                        [ITEM, {"videoId": other, "error": "Video unavailable"}])
    assert main([VID, "\\" + other, "--format", "json", "--apify-token", "x"]) == 1
    out, err = capsys.readouterr()
    assert json.loads(out) == [[{"text": "hi", "start": 0.0, "duration": 1.0}]] and other in err


def test_cli_reports_missing_language_without_fallback_or_retry(monkeypatch, capsys):
    import io

    bodies = []

    def post(request, timeout):
        bodies.append(json.loads(request.data))
        return io.BytesIO(json.dumps([{"videoId": VID, "error": m.NO_MATCH,
                                       "availableLanguages": [{"code": "fr"}]}]).encode())

    monkeypatch.setattr(m.urllib.request, "urlopen", post)
    assert main([VID, "--languages", "en-GB", "--apify-token", "token"]) == 1
    out, err = capsys.readouterr()
    assert not out and "en-GB" in err and "fr" in err
    assert len(bodies) == 1 and bodies[0]["languages"] == ["en"] and bodies[0]["strictLanguages"]
