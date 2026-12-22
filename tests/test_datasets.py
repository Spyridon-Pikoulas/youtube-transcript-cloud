import io
import json
import urllib.error
import urllib.request

import pytest

from youtube_transcript_cloud import ApifyError, CouldNotRetrieveTranscript, YouTubeTranscriptApi

DATASET = "AbCdEfGhIjKlMnOpQ"
OTHER = "0123456789ABCDEFG"
RUN = "abc123def456ghi78"
ID = "dQw4w9WgXcQ"
GOOD = {"videoId": ID, "language": "es", "text": "hola", "segments": [{"start": 0, "duration": 1, "text": "hola"}]}
NO_CAPTIONS = {"videoId": "abcdefghijk", "error": "This video has no captions."}
IMPORT_ERROR = {"source": "Dataset 2", "error": "Dataset 2: could not finish reading the dataset."}


def reply(status, message=""):
    return {"data": {"id": RUN, "status": status, "statusMessage": message, "defaultDatasetId": OTHER}}


@pytest.fixture
def transport(monkeypatch):
    answers, calls = [], []

    def open_url(request, timeout):
        assert request.get_header("Authorization") == "Bearer token"
        assert request.full_url.startswith("https://api.apify.com/v2/")
        calls.append((request.get_method(), request.full_url.split("/v2/")[1], json.loads(request.data) if request.data else None))
        value = answers.pop(0)
        if isinstance(value, Exception):
            raise value
        return io.BytesIO(json.dumps(value).encode())

    monkeypatch.setattr(urllib.request, "urlopen", open_url)
    return YouTubeTranscriptApi("token"), answers, calls


def test_one_post_then_resume_with_read_requests_and_partial_rows(transport):
    api, answers, calls = transport
    answers.extend([reply("READY"), reply("RUNNING"), [IMPORT_ERROR], reply("RUNNING"),
                    reply("SUCCEEDED", "1 transcript, 1 video without captions"), [IMPORT_ERROR, NO_CAPTIONS, GOOD]])
    run_id = api.start_dataset_run([DATASET, DATASET, OTHER], max_rows=1000, languages=["es", "en"], reuse_days=7)
    assert run_id == RUN
    assert calls == [("POST", "acts/pikoulas~youtube-transcripts/runs", {
        "datasetIds": [DATASET, OTHER], "maxDatasetRows": 1000, "languages": ["es", "en"],
        "includeTimestamps": True, "speechToText": False, "reuseDays": 7,
    })]
    early = api.dataset_results(run_id, timeout=0)
    assert calls[1] == ("GET", f"actor-runs/{RUN}?waitForFinish=0", None)
    assert not early.done and early.items == early.errors == [IMPORT_ERROR]
    final = api.dataset_results(run_id)
    assert final.done and final.status == "SUCCEEDED" and final.status_message.startswith("1 transcript")
    assert final.run_id == run_id and final.errors == [IMPORT_ERROR, NO_CAPTIONS]
    assert final.videos == {ID: GOOD, NO_CAPTIONS["videoId"]: NO_CAPTIONS}
    assert all(c[0] == "GET" for c in calls[1:]) and not answers


def test_import_errors_beyond_1000_rows_are_preserved(transport):
    api, answers, calls = transport
    answers.append(reply("SUCCEEDED"))
    answers.extend([[GOOD] * 100 for _ in range(10)])
    answers.append([IMPORT_ERROR])
    results = api.dataset_results(RUN)
    assert len(results.items) == 1001 and results.errors == [IMPORT_ERROR]
    assert calls[-1] == ("GET", f"datasets/{OTHER}/items?offset=1000&limit=100", None)


@pytest.mark.parametrize("status", ["TIMED-OUT", "FAILED", "ABORTED"])
def test_failed_runs_keep_partial_output_and_status(transport, status):
    api, answers, calls = transport
    answers.extend([reply(status, "stopped early"), [GOOD]])
    snapshot = api.dataset_results(RUN)
    assert snapshot.done and snapshot.status == status and snapshot.status_message == "stopped early"
    assert snapshot.items == [GOOD] and all(c[0] == "GET" for c in calls)


