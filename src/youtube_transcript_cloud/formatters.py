from __future__ import annotations

import json
import pprint

from .api import FetchedTranscript


class Formatter:
    """Subclass it and implement both methods, each returning a string."""

    def format_transcript(self, transcript: FetchedTranscript, **kwargs) -> str:
        raise NotImplementedError

    def format_transcripts(self, transcripts: list[FetchedTranscript], **kwargs) -> str:
        raise NotImplementedError


class JSONFormatter(Formatter):
    """Keyword arguments go to `json.dumps`."""

    def format_transcript(self, transcript, **kwargs):
        return json.dumps(transcript.to_raw_data(), **kwargs)

    def format_transcripts(self, transcripts, **kwargs):
        return json.dumps([t.to_raw_data() for t in transcripts], **kwargs)


class PrettyPrintFormatter(Formatter):
    def format_transcript(self, transcript, **kwargs):
        return pprint.pformat(transcript.to_raw_data(), **kwargs)

    def format_transcripts(self, transcripts, **kwargs):
        return pprint.pformat([t.to_raw_data() for t in transcripts], **kwargs)


class TextFormatter(Formatter):
    def format_transcript(self, transcript, **kwargs):
        return "\n".join(s.text for s in transcript)

    def format_transcripts(self, transcripts, **kwargs):
        return "\n\n\n".join(self.format_transcript(t) for t in transcripts)


class _Cues(Formatter):
    HEADER = ""
    MARK = ","

    def stamp(self, seconds: float) -> str:
        ms = round(seconds * 1000)
        return f"{ms // 3_600_000:02d}:{ms // 60_000 % 60:02d}:{ms // 1000 % 60:02d}{self.MARK}{ms % 1000:03d}"

    def cue(self, i: int, start: float, end: float, text: str) -> str:
        raise NotImplementedError

    def format_transcript(self, transcript, **kwargs):
        snippets = list(transcript)
        cues = []
        for i, s in enumerate(snippets):
            end = s.start + s.duration
            if i + 1 < len(snippets):
                end = min(end, snippets[i + 1].start)  # overlapping captions would stack on screen
            cues.append(self.cue(i + 1, s.start, end, s.text))
        return self.HEADER + "\n\n".join(cues) + "\n"

    def format_transcripts(self, transcripts, **kwargs):
        return "\n\n\n".join(self.format_transcript(t) for t in transcripts)


class SRTFormatter(_Cues):
    def cue(self, i, start, end, text):
        return f"{i}\n{self.stamp(start)} --> {self.stamp(end)}\n{text}"


class WebVTTFormatter(_Cues):
    HEADER = "WEBVTT\n\n"
    MARK = "."

    def cue(self, i, start, end, text):
        return f"{self.stamp(start)} --> {self.stamp(end)}\n{text}"


FORMATS = {"json": JSONFormatter, "pretty": PrettyPrintFormatter, "text": TextFormatter,
           "srt": SRTFormatter, "webvtt": WebVTTFormatter}
