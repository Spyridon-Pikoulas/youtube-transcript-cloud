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
        headers={"Content-Type": "application/json",
                 "User-Agent": f"youtube-transcript-cloud/{__version__}"})
    r.add_unredirected_header("Authorization", f"Bearer {token}")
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


def _validate_run_id(run_id: str) -> None:
    if not isinstance(run_id, str) or not RESOURCE_ID.fullmatch(run_id):
        raise ValueError("Provide the 17-character Apify run ID.")


def results(token: str, run_id: str, timeout: float) -> DatasetResults:
    _validate_run_id(run_id)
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


def _validate_outcome(row: dict) -> None:
    vid, outcome = row["videoId"], row["outcome"]
    if outcome == "invalid":
        if vid is not None or row["directOverlap"]:
            raise ValueError
    elif not isinstance(vid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{11}", vid):
        raise ValueError
    if outcome == "partial":
        if not isinstance(row["cached"], bool):
            raise ValueError
    elif "cached" in row:
        raise ValueError
    if "billingStatus" in row:
        allowed = {"review": ("confirmed", "unconfirmed", "incomplete"),
                   "partial": ("unconfirmed", "incomplete"), "delivered": ("unconfirmed",)}
        if row.get("cached") or row["billingStatus"] not in allowed.get(outcome, ()):
            raise ValueError
    if "recoveryKey" in row:
        if (outcome not in ("delivered", "partial", "cached", "languages", "noCaptions", "failed")
                or row["recoveryKey"] != f"recovery-{vid}.json"):
            raise ValueError


def _validate_report(report: dict) -> None:
    """Reject incomplete reports and conflicting retry advice before returning the Actor's JSON."""
    limit, scanned, rows = report["rowLimit"], report["scannedRows"], report["rows"]
    if (type(limit) is not int or type(scanned) is not int or not 1 <= limit <= 1000
            or not isinstance(rows, list) or len(rows) != scanned or scanned > limit):
        raise ValueError
    sources = report["datasets"]
    if (not isinstance(sources, list) or not 1 <= len(sources) <= 10
            or report["stopReason"] is not None and not isinstance(report["stopReason"], str)):
        raise ValueError
    positions = []
    start = rows[0]["rowOffset"] if rows and len(sources) == 1 else 0
    if type(start) is not int or start < 0:
        raise ValueError
    for number, source in enumerate(sources, 1):
        count = source["scannedRows"]
        if (type(source["datasetNumber"]) is not int or source["datasetNumber"] != number
                or not isinstance(source["status"], str) or not source["status"]
                or type(count) is not int or not 0 <= count <= scanned):
            raise ValueError
        positions.extend((number, start + i) for i in range(count))
    if len(positions) != scanned:
        raise ValueError
    videos = {}
    for position, row in zip(positions, rows):
        vid, outcome = row["videoId"], row["outcome"]
        if (type(row["datasetNumber"]) is not int or type(row["rowOffset"]) is not int
                or (row["datasetNumber"], row["rowOffset"]) != position
                or not isinstance(outcome, str) or not outcome
                or row["duplicate"] is not (vid in videos) or not isinstance(row["directOverlap"], bool)):
            raise ValueError
        _validate_outcome(row)
        if vid is None:
            continue
        details = {k: v for k, v in row.items() if k not in ("datasetNumber", "rowOffset", "duplicate")}
        if videos.setdefault(vid, details) != details:
            raise ValueError
    if (report["unprocessedVideoIds"] != [v for v, r in videos.items() if r["outcome"] == "unprocessed"]
            or report["reviewVideoIds"] != [v for v, r in videos.items()
                                            if r["outcome"] == "review" or "billingStatus" in r or "recoveryKey" in r]):
        raise ValueError


def batch_report(token: str, run_id: str) -> dict:
    _validate_run_id(run_id)
    try:
        run = _poll(token, run_id, time.monotonic())
    except (ApifyError, OSError, HTTPException, ValueError):
        raise ApifyError(f"Could not check run {run_id}. Retry batch_report('{run_id}').") from None
    if run["status"] not in DONE:
        raise ApifyError(f"Run {run_id} has not finished. Check batch_report('{run_id}') later.")
    store = run.get("defaultKeyValueStoreId")
    if not isinstance(store, str) or not RESOURCE_ID.fullmatch(store):
        raise ApifyError(f"No valid output store for run {run_id}. Check dataset_results('{run_id}').")
    try:
        report = request(token, f"/key-value-stores/{store}/records/BATCH-REPORT.json")
    except (ApifyError, OSError, HTTPException, ValueError):
        raise ApifyError(f"BATCH-REPORT.json unavailable for run {run_id}. Check batch_report=True, storage access "
                         f"and dataset_results('{run_id}') before starting another paid run.") from None
    try:
        _validate_report(report)
    except (KeyError, TypeError, ValueError):
        raise ApifyError(f"Invalid BATCH-REPORT.json for run {run_id}. Check output and charges before retrying.") from None
    return report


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
