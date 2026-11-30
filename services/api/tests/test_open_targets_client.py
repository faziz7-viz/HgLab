"""Synthetic transport attacks; recorded discovery is not a fresh live test."""
import base64
import copy
import json
import signal
import threading
import time
from pathlib import Path

import httpx
import pytest

from app.integrations.open_targets.contracts import (
    CONTRACT, ENDPOINT, EVIDENCE_QUERY, INITIALIZE_PARAMS, LABEL_QUERY,
    MCPError, digest, validate_label, validate_tool_arguments,
)
from app.integrations.open_targets.client import MCPClient, decode_response


RECORDED = json.loads((Path(__file__).parent / 'fixtures/m14-recorded-discovery.json').read_text())


def wire(identity, result, *, sse=True):
    value = json.dumps({'jsonrpc': '2.0', 'id': identity, 'result': result})
    return ('event: message\ndata: ' + value + '\n\n') if sse else value


def mock_handler(request):
    body = json.loads(request.content)
    assert str(request.url) == ENDPOINT
    assert request.headers['accept-encoding'] == 'identity'
    if body['method'] == 'initialize':
        return httpx.Response(200, text=wire(body['id'], RECORDED['initialize']['result']), headers={'content-type': 'text/event-stream'})
    if body['method'] == 'notifications/initialized':
        return httpx.Response(202, content=b'')
    if body['method'] == 'tools/list':
        return httpx.Response(200, text=wire(body['id'], RECORDED['tools_list']['result']), headers={'content-type': 'text/event-stream'})
    return httpx.Response(200, text=wire(body['id'], {'isError': False, 'content': [], 'structuredContent': {}}), headers={'content-type': 'text/event-stream'})


def initialized(client):
    client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
    client.rpc('notifications/initialized', notification=True)
    client.rpc('tools/list', {})


def test_recorded_handshake_through_bounded_transport_and_exact_audit():
    events = []
    with MCPClient(transport=httpx.MockTransport(mock_handler), observer=lambda name, payload: events.append((name, payload))) as client:
        initialized(client)
        client.rpc('tools/call', {'name': 'search_entities', 'arguments': {'query_strings': ['HSD17B13', 'non-alcoholic fatty liver']}})
        assert client.http_requests == 4 and client.tool_calls == 1
        assert [e['request'].get('id') for e in client.exchanges] == [1, None, 2, 3]
        assert [e['index'] for e in client.exchanges] == [1, 2, 3, 4]
        assert [name for name, _ in events] == ['submitted', 'received'] * 4
        for exchange in client.exchanges:
            raw = base64.b64decode(exchange['raw_base64'], validate=True)
            assert raw.decode() == exchange['raw_response']
            assert exchange['request_sha256'] == digest(exchange['request'])
            assert exchange['error_code'] is None and exchange['raw_complete'] is True
            assert not {'headers', 'session_id', 'authorization'} & exchange.keys()


@pytest.mark.parametrize('body', [
    '{"jsonrpc":"2.0","id":1,"id":1,"result":{}}',
    '{"jsonrpc":"2.0","id":true,"result":{}}',
    '{"jsonrpc":"2.0","id":2,"result":{}}',
    '{"jsonrpc":"2.0","id":1,"result":{"value":NaN}}',
    '{"jsonrpc":"2.0","id":1,"result":{},"error":{}}',
    '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{}}',
    '{"jsonrpc":"2.0","id":1,"result":{}} trailing',
])
def test_rpc_response_rejects_unbound_or_malformed_json(body):
    with pytest.raises(MCPError):
        decode_response(body, 'application/json', 1)


@pytest.mark.parametrize('body', [
    'event: tool_call\ndata: {"jsonrpc":"2.0","id":1,"result":{}}\n\n',
    wire(1, {}) + wire(1, {}),
    'data: {"jsonrpc":"2.0","method":"notifications/tools/list_changed"}\n\n',
    'retry: 1\ndata: {"jsonrpc":"2.0","id":1,"result":{}}\n\n',
])
def test_sse_rejects_unsolicited_or_multiple_events(body):
    with pytest.raises(MCPError):
        decode_response(body, 'text/event-stream', 1)


