import pytest

from youtube_transcript_cloud import runs
from youtube_transcript_cloud.api import ApifyError


def answering(monkeypatch, *runs_seen):
    asked, seen = [], list(runs_seen)

    def request(token, path, body=None):
        asked.append((path, body))
        return [{"text": "hi"}] if path.startswith("/datasets/") else {"data": seen.pop(0)}

    monkeypatch.setattr(runs, "request", request)
    return asked


def test_call_waits_for_the_run_then_reads_its_dataset(monkeypatch):
    asked = answering(monkeypatch, {"id": "r", "status": "RUNNING"},
                      {"id": "r", "status": "SUCCEEDED", "defaultDatasetId": "d"})
    assert runs.call("t", "a~b", {"x": 1}) == [{"text": "hi"}]
    assert asked == [("/acts/a~b/runs?waitForFinish=60", {"x": 1}), ("/actor-runs/r?waitForFinish=60", None),
                     ("/datasets/d/items?clean=1", None)]


def test_a_run_that_does_not_succeed_raises_its_message(monkeypatch):
    answering(monkeypatch, {"id": "r", "status": "FAILED", "statusMessage": "Not a reel URL"})
    with pytest.raises(ApifyError, match="FAILED: Not a reel URL"):
        runs.call("t", "a~b", {})


@pytest.mark.parametrize("phase", ["poll", "dataset"])
@pytest.mark.parametrize("failure", [TimeoutError(), ApifyError("transport failed"), {"data": None}])
def test_get_failure_keeps_the_paid_run_link(monkeypatch, phase, failure):
    calls = []
    run_id = "abc123def456ghi78"

    def request(token, path, body=None):
        calls.append((path, body))
        if body is not None:
            return {"data": {"id": run_id, "status": "RUNNING" if phase == "poll" else "SUCCEEDED",
                             "defaultDatasetId": "AbCdEfGhIjKlMnOpQ"}}
        if isinstance(failure, Exception):
            raise failure
        return failure

    monkeypatch.setattr(runs, "request", request)
    with pytest.raises(ApifyError, match=f"https://console.apify.com/actors/runs/{run_id}"):
        runs.call("t", "a~b", {})
    assert [body for _, body in calls] == [{}, None]
