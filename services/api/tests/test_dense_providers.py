"""Transport boundary contracts. No live calls or research inputs."""
import json
from types import SimpleNamespace
import httpx
import pytest


def p():
    from app.retrieval import providers
    return providers


def settings():
    return SimpleNamespace(openai_api_key='fixture', pinecone_api_key='fixture', pinecone_index_name='fixture-index')


def vec(n=1536): return [.5] * n


def description():
    return {'name': 'fixture-index', 'host': 'fixture-index.svc.us-east-1.pinecone.io',
        'schema': {'fields': {'_values': {'type': 'dense_vector', 'dimension': 1536, 'metric': 'cosine'}}},
        'status': {'ready': True}, 'deployment': {'deployment_type': 'managed', 'cloud': 'aws', 'region': 'us-east-1'}}


def client(handler):
    def streaming_handler(request):
        response = handler(request)
        if response.is_stream_consumed:
            # Mirror real streaming transports rather than eager Response(json=).
            return httpx.Response(response.status_code, headers=response.headers, stream=httpx.ByteStream(response.content))
        return response
    return httpx.Client(transport=httpx.MockTransport(streaming_handler), follow_redirects=True)


def test_normalization_preserves_internal_spaces():
    assert p().normalize_input(' \r\nA  B\rC\r\n ') == 'A  B\nC'
    assert p().input_hash(' A\rB ') == p().input_hash('A\nB')
    assert p().input_hash('A B') != p().input_hash('A  B')


@pytest.mark.parametrize('bad', [[], vec(1535), [True] + vec(1535), [float('nan')] + vec(1535),
    [float('inf')] + vec(1535), [0] * 1536, ['.5'] * 1536, None])
def test_invalid_vector_is_rejected(bad):
    with pytest.raises(p().RetrievalError, match='vector_invalid'): p().validate_vector(bad)


def test_embedding_fixed_request_and_batch_index_mapping():
    def handler(req):
        assert str(req.url) == 'https://api.openai.com/v1/embeddings'
        assert json.loads(req.content) == {'model': 'text-embedding-3-small', 'dimensions': 1536,
            'encoding_format': 'float', 'input': ['alpha\nbeta', 'gamma']}
        return httpx.Response(200, json={'model': 'text-embedding-3-small', 'data': [
            {'index': 1, 'embedding': [1.] * 1536}, {'index': 0, 'embedding': vec()}], 'usage': {'prompt_tokens': 6}})
    assert p().OpenAIEmbeddings(settings(), client(handler)).embed([' alpha\r\nbeta ', 'gamma']) == {'vectors': [vec(), [1.] * 1536], 'input_tokens': 6}


@pytest.mark.parametrize('change', ['missing_model', 'wrong_model', 'duplicate', 'missing', 'bool_index', 'bad_vector', 'bad_usage'])
def test_embedding_response_validation(change):
    body = {'model': 'text-embedding-3-small', 'data': [{'index': 0, 'embedding': vec()}], 'usage': {'prompt_tokens': 1}}
    if change == 'missing_model': body.pop('model')
    if change == 'wrong_model': body['model'] = 'other'
    if change == 'duplicate': body['data'] *= 2
    if change == 'missing': body['data'] = []
    if change == 'bool_index': body['data'][0]['index'] = False
    if change == 'bad_vector': body['data'][0]['embedding'][0] = True
    if change == 'bad_usage': body['usage']['prompt_tokens'] = -1
    with pytest.raises(p().RetrievalError):
        p().OpenAIEmbeddings(settings(), client(lambda req: httpx.Response(200, json=body))).embed(['alpha'])


@pytest.mark.parametrize('texts', [[], ['alpha'] * 33, ['  '], ['x ' * 8192], ['x ' * 7000] * 5])
def test_embedding_input_bounds_before_egress(texts):
    def forbidden(req): pytest.fail('invalid input reached transport')
    with pytest.raises(p().RetrievalError): p().OpenAIEmbeddings(settings(), client(forbidden)).embed(texts)


def test_embedding_timeout_safe_without_retry():
    calls = []
    def handler(req):
        calls.append(req)
        raise httpx.ReadTimeout('sensitive body/key', request=req)
    with pytest.raises(p().RetrievalError, match='^embedding_unavailable$'):
        p().OpenAIEmbeddings(settings(), client(handler)).embed(['alpha'])
    assert len(calls) == 1


