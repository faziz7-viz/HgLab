"""Synthetic transport responses prove persistence can precede parsing.

These tests make no live OpenAI request and do not stand in for M11 acceptance.
"""
import json
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from app.evidence.provider import Generator, MODEL


SCHEMA = {'type': 'object', 'properties': {}, 'additionalProperties': False}


def generator(handler):
    return Generator(SimpleNamespace(openai_api_key=SecretStr('synthetic-key')),
                     httpx.Client(transport=httpx.MockTransport(handler)))


def response_bytes(text='{}'):
    return json.dumps({'status': 'completed', 'model': MODEL,
                      'output': [{'type': 'message', 'content': [
                          {'type': 'output_text', 'text': text}]}],
                      'usage': {'input_tokens': 7, 'output_tokens': 2}}).encode()


def test_raw_response_can_be_saved_and_reparsed_without_second_request():
    requests = []
    raw = response_bytes()
    def handler(request):
        requests.append(request)
        return httpx.Response(200, content=raw)
    provider = generator(handler)
    prepared = provider.prepare_request('extract', 'synthetic input', SCHEMA)
    received = provider.submit(prepared)
    assert received == raw
    # A durable journal can persist received at this boundary, before parsing.
    assert provider.parse_response(received) == ({}, {'input_tokens': 7, 'output_tokens': 2})
    assert provider.parse_response(received) == provider.parse_response(received)
    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == 'https://api.openai.com/v1/responses'
    body = json.loads(request.content)
    assert body['model'] == MODEL and body['tools'] == [] and body['store'] is False


def test_invalid_complete_body_is_received_before_parse_fails():
    provider = generator(lambda request: httpx.Response(200, content=b'not-json'))
    received = provider.submit(provider.prepare_request('draft', 'synthetic', SCHEMA))
    assert received == b'not-json'
    with pytest.raises(ValueError, match='generation unavailable'):
        provider.parse_response(received)


@pytest.mark.parametrize('timeout', [0, -1, 21, float('nan'), float('inf'), True])
def test_invalid_deadline_cannot_submit(timeout):
    provider = generator(lambda request: pytest.fail('invalid timeout reached provider'))
    with pytest.raises(ValueError, match='generation unavailable'):
        provider.submit(provider.prepare_request('draft', 'synthetic', SCHEMA), timeout_s=timeout)


def test_remaining_deadline_is_forwarded_and_capped():
    observed = []
    def handler(request):
        observed.append(request.extensions['timeout'])
        return httpx.Response(200, content=response_bytes())
    provider = generator(handler)
    provider.submit(provider.prepare_request('support', 'synthetic', SCHEMA), timeout_s=1.5)
    assert observed == [{'connect': 1.5, 'read': 1.5, 'write': 1.5, 'pool': 1.5}]


@pytest.mark.parametrize('mutation', ['model', 'tools', 'instructions', 'store', 'oversize'])
def test_prepared_transport_cannot_override_fixed_provider_profile(mutation):
    provider = generator(lambda request: pytest.fail('invalid profile reached provider'))
    prepared = provider.prepare_request('draft', 'synthetic', SCHEMA)
    body = json.loads(prepared)
    if mutation == 'model': body['model'] = 'unapproved-model'
    if mutation == 'tools': body['tools'] = [{'type': 'web_search'}]
    if mutation == 'instructions': body['instructions'] = 'unapproved instructions'
    if mutation == 'store': body['store'] = True
    if mutation == 'oversize': body['input'] = 'x' * 40001
    with pytest.raises(ValueError, match='generation unavailable'):
        provider.submit(json.dumps(body).encode())


@pytest.mark.parametrize('body', [b'x' * 100001, b'[]', b'null', b'{"status":"incomplete"}'])
def test_parse_saved_response_is_bounded_and_closed_to_wrong_shape(body):
    provider = generator(lambda request: pytest.fail('parsing performed egress'))
    with pytest.raises(ValueError, match='generation unavailable'):
        provider.parse_response(body)


def test_timeout_is_not_retried_and_has_no_sensitive_error():
    attempts = []
    def handler(request):
        attempts.append(request)
        raise httpx.ReadTimeout('synthetic-key private prompt')
    provider = generator(handler)
    with pytest.raises(ValueError) as error:
        provider.submit(provider.prepare_request('extract', 'synthetic', SCHEMA))
    assert str(error.value) == 'generation unavailable' and len(attempts) == 1
