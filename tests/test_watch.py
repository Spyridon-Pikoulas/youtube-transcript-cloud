from __future__ import annotations

import io
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from youtube_transcript_cloud import ApifyError, YouTubeTranscriptApi, server, watch

RUN, DATASET, STORE = "r" * 17, "d" * 17, "s" * 17
VIDEO = "dQw4w9WgXcQ"
ARGS = dict(channels=["@TestOne", "@second"], depth=5, memory="news-1", max_total_charge_usd=.02)
TOKEN = "SENSITIVE"
START = "start_youtube_channel_run"
PAGE = "get_youtube_channel_page"
PASSAGES = "get_youtube_channel_passages"


def state(**options):
    return {"data": {"id": RUN, "actId": watch.ACTOR_ID, "status": "SUCCEEDED", "defaultDatasetId": DATASET,
                     "defaultKeyValueStoreId": STORE, **options}}


def report():
    vids = [VIDEO, "f" * 11, "u" * 11, "r" * 11, "k" * 11]
    rows = [{"sourceNumber": 1, "position": i + 1, "known": outcome == "known", "videoId": vids[i],
             "outcome": outcome} for i, outcome in enumerate(["delivered", "failed", "unprocessed", "review", "known"])]
    rows[3]["billingStatus"] = "unconfirmed"
    return {"sources": [{"sourceNumber": 1, "type": "channel", "observed": 5, "status": "windowLimit",
                         "checkBillingStatus": "confirmed"},
                        {"sourceNumber": 2, "type": "channel", "observed": 0, "status": "notRead"}],
            "maxVideosPerSource": 5, "rows": rows, "stopReason": "billing",
            "unprocessedVideoIds": [vids[2]], "reviewVideoIds": [vids[3]], "failedVideoIds": [vids[1]]}


def mock(monkeypatch, *replies):
    answers = iter(replies)
    calls = []

    def open_url(req, timeout):
        assert req.get_header("Authorization") == "Bearer " + TOKEN
        assert TOKEN not in req.full_url and req.full_url.startswith("https://api.apify.com/v2/")
        calls.append((req.get_method(), req.full_url, json.loads(req.data) if req.data else None))
        result = next(answers)
        if isinstance(result, Exception):
            raise result
        return io.BytesIO(json.dumps(result).encode())

    monkeypatch.setattr("urllib.request.urlopen", open_url)
    return calls


def tool(name, args, *, error=False):
    request = {"method": "tools/call", "params": {"name": name, "arguments": args}, "id": 1}
    result = server.answer(request, lambda: YouTubeTranscriptApi(TOKEN))["result"]
    assert result["isError"] == error and TOKEN not in str(result)
    text = result["content"][0]["text"]
    return text if error else json.loads(text)