@pytest.mark.parametrize('host', ['https://evil.example', 'evil.example', 'index.pinecone.io.evil.example',
    'user@index.pinecone.io', 'index.pinecone.io/path', 'index.pinecone.io:443', 'localhost', '127.0.0.1'])
def test_untrusted_host_never_receives_data(host):
    body = description(); body['host'] = host
    def handler(req):
        assert req.url.host == 'api.pinecone.io'
        return httpx.Response(200, json=body)
    index = p().PineconeIndex(settings(), client(handler))
    with pytest.raises(p().RetrievalError): index.validate_index()
    with pytest.raises(p().RetrievalError): index.count('scope')


@pytest.mark.parametrize('change', ['dimension', 'metric', 'integrated', 'not_ready', 'name', 'legacy'])
def test_index_validation_fails_closed(change):
    body = description()
    if change == 'dimension': body['schema']['fields']['_values']['dimension'] = 7
    if change == 'metric': body['schema']['fields']['_values']['metric'] = 'dotproduct'
    if change == 'integrated': body['embed'] = {'model': 'anything'}
    if change == 'not_ready': body['status']['ready'] = False
    if change == 'name': body['name'] = 'different'
    if change == 'legacy': body.pop('schema'); body.update(dimension=1536, metric='cosine')
    with pytest.raises(p().RetrievalError):
        p().PineconeIndex(settings(), client(lambda req: httpx.Response(200, json=body))).validate_index()


def test_pinecone_roundtrip_validated_host_and_payload():
    calls = []
    def handler(req):
        calls.append(req)
        assert req.headers['X-Pinecone-API-Version'] == '2026-07'
        if req.url.host == 'api.pinecone.io': return httpx.Response(200, json=description())
        if req.url.path == '/vectors/upsert':
            assert json.loads(req.content)['vectors'][0]['values'] == vec()
            return httpx.Response(200, json={'upsertedCount': 1})
        if req.url.path == '/vectors/fetch':
            assert req.url.params['namespace'] == 'scope'
            return httpx.Response(200, json={'vectors': {'chunk': {'id': 'chunk', 'values': vec(), 'metadata': {'version': 'v'}}}})
        if req.url.path == '/describe_index_stats': return httpx.Response(200, json={'namespaces': {'scope': {'vectorCount': 1}}})
        if req.url.path == '/query':
            body = json.loads(req.content)
            assert body['filter'] == {'workspace_id': {'$eq': 'w'}}
            assert body['includeValues'] is False and body['includeMetadata'] is True and body['topK'] == 40
            return httpx.Response(200, json={'matches': [{'id': 'chunk', 'score': .9, 'metadata': {'version': 'v'}}], 'usage': {'readUnits': 1}})
        pytest.fail('unexpected path')
    index = p().PineconeIndex(settings(), client(handler))
    with pytest.raises(p().RetrievalError): index.count('scope')
    index.validate_index()
    assert index.upsert('scope', [{'id': 'chunk', 'values': vec(), 'metadata': {'version': 'v'}}])['upsertedCount'] == 1
    assert index.fetch('scope', ['chunk'])['chunk']['values'] == vec()
    assert index.count('scope') == 1
    assert index.query('scope', vec(), {'workspace_id': {'$eq': 'w'}})['read_units'] == 1
    assert len(calls) == 5


def test_pinecone_reads_retry_twice_mutations_never_retry():
    calls = []
    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(200, json=description()) if req.url.host == 'api.pinecone.io' else httpx.Response(503, text='sensitive')
    index = p().PineconeIndex(settings(), client(handler)); index.validate_index()
    with pytest.raises(p().RetrievalError, match='index_unavailable'): index.count('scope')
    with pytest.raises(p().RetrievalError, match='index_unavailable'): index.upsert('scope', [{'id': 'chunk', 'values': vec(), 'metadata': {}}])
    assert calls.count('/describe_index_stats') == 3 and calls.count('/vectors/upsert') == 1


def test_create_explicit_classic_schema_and_managed_starter_settings():
    def handler(req):
        assert req.method == 'POST' and req.url.path == '/indexes'
        assert json.loads(req.content) == {'name': 'fixture-index', 'schema': {'fields': {'_values': {
            'type': 'dense_vector', 'dimension': 1536, 'metric': 'cosine'}}},
            'deployment': {'deployment_type': 'managed', 'cloud': 'aws', 'region': 'us-east-1'},
            'read_capacity': {'mode': 'OnDemand'}, 'deletion_protection': 'enabled'}
        return httpx.Response(201, json=description())
    assert p().PineconeIndex(settings(), client(handler)).create_index()['name'] == 'fixture-index'