def test_sse_comments_and_multiline_json_are_framing_only():
    body = ': heartbeat\n\nevent: message\ndata: {"jsonrpc":"2.0",\ndata: "id":1,"result":{}}\n\n'
    assert decode_response(body, 'text/event-stream; charset=utf-8', 1)['result'] == {}


@pytest.mark.parametrize('label', ['bad\nlabel', 'bad\tlabel', 'bad\x7flabel', '', ' ', 'x' * 101,
    'sk-proj-' + 'x' * 30, 'M01_FAKE_SECRET_DO_NOT_SEND', 'https://evil.test/a', 'query { secret }'])
def test_entity_labels_reject_secrets_controls_and_query_syntax(label):
    with pytest.raises(MCPError):
        validate_label(label)


@pytest.mark.parametrize('name,args', [
    ('batch_query_open_targets_graphql', {}),
    ('get_type_dependencies', {'type_names': ['Query']}),
    ('search_entities', {'query_strings': ['one', 'two', 'three']}),
    ('search_entities', {'query_strings': ['HSD17B13'], 'url': 'https://evil.test'}),
    ('get_open_targets_graphql_schema', {'categories': ['genetic-associations']}),
    ('query_open_targets_graphql', {'query_string': 'query { arbitrary }', 'variables': {}}),
    ('query_open_targets_graphql', {'query_string': LABEL_QUERY, 'variables': {'targets': ['ENSG00000170509'], 'diseases': ['https://evil.test']}}),
    ('query_open_targets_graphql', {'query_string': EVIDENCE_QUERY, 'variables': {'target': 'ENSG00000170509', 'disease': 'EFO_1001248', 'size': 11, 'cursor': None}}),
    ('query_open_targets_graphql', {'query_string': EVIDENCE_QUERY, 'variables': {'target': 'ENSG00000170509', 'disease': 'EFO_1001248', 'size': True, 'cursor': None}}),
])
def test_only_fixed_template_variables_and_tools_are_admitted(name, args):
    with pytest.raises(MCPError):
        validate_tool_arguments(name, args)


def test_invalid_request_never_reaches_transport_or_audit():
    calls = []
    with MCPClient(transport=httpx.MockTransport(lambda r: calls.append(r))) as client:
        with pytest.raises(MCPError):
            client.rpc('initialize', {**INITIALIZE_PARAMS, 'endpoint': 'http://127.0.0.1'})
        with pytest.raises(MCPError):
            client.rpc('tools/call', {'name': 'search_entities', 'arguments': {'query_strings': ['ok']}})
        assert calls == [] and client.exchanges == [] and client.http_requests == 0


@pytest.mark.parametrize('status,headers,body,expected', [
    (302, {'location': 'http://127.0.0.1/secrets'}, b'', 'HTTP_ERROR'),
    (401, {}, b'SECRET_PROVIDER_BODY', 'AUTH_REQUIRED'),
    (403, {}, b'SECRET_PROVIDER_BODY', 'AUTH_REQUIRED'),
    (429, {}, b'SECRET_PROVIDER_BODY', 'HTTP_ERROR'),
    (503, {}, b'SECRET_PROVIDER_BODY', 'HTTP_ERROR'),
    (200, {'content-type': 'application/json', 'content-encoding': 'gzip'}, b'not gzip', 'PROTOCOL_ERROR'),
    (200, {'content-type': 'application/json'}, b'\xff', 'PROTOCOL_ERROR'),
    (200, {'content-type': 'text/html'}, b'<html>bad</html>', 'PROTOCOL_ERROR'),
])
def test_http_failures_remain_safe_and_preserve_bounded_attempt(status, headers, body, expected):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(status, headers=headers, stream=httpx.ByteStream(body))
    with MCPClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(MCPError) as error:
            client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        assert error.value.code == expected and str(error.value) == expected
        assert 'SECRET' not in str(error.value)
        assert len(calls) == 1 and client.http_requests == 1
        assert client.exchanges[-1]['error_code'] == expected