def test_one_paid_start_and_only_gets_for_reads(monkeypatch):
    item = {"videoId": VIDEO, "title": "Title", "text": "Test", "url": "https://bad.example"}
    chunks = [{"index": i, "text": "t" * 4000, "start": i + .5, "end": i + 1, "link": TOKEN} for i in range(5)]
    calls = mock(monkeypatch, state(status="READY"), state(status="RUNNING"), state(), report(),
                 [item], state(), [{"videoId": VIDEO}], [{"videoId": VIDEO, "chunks": chunks}])
    for spec in server.TOOLS:
        if spec["name"] in (START, PAGE, PASSAGES):
            assert spec["annotations"]["readOnlyHint"] == (spec["name"] != START)
            assert not spec["inputSchema"]["additionalProperties"]
            if spec["name"] == START:
                assert set(spec["inputSchema"]["required"]) == set(ARGS)
    assert tool(START, ARGS)["runId"] == RUN
    _, url, body = calls[0]
    assert urlsplit(url).path == f"/v2/acts/{watch.ACTOR_ID}/runs"
    assert parse_qs(urlsplit(url).query) == {"memory": ["256"], "maxTotalChargeUsd": ["0.02"],
                                            "restartOnError": ["false"]}
    assert body == {"videos": [], "channels": ["@testone", "@second"], "maxVideosPerSource": 5,
                    "memory": "news-1", "onlyNew": True, "reuseDays": 7, "speechToText": False,
                    "chunkWords": 100, "markdown": False, "sourceReport": True}
    assert tool(PAGE, {"run_id": RUN})["status"] == "RUNNING"
    page = tool(PAGE, {"run_id": RUN})
    assert page["rows"][0]["excerpt"] == "Test" and page["rows"][0]["url"].endswith(VIDEO)
    assert page["sourceReport"]["stopReason"] == "billing"
    assert page["sourceReport"]["review"]["r" * 11]["billingStatus"] == "unconfirmed"
    assert page["sourceReport"]["unprocessedVideoIds"] == ["u" * 11]
    parts = tool(PASSAGES, {"run_id": RUN, "video_id": VIDEO, "offset": 1})
    assert parts["nextOffset"] == 4 and len(parts["passages"]) == 3
    assert parts["passages"][0]["url"].endswith("&t=1s") and parts["passages"][0]["truncated"]
    assert len(json.dumps(parts)) < 5000
    assert [c[0] for c in calls] == ["POST"] + ["GET"] * 7


@pytest.mark.parametrize("bad", [
    {"channels": arg} for arg in ([], "@user", ["@test"] * 6, ["@abc", "@ABC"], ["@good", None],
                                 ["@a/b"], ["https://www.youtube.com/@abc"], ["@abc,@def"], ["@abc\n"], ["dQw4w9WgXcQ"])
] + [{"depth": arg} for arg in (True, 1.5, 0, 11)] + [{"memory": arg} for arg in ("", " ", "a b", "a" * 61)] +
    [{"max_total_charge_usd": arg} for arg in (None, True, 0, .00001, 2, "1", float("inf"), float("nan"))])
def test_bad_calls_never_reach_transport(monkeypatch, bad):
    calls = mock(monkeypatch)
    with pytest.raises(ValueError):
        YouTubeTranscriptApi(TOKEN).start_channel_run(**{**ARGS, **bad})
    tool(START, {**ARGS, **bad}, error=True)
    assert calls == []


def test_unknown_or_missing_arguments_and_custom_actor(monkeypatch):
    calls = mock(monkeypatch)
    for k in ARGS:
        tool(START, {name: v for name, v in ARGS.items() if name != k}, error=True)
    tool(START, {**ARGS, TOKEN: True}, error=True)
    tool(PAGE, {"run_id": RUN, "offset": True}, error=True)
    tool(PAGE, {"run_id": "../bad"}, error=True)
    tool(PASSAGES, {"run_id": RUN, "video_id": "https://youtu.be/" + VIDEO}, error=True)
    with pytest.raises(ValueError):
        YouTubeTranscriptApi(TOKEN, actor="someone~else").start_channel_run(**ARGS)
    assert not calls


def test_unknown_start_never_retries_or_leaks(monkeypatch):
    calls = mock(monkeypatch, TimeoutError(TOKEN), state(id="../../bad"))
    assert "Console" in tool(START, ARGS, error=True)
    assert len(calls) == 1
    with pytest.raises(ApifyError, match="unconfirmed"):
        YouTubeTranscriptApi(TOKEN).start_channel_run(**ARGS)
    assert len(calls) == 2


def test_python_start_and_later_passages_are_independent(monkeypatch):
    chunks = [dict(index=i, start=i, end=i + 1, text="word") for i in range(4)]
    calls = mock(monkeypatch, state(), state(), [{"videoId": VIDEO}],
                 [{"videoId": VIDEO, "chunks": chunks}])
    api = YouTubeTranscriptApi(TOKEN)
    run_id = api.start_channel_run(**ARGS)
    last = api.channel_passages(run_id, VIDEO, offset=3)
    assert last["nextOffset"] is None and last["passages"][0]["index"] == 3
    assert [c[0] for c in calls] == ["POST", "GET", "GET", "GET"]


