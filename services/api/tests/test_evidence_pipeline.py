from uuid import uuid4
from app.evidence.pipeline import extract_records


def test_extraction_accepts_only_exact_selected_mapping_and_source_values():
    chunk, span = str(uuid4()), str(uuid4())
    mapping = {'chunk_id':chunk, 'source_span_id':span, 'chunk_text':'Risk was 0.75 in adults.', 'span_text':'Risk was 0.75 in adults.', 'chunk_start':0, 'chunk_end':24, 'source_start':0, 'source_end':24, 'coverage':'abstract_only', 'quantitative_extraction_eligible':True}
    item = {'claim_text':'Risk was 0.75 in adults.', 'chunk_id':chunk, 'source_span_id':span, 'source_start':0, 'source_end':24, 'quote':'Risk was 0.75 in adults.', 'gene_variant':None, 'phenotype':None, 'population':'adults', 'measures':[{'name':'risk','source_value':'0.75','unit':None}], 'limitations':[]}
    records, rejected = extract_records([item], [mapping])
    assert len(records) == 1 and not rejected
    assert records[0]['evidence']['source_coverage'] == 'abstract_only'
    for change in ({'chunk_id':str(uuid4())}, {'quote':'Risk was 0.76 in adults.'}, {'measures':[{'name':'risk','source_value':'0.80','unit':None}]}):
        records, rejected = extract_records([{**item, **change}], [mapping])
        assert not records and rejected


def test_measure_rejects_misattributed_values_from_same_quote():
    chunk, span = str(uuid4()), str(uuid4())
    text = 'Odds ratio was 0.75 in adults and 0.80 in children.'
    mapping = {'chunk_id':chunk, 'source_span_id':span, 'chunk_text':text, 'span_text':text, 'chunk_start':0, 'chunk_end':len(text), 'source_start':0, 'source_end':len(text), 'coverage':'abstract_only', 'quantitative_extraction_eligible':True}
    item = {'claim_text':text, 'chunk_id':chunk, 'source_span_id':span, 'source_start':0, 'source_end':len(text), 'quote':text, 'gene_variant':None, 'phenotype':None, 'population':None, 'measures':[{'name':'odds ratio in children','source_value':'0.75','unit':None}], 'limitations':[]}
    records, rejected = extract_records([item], [mapping])
    assert not records and rejected


def test_measure_requires_direct_value_relation():
    chunk, span = str(uuid4()), str(uuid4())
    text = 'Odds ratio was unavailable and the p value was 0.05.'
    mapping = {'chunk_id':chunk,'source_span_id':span,'chunk_text':text,'span_text':text,'chunk_start':0,'chunk_end':len(text),'source_start':0,'source_end':len(text),'coverage':'full_text','quantitative_extraction_eligible':True}
    item = {'claim_text':text,'chunk_id':chunk,'source_span_id':span,'source_start':0,'source_end':len(text),'quote':text,'gene_variant':None,'phenotype':None,'population':None,'measures':[{'name':'Odds ratio','source_value':'0.05','unit':None}],'limitations':[]}
    assert extract_records([item],[mapping])[1] == 1