def test_changed_protocol_fails_before_next_request():
    result = copy.deepcopy(RECORDED['initialize']['result']); result['protocolVersion'] = '2099-01-01'
    with MCPClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=wire(1, result), headers={'content-type': 'text/event-stream'}))) as client:
        with pytest.raises(MCPError, match='PROTOCOL_ERROR'):
            client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        assert client.http_requests == 1


def test_tool_and_request_caps_count_actual_attempts():
    with MCPClient(transport=httpx.MockTransport(mock_handler)) as client:
        initialized(client)
        for _ in range(6):
            client.rpc('tools/call', {'name': 'search_entities', 'arguments': {'query_strings': ['HSD17B13', 'fatty liver']}})
        with pytest.raises(MCPError, match='LIMIT_EXCEEDED'):
            client.rpc('tools/call', {'name': 'search_entities', 'arguments': {'query_strings': ['HSD17B13', 'fatty liver']}})
        assert client.http_requests == 9 and client.tool_calls == 6


def test_session_id_stays_in_memory_and_protocol_header_follows_negotiation():
    calls = []
    def handler(request):
        calls.append(request)
        response = mock_handler(request)
        if len(calls) == 1: response.headers['mcp-session-id'] = 'synthetic-private-session'
        else:
            assert request.headers['mcp-session-id'] == 'synthetic-private-session'
            assert request.headers['mcp-protocol-version'] == '2025-06-18'
        return response
    with MCPClient(transport=httpx.MockTransport(handler)) as client:
        initialized(client)
        assert 'synthetic-private-session' not in json.dumps(client.exchanges)


def test_oversized_raw_stream_stops_without_retry():
    with MCPClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, headers={'content-type': 'application/json'}, stream=httpx.ByteStream(b'x' * (1_048_576 + 1))))) as client:
        with pytest.raises(MCPError, match='LIMIT_EXCEEDED'):
            client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        assert client.http_requests == 1 and client.exchanges[-1]['raw_complete'] is False


def test_transport_timeout_safe_and_no_retry():
    def handler(request): raise httpx.ReadTimeout('SYNTHETIC_SECRET', request=request)
    with MCPClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(MCPError, match='TIMEOUT') as error:
            client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        assert str(error.value) == 'TIMEOUT' and client.http_requests == 1
        assert client.exchanges[-1]['error_code'] == 'TIMEOUT'


def test_aggregate_deadline_interrupts_trickle(monkeypatch):
    import app.integrations.open_targets.client as module
    monkeypatch.setattr(module, 'TOTAL_SECONDS', .05)
    class Slow(httpx.SyncByteStream):
        def __iter__(self):
            while True:
                time.sleep(.01)
                yield b' '
    with MCPClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, headers={'content-type': 'application/json'}, stream=Slow()))) as client:
        start = time.monotonic()
        with pytest.raises(MCPError, match='TIMEOUT'):
            client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        assert time.monotonic() - start < .5
    assert signal.getitimer(signal.ITIMER_REAL) == (0., 0.)


def test_background_thread_cannot_silently_drop_aggregate_deadline():
    outcomes = []
    def run():
        try:
            with MCPClient(transport=httpx.MockTransport(mock_handler)):
                outcomes.append('unsafe')
        except MCPError as error: outcomes.append(error.code)
    thread = threading.Thread(target=run); thread.start(); thread.join(timeout=1)
    assert outcomes == ['INVALID_STATE']


def test_observer_failure_prevents_egress():
    calls = []
    def observer(kind, payload): raise OSError('SYNTHETIC_SECRET')
    with MCPClient(transport=httpx.MockTransport(lambda r: calls.append(r)), observer=observer) as client:
        with pytest.raises(MCPError, match='AUDIT_FAILED'):
            client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
    assert calls == []


