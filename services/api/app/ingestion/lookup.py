"""Resolve recognized paper identifiers using fixed Europe PMC XML endpoints.

Submitted URLs are identifiers only: this module never fetches them. A preview
is evidence for review, not permission confirmation or proof of imported text.
"""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlencode, urlsplit
from uuid import uuid4

from defusedxml import ElementTree
from pydantic import ValidationError

from .acquire import acquire_url
from .contracts import IngestionError, Rights, SECRET, SourceMetadata, public_url
from .parsers import _jats_metadata
from .responses import LookupPreview

BASE = 'https://www.ebi.ac.uk/europepmc/webservices/rest/'
HOSTS = ('www.ebi.ac.uk',)
LOOKUP_TTL = timedelta(minutes=30)


def recognize_link(url):
    try:
        if len(url)>2000 or SECRET.search(url) or any(ord(c)<33 or ord(c)==127 for c in url) or '\\' in url:
            raise ValueError()
        target=urlsplit(url)
        if target.scheme!='https' or target.username or target.password or target.port not in (None,443):
            raise ValueError()
        host=(target.hostname or '').lower()
        path=unquote(target.path)
        if host in {'doi.org','dx.doi.org'}:
            kind,value='doi',path[1:]
        elif host=='link.springer.com' and path.startswith('/article/'):
            kind,value='doi',path[len('/article/'):]
        else:
            patterns={
                'pubmed.ncbi.nlm.nih.gov':[(r'/([0-9]{1,12})/?','pmid')],
                'pmc.ncbi.nlm.nih.gov':[(r'/articles/(PMC[0-9]+)/?','pmcid')],
                'www.ncbi.nlm.nih.gov':[(r'/pmc/articles/(PMC[0-9]+)/?','pmcid')],
                'europepmc.org':[(r'/article/MED/([0-9]{1,12})/?','pmid'),(r'/(?:articles|article/PMC)/(PMC[0-9]+)/?','pmcid')],
                'www.europepmc.org':[(r'/article/MED/([0-9]{1,12})/?','pmid'),(r'/(?:articles|article/PMC)/(PMC[0-9]+)/?','pmcid')],
                'www.ebi.ac.uk':[(r'/europepmc/webservices/rest/(PMC[0-9]+)/fullTextXML','pmcid')],
            }
            match=next(((m,k) for p,k in patterns.get(host,[]) if (m:=re.fullmatch(p,path,re.I))),None)
            if not match: raise ValueError()
            kind,value=match[1],match[0].group(1)
        # Restrict query syntax even after URL decoding; no search expressions.
        if kind=='doi' and not re.fullmatch(r'10\.[0-9]{4,9}/[A-Za-z0-9._;()/:+\-]+',value):
            raise ValueError()
        metadata=SourceMetadata(**{kind:value})
        return kind,getattr(metadata,kind)
    except (ValueError,TypeError,AttributeError,ValidationError):
        raise IngestionError('LOOKUP_UNSUPPORTED') from None


def _text(node,path=None):
    item=node.find(path) if path else node
    return ' '.join(''.join(item.itertext()).split()) if item is not None else ''


def _xml(data,media,limit):
    if media!='application/xml' or len(data)>limit or SECRET.search(data.decode('utf-8',errors='ignore')):
        raise ValueError()
    root=ElementTree.fromstring(data,forbid_dtd=True,forbid_entities=True,forbid_external=True)
    for index,node in enumerate(root.iter()):
        if index>100000: raise ValueError()
        node.tag=node.tag.rsplit('}',1)[-1]
    return root


def metadata_conflicts(first,second):
    conflicts=[]
    for key in ('doi','pmid','pmcid','publication_year','title'):
        a,b=first.get(key),second.get(key)
        if a and b:
            # Catalog titles commonly append a terminal period absent in JATS.
            if key=='title': a,b=(' '.join(str(x).casefold().split()).rstrip('.') for x in (a,b))
            if a!=b: conflicts.append(key)
    return conflicts


def _metadata(record):
    values={key:_text(record,key) or None for key in ('title','doi','pmid','pmcid')}
    if not values['pmid'] and _text(record,'source')=='MED': values['pmid']=_text(record,'id')
    year=_text(record,'pubYear')
    if year: values['publication_year']=int(year)
    authors=[]
    for author in record.findall('authorList/author'):
        name=' '.join(filter(None,[_text(author,'firstName'),_text(author,'lastName')])) or _text(author,'fullName') or _text(author,'collectiveName')
        if name: authors.append(name)
    values['authors']=authors
    types={_text(node).lower() for node in record.findall('pubTypeList/pubType')}
    values['source_type']='review' if types & {'review','review-article'} else 'primary_research' if 'research-article' in types else 'unknown'
    if values['doi']: values['canonical_url']='https://doi.org/'+values['doi'].lower()
    elif values['pmid']: values['canonical_url']='https://pubmed.ncbi.nlm.nih.gov/'+values['pmid']+'/'
    elif values['pmcid']: values['canonical_url']='https://pmc.ncbi.nlm.nih.gov/articles/'+values['pmcid']+'/'
    return SourceMetadata(**values)


