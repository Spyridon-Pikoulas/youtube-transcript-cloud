"""youtube-transcript-cloud <video ids or URLs> [--languages de en] [--format json]
youtube-transcript-cloud --list-transcripts <video>
youtube-transcript-cloud mcp            (an MCP server on stdio)"""

from __future__ import annotations

import argparse
import sys

from .api import ApifyError, CouldNotRetrieveTranscript, YouTubeTranscriptApi
from .formatters import FORMATS


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["mcp"]:
        from .server import serve
        return serve()
    p = argparse.ArgumentParser(prog="youtube-transcript-cloud",
                                description="YouTube transcripts read on Apify, compatible with youtube-transcript-api's CLI.")
    p.add_argument("video_ids", nargs="+", help="video IDs or URLs; mask a leading hyphen as \\-abc")
    p.add_argument("--languages", nargs="+", default=["en"], help="the languages to prefer, in order")
    p.add_argument("--format", choices=sorted(FORMATS), default="pretty")
    p.add_argument("--list-transcripts", action="store_true", help="the caption tracks each video has")
    p.add_argument("--apify-token", help="defaults to APIFY_TOKEN")
    a = p.parse_args(argv)
    ids = [v.replace("\\-", "-", 1) if v.startswith("\\-") else v for v in a.video_ids]
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # transcripts come in any script; a Windows code page fails on most
    try:
        api = YouTubeTranscriptApi(a.apify_token)
        if a.list_transcripts:
            for v in ids:
                print(api.list(v))
            return 0
        got = api.fetch_all(ids, a.languages)
    except (ApifyError, CouldNotRetrieveTranscript, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    fetched = [t for t in got.values() if not isinstance(t, Exception)]
    for e in (t for t in got.values() if isinstance(t, Exception)):
        print(e, file=sys.stderr)
    if fetched:
        print(FORMATS[a.format]().format_transcripts(fetched))
    return 0 if len(fetched) == len(got) else 1


if __name__ == "__main__":
    sys.exit(main())
