"""Capped channel checks and bounded reads from the YouTube Actor alone."""

from __future__ import annotations

import re
from http.client import HTTPException

from . import runs
from .runs import ApifyError

ACTOR_ID = "S6eODdgHDMJhAIxeh"
HANDLE = r"^@[A-Za-z0-9][A-Za-z0-9._-]{1,28}[A-Za-z0-9]$"
MEMORY = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,59}$"
VIDEO = r"^[A-Za-z0-9_-]{11}$"
MAX_ROWS = 55  # 5 sources, 10 videos each and up to one error per source
READ_ERRORS = (ApifyError, HTTPException, OSError, ValueError, TypeError, KeyError, OverflowError)


def start(token, channels, depth, memory, cap):
    if (not isinstance(channels, list) or not 1 <= len(channels) <= 5
            or any(not isinstance(c, str) or not re.fullmatch(HANDLE, c) for c in channels)
            or len(set(c.lower() for c in channels)) != len(channels)):
        raise ValueError("Supply 1–5 distinct YouTube @handles, 3–30 ASCII characters each after @.")
    if type(depth) is not int or not 1 <= depth <= 10:
        raise ValueError("depth must be an integer from 1 to 10.")
    if not isinstance(memory, str) or not re.fullmatch(MEMORY, memory):
        raise ValueError("Use a memory name of 1–60 ASCII letters, digits, _ or -, starting with a letter or digit.")
    if type(cap) not in (int, float) or not .00005 <= cap <= 1:
        raise ValueError("max_total_charge_usd must be between 0.00005 and 1.")
    body = {"videos": [], "channels": [c.lower() for c in channels], "maxVideosPerSource": depth,
            "onlyNew": True, "memory": memory, "reuseDays": 7, "sourceReport": True,
            "speechToText": False, "chunkWords": 100, "markdown": False}
    path = runs._run_path(ACTOR_ID, cap) + "&memory=256&restartOnError=false"
    try:
        run = runs.request(token, path, body)["data"]
        run_id = run["id"]
        if not runs.RESOURCE_ID.fullmatch(run_id) or run["actId"] != ACTOR_ID:
            raise ValueError
        return run_id
    except READ_ERRORS:
        raise ApifyError("Channel start unconfirmed. Check Apify Console before starting another paid run.") from None


def _run(token, run_id, offset, maximum):
    runs._validate_run_id(run_id)
    if type(offset) is not int or not 0 <= offset < maximum:
        raise ValueError(f"offset must be an integer from 0 to {maximum - 1}.")
    try:
        data = runs._status(runs.request(token, f"/actor-runs/{run_id}"), run_id)
        statuses = runs.DONE | {"READY", "RUNNING", "TIMING-OUT", "ABORTING"}
        if data.get("actId") != ACTOR_ID or data["status"] not in statuses:
            raise ValueError
        return data
    except READ_ERRORS:
        raise ApifyError(f"Cannot verify YouTube Transcripts run {run_id}. Check the run ID and permissions.") from None


def _rows(token, run, fields, offset, limit):
    dataset = run["defaultDatasetId"]
    if not runs.RESOURCE_ID.fullmatch(dataset):
        raise ValueError
    result = runs.request(token, f"/datasets/{dataset}/items?offset={offset}&limit={limit}&fields={fields}&skipEmpty=false")
    if not isinstance(result, list) or len(result) > limit or any(not isinstance(row, dict) for row in result):
        raise ValueError
    return result


def _report(token, run):
    store = run["defaultKeyValueStoreId"]
    if not runs.RESOURCE_ID.fullmatch(store):
        raise ValueError
    data = runs.request(token, f"/key-value-stores/{store}/records/SOURCE-REPORT.json")
    depth, sources, rows, stop = (data[key] for key in ("maxVideosPerSource", "sources", "rows", "stopReason"))
    if (type(depth) is not int or not 1 <= depth <= 10 or not isinstance(sources, list)
            or not 1 <= len(sources) <= 5 or not isinstance(rows, list) or len(rows) > 50
            or stop not in (None, "billing", "limit", "blocked", "timeout", "storage", "interrupted")):
        raise ValueError
    summary, positions = [], []
    for i, source in enumerate(sources, 1):
        count, status = source["observed"], source["status"]
        check = source.get("checkBillingStatus")
        if (source["type"] != "channel" or type(source["sourceNumber"]) is not int or source["sourceNumber"] != i
                or type(count) is not int or not 0 <= count <= depth
                or status not in ("listed", "windowLimit", "empty", "notRead", "interrupted", "limit",
                                  "timeout", "readError", "billing", "storage")
                or check not in (None, "confirmed", "notCharged", "unconfirmed")):
            raise ValueError
        if status in ("listed", "windowLimit", "empty"):
            expected = "windowLimit" if count == depth else "listed" if count else "empty"
            if status != expected or (check is None and stop != "interrupted"):
                raise ValueError
        elif status == "notRead" and count:
            raise ValueError
        elif check is not None and (status not in ("timeout", "limit") or not count):
            raise ValueError
        summary.append({"sourceNumber": i, "observed": count, "status": status, "checkBillingStatus": check})
        positions.extend((i, j + 1) for j in range(count))
    if len(positions) != len(rows):
        raise ValueError
    videos = {}
    for location, row in zip(positions, rows):
        vid, outcome = row["videoId"], row["outcome"]
        if (type(row["sourceNumber"]) is not int or type(row["position"]) is not int
                or (row["sourceNumber"], row["position"]) != location
                or row["known"] is not None and type(row["known"]) is not bool
                or (row["known"] is None) != (summary[location[0] - 1]["checkBillingStatus"] is None)
                or outcome == "known" and row["known"] is not True
                or outcome == "notSelected" and row["known"] is True or outcome not in
                ("known", "invalid", "notSelected", "cached", "failed", "review", "unprocessed", "noCaptions", "delivered")):
            raise ValueError
        runs._validate_outcome({**row, "directOverlap": False})
        if vid:
            flags = {k: row[k] for k in ("outcome", "billingStatus", "recoveryKey") if k in row}
            # Unselected positions reflect each channel's history. Selected videos share one outcome.
            if outcome == "known":
                flags["outcome"] = "notSelected"
            if videos.setdefault(vid, flags) != flags:
                raise ValueError
    review = {v: f for v, f in videos.items() if f["outcome"] == "review" or "billingStatus" in f or "recoveryKey" in f}
    result = {"sources": summary, "stopReason": stop, "review": review}
    for key, outcome in (("unprocessedVideoIds", "unprocessed"), ("failedVideoIds", "failed"), ("reviewVideoIds", "review")):
        ids = list(review) if outcome == "review" else [v for v, f in videos.items() if f["outcome"] == outcome and v not in review]
        if data[key] != ids:
            raise ValueError
        result[key] = ids
    expected_ids = {vid for vid, flags in videos.items()
                    if flags["outcome"] in ("delivered", "cached") and "recoveryKey" not in flags}
    return result, expected_ids


