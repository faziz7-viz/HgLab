"""Fixed-endpoint, bounded Streamable HTTP MCP transport; no automatic retries."""
import base64
import copy
from datetime import datetime, timezone
from hashlib import sha256
import json
import signal
import threading
import time

import httpx

from .contracts import ENDPOINT, INITIALIZE_PARAMS, PROTOCOL, MCPError, digest, validate_tool_arguments
from app.ingestion.contracts import reject_secrets

TOTAL_SECONDS = 90
MAX_RESPONSE_BYTES = 1_048_576
MAX_TOTAL_BYTES = 4_194_304
MAX_REQUESTS = 9
MAX_TOOL_CALLS = 6


def _now(): return datetime.now(timezone.utc).isoformat()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result: raise ValueError('duplicate key')
        result[key] = value
    return result


def _constant(_): raise ValueError('nonfinite number')


def strict_json(text):
    try:
        value = json.loads(text, object_pairs_hook=_unique, parse_constant=_constant)
        # Also checks float overflow (e.g. 1e999), surrogates and recursion.
        digest(value)
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise MCPError('PROTOCOL_ERROR') from None


def decode_response(raw_text, content_type, expected_id):
    """Decode one response, never an instruction or server-initiated request."""
    if type(raw_text) is not str:
        raise MCPError('PROTOCOL_ERROR')
    if expected_id is None:
        if raw_text != '': raise MCPError('PROTOCOL_ERROR')
        return None
    if type(expected_id) is not int or expected_id < 1:
        raise MCPError('PROTOCOL_ERROR')
    if type(content_type) is not str: raise MCPError('PROTOCOL_ERROR')
    media_type = content_type.split(';', 1)[0].strip().lower()
    if media_type == 'application/json':
        response = strict_json(raw_text)
    elif media_type == 'text/event-stream':
        events, data, event_name = [], [], None
        for line in raw_text.splitlines() + ['']:
            if line == '':
                if data:
                    if event_name not in (None, 'message'): raise MCPError('PROTOCOL_ERROR')
                    events.append('\n'.join(data)); data = []; event_name = None
                elif event_name is not None:
                    raise MCPError('PROTOCOL_ERROR')
                continue
            if line.startswith(':'): continue
            field, sep, value = line.partition(':')
            if not sep: raise MCPError('PROTOCOL_ERROR')
            if value.startswith(' '): value = value[1:]
            if field == 'data': data.append(value)
            elif field == 'event' and event_name is None: event_name = value
            elif field == 'id' and 0 < len(value) <= 256 and all(32 <= ord(c) <= 126 for c in value): pass
            else: raise MCPError('PROTOCOL_ERROR')
            if len(events) > 1: raise MCPError('PROTOCOL_ERROR')
        if len(events) != 1: raise MCPError('PROTOCOL_ERROR')
        response = strict_json(events[0])
    else:
        raise MCPError('PROTOCOL_ERROR')
    if (type(response) is not dict or response.get('jsonrpc') != '2.0'
        or type(response.get('id')) is not int or response['id'] != expected_id
        or set(response) not in ({'jsonrpc', 'id', 'result'}, {'jsonrpc', 'id', 'error'})):
        raise MCPError('PROTOCOL_ERROR')
    if 'error' in response:
        error = response['error']
        if (type(error) is not dict or not {'code', 'message'} <= error.keys()
            or not error.keys() <= {'code', 'message', 'data'}
            or type(error['code']) is not int or type(error['message']) is not str):
            raise MCPError('PROTOCOL_ERROR')
    elif type(response['result']) is not dict:
        raise MCPError('PROTOCOL_ERROR')
    return response