def test_oversized_response_and_redirect_are_safe():
    for response in [httpx.Response(200, content=b'x' * 2_000_001), httpx.Response(307, headers={'location': 'https://evil.example'}, text='secret')]:
        with pytest.raises(p().RetrievalError) as caught:
            p().PineconeIndex(settings(), client(lambda req: response)).validate_index()
        assert 'secret' not in str(caught.value)


@pytest.mark.parametrize('operation', ['upsert_batch', 'upsert_size', 'upsert_vector', 'fetch_batch', 'query_vector', 'query_topk', 'query_filter'])
def test_invalid_data_requests_do_not_reach_data_plane(operation):
    def handler(req):
        assert req.url.host == 'api.pinecone.io'
        return httpx.Response(200, json=description())
    index = p().PineconeIndex(settings(), client(handler)); index.validate_index()
    with pytest.raises(p().RetrievalError):
        if operation == 'upsert_batch': index.upsert('scope', [{'id': str(i), 'values': vec(), 'metadata': {}} for i in range(33)])
        if operation == 'upsert_size': index.upsert('scope', [{'id': 'a', 'values': vec(), 'metadata': {'oversized': 'x' * 2_000_000}}])
        if operation == 'upsert_vector': index.upsert('scope', [{'id': 'a', 'values': vec(10), 'metadata': {}}])
        if operation == 'fetch_batch': index.fetch('scope', [str(i) for i in range(101)])
        if operation == 'query_vector': index.query('scope', [0] * 1536, {'scope': 'w'})
        if operation == 'query_topk': index.query('scope', vec(), {'scope': 'w'}, top_k=41)
        if operation == 'query_filter': index.query('scope', vec(), {})


@pytest.mark.parametrize('body', [{'vectors': {'unrequested': {'id': 'unrequested', 'values': vec(), 'metadata': {}}}},
    {'vectors': {'a': {'id': 'b', 'values': vec(), 'metadata': {}}}},
    {'vectors': {'a': {'id': 'a', 'values': [0] * 1536, 'metadata': {}}}}, {'vectors': []}])
def test_malformed_fetch_records_fail_closed(body):
    index = p().PineconeIndex(settings(), client(lambda req: httpx.Response(200, json=description() if req.url.host == 'api.pinecone.io' else body)))
    index.validate_index()
    with pytest.raises(p().RetrievalError): index.fetch('scope', ['a'])


@pytest.mark.parametrize('score', [True, 1.1, -1.1, '0.5', None])
def test_malformed_query_scores_fail_closed(score):
    body = {'matches': [{'id': 'a', 'score': score, 'metadata': {}}]}
    index = p().PineconeIndex(settings(), client(lambda req: httpx.Response(200, json=description() if req.url.host == 'api.pinecone.io' else body)))
    index.validate_index()
    with pytest.raises(p().RetrievalError): index.query('scope', vec(), {'scope': 'w'})


def test_embedding_missing_key_or_incompatible_configuration_fails_before_egress():
    def forbidden(req): pytest.fail('invalid configuration reached transport')
    for field, value in [('openai_api_key', None), ('embedding_model', 'different'), ('embedding_dimensions', 1024), ('embedding_dimensions', 1536.)]:
        conf = settings(); setattr(conf, field, value)
        with pytest.raises(p().RetrievalError): p().OpenAIEmbeddings(conf, client(forbidden)).embed(['alpha'])


def test_declared_and_streamed_response_bounds():
    class OversizedStream(httpx.SyncByteStream):
        def __iter__(self):
            for _ in range(33): yield b'x' * 65536
    for reply in [httpx.Response(200, headers={'Content-Length': '2000001'}, content=b'{}'), httpx.Response(200, stream=OversizedStream())]:
        with pytest.raises(p().RetrievalError, match='provider_response_too_large'):
            p().PineconeIndex(settings(), client(lambda req: reply)).validate_index()


