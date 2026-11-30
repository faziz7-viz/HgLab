"""Provider outputs are proposals; build records only from allowed mappings."""
from uuid import uuid4
import re
from .contracts import Evidence
from .verifier import locate, _numbers, _NUMBER


class RejectedEvidence(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def missing(value, quote, field='field'):
    if value is None:
        return {'status':'not_extracted','value':None}
    if not isinstance(value,str) or not value.strip() or value not in quote:
        raise RejectedEvidence(field+'_not_in_quote')
    return {'status':'known','value':value}


def extract_records_diagnostic(items, mappings):
    if not isinstance(items,list) or len(items)>8: raise ValueError('invalid extraction')
    records, outcomes = [], []
    for index,item in enumerate(items):
        try:
            if not isinstance(item,dict) or set(item) != {'claim_text','chunk_id','source_span_id','source_start','source_end','quote','gene_variant','phenotype','population','measures','limitations'}:
                raise RejectedEvidence('invalid_structure')
            if item['source_start'] is None and item['source_end'] is None:
                choices=[]
                for m in mappings:
                    if m['chunk_id'] != item['chunk_id'] or m['source_span_id'] != item['source_span_id'] or not isinstance(item['quote'],str) or not item['quote']: continue
                    region=m['span_text'][m['source_start']:m['source_end']]
                    offset=region.find(item['quote'])
                    if offset>=0 and region.find(item['quote'],offset+1)<0:
                        start=m['source_start']+offset;end=start+len(item['quote'])
                        if locate(m,item['chunk_id'],item['source_span_id'],start,end,item['quote']): choices.append((start,end))
                if len(choices)!=1: raise RejectedEvidence('locator_invalid')
                item={**item,'source_start':choices[0][0],'source_end':choices[0][1]}
            matching = [m for m in mappings if locate(m,item['chunk_id'],item['source_span_id'],item['source_start'],item['source_end'],item['quote'])]
            if len(matching) != 1: raise RejectedEvidence('locator_invalid')
            mapping = matching[0]
            quote = item['quote']
            if not isinstance(item['claim_text'],str) or not item['claim_text'].strip() or item['claim_text'] not in quote:
                raise RejectedEvidence('claim_text_not_in_quote')
            if not isinstance(item['measures'],list) or len(item['measures'])>20: raise RejectedEvidence('measure_invalid')
            measures = []
            for measure in item['measures']:
                if not isinstance(measure,dict) or set(measure) != {'name','source_value','unit'} or not isinstance(measure['source_value'],str) or not measure['source_value'] or measure['source_value'] not in quote:
                    raise RejectedEvidence('measure_value_not_exact')
                if not mapping['quantitative_extraction_eligible']: raise RejectedEvidence('measure_source_unsafe')
                if len(_numbers(quote) or []) != 1: raise RejectedEvidence('measure_ambiguous')
                if measure['source_value'] not in [m.group() for m in _NUMBER.finditer(quote)]: raise RejectedEvidence('measure_value_not_exact')
                if not isinstance(measure['name'],str) or not measure['name'].strip(): raise RejectedEvidence('measure_invalid')
                relation = re.escape(measure['name']) + r'\s*(?:was|is|of|=|:)\s*' + re.escape(measure['source_value'])
                if not re.search(relation, quote, re.I): raise RejectedEvidence('measure_relation_unverified')
                measures.append({'name':measure['name'],'source_value':measure['source_value'],'unit':missing(measure['unit'],quote,'unit')})
            evidence = {'id':str(uuid4()),'claim_text':item['claim_text'],'source_span_ids':[item['source_span_id']], 'chunk_ids':[item['chunk_id']],
                        'gene_variant':missing(item['gene_variant'],quote,'gene_variant'), 'phenotype':missing(item['phenotype'],quote,'phenotype'), 'population':missing(item['population'],quote,'population'),
                        'study_id':None,'analysis_ids':[],'source_coverage':mapping['coverage'],'reported_measures':measures,
                        'limitations':item['limitations'],'extraction_status':'extracted'}
            evidence = Evidence.model_validate(evidence).model_dump(mode='json')
            records.append({'evidence':evidence,'mapping':mapping,'source_start':item['source_start'],'source_end':item['source_end'],'quote':quote})
            outcomes.append({'index':index,'code':'accepted'})
        except RejectedEvidence as error:
            outcomes.append({'index':index,'code':error.code})
        except (ValueError, TypeError, KeyError):
            outcomes.append({'index':index,'code':'invalid_structure'})
    return records, outcomes


def extract_records(items, mappings):
    records, outcomes = extract_records_diagnostic(items, mappings)
    return records, sum(item['code']!='accepted' for item in outcomes)
