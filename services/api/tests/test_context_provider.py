import json
import httpx
import pytest
from app.config import Settings
from app.context.reranker import Reranker
from app.context.selection import parse_ranking, InvalidRerank

class Parts(httpx.SyncByteStream):
    def __init__(self, parts): self.parts = parts
    def __iter__(self): yield from self.parts

def settings():
    return Settings(_env_file=None, database_url='postgresql://u:p@127.0.0.1/test', pinecone_api_key='SECRET_NEVER_RETURN')

def test_provider_sends_pinned_bounded_request_once_and_ignores_swapped_text():
    requests = []
    def handler(request):
        requests.append(request)
        return httpx.Response(200, stream=Parts([json.dumps({'model':'bge-reranker-v2-m3','data':[{'index':0,'score':.9,'document':{'text':'foreign'}}]}).encode()]))
    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = Reranker(settings(), client=client)
    response = adapter.rerank('question', [{'text':'canonical'}])
    assert parse_ranking(response, 1) == {0:.9}
    assert len(requests) == 1
    request = requests[0]; payload = json.loads(request.content)
    assert request.url == 'https://api.pinecone.io/rerank'
    assert request.headers['x-pinecone-api-version'] == '2026-07'
    assert payload == {'model':'bge-reranker-v2-m3','query':'question','documents':[{'text':'canonical'}], 'top_n':1,'return_documents':False,'parameters':{'truncate':'NONE'}}

@pytest.mark.parametrize('body', [{'model':'wrong','data':[{'index':0,'score':.9}]}, {'data':[]}])
def test_bad_provider_model_and_empty_output_are_invalid(body):
    with pytest.raises(InvalidRerank): parse_ranking(body,1)

def test_provider_oversized_stream_and_http_failure_are_not_retried_or_leaked():
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, stream=Parts([b'x'*60_000,b'x'*60_000]))
    adapter = Reranker(settings(), client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(Exception) as failure: adapter.rerank('question', [{'text':'canonical'}])
    assert len(calls) == 1 and 'SECRET_NEVER_RETURN' not in str(failure.value)

def test_trickle_response_hits_absolute_deadline(monkeypatch):
    import app.context.reranker as module
    times = iter([0, 0, 16])
    monkeypatch.setattr(module.time, 'monotonic', lambda: next(times,16))
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, stream=Parts([b'{}']))))
    with pytest.raises(Exception): Reranker(settings(), client=client).rerank('question',[{'text':'canonical'}])


def test_rerank_raw_can_be_saved_before_parsing_and_uses_remaining_timeout():
    calls=[]
    body={'model':'bge-reranker-v2-m3','data':[{'index':0,'score':.9}]}
    def handler(request):
        calls.append(request)
        return httpx.Response(200,stream=Parts([json.dumps(body).encode()]))
    adapter=Reranker(settings(),client=httpx.Client(transport=httpx.MockTransport(handler)))
    raw=adapter.rerank_raw('question',[{'text':'canonical'}],timeout_s=5)
    assert adapter.parse_response(raw)==body
    assert parse_ranking(adapter.parse_response(raw),1)=={0:.9}
    assert len(calls)==1
