"""A run of any Actor, started and then waited on, for the speech-to-text Actors whose runs outlast the
300 s that run-sync-get-dataset-items holds a connection."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from . import __version__
from .api import ApifyError

API = "https://api.apify.com/v2"
DONE = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}


def request(token: str, path: str, body: dict | None = None):
    r = urllib.request.Request(
        API + path, data=None if body is None else json.dumps(body).encode(), method="GET" if body is None else "POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "User-Agent": f"youtube-transcript-cloud/{__version__}"})
    try:
        with urllib.request.urlopen(r, timeout=90) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as e:
        try:
            message = json.load(e)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = e.reason
        raise ApifyError(f"Apify answered {e.code}: {message}") from None


def call(token: str, actor: str, body: dict, timeout: float = 1800) -> list[dict]:
    """The run's dataset items once it succeeds. A run still going at `timeout` is left to finish, its
    items then in the Apify console."""
    run = request(token, f"/acts/{actor}/runs?waitForFinish=60", body)["data"]
    end = time.monotonic() + timeout
    while run["status"] not in DONE:
        if time.monotonic() > end:
            raise ApifyError(f"The run {run['id']} is still going after {timeout:.0f} s; its results will be in "
                             f"https://console.apify.com/actors/runs/{run['id']}")
        run = request(token, f"/actor-runs/{run['id']}?waitForFinish=60")["data"]
    if run["status"] != "SUCCEEDED":
        raise ApifyError(f"The run ended {run['status']}: {run.get('statusMessage') or 'no message'}")
    return request(token, f"/datasets/{run['defaultDatasetId']}/items?clean=1")