def test_no_results_and_unreadable_response_can_be_checked_again(transport):
    api, answers, calls = transport
    answers.extend([reply("RUNNING"), [], reply("SUCCEEDED"), TimeoutError(), reply("SUCCEEDED"), [GOOD]])
    assert api.dataset_results(RUN, timeout=0).items == []
    with pytest.raises(ApifyError, match=RUN):
        api.dataset_results(RUN)
    assert api.dataset_results(RUN).items == [GOOD]
    assert all(c[0] == "GET" for c in calls)


@pytest.mark.parametrize("error", [TimeoutError(), {"data": {}}, None])
def test_uncertain_start_never_resubmits(transport, error):
    api, answers, calls = transport
    answers.append(error)
    with pytest.raises(ApifyError, match="Apify Console"):
        api.start_dataset_run([DATASET], max_rows=1)
    assert len(calls) == 1


@pytest.mark.parametrize("datasets", [
    [], ["bad"], ["_" * 17], ["a" * 16], ["a" * 18], [123], [None], [DATASET] * 11,
    [f"https://api.apify.com/v2/datasets/{DATASET}"],
])
def test_invalid_dataset_selection(transport, datasets):
    api, _, calls = transport
    with pytest.raises(ValueError):
        api.start_dataset_run(datasets, max_rows=20)
    assert not calls


@pytest.mark.parametrize("limit", [0, -1, 1001, True, 2.5, None, "20"])
def test_explicit_total_limit(transport, limit):
    api, _, calls = transport
    with pytest.raises(TypeError):
        api.start_dataset_run([DATASET])
    with pytest.raises(ValueError):
        api.start_dataset_run([DATASET], max_rows=limit)
    assert not calls


@pytest.mark.parametrize("run_id", ["", "abc", RUN + "/input", RUN + "?token=x", [RUN], 123, "a" * 16 + "_"])
def test_only_run_ids_can_be_used_to_resume(transport, run_id):
    api, _, calls = transport
    with pytest.raises(ValueError):
        api.dataset_results(run_id)
    with pytest.raises(ValueError):
        api.batch_report(run_id)
    assert not calls


def test_missing_single_video_gives_actionable_exception(transport):
    api, answers, _ = transport
    answers.extend([[], [], [{"videoId": ID, "language": "en"}]])
    with pytest.raises(CouldNotRetrieveTranscript, match=ID):
        api.list(ID)
    assert isinstance(api.fetch_all([ID])[ID], CouldNotRetrieveTranscript)
    with pytest.raises(CouldNotRetrieveTranscript, match="timestamped"):
        api.fetch(ID)


def test_run_response_cannot_redirect_reads_to_another_run(transport):
    api, answers, calls = transport
    response = reply("SUCCEEDED")
    response["data"]["id"] = OTHER
    answers.append(response)
    with pytest.raises(ApifyError, match=RUN):
        api.dataset_results(RUN)
    assert len(calls) == 1


@pytest.mark.parametrize("options", [{"reuse_days": -1}, {"reuse_days": 31}, {"reuse_days": True},
                                     {"languages": []}, {"languages": [""]}, {"languages": [123]}])
def test_invalid_options_never_start_work(transport, options):
    api, _, calls = transport
    with pytest.raises(ValueError):
        api.start_dataset_run([DATASET], max_rows=10, **options)
    assert not calls


@pytest.mark.parametrize("data", [None, [], {}, {"id": RUN, "status": None}])
def test_malformed_poll_results_explain_how_to_resume(transport, data):
    api, answers, calls = transport
    answers.append({"data": data})
    with pytest.raises(ApifyError, match=f"dataset_results\\('{RUN}'\\)"):
        api.dataset_results(RUN)
    assert len(calls) == 1 and calls[0][0] == "GET"


