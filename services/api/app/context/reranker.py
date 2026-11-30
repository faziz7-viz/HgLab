import json
import math
import time
import httpx

MODEL = 'bge-reranker-v2-m3'
API_VERSION = '2026-07'

class Reranker:
    def __init__(self, settings, client=None):
        self.key = settings.pinecone_api_key
        self.client = client
    @property
    def configured(self):
        return bool(self.key and self.key.get_secret_value().strip())
    def rerank(self, question, candidates):
        return self.parse_response(self.rerank_raw(question, candidates))

    def rerank_raw(self, question, candidates, *, timeout_s=15):
        if type(timeout_s) not in (int,float) or not math.isfinite(timeout_s) or not 0 < timeout_s <= 15:
            raise ValueError('reranker unavailable')
        if not self.configured: raise ValueError('unconfigured')
        payload = {'model': MODEL, 'query': question, 'documents': [{'text': c['text']} for c in candidates],
                   'top_n': min(10, len(candidates)), 'return_documents': False, 'parameters': {'truncate': 'NONE'}}
        raw = json.dumps(payload).encode()
        if len(raw) > 1_000_000: raise ValueError('request too large')
        deadline = time.monotonic() + timeout_s
        def remaining():
            left = deadline - time.monotonic()
            if left <= 0: raise ValueError('deadline exceeded')
            return left
        owned = self.client is None
        client = self.client or httpx.Client(follow_redirects=False, trust_env=False)
        try:
            timeout = httpx.Timeout(min(timeout_s,remaining()), connect=min(3,timeout_s), pool=min(3,timeout_s))
            with client.stream('POST', 'https://api.pinecone.io/rerank', content=raw, timeout=timeout, follow_redirects=False,
                               headers={'Api-Key': self.key.get_secret_value(), 'X-Pinecone-API-Version': API_VERSION,
                                        'Content-Type': 'application/json', 'Accept-Encoding':'identity'}) as response:
                remaining()
                if not 200 <= response.status_code < 300: raise ValueError('provider unavailable')
                if response.headers.get('content-encoding', 'identity').strip().lower() != 'identity': raise ValueError('invalid encoding')
                declared = response.headers.get('content-length')
                if declared is not None and (not declared.isascii() or not declared.isdecimal() or len(declared)>10 or int(declared)>100_000): raise ValueError('invalid length')
                body = bytearray()
                for part in response.iter_raw():
                    remaining()
                    body.extend(part)
                    if len(body) > 100_000: raise ValueError('response too large')
                remaining()
            return bytes(body)
        except (httpx.HTTPError, ValueError, UnicodeError, RecursionError):
            raise ValueError('reranker unavailable') from None
        finally:
            if owned: client.close()

    @staticmethod
    def parse_response(raw):
        try:
            if type(raw) is not bytes or len(raw) > 100_000:
                raise ValueError()
            response = json.loads(raw)
            if not isinstance(response,dict):
                raise ValueError()
            return response
        except (ValueError, UnicodeError, RecursionError):
            raise ValueError('reranker unavailable') from None