def test_setup_default_read_only_and_explicit_create(capsys, monkeypatch):
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[3] / 'scripts' / 'm05_index.py'
    spec = importlib.util.spec_from_file_location('m05_setup', path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    calls = []
    class Index:
        def __init__(self, conf): pass
        def validate_index(self): calls.append('validate'); return description()
        def create_index(self): calls.append('create'); return description()
    monkeypatch.setattr(module, 'Settings', settings)
    monkeypatch.setattr(module, 'PineconeIndex', Index)
    assert module.main([]) == 0 and calls == ['validate']
    assert module.main(['--create']) == 0 and calls == ['validate', 'create']
    assert 'fixture' not in capsys.readouterr().out


def test_fixed_local_error_codes_preserved_and_unknown_text_replaced():
    assert p().RetrievalError('SNAPSHOT_REVOKED').code == 'SNAPSHOT_REVOKED'
    error = p().RetrievalError('sensitive arbitrary provider body')
    assert error.code == 'index_response_invalid' and str(error) == 'index_response_invalid'


def test_transport_timeouts_are_explicit_and_finite():
    def handler(req):
        assert all(0 < duration <= 20 for duration in req.extensions['timeout'].values())
        return httpx.Response(200, json=description())
    p().PineconeIndex(settings(), client(handler)).validate_index()


def test_setup_error_is_safe_and_nonzero(capsys, monkeypatch):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location('m05_setup_errors', Path(__file__).resolve().parents[3] / 'scripts' / 'm05_index.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    class Index:
        def __init__(self, conf): pass
        def validate_index(self): raise p().RetrievalError('sensitive provider body')
    monkeypatch.setattr(module, 'Settings', settings); monkeypatch.setattr(module, 'PineconeIndex', Index)
    assert module.main([]) == 1
    output = capsys.readouterr()
    assert output.out == '' and output.err == 'Index setup failed: index_response_invalid\n'


@pytest.mark.parametrize('change', ['text_schema', 'serverless', 'wrong_cloud', 'wrong_region', 'missing_deployment'])
def test_index_requires_classic_schema_and_managed_aws_region(change):
    body = description()
    if change == 'text_schema': body['schema']['fields']['passage'] = {'type': 'string'}
    if change == 'serverless': body['deployment']['deployment_type'] = 'serverless'
    if change == 'wrong_cloud': body['deployment']['cloud'] = 'gcp'
    if change == 'wrong_region': body['deployment']['region'] = 'eu-west-1'
    if change == 'missing_deployment': body.pop('deployment')
    with pytest.raises(p().RetrievalError):
        p().PineconeIndex(settings(), client(lambda req: httpx.Response(200, json=body))).validate_index()


@pytest.mark.parametrize('metadata', [{'a': None}, {'a': {'nested': 'value'}}, {'a': float('nan')}, {'a': [1]}, {'a': [['x']]}])
def test_invalid_upsert_metadata_rejected_before_data_egress(metadata):
    def handler(req):
        assert req.url.host == 'api.pinecone.io'
        return httpx.Response(200, json=description())
    index = p().PineconeIndex(settings(), client(handler)); index.validate_index()
    with pytest.raises(p().RetrievalError): index.upsert('scope', [{'id': 'a', 'values': vec(), 'metadata': metadata}])


def test_large_bounded_fetch_response_is_accepted():
    records = {str(i): {'id': str(i), 'values': [0.12345678901234567] * 1536, 'metadata': {}} for i in range(100)}
    response_bytes = json.dumps({'vectors': records}).encode()
    assert 2_000_000 < len(response_bytes) < 4_000_000
    index = p().PineconeIndex(settings(), client(lambda req: httpx.Response(200, json=description()) if req.url.host == 'api.pinecone.io' else httpx.Response(200, content=response_bytes)))
    index.validate_index()
    assert len(index.fetch('scope', [str(i) for i in range(100)])) == 100


def test_transient_read_retries_have_bounded_backoff(monkeypatch):
    delays = []
    monkeypatch.setattr(p().time, 'sleep', delays.append)
    index = p().PineconeIndex(settings(), client(lambda req: httpx.Response(503)))
    with pytest.raises(p().RetrievalError): index.validate_index()
    assert len(delays) == 2 and .05 <= delays[0] <= .075 and .1 <= delays[1] <= .125


def test_slow_tiny_transport_chunks_stop_at_overall_deadline(monkeypatch):
    elapsed = [0.]
    consumed = []
    monkeypatch.setattr(p().time, 'monotonic', lambda: elapsed[0])
    class SlowStream(httpx.SyncByteStream):
        def __iter__(self):
            for i in range(10):
                elapsed[0] += 10
                consumed.append(i)
                yield b' '
    index = p().PineconeIndex(settings(), client(lambda req: httpx.Response(200, stream=SlowStream())))
    with pytest.raises(p().RetrievalError, match='index_unavailable'): index.validate_index()
    assert elapsed[0] <= 40 and len(consumed) <= 4


def test_compressed_response_is_rejected_before_any_decompression(monkeypatch):
    import gzip
    import httpx._decoders
    wire = gzip.compress(b'x' * 8_000_000)
    def forbidden(*args): pytest.fail('compressed body was decoded before rejection')
    monkeypatch.setattr(httpx._decoders.GZipDecoder, 'decode', forbidden)
    def handler(req):
        assert req.headers['Accept-Encoding'] == 'identity'
        return httpx.Response(200, headers={'Content-Encoding': 'gzip', 'Content-Length': str(len(wire))}, stream=httpx.ByteStream(wire))
    with pytest.raises(p().RetrievalError, match='index_response_invalid'):
        p().PineconeIndex(settings(), client(handler)).validate_index()


@pytest.mark.parametrize('key', ['fixture\u2019', 'fixture\x00', 'fixture\x7f', 'fixture key'])
@pytest.mark.parametrize('kind', ['pinecone', 'openai'])
def test_invalid_header_credentials_become_fixed_errors_before_transport(key, kind):
    conf = settings(); setattr(conf, f'{kind}_api_key', key)
    def forbidden(req): pytest.fail('invalid key reached transport')
    with pytest.raises(p().RetrievalError, match='^provider_not_configured$'):
        if kind == 'pinecone': p().PineconeIndex(conf, client(forbidden)).validate_index()
        else: p().OpenAIEmbeddings(conf, client(forbidden)).embed(['alpha'])


def test_giant_content_length_becomes_fixed_error_before_body_read():
    class ForbiddenStream(httpx.SyncByteStream):
        def __iter__(self): pytest.fail('oversized declared body read'); yield b''
    with pytest.raises(p().RetrievalError):
        p().PineconeIndex(settings(), client(lambda req: httpx.Response(200, headers={'Content-Length': '9' * 5000}, stream=ForbiddenStream()))).validate_index()


def test_outer_deadline_bounds_retry_attempts_and_timeouts(monkeypatch):
    elapsed = [0.]
    attempts = []
    monkeypatch.setattr(p().time, 'monotonic', lambda: elapsed[0])
    monkeypatch.setattr(p().time, 'sleep', lambda delay: elapsed.__setitem__(0, elapsed[0] + delay))
    def handler(req):
        attempts.append(req)
        assert all(value <= 2 for value in req.extensions['timeout'].values())
        elapsed[0] += 2
        return httpx.Response(503)
    index = p().PineconeIndex(settings(), client(handler)); index.deadline = 2.
    with pytest.raises(p().RetrievalError, match='index_unavailable'): index.validate_index()
    assert len(attempts) == 1 and elapsed[0] == 2.


def test_retry_sequence_shares_one_default_elapsed_budget(monkeypatch):
    elapsed = [0.]
    attempts = []
    monkeypatch.setattr(p().time, 'monotonic', lambda: elapsed[0])
    monkeypatch.setattr(p().time, 'sleep', lambda delay: elapsed.__setitem__(0, elapsed[0] + delay))
    def handler(req):
        attempts.append(req)
        elapsed[0] += 15
        return httpx.Response(503)
    index = p().PineconeIndex(settings(), client(handler))
    with pytest.raises(p().RetrievalError): index.validate_index()
    assert len(attempts) == 2 and elapsed[0] < 31


def test_setup_invalid_credential_returns_fixed_error_without_traceback(capsys, monkeypatch):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location('m05_setup_header_error', Path(__file__).resolve().parents[3] / 'scripts' / 'm05_index.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    conf = settings(); conf.pinecone_api_key = 'fixture\u2019'
    monkeypatch.setattr(module, 'Settings', lambda: conf)
    assert module.main([]) == 1
    output = capsys.readouterr()
    assert output.out == '' and output.err == 'Index setup failed: provider_not_configured\n'


def test_compressed_response_rejected_without_reading_wire_body():
    class ForbiddenCompressedStream(httpx.SyncByteStream):
        def __iter__(self): pytest.fail('compressed wire body read'); yield b''
    with pytest.raises(p().RetrievalError, match='index_response_invalid'):
        p().PineconeIndex(settings(), client(lambda req: httpx.Response(200,
            headers={'Content-Encoding': 'gzip'}, stream=ForbiddenCompressedStream()))).validate_index()


def test_live_shape_reserved_sparse_field_allows_only_dense_requests():
    # Exact observed 2026-07 describe schema; Pinecone adds this reserved field.
    body = description()
    body['schema']['fields'] = {
        '_sparse_values': {'type': 'sparse_vector', 'description': None},
        '_values': {'type': 'dense_vector', 'description': None, 'dimension': 1536, 'metric': 'cosine'},
    }
    def handler(req):
        if req.url.host == 'api.pinecone.io': return httpx.Response(200, json=body)
        payload = json.loads(req.content)
        assert set(payload) == {'namespace', 'vectors'}
        assert set(payload['vectors'][0]) == {'id', 'values', 'metadata'}
        return httpx.Response(200, json={'upsertedCount': 1})
    index = p().PineconeIndex(settings(), client(handler))
    assert index.validate_index()['status']['ready'] is True
    assert index.upsert('scope', [{'id': 'chunk', 'values': vec(), 'metadata': {}}])['upsertedCount'] == 1


@pytest.mark.parametrize('sparse', [None, {}, {'type': 'dense_vector'}, {'type': 'string'}, 'sparse_vector'])
def test_invalid_reserved_sparse_field_is_rejected(sparse):
    body = description(); body['schema']['fields']['_sparse_values'] = sparse
    with pytest.raises(p().RetrievalError, match='index_configuration_invalid'):
        p().PineconeIndex(settings(), client(lambda req: httpx.Response(200, json=body))).validate_index()


@pytest.mark.parametrize('change', ['ordinary_field', 'integrated_embedding'])
def test_reserved_sparse_does_not_allow_document_indexes_or_integrated_embeddings(change):
    body = description(); body['schema']['fields']['_sparse_values'] = {'type': 'sparse_vector', 'description': None}
    if change == 'ordinary_field': body['schema']['fields']['passage'] = {'type': 'string'}
    if change == 'integrated_embedding': body['embed'] = {'model': 'illustrative-integrated-model'}
    with pytest.raises(p().RetrievalError, match='index_configuration_invalid'):
        p().PineconeIndex(settings(), client(lambda req: httpx.Response(200, json=body))).validate_index()


def test_embedding_raw_envelope_can_be_saved_then_parsed_without_reissue():
    body = {'model':'text-embedding-3-small','data':[{'index':0,'embedding':vec()}], 'usage':{'prompt_tokens':1}}
    calls = []
    def handler(req):
        calls.append(req)
        return httpx.Response(200,json=body)
    adapter = p().OpenAIEmbeddings(settings(),client(handler))
    raw = adapter.embed_raw(['alpha'])
    assert isinstance(raw,bytes)
    assert adapter.parse_embedding_response(raw,1) == {'vectors':[vec()],'input_tokens':1}
    assert len(calls) == 1


def test_workflow_query_raw_does_not_retry_chargeable_read():
    calls = []
    def handler(req):
        calls.append(req)
        return httpx.Response(503)
    index = p().PineconeIndex(settings(),client(handler))
    index._host = 'fixture-index.svc.us-east-1.pinecone.io'
    with pytest.raises(p().RetrievalError):
        index.query_raw('scope',vec(),{'chunk_id':{'$in':['example']}},40)
    assert len(calls) == 1


def test_legacy_query_preserves_existing_read_retry_behavior(monkeypatch):
    monkeypatch.setattr(p().time,'sleep',lambda _:None)
    calls=[]
    def handler(req):
        calls.append(req)
        return httpx.Response(503) if len(calls)==1 else httpx.Response(200,json={'matches':[],'usage':{'readUnits':0}})
    index=p().PineconeIndex(settings(),client(handler))
    index._host='fixture-index.svc.us-east-1.pinecone.io'
    assert index.query('scope',vec(),{'chunk_id':{'$in':['example']}},40)['matches']==[]
    assert len(calls)==2


def test_workflow_dense_raw_accepts_bounded_deadline_without_mutating_adapter():
    adapter=p().OpenAIEmbeddings(settings(),client(lambda req:httpx.Response(200,json={'model':'text-embedding-3-small','data':[{'index':0,'embedding':vec()}],'usage':{'prompt_tokens':1}})))
    raw=adapter.embed_raw(['alpha'],timeout_s=2)
    assert adapter.parse_embedding_response(raw,1)['input_tokens']==1
    assert adapter.deadline is None
    for invalid in (0,-1,float('nan'),True,21):
        with pytest.raises(p().RetrievalError): adapter.embed_raw(['alpha'],timeout_s=invalid)


def test_index_validation_accepts_explicit_remaining_timeout():
    adapter=p().PineconeIndex(settings(),client(lambda req:httpx.Response(200,json=description())))
    assert adapter.validate_index(timeout_s=3)['status']['ready'] is True
    assert adapter.deadline is None