def test_one_second_deadline_uses_a_nonzero_wait(transport):
    api, answers, calls = transport
    answers.extend([reply("SUCCEEDED"), [GOOD]])
    assert api.dataset_results(RUN, timeout=1).items == [GOOD]
    assert calls[0] == ("GET", f"actor-runs/{RUN}?waitForFinish=1", None)


def test_later_batch_limits_one_paid_start_and_reads_partial_output_from_the_beginning(transport):
    api, answers, calls = transport
    answers.extend([reply("READY"), reply("RUNNING"), [], reply("SUCCEEDED", "Stopped at the spending limit."), [GOOD]])
    run_id = api.start_dataset_run([DATASET], max_rows=100, dataset_offset=100, max_total_charge_usd=0.12,
                                   languages=["en", "es"], reuse_days=7)
    assert calls == [("POST", "acts/pikoulas~youtube-transcripts/runs?maxTotalChargeUsd=0.12", {
        "datasetIds": [DATASET], "maxDatasetRows": 100, "datasetOffset": 100, "languages": ["en", "es"],
        "includeTimestamps": True, "speechToText": False, "reuseDays": 7,
    })]
    assert not api.dataset_results(run_id, timeout=0).done
    final = api.dataset_results(run_id)
    assert final.done and "spending limit" in final.status_message and final.items == [GOOD]
    assert all(method == "GET" and "maxTotalChargeUsd" not in path for method, path, _ in calls[1:])
    assert calls[-1] == ("GET", f"datasets/{OTHER}/items?offset=0&limit=100", None)
    assert not answers


@pytest.mark.parametrize("price,encoded", [(1, "1"), (0.00005, "0.00005"), (0.08365, "0.08365")])
def test_charge_limit_alone_preserves_the_multi_dataset_default(transport, price, encoded):
    api, answers, calls = transport
    answers.append(reply("READY"))
    api.start_dataset_run([DATASET, OTHER], max_rows=20, max_total_charge_usd=price)
    (method, path, body), = calls
    assert method == "POST" and path.endswith("/runs?maxTotalChargeUsd=" + encoded)
    assert body["datasetIds"] == [DATASET, OTHER] and "datasetOffset" not in body
    assert "maxTotalChargeUsd" not in body


def test_offset_zero_is_explicit_and_does_not_change_default_spending(transport):
    api, answers, calls = transport
    answers.append(reply("READY"))
    api.start_dataset_run(DATASET, max_rows=1, dataset_offset=0)
    (_, path, body), = calls
    assert path.endswith("/runs") and body["datasetOffset"] == 0


@pytest.mark.parametrize("name", ["recordingUrl", "_URL-2", "V" * 128])
def test_exact_url_column_in_mixed_exports(transport, name):
    api, answers, calls = transport
    answers.extend([reply("READY"), reply("READY")])
    api.start_dataset_run([DATASET, OTHER], max_rows=10, dataset_url_field=name)
    api.start_dataset_run(DATASET, max_rows=10, dataset_url_field=name, dataset_offset=10, max_total_charge_usd=.02)
    assert [body["datasetUrlField"] for _, _, body in calls] == [name, name]
    assert calls[0][2]["datasetIds"] == [DATASET, OTHER]
    assert calls[1][2]["datasetOffset"] == 10 and calls[1][1].endswith("?maxTotalChargeUsd=0.02")


@pytest.mark.parametrize("options", [
    *({"dataset_offset": bad} for bad in (-1, False, 2.5, "1")),
    *({"batch_report": bad} for bad in (None, 0, 1, "true", [])),
    *({"max_video_duration_seconds": bad} for bad in (-1, 0, False, True, 2.5, "60")),
    *({"dataset_url_field": bad} for bad in ("", " url", "url\n", "0link", "link.url", "url,id",
                                             "url[1]", "café", "-url", "u" * 129, True, 1, ["url"])),
    *({"max_total_charge_usd": bad} for bad in (0, -0.5, True, "1", float("nan"), float("inf"), 10 ** 400)),
])
def test_invalid_batch_controls_rejected_before_start(transport, options):
    api, _, calls = transport
    with pytest.raises(ValueError):
        api.start_dataset_run([DATASET], max_rows=100, **options)
    assert not calls


