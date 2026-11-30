import httpx
import pytest

from pv_agents.cache import ResponseCache
from pv_agents.http import HttpClient


@pytest.fixture
def make_client(tmp_path):
    """Build an HttpClient whose requests go to a fake handler instead of the network."""

    def factory(handler, cache=True):
        transport = httpx.MockTransport(handler)
        return HttpClient(
            cache=ResponseCache(tmp_path / "cache.sqlite") if cache else None,
            client=httpx.Client(transport=transport),
            backoff_seconds=0,
        )

    return factory


@pytest.fixture(autouse=True)
def no_api_keys(monkeypatch):
    """Unit tests never depend on a developer's real keys."""
    for name in ("OPENFDA_API_KEY", "NCBI_API_KEY", "NCBI_EMAIL"):
        monkeypatch.delenv(name, raising=False)