def test_unique_exact_quote_offsets_can_be_derived_server_side():
    chunk, span = str(uuid4()), str(uuid4())
    text='The risk was 0.75 in adults.'
    mapping={'chunk_id':chunk,'source_span_id':span,'chunk_text':text,'span_text':text,'chunk_start':0,'chunk_end':len(text),'source_start':0,'source_end':len(text),'coverage':'full_text','quantitative_extraction_eligible':True}
    item={'claim_text':'risk was 0.75','chunk_id':chunk,'source_span_id':span,'source_start':None,'source_end':None,'quote':'risk was 0.75','gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}
    records,rejected=extract_records([item],[mapping])
    assert not rejected and records[0]['source_start']==4 and records[0]['source_end']==17


def test_extracted_claim_text_must_be_present_in_exact_source_quote():
    chunk,span=str(uuid4()),str(uuid4()); text='The variant was associated with lower risk.'
    mapping={'chunk_id':chunk,'source_span_id':span,'chunk_text':text,'span_text':text,'chunk_start':0,'chunk_end':len(text),'source_start':0,'source_end':len(text),'coverage':'abstract_only','quantitative_extraction_eligible':True}
    item={'claim_text':'The variant caused higher risk.','chunk_id':chunk,'source_span_id':span,'source_start':0,'source_end':len(text),'quote':text,'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}
    assert extract_records([item],[mapping])[1]==1


def test_question_relevant_quote_keeps_inline_references_in_canonical_source():
    from app.evidence.pipeline import extract_records_diagnostic
    chunk,span=str(uuid4()),str(uuid4())
    text='The PNPLA3 variant was associated with liver fat [2, 3].'
    mapping={'chunk_id':chunk,'source_span_id':span,'chunk_text':text,'span_text':text,
        'chunk_start':0,'chunk_end':len(text),'source_start':0,'source_end':len(text),
        'coverage':'full_text','quantitative_extraction_eligible':True}
    item={'claim_text':text,'chunk_id':chunk,'source_span_id':span,'source_start':None,
        'source_end':None,'quote':text,'gene_variant':'PNPLA3','phenotype':'liver fat',
        'population':None,'measures':[],'limitations':[]}
    records,outcomes=extract_records_diagnostic([item],[mapping])
    assert outcomes==[{'index':0,'code':'accepted'}]
    assert records[0]['quote']==text and records[0]['source_end']==len(text)
    shortened=text.replace(' [2, 3]','')
    records,outcomes=extract_records_diagnostic([{**item,'claim_text':shortened,'quote':shortened}],[mapping])
    assert records==[] and outcomes==[{'index':0,'code':'locator_invalid'}]


def test_measure_cannot_use_prefix_of_source_number():
    chunk,span=str(uuid4()),str(uuid4()); text='Risk was 0.75 in adults.'
    mapping={'chunk_id':chunk,'source_span_id':span,'chunk_text':text,'span_text':text,'chunk_start':0,'chunk_end':len(text),'source_start':0,'source_end':len(text),'coverage':'abstract_only','quantitative_extraction_eligible':True}
    item={'claim_text':text,'chunk_id':chunk,'source_span_id':span,'source_start':0,'source_end':len(text),'quote':text,'gene_variant':None,'phenotype':None,'population':None,'measures':[{'name':'Risk','source_value':'0.7','unit':None}],'limitations':[]}
    assert extract_records([item],[mapping])[1]==1


def test_fixed_rejection_codes_identify_failed_boundaries_without_source_content():
    from app.evidence.pipeline import extract_records_diagnostic
    chunk,span=str(uuid4()),str(uuid4());text='Risk was 0.75 in adults.'
    mapping={'chunk_id':chunk,'source_span_id':span,'chunk_text':text,'span_text':text,'chunk_start':0,'chunk_end':len(text),'source_start':0,'source_end':len(text),'coverage':'abstract_only','quantitative_extraction_eligible':True}
    item={'claim_text':text,'chunk_id':chunk,'source_span_id':span,'source_start':0,'source_end':len(text),'quote':text,'gene_variant':None,'phenotype':None,'population':None,'measures':[],'limitations':[]}
    items=[item,{**item,'chunk_id':str(uuid4())},{**item,'claim_text':'invented'}, {**item,'population':'children'}, {**item,'measures':[{'name':'Risk','source_value':'0.7','unit':None}]}]
    records, outcomes=extract_records_diagnostic(items,[mapping])
    assert len(records)==1
    assert outcomes==[{'index':0,'code':'accepted'},{'index':1,'code':'locator_invalid'},{'index':2,'code':'claim_text_not_in_quote'},{'index':3,'code':'population_not_in_quote'},{'index':4,'code':'measure_value_not_exact'}]
    assert text not in str(outcomes)