@pytest.mark.parametrize("datasets", [[DATASET, OTHER], [DATASET, DATASET]])
def test_offset_requires_one_id_even_when_zero(transport, datasets):
    api, _, calls = transport
    with pytest.raises(ValueError):
        api.start_dataset_run(iter(datasets), max_rows=100, dataset_offset=0)
    assert not calls


def test_capped_start_timeout_never_retries_without_the_limit(transport):
    api, answers, calls = transport
    answers.append(TimeoutError())
    with pytest.raises(ApifyError, match="Apify Console"):
        api.start_dataset_run([DATASET], max_rows=100, dataset_offset=200, max_total_charge_usd=0.12)
    assert len(calls) == 1 and calls[0][1].endswith("?maxTotalChargeUsd=0.12")


def test_strict_dataset_uses_exact_tag_type_offset_budget_and_one_post(transport):
    api, answers, calls = transport
    answers.append(reply("READY"))
    assert api.start_dataset_run(DATASET, max_rows=5, dataset_offset=10, max_total_charge_usd=.01,
                                 languages=["pt-BR"], strict_languages=True, caption_type="manual") == RUN
    assert calls == [("POST", "acts/pikoulas~youtube-transcripts/runs?maxTotalChargeUsd=0.01", {
        "datasetIds": [DATASET], "maxDatasetRows": 5, "languages": ["pt-BR"],
        "strictLanguages": True, "captionType": "manual", "datasetOffset": 10,
        "includeTimestamps": True, "speechToText": False, "reuseDays": 0,
    })]


@pytest.mark.parametrize("options", [
    {"strict_languages": "true"}, {"caption_type": "automatic"},
    {"strict_languages": True, "languages": ["en", "pt_BR"]},
    {"strict_languages": True, "languages": [""]}, {"strict_languages": True, "languages": []},
])
def test_bad_language_options_stop_before_paid_requests(transport, options):
    api, _, calls = transport
    with pytest.raises(ValueError):
        api.start_dataset_run(DATASET, max_rows=5, **options)
    with pytest.raises(ValueError):
        api.run([ID], **options)
    assert not calls


STORE = "0123456789abcdefg"
RECORD = f"key-value-stores/{STORE}/records/BATCH-REPORT.json"


def stored(status="SUCCEEDED", store=STORE):
    run = reply(status)
    run["data"]["defaultKeyValueStoreId"] = store
    return run


def report():
    pending = "abcdefghijk"
    recovery = "ZYXWVUTSRQP"
    rows = [
        {"videoId": ID, "outcome": "delivered", "billingStatus": "unconfirmed"},
        {"videoId": recovery, "outcome": "delivered", "recoveryKey": f"recovery-{recovery}.json"},
        {"videoId": pending, "outcome": "unprocessed"},
        {"videoId": pending, "outcome": "unprocessed"},
        {"videoId": None, "outcome": "invalid"},
    ]
    return {
        "rowLimit": 5, "scannedRows": 5, "stopReason": "billing",
        "datasets": [{"datasetNumber": 1, "scannedRows": 5, "status": "rowLimit"}],
        "rows": [dict(row, datasetNumber=1, rowOffset=10 + i, duplicate=i == 3, directOverlap=False)
                 for i, row in enumerate(rows)],
        "unprocessedVideoIds": [pending], "reviewVideoIds": [ID, recovery],
    }