def test_no_storage_reads_for_bad_resource_ids_or_pending_passages(monkeypatch):
    calls = mock(monkeypatch, state(defaultDatasetId="../bad", defaultKeyValueStoreId="../../bad"),
                 state(status="RUNNING"))
    page = tool(PAGE, {"run_id": RUN})
    assert page["warning"] and page["outputWarning"] and page["rows"] == []
    assert "progress" in tool(PASSAGES, {"run_id": RUN, "video_id": VIDEO}, error=True)
    assert len(calls) == 2 and all(method == "GET" for method, *_ in calls)


@pytest.mark.parametrize("invalid", [state(actId="other"), state(id="a" * 17), state(status=None), {"data": None}])
def test_read_validates_run_before_any_storage_access(monkeypatch, invalid):
    calls = mock(monkeypatch, invalid, invalid)
    tool(PAGE, {"run_id": RUN}, error=True)
    tool(PASSAGES, {"run_id": RUN, "video_id": VIDEO}, error=True)
    assert len(calls) == 2 and all(method == "GET" and url.endswith("/actor-runs/" + RUN) for method, url, _ in calls)


def test_partial_run_paging_and_unavailable_report(monkeypatch):
    rows = [{"videoId": str(i).zfill(11), "title": "t" * 9000, "text": "x" * 10000} for i in range(6)]
    rows[0]["videoId"] = VIDEO
    calls = mock(monkeypatch, state(status="ABORTED"), OSError(TOKEN), rows,
                 state(status="ABORTED"), report(), rows[-1:], [{"videoId": r["videoId"]} for r in rows])
    api = YouTubeTranscriptApi(TOKEN)
    first = api.channel_page(RUN)
    assert first["warning"] and first["status"] == "ABORTED" and first["nextOffset"] == 5
    assert len(first["rows"]) == 5 and len(json.dumps(first)) < 4000
    second = api.channel_page(RUN, offset=first["nextOffset"])
    assert second["nextOffset"] is None and len(second["rows"]) == 1
    assert "outputWarning" not in second and "offset=5&limit=6" in calls[-2][1]
    assert "offset=0&limit=56&fields=videoId&skipEmpty=false" in calls[-1][1] and all(c[0] == "GET" for c in calls)


def test_recovery_and_quiet_or_contradictory_reports(monkeypatch):
    recovered = report()
    recovered["rows"][3].update(outcome="delivered", recoveryKey="recovery-" + "r" * 11 + ".json")
    recovered["sources"][1].update(status="empty", checkBillingStatus="unconfirmed")
    quiet = report()
    quiet.update(rows=[], stopReason=None, reviewVideoIds=[], unprocessedVideoIds=[], failedVideoIds=[],
                 sources=[dict(sourceNumber=1, type="channel", observed=0, status="empty", checkBillingStatus="confirmed")])
    calls = mock(monkeypatch, state(), recovered, [dict(videoId=VIDEO, text="ok")], state(), quiet, [], state(),
                 dict(recovered, reviewVideoIds=[]), [])
    api = YouTubeTranscriptApi(TOKEN)
    page = api.channel_page(RUN)
    assert "outputWarning" not in page
    result = page["sourceReport"]
    assert result["review"]["r" * 11]["recoveryKey"].startswith("recovery-")
    assert result["sources"][1]["checkBillingStatus"] == "unconfirmed"
    quiet_page = api.channel_page(RUN)
    assert quiet_page["sourceReport"]["stopReason"] is None and "outputWarning" not in quiet_page
    invalid = api.channel_page(RUN)
    assert not invalid["sourceReport"] and invalid["warning"]
    assert all(c[0] == "GET" for c in calls)