def test_invalid_utf8_preserves_exact_wire_bytes_without_invented_text():
    events = []
    def handler(request):
        return httpx.Response(200, headers={'content-type': 'application/json'}, stream=httpx.ByteStream(b'\xff\xfe'))
    with MCPClient(transport=httpx.MockTransport(handler), observer=lambda kind, value: events.append((kind, value))) as client:
        with pytest.raises(MCPError, match='PROTOCOL_ERROR'):
            client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        exchange = client.exchanges[-1]
        assert base64.b64decode(exchange['raw_base64']) == b'\xff\xfe'
        assert exchange['raw_response'] is None and exchange['parsed_response'] is None
        assert exchange['raw_complete'] is True and exchange['status_code'] == 200
        assert [kind for kind, _ in events] == ['submitted', 'received', 'failed']


def test_jsonrpc_error_retains_exact_envelope_but_never_echoes_message():
    body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'error': {'code': -32000, 'message': 'SYNTHETIC_SECRET', 'data': {'nested': 'SECRET'}}})
    with MCPClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=body, headers={'content-type': 'application/json'}))) as client:
        with pytest.raises(MCPError, match='RPC_ERROR') as error:
            client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        assert str(error.value) == 'RPC_ERROR'
        assert client.exchanges[-1]['parsed_response']['error']['message'] == 'SYNTHETIC_SECRET'


def test_aggregate_bytes_apply_across_handshake_and_tools(monkeypatch):
    import app.integrations.open_targets.client as module
    def handler(request):
        response = mock_handler(request)
        if json.loads(request.content)['method'] == 'tools/call':
            response = httpx.Response(200, text=wire(json.loads(request.content)['id'], {'synthetic_padding': 'x' * 100}), headers={'content-type': 'text/event-stream'})
        return response
    with MCPClient(transport=httpx.MockTransport(handler)) as client:
        initialized(client)
        monkeypatch.setattr(module, 'MAX_TOTAL_BYTES', client._total_bytes + 200)
        args = {'name': 'search_entities', 'arguments': {'query_strings': ['HSD17B13', 'fatty liver']}}
        client.rpc('tools/call', args)
        with pytest.raises(MCPError, match='LIMIT_EXCEEDED'):
            client.rpc('tools/call', args)
        assert client._total_bytes <= module.MAX_TOTAL_BYTES
        assert client.tool_calls == 2 and client.http_requests == 5


def test_observer_cannot_mutate_submitted_request():
    observed = []
    def observer(kind, value):
        if kind == 'submitted':
            value['request']['method'] = 'arbitrary'
    def handler(request):
        observed.append(json.loads(request.content)['method'])
        return mock_handler(request)
    with MCPClient(transport=httpx.MockTransport(handler), observer=observer) as client:
        initialized(client)
    assert observed == ['initialize', 'notifications/initialized', 'tools/list']


def test_preexisting_timer_is_not_overwritten():
    signal.setitimer(signal.ITIMER_REAL, 5)
    try:
        with pytest.raises(MCPError, match='INVALID_STATE'):
            with MCPClient(transport=httpx.MockTransport(mock_handler)): pass
        assert signal.getitimer(signal.ITIMER_REAL)[0] > 4
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)


def test_subsequent_session_change_is_rejected_without_echoing_value():
    count = 0
    def handler(request):
        nonlocal count
        count += 1
        response = mock_handler(request)
        response.headers['mcp-session-id'] = 'private-first' if count == 1 else 'private-second'
        return response
    with MCPClient(transport=httpx.MockTransport(handler)) as client:
        client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        with pytest.raises(MCPError, match='PROTOCOL_ERROR'):
            client.rpc('notifications/initialized', notification=True)
        assert 'private-second' not in json.dumps(client.exchanges)


def test_pre_egress_timeout_is_a_rejection_not_an_http_attempt():
    events = []
    with MCPClient(transport=httpx.MockTransport(mock_handler), observer=lambda kind, value: events.append((kind, value))) as client:
        initialized(client)
        client._started -= 91
        args = {'name': 'search_entities', 'arguments': {'query_strings': ['HSD17B13', 'fatty liver']}}
        with pytest.raises(MCPError, match='TIMEOUT'):
            client.rpc('tools/call', args)
        proof = client.terminal_rejection
        assert proof['method'] == 'tools/call' and proof['params'] == args
        assert proof['error_code'] == 'TIMEOUT' and proof['redacted'] is False
        assert proof['request_sha256'] == digest({'method': 'tools/call', 'params': args, 'notification': False})
        assert proof['http_requests_before'] == client.http_requests == 3
        assert proof['tool_calls_before'] == client.tool_calls == 0
        assert proof['state_before'] == 'listed' and proof['run_elapsed_ms'] >= 90000
        assert len(client.exchanges) == 3 and events[-1][0] == 'rejected'


