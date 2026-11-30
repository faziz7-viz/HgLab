"""Small bounded REST adapters for externally supplied dense vectors.

No provider response bodies or transport exceptions leave this module. Inject an
httpx.Client for offline transport tests; injected clients remain caller-owned.
"""
from hashlib import sha256
import json
import math
import random
import re
import time

import httpx
import tiktoken

MODEL = 'text-embedding-3-small'
DIMENSIONS = 1536
METRIC = 'cosine'
_BASE_CONFIG = {'model': MODEL, 'dimensions': DIMENSIONS, 'metric': METRIC, 'normalization_version': 'm05-input-v1'}
CONFIG_HASH = sha256(json.dumps(_BASE_CONFIG, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
CONFIG = {**_BASE_CONFIG, 'config_hash': CONFIG_HASH}
_SAFE_CODES = frozenset({'provider_not_configured', 'embedding_configuration_invalid', 'embedding_input_invalid',
    'embedding_response_invalid', 'embedding_unavailable', 'vector_invalid', 'index_configuration_invalid',
    'index_not_ready', 'index_unavailable', 'index_response_invalid', 'index_request_invalid', 'provider_response_too_large',
    'INVALID_REQUEST', 'INVALID_ORIGIN', 'NOT_FOUND', 'IDEMPOTENCY_CONFLICT', 'SNAPSHOT_NOT_READY', 'SNAPSHOT_REVOKED',
    'RETRY_NOT_ALLOWED', 'DENSE_LIMIT_EXCEEDED', 'DENSE_BUDGET_EXCEEDED', 'DENSE_STAGE_INCOMPLETE', 'EMBEDDING_UNCERTAIN',
    'RECONCILIATION_INCOMPLETE', 'SEARCH_INCOMPLETE', 'DENSE_UNAVAILABLE',
    'HYBRID_STAGE_INCOMPLETE', 'HYBRID_UNAVAILABLE', 'FILTER_SCOPE_MISMATCH',
    'CONTEXT_UNAVAILABLE', 'CONTEXT_BUDGET_EXCEEDED', 'CONTEXT_INCOMPLETE',
    'DRAFT_UNAVAILABLE', 'DRAFT_BUDGET_EXCEEDED', 'DRAFT_INCOMPLETE', 'DRAFT_LIMIT_REACHED',
    'REGISTRY_CONFLICT', 'REGISTRY_SOURCE_UNAVAILABLE', 'REGISTRY_LIMIT_REACHED', 'REGISTRY_UNAVAILABLE',
    'GRAPH_CONFLICT', 'GRAPH_SOURCE_UNAVAILABLE', 'GRAPH_LIMIT_REACHED', 'GRAPH_UNAVAILABLE'})
_TIMEOUT = httpx.Timeout(20., connect=5., pool=5.)
_LIMIT = 2_000_000


class RetrievalError(Exception):
    def __init__(self, code, retryable=False):
        self.code = code if code in _SAFE_CODES else 'index_response_invalid'
        self.retryable = bool(retryable)
        super().__init__(self.code)


def normalize_input(text):
    if not isinstance(text, str):
        raise RetrievalError('embedding_input_invalid')
    return text.replace('\r\n', '\n').replace('\r', '\n').strip()


def input_hash(text):
    return sha256(normalize_input(text).encode('utf-8')).hexdigest()


def validate_vector(value):
    if not isinstance(value, list) or len(value) != DIMENSIONS:
        raise RetrievalError('vector_invalid')
    result = []
    for item in value:
        if type(item) not in (int, float):
            raise RetrievalError('vector_invalid')
        try:
            number = float(item)
        except (ValueError, OverflowError):
            raise RetrievalError('vector_invalid') from None
        if not math.isfinite(number):
            raise RetrievalError('vector_invalid')
        result.append(number)
    if not any(result):
        raise RetrievalError('vector_invalid')
    return result


def _secret(settings, name):
    value = getattr(settings, name, None)
    if hasattr(value, 'get_secret_value'):
        value = value.get_secret_value()
    if not isinstance(value, str) or not value or any(not 33 <= ord(char) <= 126 for char in value):
        raise RetrievalError('provider_not_configured')
    return value


def _integer(value):
    return type(value) is int and value >= 0


def _safe_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[A-Za-z0-9_:-]{1,128}', value))


def _metadata(value):
    if not isinstance(value, dict):
        return False
    for key, item in value.items():
        if not isinstance(key, str) or not key:
            return False
        if isinstance(item, (str, bool)):
            continue
        if type(item) in (int, float):
            try:
                if math.isfinite(item):
                    continue
            except OverflowError:
                pass
        if isinstance(item, list) and all(isinstance(part, str) for part in item):
            continue
        return False
    return True


def _json_bytes(body):
    try:
        raw = json.dumps(body, allow_nan=False, separators=(',', ':')).encode('utf-8')
    except (TypeError, ValueError, OverflowError, UnicodeError, RecursionError):
        raise RetrievalError('index_request_invalid') from None
    if len(raw) > _LIMIT:
        raise RetrievalError('index_request_invalid')
    return raw


class _REST:
    def __init__(self, client):
        self.client = client
        # Absolute monotonic deadline optionally set by the operation owner.
        self.deadline = None

    def _request(self, method, url, *, headers, body=None, params=None, read=False, embedding=False, response_limit=_LIMIT, raw_response=False, timeout_s=None):
        failure = 'embedding_unavailable' if embedding else 'index_unavailable'
        invalid = 'embedding_response_invalid' if embedding else 'index_response_invalid'
        deadline = time.monotonic() + 30.
        if timeout_s is not None:
            if type(timeout_s) not in (int,float) or not math.isfinite(timeout_s) or not 0 < timeout_s <= 20:
                raise RetrievalError('embedding_input_invalid' if embedding else 'index_request_invalid')
            deadline = min(deadline,time.monotonic()+timeout_s)
        if self.deadline is not None:
            deadline = min(deadline, self.deadline)

        def remaining():
            seconds = deadline - time.monotonic()
            if seconds <= 0:
                raise RetrievalError(failure, retryable=True)
            return seconds

        def backoff(attempt):
            seconds = remaining()
            delay = .05 * 2 ** attempt + random.uniform(0, .025)
            if delay >= seconds:
                raise RetrievalError(failure, retryable=True)
            time.sleep(delay)

        raw = _json_bytes(body) if body is not None else None
        for attempt in range(3 if read and not embedding else 1):
            seconds = remaining()
            owned = self.client is None
            client = self.client or httpx.Client(timeout=_TIMEOUT, follow_redirects=False, trust_env=False)
            timeout = httpx.Timeout(min(20., seconds), connect=min(5., seconds), pool=min(5., seconds))
            try:
                with client.stream(method, url, headers={**headers, 'Content-Type': 'application/json', 'Accept-Encoding': 'identity'},
                    content=raw, params=params, timeout=timeout, follow_redirects=False) as response:
                    remaining()
                    if response.status_code in (408, 429) or response.status_code >= 500:
                        if read and attempt < 2:
                            backoff(attempt)
                            continue
                        raise RetrievalError(failure, retryable=True)
                    if response.status_code < 200 or response.status_code >= 300:
                        raise RetrievalError(failure)
                    if response.headers.get('content-encoding', 'identity').strip().lower() != 'identity':
                        raise RetrievalError(invalid)
                    declared = response.headers.get('content-length')
                    if declared is not None:
                        if not declared or not declared.isascii() or not declared.isdecimal():
                            raise RetrievalError(invalid)
                        if len(declared) > 10 or int(declared) > response_limit:
                            raise RetrievalError('provider_response_too_large')
                    chunks, length = [], 0
                    # No decoder or fixed-size coalescing may run ahead of guards.
                    # Synchronous transport can overrun by one bounded blocking I/O.
                    for chunk in response.iter_raw():
                        remaining()
                        length += len(chunk)
                        if length > response_limit:
                            raise RetrievalError('provider_response_too_large')
                        chunks.append(chunk)
                    remaining()
                    if raw_response:
                        return b''.join(chunks)
                    try:
                        result = json.loads(b''.join(chunks))
                    except (ValueError, UnicodeError, RecursionError):
                        raise RetrievalError(invalid) from None
                    if not isinstance(result, dict):
                        raise RetrievalError(invalid)
                    remaining()
                    return result
            except httpx.HTTPError:
                if read and attempt < 2:
                    backoff(attempt)
                    continue
                raise RetrievalError(failure, retryable=True) from None
            finally:
                if owned:
                    client.close()


class OpenAIEmbeddings(_REST):
    def __init__(self, settings, client=None):
        super().__init__(client)
        self.settings = settings

    def embed_raw(self, texts, *, timeout_s=None):
        dimensions = getattr(self.settings, 'embedding_dimensions', DIMENSIONS)
        if getattr(self.settings, 'embedding_model', MODEL) != MODEL or type(dimensions) is not int or dimensions != DIMENSIONS:
            raise RetrievalError('embedding_configuration_invalid')
        key = _secret(self.settings, 'openai_api_key')
        if not isinstance(texts, list) or not 1 <= len(texts) <= 32:
            raise RetrievalError('embedding_input_invalid')
        inputs = [normalize_input(text) for text in texts]
        encoding = tiktoken.get_encoding('cl100k_base')
        counts = [len(encoding.encode_ordinary(text)) for text in inputs]
        if any(not text for text in inputs) or any(n > 8191 for n in counts) or sum(counts) > 32768:
            raise RetrievalError('embedding_input_invalid')
        return self._request('POST', 'https://api.openai.com/v1/embeddings',
            headers={'Authorization': f'Bearer {key}'}, embedding=True, raw_response=True, timeout_s=timeout_s,
            body={'model': MODEL, 'dimensions': DIMENSIONS, 'encoding_format': 'float', 'input': inputs})

    def embed(self, texts):
        return self.parse_embedding_response(self.embed_raw(texts), len(texts))

    @staticmethod
    def parse_embedding_response(raw, input_count):
        try:
            if type(raw) is not bytes or len(raw) > _LIMIT or type(input_count) is not int or not 1 <= input_count <= 32:
                raise ValueError
            body = json.loads(raw)
            data = body['data']
            if body['model'] != MODEL or not isinstance(data, list) or len(data) != input_count:
                raise ValueError
            result = [None] * input_count
            for item in data:
                index = item['index']
                if type(index) is not int or not 0 <= index < input_count or result[index] is not None:
                    raise ValueError
                result[index] = validate_vector(item['embedding'])
            tokens = body['usage']['prompt_tokens']
            if not _integer(tokens) or tokens > 32768:
                raise ValueError
            return {'vectors': result, 'input_tokens': tokens}
        except (KeyError, TypeError, ValueError, RetrievalError, UnicodeError, RecursionError):
            raise RetrievalError('embedding_response_invalid') from None


class PineconeIndex(_REST):
    def __init__(self, settings, client=None):
        super().__init__(client)
        self.settings = settings
        self._host = None

    def _name(self):
        value = getattr(self.settings, 'pinecone_index_name', None)
        if not isinstance(value, str) or not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,43}[a-z0-9])?', value):
            raise RetrievalError('provider_not_configured' if not value else 'index_configuration_invalid')
        return value

    def _headers(self):
        return {'Api-Key': _secret(self.settings, 'pinecone_api_key'), 'X-Pinecone-API-Version': '2026-07'}

    def validate_index(self, *, timeout_s=None):
        # Clear any previously trusted endpoint before every describe attempt.
        self._host = None
        name = self._name()
        body = self._request('GET', f'https://api.pinecone.io/indexes/{name}', headers=self._headers(), read=True, timeout_s=timeout_s)
        try:
            fields = body['schema']['fields']
            values = fields['_values']
            if set(fields) - {'_values', '_sparse_values'}:
                raise ValueError
            # Pinecone may add its reserved sparse slot to classic indexes.
            # This adapter continues to submit and query dense vectors only.
            if '_sparse_values' in fields:
                sparse = fields['_sparse_values']
                if not isinstance(sparse, dict) or sparse.get('type') != 'sparse_vector':
                    raise ValueError
            deployment = body['deployment']
            if deployment['deployment_type'] != 'managed' or deployment['cloud'] != 'aws' or deployment['region'] != 'us-east-1':
                raise ValueError
            if body['name'] != name or values['type'] != 'dense_vector' or type(values['dimension']) is not int or values['dimension'] != DIMENSIONS or values['metric'] != METRIC or body.get('embed') is not None:
                raise ValueError
            host = body['host']
            if not isinstance(host, str) or len(host) > 253 or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+pinecone\.io', host):
                raise ValueError
            if body['status']['ready'] is not True:
                raise RetrievalError('index_not_ready', retryable=True)
        except (KeyError, TypeError, ValueError):
            raise RetrievalError('index_configuration_invalid') from None
        self._host = host
        return body

    def create_index(self):
        return self._request('POST', 'https://api.pinecone.io/indexes', headers=self._headers(), body={
            'name': self._name(), 'schema': {'fields': {'_values': {'type': 'dense_vector', 'dimension': DIMENSIONS, 'metric': METRIC}}},
            'deployment': {'deployment_type': 'managed', 'cloud': 'aws', 'region': 'us-east-1'},
            'read_capacity': {'mode': 'OnDemand'}, 'deletion_protection': 'enabled'})

    def _data(self, method, path, namespace, *, body=None, params=None, read=False, response_limit=_LIMIT, raw_response=False, timeout_s=None):
        if self._host is None:
            raise RetrievalError('index_configuration_invalid')
        if not _safe_id(namespace):
            raise RetrievalError('index_request_invalid')
        return self._request(method, f'https://{self._host}{path}', headers=self._headers(), body=body, params=params, read=read, response_limit=response_limit, raw_response=raw_response, timeout_s=timeout_s)

    def upsert(self, namespace, records):
        if not isinstance(records, list) or not 1 <= len(records) <= 32:
            raise RetrievalError('index_request_invalid')
        checked, ids = [], set()
        for record in records:
            if not isinstance(record, dict) or not _safe_id(record.get('id')) or record['id'] in ids or not _metadata(record.get('metadata')):
                raise RetrievalError('index_request_invalid')
            ids.add(record['id'])
            checked.append({'id': record['id'], 'values': validate_vector(record.get('values')), 'metadata': record['metadata']})
        body = self._data('POST', '/vectors/upsert', namespace, body={'namespace': namespace, 'vectors': checked})
        if type(body.get('upsertedCount')) is not int or body['upsertedCount'] != len(records):
            raise RetrievalError('index_response_invalid')
        return body

    def delete_ids(self, namespace, ids):
        if not 1 <= len(ids) <= 32 or any(not _safe_id(i) for i in ids) or len(set(ids)) != len(ids):
            raise RetrievalError('INVALID_REQUEST')
        self._data('POST', '/vectors/delete', namespace, body={'namespace': namespace, 'ids': ids})

    def fetch(self, namespace, ids):
        if not isinstance(ids, list) or not 1 <= len(ids) <= 100 or any(not _safe_id(i) for i in ids) or len(set(ids)) != len(ids):
            raise RetrievalError('index_request_invalid')
        body = self._data('GET', '/vectors/fetch', namespace, params=[('namespace', namespace)] + [('ids', i) for i in ids], read=True, response_limit=4_000_000)
        records = body.get('vectors')
        if not isinstance(records, dict) or any(key not in ids for key in records):
            raise RetrievalError('index_response_invalid')
        try:
            for key, record in records.items():
                if record['id'] != key or not _metadata(record.get('metadata')):
                    raise ValueError
                record['values'] = validate_vector(record['values'])
        except (KeyError, TypeError, ValueError, RetrievalError):
            raise RetrievalError('index_response_invalid') from None
        return records

    def count(self, namespace):
        body = self._data('POST', '/describe_index_stats', namespace, body={}, read=True)
        try:
            namespaces = body['namespaces']
            if not isinstance(namespaces, dict): raise ValueError
            count = namespaces.get(namespace, {}).get('vectorCount', 0)
            if not _integer(count): raise ValueError
        except (KeyError, TypeError, ValueError, AttributeError):
            raise RetrievalError('index_response_invalid') from None
        return count

    def _query_raw(self, namespace, vector, filters, top_k, *, read_retry, timeout_s=None):
        if not isinstance(filters, dict) or not filters or type(top_k) is not int or not 1 <= top_k <= 40:
            raise RetrievalError('index_request_invalid')
        return self._data('POST', '/query', namespace, body={'namespace': namespace, 'vector': validate_vector(vector),
            'filter': filters, 'topK': top_k, 'includeMetadata': True, 'includeValues': False}, read=read_retry, raw_response=True, timeout_s=timeout_s)

    def query_raw(self, namespace, vector, filters, top_k=40, *, timeout_s=None):
        # Workflow chargeable reads are journaled and never silently retried.
        return self._query_raw(namespace, vector, filters, top_k, read_retry=False, timeout_s=timeout_s)

    def query(self, namespace, vector, filters, top_k=40):
        return self.parse_query_response(self._query_raw(namespace, vector, filters, top_k, read_retry=True),top_k)

    @staticmethod
    def parse_query_response(raw, top_k):
        try:
            if type(raw) is not bytes or len(raw)>_LIMIT or type(top_k) is not int or not 1<=top_k<=40: raise ValueError
            body = json.loads(raw)
            matches = body['matches']
            if not isinstance(matches, list) or len(matches) > top_k: raise ValueError
            for match in matches:
                score = match['score']
                if not _safe_id(match['id']) or type(score) not in (int, float) or not math.isfinite(score) or not -1.00001 <= score <= 1.00001 or not _metadata(match.get('metadata')):
                    raise ValueError
            units = body.get('usage', {}).get('readUnits', 0)
            if not _integer(units): raise ValueError
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError, UnicodeError, RecursionError):
            raise RetrievalError('index_response_invalid') from None
        return {'matches': matches, 'read_units': units}
