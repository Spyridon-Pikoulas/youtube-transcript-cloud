"""Start Apify runs and read their output without resubmitting work."""

from __future__ import annotations

import json
import math
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from decimal import Decimal
from http.client import HTTPException

from . import __version__

API = "https://api.apify.com/v2"
DONE = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}
RESOURCE_ID = re.compile(r"[A-Za-z0-9]{17}")
PAGE = 100


class ApifyError(Exception):
    """Apify refused the call, the run failed, or its response could not be read."""


@dataclass
class DatasetResults:
    """A snapshot of the output, including any rows from unfinished or failed runs."""

    run_id: str
    status: str
    status_message: str
    items: list[dict]

    @property
    def done(self) -> bool:
        return self.status in DONE

    @property
    def videos(self) -> dict[str, dict]:
        """Rows by video ID, including videos with an error."""
        return {row["videoId"]: row for row in self.items if row.get("videoId")}

    @property
    def errors(self) -> list[dict]:
        """Import errors and rows without usable caption text."""
        return [row for row in self.items if row.get("error") or not row.get("videoId") or not row.get("text")]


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
        advice = " Check Apify Console before starting another paid run." if body is not None and e.code >= 500 else ""
        raise ApifyError(f"Apify answered {e.code}: {message}{advice}") from None
    except (OSError, HTTPException, ValueError) as e:
        advice = " Check Apify Console before starting another paid run." if body is not None else ""
        raise ApifyError(f"Could not read the Apify response ({type(e).__name__}).{advice}") from None


def _run_path(actor: str, max_total_charge_usd: float | None, *, wait: bool = False) -> str:
    params = ["waitForFinish=60"] if wait else []
    if max_total_charge_usd is not None:
        if type(max_total_charge_usd) not in (int, float) or not 0 < max_total_charge_usd <= sys.float_info.max:
            raise ValueError("max_total_charge_usd must be a positive finite number.")
        params.append(f"maxTotalChargeUsd={Decimal(str(max_total_charge_usd)):f}")
    return f"/acts/{actor}/runs" + ("?" + "&".join(params) if params else "")


def start(token: str, actor: str, body: dict, *, max_total_charge_usd: float | None = None) -> str:
    response = request(token, _run_path(actor, max_total_charge_usd), body)
    data = response.get("data") if isinstance(response, dict) else None
    run_id = data.get("id") if isinstance(data, dict) else None
    if not isinstance(run_id, str) or not RESOURCE_ID.fullmatch(run_id):
        raise ApifyError("No run ID returned. Check Apify Console before starting another paid run.")
    return run_id


def _status(response, run_id: str) -> dict:
    data = response.get("data") if isinstance(response, dict) else None
    if not isinstance(data, dict) or data.get("id") != run_id:
        raise ApifyError("Response did not identify this run.")
    if not isinstance(data.get("status"), str) or not data["status"]:
        raise ApifyError("Missing or invalid run status.")
    return data


def _poll(token: str, run_id: str, end: float) -> dict:
    while True:
        wait = math.ceil(min(60, max(0, end - time.monotonic())))
        run = _status(request(token, f"/actor-runs/{run_id}?waitForFinish={wait}"), run_id)
        if run["status"] in DONE or wait == 0 or time.monotonic() >= end:
            return run
        time.sleep(min(0.25, max(0, end - time.monotonic())))


def results(token: str, run_id: str, timeout: float) -> DatasetResults:
    if not isinstance(run_id, str) or not RESOURCE_ID.fullmatch(run_id):
        raise ValueError("Provide the 17-character Apify run ID.")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout < 0:
        raise ValueError("timeout must be a nonnegative number of seconds.")
    end = time.monotonic() + timeout
    try:
        run = _poll(token, run_id, end)
        snapshot = DatasetResults(run_id, run["status"], run.get("statusMessage") or "", [])
        dataset = run.get("defaultDatasetId")
        if not dataset and snapshot.status != "SUCCEEDED":
            return snapshot
        if not isinstance(dataset, str) or not RESOURCE_ID.fullmatch(dataset):
            raise ApifyError("Missing or invalid output dataset ID.")
        # Apify's dataset itemCount can lag the actual rows, even at completion.
        # The Actor can emit source errors in addition to its 1,000 video rows.
        while True:
            offset = len(snapshot.items)
            rows = request(token, f"/datasets/{dataset}/items?offset={offset}&limit={PAGE}")
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise ApifyError(f"Could not read output rows at offset {offset}.")
            snapshot.items.extend(rows)
            if len(snapshot.items) > 1010:
                raise ApifyError("More rows than expected for a caption dataset run. Check the run ID.")
            if len(rows) < PAGE:
                return snapshot
    except (ApifyError, OSError, HTTPException, ValueError) as exc:
        raise ApifyError(f"Could not read run {run_id} ({exc}). Retry dataset_results('{run_id}').") from exc


def call(token: str, actor: str, body: dict, timeout: float = 1800, *,
         max_total_charge_usd: float | None = None) -> list[dict]:
    """The run's dataset items once it succeeds. A run still going at `timeout` is left to finish, its
    items then in the Apify console."""
    response = request(token, _run_path(actor, max_total_charge_usd, wait=True), body)
    data = response.get("data") if isinstance(response, dict) else None
    run_id = data.get("id") if isinstance(data, dict) else None
    if not isinstance(run_id, str) or not run_id.isalnum():
        raise ApifyError("No run ID returned. Check Apify Console before starting another paid run.")
    console = f"https://console.apify.com/actors/runs/{run_id}"
    try:
        run = _status(response, run_id)
        if run["status"] not in DONE:
            run = _poll(token, run_id, time.monotonic() + timeout)
        if run["status"] not in DONE:
            raise ApifyError(f"The run is still going after {timeout:.0f} seconds.")
        note = run.get("statusMessage") or ""
        if run["status"] != "SUCCEEDED":
            raise ApifyError(f"The run ended {run['status']}: {note or 'no message'}")
        dataset = run.get("defaultDatasetId")
        if not isinstance(dataset, str) or not dataset.isalnum():
            raise ApifyError("Missing or invalid output dataset ID.")
        rows = request(token, f"/datasets/{dataset}/items?clean=1")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ApifyError("The output dataset response was malformed.")
        if not rows:
            raise ApifyError(f"No transcript row was returned. {note}".strip())
        if re.search(r"billing|charge|recover|spending limit|stopped", str(note), re.I):
            return [{**row, "runWarning": f"{note} {console}"} for row in rows]
        return rows
    except (ApifyError, OSError, HTTPException, ValueError) as exc:
        raise ApifyError(f"{exc} Check run {run_id} before starting another paid run. {console}") from exc