def test_one_capped_start_then_read_only_rows_and_report(transport):
    api, answers, calls = transport
    answers.extend([reply("READY"), stored("RUNNING"), stored(), [GOOD], stored(), report()])
    run_id = api.start_dataset_run(DATASET, dataset_offset=10, max_rows=5, batch_report=True,
                                   max_total_charge_usd=.01, max_video_duration_seconds=1)
    assert calls == [("POST", "acts/pikoulas~youtube-transcripts/runs?maxTotalChargeUsd=0.01", {
        "datasetIds": [DATASET], "maxDatasetRows": 5, "datasetOffset": 10, "batchReport": True,
        "maxVideoDurationSeconds": 1, "languages": ["en"], "includeTimestamps": True,
        "speechToText": False, "reuseDays": 0,
    })]
    with pytest.raises(ApifyError, match=f"batch_report\\('{RUN}'\\)"):
        api.batch_report(run_id)
    assert api.dataset_results(run_id).items == [GOOD]
    assert api.batch_report(run_id) == report()
    assert all(c[0] == "GET" and c[2] is None for c in calls[1:])
    assert [c[1] for c in calls[1:]] == [f"actor-runs/{RUN}?waitForFinish=0", f"actor-runs/{RUN}?waitForFinish=60",
                                       f"datasets/{OTHER}/items?offset=0&limit=100",
                                       f"actor-runs/{RUN}?waitForFinish=0", RECORD]
    assert not answers


@pytest.mark.parametrize("status", ["TIMED-OUT", "FAILED", "ABORTED"])
def test_failed_runs_can_have_reports_and_recovery_files(transport, status):
    api, answers, calls = transport
    answers.extend([stored(status), report()])
    result = api.batch_report(RUN)
    assert result["rows"][1]["recoveryKey"] == "recovery-ZYXWVUTSRQP.json"
    assert result["reviewVideoIds"] == [ID, "ZYXWVUTSRQP"] and result["unprocessedVideoIds"] == ["abcdefghijk"]
    assert len(calls) == 2 and calls[-1] == ("GET", RECORD, None)


@pytest.mark.parametrize("bad_run", [reply("SUCCEEDED"), {"data": None}, TimeoutError(),
                                      {"data": {**stored()["data"], "id": OTHER}},
                                      stored(store=STORE + "/../private"), stored(store=STORE + "?token=bad")])
def test_report_rejects_bad_run_or_store_before_record_read(transport, bad_run):
    api, answers, calls = transport
    answers.append(bad_run)
    with pytest.raises(ApifyError, match=RUN):
        api.batch_report(RUN)
    assert calls == [("GET", f"actor-runs/{RUN}?waitForFinish=0", None)]


@pytest.mark.parametrize("error", [403, 404, 500, None])
def test_missing_or_unreadable_report_is_not_an_empty_report(transport, error):
    api, answers, calls = transport
    failure = (urllib.error.HTTPError("url", error, "private", {}, io.BytesIO(b'{"error":{"message":"private"}}'))
               if error else TimeoutError("private"))
    empty = {"rowLimit": 5, "scannedRows": 0, "rows": [], "stopReason": None,
             "datasets": [{"datasetNumber": 1, "status": "readError", "scannedRows": 0}],
             "reviewVideoIds": [], "unprocessedVideoIds": []}
    answers.extend([stored(), failure, stored(), empty])
    with pytest.raises(ApifyError, match=RUN) as exc:
        api.batch_report(RUN)
    assert "private" not in str(exc.value)
    assert api.batch_report(RUN) == empty
    assert all(c[0] == "GET" for c in calls)


@pytest.mark.parametrize("bad", [
    None, [], {}, {"rows": []}, dict(report(), rowLimit=1001), dict(report(), scannedRows=4),
    dict(report(), rows=[{}] * 5), dict(report(), datasets=[]),
    dict(report(), reviewVideoIds=[]), dict(report(), unprocessedVideoIds=[ID]),
    dict(report(), unprocessedVideoIds=["abcdefghijk"] * 2),
])
def test_never_offer_inconsistent_retry_information(transport, bad):
    api, answers, calls = transport
    answers.extend([stored(), bad])
    with pytest.raises(ApifyError, match=RUN):
        api.batch_report(RUN)
    assert len(calls) == 2 and calls[-1] == ("GET", RECORD, None)


@pytest.mark.parametrize("changes", [
    {"recoveryKey": "../input"}, {"rowOffset": 10}, {"videoId": []}, {"datasetNumber": True},
    {"videoId": "abcdefghijk", "outcome": "unprocessed", "recoveryKey": "recovery-abcdefghijk.json"},
])
def test_invalid_report_positions_and_recovery_keys(transport, changes):
    api, answers, calls = transport
    doc = report()
    doc["rows"][1].update(changes)
    answers.extend([stored(), doc])
    with pytest.raises(ApifyError, match=RUN):
        api.batch_report(RUN)
    assert len(calls) == 2


