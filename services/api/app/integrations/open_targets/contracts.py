"""Reviewed current capability contract and immutable query allowlist."""
from hashlib import sha256
import json
from pathlib import Path
import re

from app.ingestion.contracts import reject_secrets

CONTRACT = json.loads(Path(__file__).with_name('contract.v1.json').read_text())
ENDPOINT = 'https://mcp.platform.opentargets.org/mcp'
PROTOCOL = '2025-06-18'
INITIALIZE_PARAMS = {'protocolVersion': PROTOCOL, 'capabilities': {},
    'clientInfo': {'name': 'human-genetics-evidence-lab-diagnostic', 'version': 'm14-v1'}}
LABEL_QUERY = 'query M14Entities($targets:[String!]!,$diseases:[String!]!){targets(ensemblIds:$targets){id approvedSymbol} diseases(efoIds:$diseases){id name} meta{dataVersion{year month iteration}}}'
EVIDENCE_QUERY = 'query M14Evidence($target:String!,$disease:String!,$size:Int!,$cursor:String){target(ensemblId:$target){id approvedSymbol evidences(efoIds:[$disease],size:$size,cursor:$cursor){count cursor rows{id datasourceId datatypeId score target{id} disease{id} literature}}} disease(efoId:$disease){id name} meta{dataVersion{year month iteration}}}'
ERROR_CODES = frozenset('INVALID_REQUEST INVALID_STATE PROTOCOL_ERROR SCHEMA_CHANGED AUTH_REQUIRED HTTP_ERROR TRANSPORT_ERROR TIMEOUT LIMIT_EXCEEDED TOOL_ERROR RPC_ERROR AUDIT_FAILED INVALID_RESPONSE REPLAY_INVALID AMBIGUOUS_MAPPING SCOPE_MISMATCH PAGINATION_INVALID RELEASE_CHANGED NO_MATCH'.split())


class MCPError(Exception):
    """Only fixed local codes may cross console/exception boundaries."""
    def __init__(self, code):
        self.code = code if isinstance(code, str) and code in ERROR_CODES else 'INVALID_RESPONSE'
        super().__init__(self.code)


def digest(value):
    try:
        return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
            ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise MCPError('PROTOCOL_ERROR') from None


def validate_label(value):
    if (type(value) is not str or not 1 <= len(value) <= 100 or value.strip() != value
        or not any(c.isalnum() for c in value)
        or any(not (c.isalnum() or c in " -(),.'/+") for c in value)):
        raise MCPError('INVALID_REQUEST')
    try: reject_secrets(value)
    except ValueError: raise MCPError('INVALID_REQUEST') from None
    return value


def validate_target_id(value):
    if type(value) is not str or re.fullmatch(r'ENSG[0-9]{11}', value) is None:
        raise MCPError('INVALID_REQUEST')
    return value


def validate_phenotype_id(value):
    if type(value) is not str or re.fullmatch(r'(?:EFO|MONDO|HP|DOID|Orphanet)_[0-9]{1,12}', value) is None:
        raise MCPError('INVALID_REQUEST')
    return value


def _closed(value, keys):
    if type(value) is not dict or set(value) != set(keys):
        raise MCPError('INVALID_REQUEST')


def validate_tool_arguments(name, arguments):
    """No caller can replace templates, add fields, or select another tool."""
    if name == 'search_entities':
        _closed(arguments, ('query_strings',))
        values = arguments['query_strings']
        if type(values) is not list or not 1 <= len(values) <= 2:
            raise MCPError('INVALID_REQUEST')
        for value in values: validate_label(value)
        if len(set(values)) != len(values): raise MCPError('INVALID_REQUEST')
    elif name == 'get_open_targets_graphql_schema':
        _closed(arguments, ('categories',))
        if arguments['categories'] != CONTRACT['schema_categories']:
            raise MCPError('INVALID_REQUEST')
    elif name == 'query_open_targets_graphql':
        _closed(arguments, ('query_string', 'variables'))
        values = arguments['variables']
        if arguments['query_string'] == LABEL_QUERY:
            _closed(values, ('targets', 'diseases'))
            for field, validator in (('targets', validate_target_id), ('diseases', validate_phenotype_id)):
                ids = values[field]
                if type(ids) is not list or not 1 <= len(ids) <= 3:
                    raise MCPError('INVALID_REQUEST')
                for identity in ids: validator(identity)
                if len(set(ids)) != len(ids): raise MCPError('INVALID_REQUEST')
        elif arguments['query_string'] == EVIDENCE_QUERY:
            _closed(values, ('target', 'disease', 'size', 'cursor'))
            validate_target_id(values['target']); validate_phenotype_id(values['disease'])
            if type(values['size']) is not int or values['size'] != 10:
                raise MCPError('INVALID_REQUEST')
            cursor = values['cursor']
            if cursor is not None:
                if type(cursor) is not str or not 1 <= len(cursor) <= 4096 or any(not 32 <= ord(c) <= 126 for c in cursor):
                    raise MCPError('INVALID_REQUEST')
                try: reject_secrets(cursor)
                except ValueError: raise MCPError('INVALID_REQUEST') from None
        else:
            raise MCPError('INVALID_REQUEST')
    else:
        raise MCPError('INVALID_REQUEST')
    return arguments
