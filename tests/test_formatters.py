import json

from youtube_transcript_cloud.api import FetchedTranscript, FetchedTranscriptSnippet
from youtube_transcript_cloud.formatters import JSONFormatter, SRTFormatter, TextFormatter, WebVTTFormatter

T = FetchedTranscript([FetchedTranscriptSnippet("hi", 0.0, 2.0), FetchedTranscriptSnippet("there", 1.5, 3661.25)],
                      "dQw4w9WgXcQ", "English", "en", False)


def test_json_is_the_raw_data():
    assert json.loads(JSONFormatter().format_transcripts([T])) == [T.to_raw_data()]


def test_text_is_a_line_per_snippet():
    assert TextFormatter().format_transcript(T) == "hi\nthere"


def test_srt_cues_end_where_the_next_starts():
    assert SRTFormatter().format_transcript(T) == ("1\n00:00:00,000 --> 00:00:01,500\nhi\n\n"
                                                   "2\n00:00:01,500 --> 01:01:02,750\nthere\n")


def test_webvtt_has_its_header_and_dots():
    assert WebVTTFormatter().format_transcript(T).startswith("WEBVTT\n\n00:00:00.000 --> 00:00:01.500\nhi")