def one_video(*rows):
    source = {"datasetNumber": 1, "scannedRows": len(rows), "status": "finished"}
    return {
        "rowLimit": 10, "scannedRows": len(rows), "stopReason": None, "datasets": [source],
        "rows": [dict(row, datasetNumber=1, rowOffset=i, duplicate=i > 0, directOverlap=False)
                 for i, row in enumerate(rows)],
        "reviewVideoIds": [], "unprocessedVideoIds": [],
    }


@pytest.mark.parametrize("extra", [
    {"billingStatus": "unconfirmed"}, {"recoveryKey": "../input"}, {"cached": False},
    {"billingStatus": "unconfirmed", "recoveryKey": "bogus"},
])
def test_invalid_source_rows_cannot_hide_delivery_fields(transport, extra):
    api, answers, calls = transport
    answers.extend([stored(), one_video(dict(extra, videoId=None, outcome="invalid"))])
    with pytest.raises(ApifyError, match=RUN):
        api.batch_report(RUN)
    assert len(calls) == 2


def test_unprocessed_cannot_be_a_cache_hit(transport):
    api, answers, _ = transport
    doc = one_video(dict(videoId=ID, outcome="unprocessed", cached=True))
    doc["unprocessedVideoIds"] = [ID]
    answers.extend([stored(), doc])
    with pytest.raises(ApifyError, match=RUN):
        api.batch_report(RUN)


@pytest.mark.parametrize("first,second", [
    (dict(outcome="review", billingStatus="confirmed"), dict(billingStatus="unconfirmed")),
    (dict(outcome="delivered", billingStatus="unconfirmed"), dict(recoveryKey=f"recovery-{ID}.json")),
    (dict(outcome="partial", cached=True), dict(cached=False)),
    (dict(outcome="unprocessed"), dict(directOverlap=True)),
])
def test_duplicates_must_agree_on_delivery_and_review_details(transport, first, second):
    api, answers, _ = transport
    row = dict(first, videoId=ID)
    doc = one_video(row, row)
    if "billingStatus" in first:
        doc["reviewVideoIds"] = [ID]
    if first["outcome"] == "unprocessed":
        doc["unprocessedVideoIds"] = [ID]
    doc["rows"][1].update(second)
    answers.extend([stored(), doc])
    with pytest.raises(ApifyError, match=RUN):
        api.batch_report(RUN)


@pytest.mark.parametrize("fields", [
    dict(outcome="review", billingStatus="confirmed"), dict(outcome="review"),
    dict(outcome="partial", cached=False, billingStatus="incomplete", recoveryKey=f"recovery-{ID}.json"),
    dict(outcome="partial", cached=True, recoveryKey=f"recovery-{ID}.json"),
    dict(outcome="noCaptions", recoveryKey=f"recovery-{ID}.json"),
])
def test_consistent_duplicate_review_rows_are_preserved(transport, fields):
    api, answers, _ = transport
    row = dict(fields, videoId=ID)
    doc = one_video(row, row)
    doc["reviewVideoIds"] = [ID]
    answers.extend([stored(), doc])
    assert api.batch_report(RUN) == doc


def test_report_redirect_cannot_forward_bearer_token(monkeypatch):
    def redirect(request, timeout):
        handler = urllib.request.HTTPRedirectHandler()
        redirected = handler.redirect_request(request, None, 302, "", {}, "https://example.org/file")
        assert request.get_header("Authorization") == "Bearer token"
        assert redirected.get_header("Authorization") is None
        return io.BytesIO(json.dumps(stored() if "actor-runs/" in request.full_url else report()).encode())

    monkeypatch.setattr(urllib.request, "urlopen", redirect)
    assert YouTubeTranscriptApi("token").batch_report(RUN) == report()
