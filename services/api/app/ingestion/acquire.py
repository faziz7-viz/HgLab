"""Bounded public HTTPS acquisition, with DNS validation and pinned TLS sockets."""

import http.client
import ipaddress
import queue
import socket
import ssl
import threading
import time
from urllib.parse import urljoin, urlsplit

import certifi

from .contracts import IngestionError, MAX_BYTES, SECRET

FETCH_SECONDS = 25.0
IO_SECONDS = 8.0
DNS_SECONDS = 4.0


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, ip, timeout, context):
        super().__init__(host, timeout=timeout, context=context)
        self._validated_ip = ip

    def connect(self):
        # This numeric address has already passed public-IP validation. Never ask
        # HTTPSConnection to resolve the hostname again (DNS rebinding).
        raw = socket.create_connection((self._validated_ip, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def _target(url, allowed_hosts):
    try:
        if any(ord(c) < 33 or ord(c) == 127 for c in url) or "\\" in url or SECRET.search(url):
            raise ValueError()
        target = urlsplit(url)
        hosts = {h.lower().encode("idna").decode("ascii") for h in allowed_hosts}
        host = (target.hostname or "").lower().encode("idna").decode("ascii")
        if target.scheme != "https" or host not in hosts or target.username or target.password or target.port not in (None, 443):
            raise ValueError()
        # Hostnames, not textual IP addresses, are the configured allowlist.
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return target, host
        raise ValueError()
    except (ValueError, UnicodeError, AttributeError, TypeError):
        raise IngestionError("URL_NOT_ALLOWED") from None


def _resolve(host, timeout):
    result = queue.Queue(maxsize=1)
    def lookup():
        try:
            result.put(socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM))
        except Exception:
            result.put(None)
    # getaddrinfo has no portable per-call timeout. A bounded daemon lookup keeps
    # a stuck resolver from blocking the durable worker or interpreter shutdown.
    threading.Thread(target=lookup, daemon=True).start()
    try:
        answers = result.get(timeout=timeout)
    except queue.Empty:
        raise IngestionError("FETCH_FAILED", retryable=True) from None
    if not answers:
        raise IngestionError("FETCH_FAILED", retryable=True)
    try:
        addresses = list(dict.fromkeys(answer[4][0] for answer in answers))
        if len(addresses) > 32 or any(not ipaddress.ip_address(ip).is_global or "%" in ip for ip in addresses):
            raise ValueError()
    except (ValueError, IndexError, TypeError):
        raise IngestionError("URL_NOT_ALLOWED") from None
    return addresses[0]


def _request(target, ip, timeout):
    context = ssl.create_default_context(cafile=certifi.where())
    host = target.hostname.lower().encode("idna").decode("ascii")
    connection = _PinnedHTTPSConnection(host, ip, timeout, context)
    expired = threading.Event()
    def abort():
        expired.set()
        if connection.sock is not None:
            try:
                connection.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
    timer = threading.Timer(timeout, abort)
    timer.daemon = True
    timer.start()
    def close():
        timer.cancel()
        connection.close()
    class DeadlineResponse:
        def __init__(self, response):
            self.response = response
        def __getattr__(self, name):
            return getattr(self.response, name)
        def read(self, size):
            result = self.response.read(size)
            if expired.is_set():
                raise IngestionError("FETCH_FAILED", retryable=True)
            return result
    try:
        # http.client does not consult proxy environment variables.
        path = target.path or "/"
        if target.query:
            path += "?" + target.query
        connection.request("GET", path, headers={"Host": host, "Accept": "application/xml, application/pdf", "Accept-Encoding": "identity", "User-Agent": "HumanGeneticsEvidenceLab/0.1"})
        return DeadlineResponse(connection.getresponse()), close
    except Exception:
        close()
        raise


def acquire_url(url: str, allowed_hosts, *, max_bytes=None, fetch_seconds=None, max_redirects=3) -> tuple[bytes, str, str]:
    max_bytes = MAX_BYTES if max_bytes is None else min(max_bytes, MAX_BYTES)
    deadline = time.monotonic() + (FETCH_SECONDS if fetch_seconds is None else min(fetch_seconds, FETCH_SECONDS))
    current = url
    try:
        for redirect in range(max_redirects + 1):
            target, host = _target(current, allowed_hosts)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise IngestionError("FETCH_FAILED", retryable=True)
            ip = _resolve(host, min(DNS_SECONDS, remaining))
            response, close = _request(target, ip, min(IO_SECONDS, max(0.01, deadline - time.monotonic())))
            try:
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if not location or redirect == max_redirects:
                        raise IngestionError("FETCH_FAILED", retryable=True)
                    current = urljoin(current, location)
                    continue
                if response.status != 200:
                    raise IngestionError("FETCH_FAILED", retryable=response.status >= 500 or response.status == 429)
                if response.getheader("Content-Encoding", "identity").lower() != "identity":
                    raise IngestionError("UNSUPPORTED_TYPE")
                length = response.getheader("Content-Length")
                if length is not None and int(length) > max_bytes:
                    raise IngestionError("TOO_LARGE")
                media = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                if media in ("text/xml", "application/jats+xml"):
                    media = "application/xml"
                if media not in ("application/xml", "application/pdf"):
                    raise IngestionError("UNSUPPORTED_TYPE")
                parts, total = [], 0
                while True:
                    if time.monotonic() >= deadline:
                        raise IngestionError("FETCH_FAILED", retryable=True)
                    part = response.read(min(65536, max_bytes - total + 1))
                    if not part:
                        break
                    total += len(part)
                    if total > max_bytes:
                        raise IngestionError("TOO_LARGE")
                    parts.append(part)
                data = b"".join(parts)
                prefix = data.lstrip(b"\xef\xbb\xbf \r\n\t")
                if (media == "application/pdf" and not data.startswith(b"%PDF-")) or (media == "application/xml" and not prefix.startswith(b"<")):
                    raise IngestionError("UNSUPPORTED_TYPE")
                if not data:
                    raise IngestionError("UNREADABLE_SOURCE")
                return data, media, current
            finally:
                response.close()
                close()
    except IngestionError:
        raise
    except Exception:
        raise IngestionError("FETCH_FAILED", retryable=True) from None
    raise IngestionError("FETCH_FAILED", retryable=True)