class MCPClient:
    def __init__(self, *, transport=None, observer=None):
        self._transport = transport
        self._observer = observer
        self._http = None
        self._state = 'new'
        self._rpc_id = 0
        self._session = None
        self._started = None
        self._prior_signal = None
        self.exchanges = []
        self.tool_calls = 0
        self.http_requests = 0
        self._total_bytes = 0
        self.terminal_rejection = None

    def __enter__(self):
        if (self._state != 'new' or threading.current_thread() is not threading.main_thread()
            or not hasattr(signal, 'setitimer') or signal.getitimer(signal.ITIMER_REAL) != (0., 0.)):
            raise MCPError('INVALID_STATE')
        self._prior_signal = signal.getsignal(signal.SIGALRM)
        self._started = time.monotonic()
        def expire(*_): raise MCPError('TIMEOUT')
        signal.signal(signal.SIGALRM, expire)
        try:
            self._http = httpx.Client(transport=self._transport or httpx.HTTPTransport(retries=0, trust_env=False),
                trust_env=False, follow_redirects=False, timeout=httpx.Timeout(15, connect=3),
                headers={'Accept': 'application/json, text/event-stream', 'Accept-Encoding': 'identity'})
            self._state = 'open'
            return self
        except Exception:
            self._restore_timer()
            raise MCPError('TRANSPORT_ERROR') from None

    def _disarm_timer(self):
        signal.setitimer(signal.ITIMER_REAL, 0)

    def _restore_timer(self):
        if self._prior_signal is not None:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, self._prior_signal)
            self._prior_signal = None

    def __exit__(self, *_):
        try:
            if self._http is not None: self._http.close()
        finally:
            self._restore_timer()
            self._state = 'closed'

    def _emit(self, kind, value):
        if self._observer is not None:
            try: self._observer(kind, copy.deepcopy(value))
            except MCPError: raise
            except Exception: raise MCPError('AUDIT_FAILED') from None

    def _remaining(self):
        if self._started is None: raise MCPError('INVALID_STATE')
        remaining = TOTAL_SECONDS - (time.monotonic() - self._started)
        if remaining <= 0: raise MCPError('TIMEOUT')
        return remaining

    def finish(self):
        """Check finalization without interrupting immutable audit persistence."""
        if self._state == 'failed': return
        if self._http is None or self._state in ('new', 'closed'):
            raise MCPError('INVALID_STATE')
        try: self._remaining()
        except MCPError:
            self._reject(None, None, False, 'TIMEOUT', finalization=True)
            raise

    def _reject(self, method, params, notification, code, *, finalization=False):
        """A local admission failure is not a response or an HTTP attempt."""
        if self.terminal_rejection is not None:
            return
        intended = {'method': method, 'params': params, 'notification': notification}
        try: fingerprint = None if finalization else digest(intended)
        except MCPError: fingerprint = None
        redacted = False
        try:
            encoded = json.dumps(intended, allow_nan=False)
            if len(encoded.encode()) > 32768: raise ValueError()
            reject_secrets(intended)
            def printable(value):
                if isinstance(value, str):
                    if any(not c.isprintable() for c in value): raise ValueError()
                elif isinstance(value, dict):
                    for key, item in value.items(): printable(key); printable(item)
                elif isinstance(value, list):
                    for item in value: printable(item)
            printable(intended)
            if not finalization and method not in ('initialize', 'notifications/initialized', 'tools/list', 'tools/call'):
                raise ValueError()
        except (TypeError, ValueError, UnicodeError, RecursionError):
            redacted = True
        proof = {'method': None if redacted else method, 'params': None if redacted else copy.deepcopy(params),
            'notification': notification if type(notification) is bool else False,
            'request_sha256': fingerprint, 'error_code': code,
            'http_requests_before': self.http_requests, 'tool_calls_before': self.tool_calls,
            'redacted': redacted, 'state_before': self._state,
            'run_elapsed_ms': max(0., (time.monotonic() - self._started) * 1000) if self._started is not None else 0.}
        self.terminal_rejection = proof
        self._state = 'failed'
        try: self._emit('rejected', proof)
        except MCPError: pass

    def _validate(self, method, params, notification):
        if type(notification) is not bool: raise MCPError('INVALID_REQUEST')
        if self._http is None or self._state in ('new', 'closed', 'failed'):
            raise MCPError('INVALID_STATE')
        if method == 'initialize':
            if notification or params != INITIALIZE_PARAMS or type(params) is not dict:
                raise MCPError('INVALID_REQUEST')
            if self._state != 'open': raise MCPError('INVALID_STATE')
        elif method == 'notifications/initialized':
            if not notification or params is not None: raise MCPError('INVALID_REQUEST')
            if self._state != 'initialized': raise MCPError('INVALID_STATE')
        elif method == 'tools/list':
            if notification or params != {} or type(params) is not dict: raise MCPError('INVALID_REQUEST')
            if self._state != 'notified': raise MCPError('INVALID_STATE')
        elif method == 'tools/call':
            if notification or type(params) is not dict or set(params) != {'name', 'arguments'}:
                raise MCPError('INVALID_REQUEST')
            validate_tool_arguments(params['name'], params['arguments'])
            if self._state != 'listed': raise MCPError('INVALID_STATE')
        else: raise MCPError('INVALID_REQUEST')
        if self.http_requests >= MAX_REQUESTS or method == 'tools/call' and self.tool_calls >= MAX_TOOL_CALLS:
            raise MCPError('LIMIT_EXCEEDED')
        self._remaining()

    def rpc(self, method, params=None, *, notification=False):
        # A submitted audit intent is durable before the network attempt. Its
        # admission timer may expire there without creating a received exchange.
        attempted = False
        try:
            self._validate(method, params, notification)
            signal.setitimer(signal.ITIMER_REAL, self._remaining())
            request = {'jsonrpc': '2.0', 'method': method}
            if not notification: request['id'] = self._rpc_id + 1
            if params is not None: request['params'] = copy.deepcopy(params)
            if len(json.dumps(request).encode()) > 32768:
                raise MCPError('LIMIT_EXCEEDED')
            index = self.http_requests + 1
            sent_at, started = _now(), time.monotonic()
            submitted = {'index': index, 'request': request, 'request_sha256': digest(request), 'sent_at': sent_at}
            self._emit('submitted', submitted)
            headers = {'Accept-Encoding': 'identity'}
            if self._state != 'open': headers['MCP-Protocol-Version'] = PROTOCOL
            if self._session is not None: headers['Mcp-Session-Id'] = self._session
            self._http.cookies.clear()
            remaining = self._remaining()
            timeout = httpx.Timeout(min(15, remaining), connect=min(3, remaining))
            raw, parsed, error = bytearray(), None, None
            raw_complete, status, content_type, declared_bytes = False, None, None, None
            # All local preparation is guarded and precedes the final admission
            # check. Only the subsequent network handoff advances usage.
            self._remaining()
            attempted = True
            self.http_requests += 1
            if method == 'tools/call': self.tool_calls += 1
            if not notification: self._rpc_id += 1
            with self._http.stream('POST', ENDPOINT, headers=headers, json=request,
                timeout=timeout) as response:
                status, content_type = response.status_code, response.headers.get('content-type')
                if response.headers.get('content-encoding', 'identity').lower() != 'identity':
                    raise MCPError('PROTOCOL_ERROR')
                length = response.headers.get('content-length')
                if length is not None:
                    if not length.isascii() or not length.isdecimal() or len(length) > 10:
                        raise MCPError('PROTOCOL_ERROR')
                    declared_bytes = int(length)
                    if declared_bytes > MAX_RESPONSE_BYTES or self._total_bytes + declared_bytes > MAX_TOTAL_BYTES:
                        raise MCPError('LIMIT_EXCEEDED')
                # Reject invalid protocol/session headers before reading a body,
                # preserving an explicit incomplete header-level rejection.
                if status == (202 if notification else 200):
                    session = response.headers.get('mcp-session-id')
                    if session is not None:
                        if not 1 <= len(session) <= 256 or any(not 33 <= ord(c) <= 126 for c in session):
                            raise MCPError('PROTOCOL_ERROR')
                        if self._session is not None and self._session != session:
                            raise MCPError('PROTOCOL_ERROR')
                        if method != 'initialize' and self._session is None:
                            raise MCPError('PROTOCOL_ERROR')
                        self._session = session
                chunks = (response.content,) if response.is_stream_consumed else response.iter_raw(chunk_size=4096)
                for chunk in chunks:
                    self._remaining()
                    available = min(MAX_RESPONSE_BYTES - len(raw), MAX_TOTAL_BYTES - self._total_bytes)
                    raw.extend(chunk[:available]); self._total_bytes += min(len(chunk), available)
                    if len(chunk) > available: raise MCPError('LIMIT_EXCEEDED')
                raw_complete = True
                if length is not None and len(raw) != int(length): raise MCPError('PROTOCOL_ERROR')
                if status in (401, 403): raise MCPError('AUTH_REQUIRED')
                if status != (202 if notification else 200): raise MCPError('HTTP_ERROR')
                try: text = raw.decode('utf-8')
                except UnicodeError: raise MCPError('PROTOCOL_ERROR') from None
                parsed = decode_response(text, content_type, request.get('id'))
                if parsed is not None and 'error' in parsed: raise MCPError('RPC_ERROR')
                result = parsed['result'] if parsed is not None else None
                if method == 'initialize':
                    if (result.get('protocolVersion') != PROTOCOL or type(result.get('capabilities')) is not dict
                        or type(result['capabilities'].get('tools')) is not dict
                        or type(result.get('serverInfo')) is not dict):
                        raise MCPError('PROTOCOL_ERROR')
                    self._state = 'initialized'
                elif method == 'notifications/initialized': self._state = 'notified'
                elif method == 'tools/list': self._state = 'listed'
                self._remaining()
        except MCPError as exc: error = exc.code
        except httpx.TimeoutException: error = 'TIMEOUT'
        except (httpx.HTTPError, OSError): error = 'TRANSPORT_ERROR'
        except Exception: error = 'PROTOCOL_ERROR'
        finally:
            self._disarm_timer()
        if not attempted:
            if error == 'AUDIT_FAILED': self._state = 'failed'
            else: self._reject(method, params, notification, error)
            raise MCPError(error) from None
        try: text = raw.decode('utf-8')
        except UnicodeError: text = None
        exchange = {'index': index, 'request': request, 'request_sha256': submitted['request_sha256'],
            'raw_response': text, 'raw_base64': base64.b64encode(raw).decode('ascii'),
            'raw_sha256': sha256(raw).hexdigest(), 'parsed_response': parsed,
            'parsed_sha256': digest(parsed) if parsed is not None else None,
            'status_code': status, 'content_type': content_type, 'received_at': _now(),
            'elapsed_ms': max(0., (time.monotonic() - started) * 1000),
            'declared_bytes': declared_bytes,
            'run_elapsed_ms': max(0., (time.monotonic() - self._started) * 1000),
            'raw_complete': raw_complete, 'error_code': error}
        self.exchanges.append(exchange)
        try: self._emit('received', exchange)
        except MCPError as exc: error = exc.code
        if error is not None:
            self._state = 'failed'
            try: self._emit('failed', {'index': index, 'code': error})
            except MCPError: pass
            raise MCPError(error) from None
        return parsed['result'] if parsed is not None else None
