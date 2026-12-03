import httpx
import pytest

from pv_agents.cache import ResponseCache
from pv_agents.http import ApiError

URL = "https://api.example.org/data.json"


def test_second_call_is_served_from_cache(make_client):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"n": 1})

    client = make_client(handler)
    assert client.get_json("ns", URL, {"q": "x"}) == {"n": 1}
    assert client.get_json("ns", URL, {"q": "x"}) == {"n": 1}
    assert len(calls) == 1


def test_api_key_is_sent_but_not_part_of_cache_key(make_client):
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"ok": True})

    client = make_client(handler)
    client.get_json("ns", URL, {"q": "x"}, secret_params={"api_key": "secret-1"})
    # A different key must hit the same cache entry, so the key never shapes stored data
    client.get_json("ns", URL, {"q": "x"}, secret_params={"api_key": "secret-2"})
    assert seen == [{"q": "x", "api_key": "secret-1"}]


def test_cache_file_never_contains_the_api_key(make_client, tmp_path):
    client = make_client(lambda r: httpx.Response(200, json={"ok": True}))
    client.get_json("ns", URL, {"q": "x"}, secret_params={"api_key": "super-secret-value"})
    client.cache.close()
    assert b"super-secret-value" not in (tmp_path / "cache.sqlite").read_bytes()


def test_api_key_never_reaches_the_logs(make_client, caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    # Restore what http.py sets, in case caplog lowered it
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    client = make_client(lambda r: httpx.Response(200, json={"ok": True}))
    client.get_json("ns", URL, {"q": "x"}, secret_params={"api_key": "super-secret-value"})
    assert "super-secret-value" not in caplog.text


def test_httpx_request_logging_is_quiet():
    import logging

    import pv_agents.http  # noqa: F401  (importing applies the setting)

    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING


def test_empty_secret_is_not_sent(make_client):
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={})

    make_client(handler).get_json("ns", URL, {"q": "x"}, secret_params={"api_key": None})
    assert seen == [{"q": "x"}]


def test_not_found_returns_none_and_is_cached(make_client):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND"}})

    client = make_client(handler)
    assert client.get_json("ns", URL, {}, not_found_ok=True) is None
    assert client.get_json("ns", URL, {}, not_found_ok=True) is None
    assert len(calls) == 1


def test_retries_on_server_error_then_succeeds(make_client):
    responses = iter([httpx.Response(503), httpx.Response(200, json={"ok": True})])
    client = make_client(lambda r: next(responses))
    assert client.get_json("ns", URL, {}) == {"ok": True}


def test_client_error_raises(make_client):
    client = make_client(lambda r: httpx.Response(400, text="bad query"))
    with pytest.raises(ApiError, match="400"):
        client.get_json("ns", URL, {})


def test_record_calls_reports_network_then_cache(make_client):
    from pv_agents.http import record_calls

    body = {"meta": {"last_updated": "2026-11-27"}, "results": []}
    client = make_client(lambda r: httpx.Response(200, json=body))
    with record_calls() as first:
        client.get_json("ns", URL, {"q": "x"})
    with record_calls() as second:
        client.get_json("ns", URL, {"q": "x"})
    assert [c.from_cache for c in first] == [False]
    assert [c.from_cache for c in second] == [True]
    # A cached answer keeps the time it was originally fetched
    assert second[0].fetched_at == first[0].fetched_at
    assert second[0].data_as_of == "2026-11-27"
    assert first[0].host == "api.example.org"


def test_nothing_is_recorded_outside_record_calls(make_client):
    from pv_agents.http import _recorder

    make_client(lambda r: httpx.Response(200, json={})).get_json("ns", URL, {})
    assert _recorder.get() is None


def test_expired_entries_are_ignored(tmp_path):
    cache = ResponseCache(tmp_path / "c.sqlite", ttl_days=0)
    cache.set("k", "ns", {"v": 1})
    assert cache.get("k") is None