@pytest.mark.parametrize("status,check", [("listed", "unconfirmed"), ("readError", None)])
def test_unselected_duplicates_can_differ_by_channel(monkeypatch, status, check):
    data = report()
    data.update(rows=[dict(data["rows"][-1], position=1)], stopReason="billing" if check else None,
                failedVideoIds=[], reviewVideoIds=[], unprocessedVideoIds=[])
    data["sources"][0].update(status="listed", observed=1)
    data["sources"][1].update(status=status, observed=1)
    if check:
        data["sources"][1]["checkBillingStatus"] = check
    data["rows"].append(dict(sourceNumber=2, position=1, videoId="k" * 11,
                             outcome="notSelected", known=False if check else None))
    mock(monkeypatch, state(), data, [])
    page = tool(PAGE, {"run_id": RUN})
    assert page["sourceReport"]["sources"][1]["status"] == status
    assert "outputWarning" not in page and "warning" not in page


def test_selected_duplicate_needs_one_consistent_delivery(monkeypatch):
    data = report()
    data["sources"][1].update(status="readError", observed=1)
    data["rows"].append(dict(sourceNumber=2, position=1, videoId=VIDEO, outcome="delivered", known=None))
    for outcome in ("delivered", "notSelected"):
        data["rows"][-1]["outcome"] = outcome
        mock(monkeypatch, state(), data, [dict(videoId=VIDEO, text="ok")])
        page = tool(PAGE, {"run_id": RUN})
        assert ("warning" in page) == (outcome != "delivered")
        assert "outputWarning" not in page


@pytest.mark.parametrize("change", [
    dict(status=status) for status in ("empty", "listed", "notRead", "interrupted", "readError")
] + [dict(checkBillingStatus=None)])
def test_source_controls_must_match_positions(monkeypatch, change):
    data = report()
    data["sources"][0].update(change)
    mock(monkeypatch, state(), data, [dict(videoId=VIDEO, text="ok")])
    page = tool(PAGE, {"run_id": RUN})
    assert page["warning"] and page["sourceReport"] is None and page["rows"][0]["excerpt"] == "ok"


def test_missing_deliveries_never_look_quiet(monkeypatch):
    data = report()
    data.update(sources=data["sources"][:1], stopReason=None, reviewVideoIds=[], unprocessedVideoIds=[], failedVideoIds=[])
    rows = []
    for row in data["rows"]:
        row.pop("billingStatus", None)
        row.update(known=False, outcome="cached" if row["position"] == 5 else "delivered")
        rows.append(dict(videoId=row["videoId"], text="ok"))
    calls = mock(monkeypatch, state(), data, [], state(), data, rows[:4],
                 state(), data, rows[:4] + [dict(videoId="x" * 11, text="other")],
                 state(), data, rows[:4] + [dict(videoId="", text="invalid")])
    for count in (0, 4, 5, 4):
        page = tool(PAGE, {"run_id": RUN})
        assert page["sourceReport"] and page["outputWarning"] and len(page["rows"]) == count
    assert all(c[0] == "GET" for c in calls)


@pytest.mark.parametrize("projection", [[], TimeoutError(TOKEN)])
def test_unverified_earlier_deliveries_keep_readable_page(monkeypatch, projection):
    calls = mock(monkeypatch, state(), report(), [dict(videoId="a" * 11, text="visible")], projection)
    page = tool(PAGE, {"run_id": RUN, "offset": 5})
    assert page["outputWarning"] and page["rows"][0]["excerpt"] == "visible"
    assert all(c[0] == "GET" for c in calls)


@pytest.mark.parametrize("rows", [[], [{"videoId": VIDEO}] * 2, [{"videoId": VIDEO}]])
def test_no_fallback_to_paid_run_for_missing_or_mismatched_results(monkeypatch, rows):
    calls = mock(monkeypatch, state(), rows, [{"videoId": "a" * 11, "chunks": []}])
    msg = tool(PASSAGES, {"run_id": RUN, "video_id": VIDEO}, error=True)
    assert RUN in msg and all(c[0] == "GET" for c in calls)
