"""Public-link recognition and evidence use only fixed, bounded provider records."""
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from app.ingestion.contracts import IngestionError

RECORD = '''<result><id>12345678</id><source>MED</source><pmid>12345678</pmid><pmcid>PMC1234567</pmcid><doi>10.1234/example</doi><title>Illustrative paper.</title><authorList><author><firstName>Ada</firstName><lastName>Example</lastName></author></authorList><pubYear>2021</pubYear><isOpenAccess>Y</isOpenAccess><pubTypeList><pubType>research-article</pubType></pubTypeList></result>'''
ARTICLE = b'''<article article-type="research-article" xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta><article-id pub-id-type="doi">10.1234/example</article-id><article-id pub-id-type="pmid">12345678</article-id><article-id pub-id-type="pmc">PMC1234567</article-id><title-group><article-title>Illustrative paper</article-title></title-group><permissions><license xlink:href="https://creativecommons.org/licenses/by/4.0/"><license-p>Reuse under Creative Commons Attribution 4.0.</license-p></license></permissions></article-meta></front><body><sec><p>Original synthetic teaching text, not research evidence.</p></sec></body></article>'''


def provider(record=RECORD, article=ARTICLE, hit_count=1):
    def fetch(url, hosts, **limits):
        assert hosts == ('www.ebi.ac.uk',)
        assert urlsplit(url).hostname == 'www.ebi.ac.uk'
        if '/search?' in url:
            return f'<responseWrapper><hitCount>{hit_count}</hitCount><resultList>{record}</resultList></responseWrapper>'.encode(), 'application/xml', url
        if isinstance(article, Exception):
            raise article
        return article, 'application/xml', url
    return fetch


@pytest.mark.parametrize(('url','kind','identifier'), [
    ('https://doi.org/10.1234/EXAMPLE','doi','10.1234/example'),
    ('https://dx.doi.org/10.1234/example','doi','10.1234/example'),
    ('https://pubmed.ncbi.nlm.nih.gov/12345678/?from=search','pmid','12345678'),
    ('https://pmc.ncbi.nlm.nih.gov/articles/PMC1234567/','pmcid','PMC1234567'),
    ('https://www.ncbi.nlm.nih.gov/pmc/articles/PMC1234567/','pmcid','PMC1234567'),
    ('https://europepmc.org/article/MED/12345678','pmid','12345678'),
    ('https://europepmc.org/articles/PMC1234567','pmcid','PMC1234567'),
    ('https://europepmc.org/article/PMC/PMC1234567','pmcid','PMC1234567'),
    ('https://link.springer.com/article/10.1234/example','doi','10.1234/example'),
    ('https://www.ebi.ac.uk/europepmc/webservices/rest/PMC1234567/fullTextXML','pmcid','PMC1234567'),
])
def test_recognized_links_resolve_identifiers_without_following_input(url,kind,identifier):
    from app.ingestion.lookup import recognize_link
    assert recognize_link(url) == (kind,identifier)


@pytest.mark.parametrize('url', ['http://doi.org/10.1234/example','https://user:secret@doi.org/10.1234/example','https://doi.org.evil/10.1234/example','https://127.0.0.1/10.1234/example','https://doi.org:444/10.1234/example','https://example.org/paper','https://pubmed.ncbi.nlm.nih.gov/123/not-paper','https://doi.org/10.1234/%22%20OR%20*','https://doi.org/10.1234/a%0ab'])
def test_unsupported_or_injected_link_is_rejected_before_network(url):
    from app.ingestion.lookup import lookup_paper
    def forbidden(*args,**kwargs):
        pytest.fail('Submitted link must never be fetched')
    with pytest.raises(IngestionError,match='LOOKUP_UNSUPPORTED'):
        lookup_paper(url,fetcher=forbidden)


def test_actual_article_license_fills_review_without_confirming_permission():
    from app.ingestion.lookup import lookup_paper
    result=lookup_paper('https://doi.org/10.1234/example',fetcher=provider())
    assert result.metadata.doi=='10.1234/example'
    assert result.metadata.authors==['Ada Example'] and result.metadata.publication_year==2021
    assert result.metadata.title=='Illustrative paper.'
    assert result.metadata.publication_status=='not_checked'
    assert result.rights.license_label=='CC BY 4.0'
    assert result.rights.statement=='Reuse under Creative Commons Attribution 4.0.'
    assert result.rights.evidence_url==result.source_url
    assert result.rights.reuse_permitted is False
    assert result.availability=='full_text_candidate'
    assert result.expires_at>result.checked_at