def test_pre_egress_invalid_secret_input_rejection_is_redacted():
    with MCPClient(transport=httpx.MockTransport(mock_handler)) as client:
        initialized(client)
        args = {'name': 'search_entities', 'arguments': {'query_strings': ['sk-proj-' + 'x' * 30]}}
        with pytest.raises(MCPError, match='INVALID_REQUEST'):
            client.rpc('tools/call', args)
        proof = client.terminal_rejection
        assert proof['redacted'] is True and proof['params'] is None and proof['method'] is None
        assert proof['request_sha256'] == digest({'method': 'tools/call', 'params': args, 'notification': False})
        assert 'sk-proj' not in json.dumps(proof)
        assert client.http_requests == 3 and client.tool_calls == 0


def test_cap_rejection_preserves_original_proof_and_counts():
    with MCPClient(transport=httpx.MockTransport(mock_handler)) as client:
        initialized(client)
        args = {'name': 'search_entities', 'arguments': {'query_strings': ['HSD17B13', 'fatty liver']}}
        for _ in range(6): client.rpc('tools/call', args)
        with pytest.raises(MCPError, match='LIMIT_EXCEEDED'): client.rpc('tools/call', args)
        proof = copy.deepcopy(client.terminal_rejection)
        with pytest.raises(MCPError): client.rpc('tools/call', args)
        assert client.terminal_rejection == proof
        assert proof['http_requests_before'] == 9 and proof['tool_calls_before'] == 6


def test_length_mismatch_and_elapsed_receipt_are_explicit():
    body = wire(1, RECORDED['initialize']['result']).encode()
    def handler(request):
        return httpx.Response(200, headers={'content-type': 'text/event-stream', 'content-length': str(len(body) + 1)}, stream=httpx.ByteStream(body))
    with MCPClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(MCPError, match='PROTOCOL_ERROR'):
            client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        receipt = client.exchanges[-1]
        assert receipt['declared_bytes'] == len(body) + 1 and receipt['run_elapsed_ms'] >= receipt['elapsed_ms']
        assert receipt['raw_complete'] is True and receipt['parsed_response'] is None


def test_bad_session_header_is_rejected_before_reading_response_body():
    class NeverRead(httpx.SyncByteStream):
        def __iter__(self): raise AssertionError('body should not be read')
    def handler(request):
        return httpx.Response(200, headers={'content-type': 'text/event-stream', 'mcp-session-id': 'bad session'}, stream=NeverRead())
    with MCPClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(MCPError, match='PROTOCOL_ERROR'):
            client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        receipt = client.exchanges[-1]
        assert receipt['raw_complete'] is False and receipt['raw_base64'] == ''


def test_deadline_timer_is_armed_only_during_rpc_and_disarmed_for_receipts():
    seen = []
    def observer(kind, value):
        seen.append((kind, signal.getitimer(signal.ITIMER_REAL)[0]))
    def handler(request):
        assert signal.getitimer(signal.ITIMER_REAL)[0] > 0
        return mock_handler(request)
    prior = signal.getsignal(signal.SIGALRM)
    with MCPClient(transport=httpx.MockTransport(handler), observer=observer) as client:
        assert signal.getitimer(signal.ITIMER_REAL) == (0., 0.)
        initialized(client)
        assert signal.getitimer(signal.ITIMER_REAL) == (0., 0.)
    assert all(remaining > 0 for kind, remaining in seen if kind == 'submitted')
    assert all(remaining == 0 for kind, remaining in seen if kind == 'received')
    assert signal.getsignal(signal.SIGALRM) == prior


