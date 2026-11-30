import hashlib
import socket
from urllib.parse import urlsplit

import pytest

from app.ingestion.contracts import IngestionError


def test_artifacts_are_immutable_deduplicated_and_hash_checked(tmp_path):
    from app.ingestion.artifacts import ArtifactStore
    store = ArtifactStore(tmp_path)
    digest = store.put(b"synthetic public artifact")
    assert digest == hashlib.sha256(b"synthetic public artifact").hexdigest()
    assert store.put(b"synthetic public artifact") == digest
    assert store.read(digest) == b"synthetic public artifact"
    store.path(digest).write_bytes(b"corrupt")
    with pytest.raises(IngestionError, match="ARTIFACT_CORRUPT"):
        store.read(digest)
    with pytest.raises(IngestionError, match="ARTIFACT_INVALID"):
        store.path("../../secret")


def test_artifact_write_failures_do_not_expose_filesystem_details(tmp_path):
    from app.ingestion.artifacts import ArtifactStore
    store = ArtifactStore(tmp_path)
    digest = hashlib.sha256(b"synthetic").hexdigest()
    (tmp_path / digest[:2]).write_bytes(b"blocked")
    with pytest.raises(IngestionError, match="ARTIFACT_WRITE_FAILED"):
        store.put(b"synthetic")


@pytest.mark.parametrize("url", ["http://papers.example/a", "https://user:pass@papers.example/a", "https://papers.example:444/a", "https://other.example/a", "https://papers.example.evil/a", "https://papers.example/a\nHost: evil"])
def test_disallowed_urls_never_reach_network(url, monkeypatch):
    from app.ingestion import acquire
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: pytest.fail("must reject before DNS"))
    with pytest.raises(IngestionError, match="URL_NOT_ALLOWED"):
        acquire.acquire_url(url, ["papers.example"])


@pytest.mark.parametrize("addresses", [["127.0.0.1"], ["169.254.169.254"], ["::1"], ["8.8.8.8", "10.1.1.1"]])
def test_dns_private_and_mixed_answers_are_rejected(addresses, monkeypatch):
    from app.ingestion import acquire
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in addresses])
    with pytest.raises(IngestionError, match="URL_NOT_ALLOWED"):
        acquire.acquire_url("https://papers.example/a", ["papers.example"])


class Response:
    def __init__(self, data=b"<article/>", status=200, headers=None):
        self.data, self.status = data, status
        self.headers = {"content-type": "application/xml", **(headers or {})}

    def getheader(self, name, default=None):
        return self.headers.get(name.lower(), default)

    def read(self, size):
        result, self.data = self.data[:size], self.data[size:]
        return result

    def close(self):
        pass


def mock_public_network(monkeypatch, responses):
    from app.ingestion import acquire
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))])
    monkeypatch.setattr(acquire, "_request", lambda target, ip, timeout: (responses.pop(0), lambda: None))
    return acquire


def test_xml_acquisition_revalidates_redirect_and_returns_final_url(monkeypatch):
    acquire = mock_public_network(monkeypatch, [Response(status=302, headers={"location": "/final"}), Response(b"<article><body/></article>")])
    assert acquire.acquire_url("https://papers.example/start", ["papers.example"]) == (b"<article><body/></article>", "application/xml", "https://papers.example/final")


def test_redirect_cannot_leave_allowlist(monkeypatch):
    acquire = mock_public_network(monkeypatch, [Response(status=302, headers={"location": "https://private.example/a"})])
    with pytest.raises(IngestionError, match="URL_NOT_ALLOWED"):
        acquire.acquire_url("https://papers.example/a", ["papers.example"])


def test_redirect_loop_and_network_errors_have_bounded_safe_failures(monkeypatch):
    acquire = mock_public_network(monkeypatch, [Response(status=302, headers={"location": "/again"}) for _ in range(4)])
    with pytest.raises(IngestionError, match="FETCH_FAILED"):
        acquire.acquire_url("https://papers.example/a", ["papers.example"])
    def broken_transport(*args):
        raise OSError("sensitive transport details")
    monkeypatch.setattr(acquire, "_request", broken_transport)
    with pytest.raises(IngestionError) as error:
        acquire.acquire_url("https://papers.example/a", ["papers.example"])
    assert str(error.value) == "FETCH_FAILED"
    assert error.value.retryable


def test_streaming_size_limit_is_enforced(monkeypatch):
    acquire = mock_public_network(monkeypatch, [Response(b"<article>too much</article>")])
    monkeypatch.setattr(acquire, "MAX_BYTES", 10)
    with pytest.raises(IngestionError, match="TOO_LARGE"):
        acquire.acquire_url("https://papers.example/a", ["papers.example"])


def test_mime_and_magic_are_enforced(monkeypatch):
    acquire = mock_public_network(monkeypatch, [Response(b"MZ executable")])
    with pytest.raises(IngestionError, match="UNSUPPORTED_TYPE"):
        acquire.acquire_url("https://papers.example/a", ["papers.example"])


def test_tls_connects_to_validated_ip_with_original_hostname(monkeypatch):
    from app.ingestion.acquire import _PinnedHTTPSConnection
    connected = []
    wrapped = []
    sentinel = object()
    monkeypatch.setattr(socket, "create_connection", lambda address, timeout, source_address=None: connected.append(address) or sentinel)
    class Context:
        def wrap_socket(self, sock, server_hostname):
            wrapped.append((sock, server_hostname))
            return sentinel
    conn = _PinnedHTTPSConnection("papers.example", "8.8.8.8", 5, Context())
    conn.connect()
    assert connected == [("8.8.8.8", 443)]
    assert wrapped == [(sentinel, "papers.example")]


def test_request_deadline_interrupts_a_stalled_response(monkeypatch):
    from app.ingestion import acquire
    client, peer = socket.socketpair()
    client.settimeout(0.2)
    response = client.makefile("rb")
    class Connection:
        def __init__(self, *args):
            self.sock = client
        def request(self, *args, **kwargs):
            pass
        def getresponse(self):
            return response
        def close(self):
            client.close()
    monkeypatch.setattr(acquire, "_PinnedHTTPSConnection", Connection)
    try:
        received, close = acquire._request(urlsplit("https://papers.example/a"), "8.8.8.8", 0.01)
        with pytest.raises(IngestionError, match="FETCH_FAILED"):
            received.read(1)
        close()
    finally:
        response.close()
        client.close()
        peer.close()