@pytest.mark.parametrize(('record','count','code'),[(RECORD.replace('10.1234/example','10.1234/other'),1,'LOOKUP_NOT_FOUND'),('',0,'LOOKUP_NOT_FOUND'),(RECORD+RECORD,2,'LOOKUP_AMBIGUOUS')])
def test_exact_identifier_and_unique_record_required(record,count,code):
    from app.ingestion.lookup import lookup_paper
    with pytest.raises(IngestionError,match=code):
        lookup_paper('https://doi.org/10.1234/example',fetcher=provider(record=record,hit_count=count))


def test_open_access_flag_alone_does_not_create_rights_evidence():
    from app.ingestion.lookup import lookup_paper
    article=ARTICLE.replace(b'<permissions>',b'<other>').replace(b'</permissions>',b'</other>')
    result=lookup_paper('https://doi.org/10.1234/example',fetcher=provider(article=article))
    assert result.availability=='rights_review'
    assert result.rights.license_label=='Unknown' and not result.rights.reuse_permitted
    assert result.warnings


def test_record_without_pmc_is_citation_only():
    from app.ingestion.lookup import lookup_paper
    result=lookup_paper('https://doi.org/10.1234/example',fetcher=provider(record=RECORD.replace('<pmcid>PMC1234567</pmcid>','')))
    assert result.source_url is None and result.availability=='citation_only'


@pytest.mark.parametrize('article', [IngestionError('FETCH_FAILED',True), ARTICLE.replace(b'<body>',b'<back>').replace(b'</body>',b'</back>'), ARTICLE.replace(b'10.1234/example',b'10.1234/wrong')])
def test_unavailable_or_nonmatching_text_never_becomes_full_text_candidate(article):
    from app.ingestion.lookup import lookup_paper
    result=lookup_paper('https://doi.org/10.1234/example',fetcher=provider(article=article))
    assert result.source_url is None and result.availability=='citation_only'
    assert result.warnings


def test_provider_failure_and_unsafe_xml_have_safe_bounded_error():
    from app.ingestion.lookup import lookup_paper
    def unavailable(*args,**kwargs):
        raise IngestionError('FETCH_FAILED',True)
    with pytest.raises(IngestionError,match='LOOKUP_UNAVAILABLE') as error:
        lookup_paper('https://doi.org/10.1234/example',fetcher=unavailable)
    assert error.value.retryable
    with pytest.raises(IngestionError,match='LOOKUP_UNAVAILABLE'):
        lookup_paper('https://doi.org/10.1234/example',fetcher=lambda *a,**k:(b'<!DOCTYPE r [<!ENTITY x "bad">]><r>&x;</r>','application/xml',a[0]))


def test_lookup_transport_is_bounded_and_refuses_redirects(monkeypatch):
    from app.ingestion import lookup
    seen=[]
    def transport(url,hosts,**kwargs):
        seen.append(kwargs)
        return provider()(url,hosts,**kwargs)
    monkeypatch.setattr(lookup,'acquire_url',transport)
    lookup.lookup_paper('https://doi.org/10.1234/example')
    assert len(seen)==2
    assert all(x['fetch_seconds']<=12 and x['max_redirects']==0 for x in seen)
    assert seen[0]['max_bytes']<=2*1024*1024 and seen[1]['max_bytes']<=8*1024*1024


def test_available_license_statement_survives_an_unsupported_license_link():
    from app.ingestion.lookup import lookup_paper
    article=ARTICLE.replace(b'https://creativecommons.org/licenses/by/4.0/',b'http://publisher.example/license')
    result=lookup_paper('https://doi.org/10.1234/example',fetcher=provider(article=article))
    assert result.availability=='rights_review'
    assert result.rights.statement=='Reuse under Creative Commons Attribution 4.0.'
    assert result.rights.license_url is None
    assert result.rights.evidence_url==result.source_url


def test_matching_xml_without_body_preserves_available_license_evidence():
    from app.ingestion.lookup import lookup_paper
    article=ARTICLE.replace(b'<body>',b'<back>').replace(b'</body>',b'</back>')
    result=lookup_paper('https://doi.org/10.1234/example',fetcher=provider(article=article))
    assert result.availability=='citation_only' and result.source_url is None
    assert result.rights.license_label=='CC BY 4.0'
    assert result.rights.license_url=='https://creativecommons.org/licenses/by/4.0/'
    assert result.rights.statement=='Reuse under Creative Commons Attribution 4.0.'
    assert result.rights.evidence_url=='https://www.ebi.ac.uk/europepmc/webservices/rest/PMC1234567/fullTextXML'
    assert result.rights.reuse_permitted is False
    assert any('no full-text body' in warning.lower() for warning in result.warnings)