@pytest.mark.parametrize('interrupt', [False, True])
def test_submitted_intent_expiry_before_egress_has_zero_network_usage(interrupt):
    events = []
    def observer(kind, value):
        events.append((kind, value))
        if kind == 'submitted':
            client._started -= 181
            if interrupt:
                signal.getsignal(signal.SIGALRM)(signal.SIGALRM, None)
    with MCPClient(transport=httpx.MockTransport(mock_handler), observer=observer) as client:
        with pytest.raises(MCPError, match='TIMEOUT'):
            client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        assert client.http_requests == client.tool_calls == client._rpc_id == 0
        assert client.exchanges == []
        assert [kind for kind, _ in events] == ['submitted', 'rejected']
        proof = client.terminal_rejection
        assert proof['state_before'] == 'open' and proof['error_code'] == 'TIMEOUT'
        assert proof['run_elapsed_ms'] >= 181_000
        assert proof['request_sha256'] == digest({'method': 'initialize', 'params': INITIALIZE_PARAMS, 'notification': False})
        assert signal.getitimer(signal.ITIMER_REAL) == (0., 0.)


def test_finish_expiry_is_a_local_proof_and_never_changes_received_receipts():
    events = []
    with MCPClient(transport=httpx.MockTransport(mock_handler), observer=lambda kind, value: events.append((kind, value))) as client:
        initialized(client)
        receipts = copy.deepcopy(client.exchanges)
        client._started -= 181
        with pytest.raises(MCPError, match='TIMEOUT'): client.finish()
        proof = client.terminal_rejection
        assert proof == {'method': None, 'params': None, 'notification': False,
            'request_sha256': None, 'error_code': 'TIMEOUT', 'http_requests_before': 3,
            'tool_calls_before': 0, 'redacted': False, 'state_before': 'listed',
            'run_elapsed_ms': proof['run_elapsed_ms']}
        assert proof['run_elapsed_ms'] >= 181_000 and client.exchanges == receipts
        assert client.http_requests == 3 and client.tool_calls == 0
        assert events[-1] == ('rejected', proof)
        client.finish()
        assert client.terminal_rejection == proof


def test_finish_does_not_replace_prior_network_failure():
    with MCPClient(transport=httpx.MockTransport(lambda request: httpx.Response(503))) as client:
        with pytest.raises(MCPError, match='HTTP_ERROR'):
            client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        client._started -= 181
        client.finish()
        assert client.terminal_rejection is None
        assert client.exchanges[-1]['error_code'] == 'HTTP_ERROR'


@pytest.mark.parametrize('tool_call', [False, True])
@pytest.mark.parametrize('interrupt', [False, True])
def test_cookie_preparation_expiry_is_local_rejection_without_network_attempt(monkeypatch, tool_call, interrupt):
    calls, events = [], []
    def handler(request):
        calls.append(request)
        return mock_handler(request)
    with MCPClient(transport=httpx.MockTransport(handler), observer=lambda kind, value: events.append((kind, value))) as client:
        if tool_call: initialized(client)
        method = 'tools/call' if tool_call else 'initialize'
        params = {'name': 'search_entities', 'arguments': {'query_strings': ['HSD17B13', 'fatty liver']}} if tool_call else copy.deepcopy(INITIALIZE_PARAMS)
        before = (client.http_requests, client.tool_calls, client._rpc_id, len(client.exchanges), len(calls))
        events.clear()
        def expire():
            client._started -= 181
            if interrupt: raise MCPError('TIMEOUT')
        monkeypatch.setattr(client._http.cookies, 'clear', expire)
        with pytest.raises(MCPError, match='TIMEOUT'): client.rpc(method, params)
        assert (client.http_requests, client.tool_calls, client._rpc_id, len(client.exchanges), len(calls)) == before
        assert [kind for kind, _ in events] == ['submitted', 'rejected']
        proof = client.terminal_rejection
        assert proof['error_code'] == 'TIMEOUT' and proof['run_elapsed_ms'] >= 181_000
        assert proof['state_before'] == ('listed' if tool_call else 'open')
        assert proof['http_requests_before'] == before[0] and proof['tool_calls_before'] == before[1]
        assert proof['request_sha256'] == digest({'method': method, 'params': params, 'notification': False})
        assert signal.getitimer(signal.ITIMER_REAL) == (0., 0.)