def _preview(row):
    vid = row.get("videoId")
    if vid is None and row.get("error"):
        return {"sourceError": True}
    if not re.fullmatch(VIDEO, vid):
        raise ValueError
    title, text, channel = (row.get(k) or "" for k in ("title", "text", "channel"))
    if not all(isinstance(s, str) for s in (title, text, channel)) or not (row.get("error") or text.strip()):
        raise ValueError
    return {"videoId": vid, "url": f"https://www.youtube.com/watch?v={vid}", "title": title[:140],
            "channel": channel[:100], "excerpt": text[:240], "error": bool(row.get("error")), "cached": row.get("cached") is True,
            "checkBilling": bool(row.get("billingStatus"))}


def page(token, run_id, offset):
    run = _run(token, run_id, offset, MAX_ROWS)
    result = {"runId": run_id, "status": run["status"], "rows": [], "nextOffset": None, "sourceReport": None}
    if run["status"] not in runs.DONE:
        return result
    expected = set()
    try:
        result["sourceReport"], expected = _report(token, run)
    except READ_ERRORS:
        result["warning"] = "Source report unavailable or invalid. Check run charges and output before retrying."
    if re.search(r"billing|charge|recover|spending limit|stopped|history|failed|unavailable", str(run.get("statusMessage")), re.I):
        result["checkConsole"] = True
    try:
        rows = _rows(token, run, "videoId,title,channel,text,error,cached,billingStatus", offset, 6)
        if offset + len(rows) > MAX_ROWS:
            raise ValueError
        result["nextOffset"] = offset + 5 if len(rows) > 5 else None
        for row in rows[:5]:
            try:
                result["rows"].append(_preview(row))
            except READ_ERRORS:
                result["outputWarning"] = "Some output rows are invalid. Check this run in Console before retrying."
    except READ_ERRORS:
        result["outputWarning"] = "Output unavailable or invalid. Check this run in Console before retrying."
        return result
    if expected:
        try:
            identities = rows if not offset and len(rows) <= 5 else _rows(token, run, "videoId", 0, MAX_ROWS + 1)
            ids = [row.get("videoId") for row in identities]
            if (len(ids) > MAX_ROWS or any(ids.count(vid) != 1 for vid in expected)
                    or ids[offset:offset + 6] != [row.get("videoId") for row in rows]
                    or any(row.get("error") and row.get("videoId") in expected for row in rows[:5])):
                raise ValueError
        except READ_ERRORS:
            result["outputWarning"] = ("Cannot verify all reported deliveries in the dataset. "
                                       "Check this run in Console before retrying.")
    return result


def passages(token, run_id, video_id, offset):
    if not isinstance(video_id, str) or not re.fullmatch(VIDEO, video_id):
        raise ValueError("Supply one 11-character video ID from the results.")
    run = _run(token, run_id, offset, 100000)
    if run["status"] not in runs.DONE:
        raise ApifyError(f"Run {run_id} is still in progress. Read the same run later.")
    try:
        rows = _rows(token, run, "videoId", 0, MAX_ROWS + 1)
        matches = [i for i, row in enumerate(rows) if row.get("videoId") == video_id]
        if len(rows) > MAX_ROWS or len(matches) != 1:
            raise ValueError
        row, = _rows(token, run, "videoId,chunks,billingStatus", matches[0], 1)
        parts = row["chunks"]
        if row["videoId"] != video_id or not isinstance(parts, list) or not offset < len(parts) <= 100000:
            raise ValueError
        items = []
        for i, part in enumerate(parts[offset:offset + 3], offset):
            start, end, text = part["start"], part["end"], part["text"]
            if (type(part["index"]) is not int or part["index"] != i or type(start) not in (int, float)
                    or type(end) not in (int, float) or not 0 <= start <= end <= 1e9
                    or not isinstance(text, str) or not text.strip()):
                raise ValueError
            items.append({"index": i, "start": start, "end": end, "text": text[:1200], "truncated": len(text) > 1200,
                          "url": f"https://www.youtube.com/watch?v={video_id}&t={int(start)}s"})
        return {"runId": run_id, "videoId": video_id, "passages": items, "checkBilling": bool(row.get("billingStatus")),
                "nextOffset": offset + 3 if offset + 3 < len(parts) else None}
    except READ_ERRORS:
        raise ApifyError(f"No verified passages at this offset in run {run_id}. Check channel_page and Console.") from None
