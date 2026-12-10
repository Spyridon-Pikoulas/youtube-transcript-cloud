import json

from youtube_transcript_cloud import api as m
from youtube_transcript_cloud.cli import main

VID = "dQw4w9WgXcQ"
ITEM = {"videoId": VID, "title": "T", "language": "en", "text": "hi",
        "segments": [{"text": "hi", "start": 0, "duration": 1}], "availableLanguages": []}


def test_prints_the_format_and_fails_on_a_missing_one(monkeypatch, capsys):
    other = "-bcdefghijk"
    monkeypatch.setattr(m.YouTubeTranscriptApi, "run", lambda self, v, l=("en",), t=True:
                        [ITEM, {"videoId": other, "error": "Video unavailable"}])
    assert main([VID, "\\" + other, "--format", "json", "--apify-token", "x"]) == 1
    out, err = capsys.readouterr()
    assert json.loads(out) == [[{"text": "hi", "start": 0.0, "duration": 1.0}]] and other in err