def lookup_paper(url,fetcher=None,now=None):
    kind,identifier=recognize_link(url)
    fetcher=fetcher or acquire_url
    query={'doi':f'DOI:"{identifier}"','pmid':f'EXT_ID:{identifier} AND SRC:MED','pmcid':f'PMCID:{identifier}'}[kind]
    provider_url=BASE+'search?'+urlencode({'query':query,'format':'xml','resultType':'core','pageSize':2})
    try:
        data,media,_=fetcher(provider_url,HOSTS,max_bytes=2*1024*1024,fetch_seconds=12,max_redirects=0)
        root=_xml(data,media,2*1024*1024)
        if root.tag!='responseWrapper': raise ValueError()
        count=int(_text(root,'hitCount'))
        records=root.findall('resultList/result')
        if count>1 or len(records)>1: raise IngestionError('LOOKUP_AMBIGUOUS')
        if count!=1 or len(records)!=1: raise IngestionError('LOOKUP_NOT_FOUND')
        metadata=_metadata(records[0])
        if getattr(metadata,kind)!=identifier: raise IngestionError('LOOKUP_NOT_FOUND')
    except IngestionError as error:
        if error.code.startswith('LOOKUP_'): raise
        raise IngestionError('LOOKUP_UNAVAILABLE',True) from None
    except Exception:
        raise IngestionError('LOOKUP_UNAVAILABLE',True) from None
    checked_at=now or datetime.now(timezone.utc)
    rights=Rights()
    source_url=None
    availability='citation_only'
    warnings=['Publication-status checks were not performed by this citation lookup.']
    if metadata.pmcid:
        candidate=BASE+metadata.pmcid+'/fullTextXML'
        try:
            data,media,_=fetcher(candidate,HOSTS,max_bytes=8*1024*1024,fetch_seconds=12,max_redirects=0)
            article=_xml(data,media,8*1024*1024)
            if article.tag!='article': raise ValueError()
            observed,label,href=_jats_metadata(article)
            original=metadata.model_dump()
            extracted=observed.model_dump()
            if metadata_conflicts(original,extracted) or not any(original.get(k) and original[k]==extracted.get(k) for k in ('doi','pmid','pmcid')):
                raise ValueError()
            has_body=any(_text(node) for node in article.findall('body//p'))
            license_node=article.find('front/article-meta/permissions/license')
            statement=_text(license_node) if license_node is not None else ''
            href=href.replace('http://creativecommons.org/','https://creativecommons.org/') if href else None
            try:
                public_url(href)
            except ValueError:
                href=None
                warnings.append('The article license link is not a supported public HTTPS URL; its statement is retained for review.')
            rights=Rights(license_label=label or 'Unknown',license_url=href,evidence_url=candidate if label or statement else None,statement=statement[:2000])
            # A permissive flag is not license evidence. Require a known license
            # document on the genuine Creative Commons host, then user review.
            license_target=urlsplit(href or '')
            known=license_target.hostname=='creativecommons.org' and bool(re.fullmatch(r'/(?:licenses/(?:by|by-sa|by-nc|by-nc-sa|by-nd|by-nc-nd)/[1-4]\.0|publicdomain/zero/1\.0)/?',license_target.path))
            if has_body:
                source_url=candidate
                availability='full_text_candidate' if known and label else 'rights_review'
                if availability=='rights_review': warnings.append('Article-specific permission is missing or unresolved. Save the citation or review rights manually.')
            else:
                warnings.append('The matched article XML has no full-text body. Available license evidence is retained; save citation only.')
        except Exception:
            warnings.append('Full text and its license could not be verified. Save citation only, or retry lookup.')
    else:
        warnings.append('No Europe PMC full-text XML source was identified. Citation details only are available.')
    return LookupPreview(lookup_id=uuid4(),input_url=url,metadata=metadata,rights=rights,source_url=source_url,availability=availability,checked_at=checked_at,expires_at=checked_at+LOOKUP_TTL,provider_url=provider_url,warnings=warnings)
