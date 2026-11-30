"""Bounded, source-preserving M14 diagnostic; never enriches paper answers.

The projection is deterministic over exact recorded exchanges. Search hits are
only candidate identifiers; the provider's confirmed labels and explicit scope
remain visible. Provider records are neither studies nor independent cohorts.
"""
import base64
import copy
from datetime import datetime
from hashlib import sha256
import math
import re

from .client import decode_response, strict_json
from .contracts import (CONTRACT, ENDPOINT, EVIDENCE_QUERY, INITIALIZE_PARAMS,
    LABEL_QUERY, PROTOCOL, ERROR_CODES, MCPError, digest, validate_label,
    validate_phenotype_id, validate_target_id, validate_tool_arguments)


class _Problem(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _require(condition, code='INVALID_RESPONSE'):
    if not condition:
        raise _Problem(code)


def _closed(value, fields, code='INVALID_RESPONSE'):
    _require(type(value) is dict and set(value) == set(fields), code)
    return value


def _safe_text(value, maximum=200):
    _require(type(value) is str and 1 <= len(value) <= maximum
             and all(c.isprintable() for c in value))
    return value


def _identifier(value):
    _require(type(value) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}', value) is not None)
    return value


def _pointer(*parts):
    return '/' + '/'.join(str(p).replace('~', '~0').replace('/', '~1') for p in parts)


def _field(exchange, field, path, value):
    return {'field': field, 'pointer': path, 'exchange_index': exchange['index'],
            'raw_sha256': exchange['raw_sha256'], 'value_sha256': digest(value)}


def _last(client):
    _require(bool(client.exchanges))
    return client.exchanges[-1]


def _tool(client, name, arguments):
    validate_tool_arguments(name, arguments)
    result = client.rpc('tools/call', {'name': name, 'arguments': arguments})
    _closed(result, ('content', 'structuredContent', 'isError'))
    _require(type(result['isError']) is bool)
    _require(not result['isError'], 'TOOL_ERROR')
    content = result['content']; structured = result['structuredContent']
    _require(type(content) is list and len(content) == 1)
    _closed(content[0], ('type', 'text'))
    _require(content[0]['type'] == 'text' and type(content[0]['text']) is str)
    _require(type(structured) is dict)
    if name == 'get_open_targets_graphql_schema':
        _closed(structured, ('result',), 'SCHEMA_CHANGED')
        _require(type(structured['result']) is str and content[0]['text'] == structured['result'], 'SCHEMA_CHANGED')
    else:
        _require(strict_json(content[0]['text']) == structured)
    return structured, _last(client)


def _query(client, query, variables, result):
    payload, exchange = _tool(client, 'query_open_targets_graphql',
                              {'query_string': query, 'variables': variables})
    result['provenance']['templates'].append({
        'id': 'm14-candidate-labels' if query == LABEL_QUERY else 'm14-target-phenotype-evidence',
        'version': 'v1', 'sha256': sha256(query.encode()).hexdigest(),
        'variables': copy.deepcopy(variables), 'exchange_index': exchange['index'],
        'raw_sha256': exchange['raw_sha256'], 'retrieved_at': exchange['received_at']})
    _closed(payload, ('status', 'data', 'message'))
    _require(payload['status'] in ('success', 'error', 'warning'))
    _require(payload['message'] is None or type(payload['message']) is str)
    _require(payload['status'] == 'success', 'TOOL_ERROR')
    _require(type(payload['data']) is dict)
    return payload['data'], exchange


def _capabilities(initialized, listed):
    _require(type(initialized) is dict and initialized.get('protocolVersion') == PROTOCOL, 'SCHEMA_CHANGED')
    capabilities = initialized.get('capabilities')
    _require(type(capabilities) is dict and type(capabilities.get('tools')) is dict, 'SCHEMA_CHANGED')
    tool_capability = capabilities['tools']
    _require(set(tool_capability) <= {'listChanged'} and
             ('listChanged' not in tool_capability or type(tool_capability['listChanged']) is bool), 'SCHEMA_CHANGED')
    server = initialized.get('serverInfo')
    _require(type(server) is dict and 'name' in server and 'version' in server, 'SCHEMA_CHANGED')
    safe_server = {'name': _safe_text(server['name']), 'version': _safe_text(server['version'], 80)}
    _require(type(listed) is dict and set(listed) <= {'tools', 'nextCursor'} and 'tools' in listed, 'SCHEMA_CHANGED')
    _require(listed.get('nextCursor') is None, 'SCHEMA_CHANGED')
    tools = listed['tools']; _require(type(tools) is list and 1 <= len(tools) <= 100, 'SCHEMA_CHANGED')
    discovered = {}; names = []
    for tool in tools:
        _require(type(tool) is dict and type(tool.get('name')) is str and
                 re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,79}', tool['name']) is not None, 'SCHEMA_CHANGED')
        _require(tool['name'] not in discovered, 'SCHEMA_CHANGED')
        discovered[tool['name']] = tool; names.append(tool['name'])
    hashes = {}
    for expected in CONTRACT['tools']:
        name = expected['name']; tool = discovered.get(name)
        _require(tool is not None and all(k in tool for k in ('inputSchema', 'outputSchema')), 'SCHEMA_CHANGED')
        projection = {key: tool[key] for key in ('name', 'inputSchema', 'outputSchema')}
        _require(projection == expected and digest(projection) == CONTRACT['tool_schema_hashes'][name], 'SCHEMA_CHANGED')
        hashes[name] = digest(projection)
    return safe_server, {'tools': copy.deepcopy(tool_capability)}, names, hashes


def _search_candidates(payload, target_label, phenotype_label):
    _closed(payload, (target_label, phenotype_label))
    result = {}
    for label, kind, field, validator in ((target_label, 'target', 'targets', validate_target_id),
                                        (phenotype_label, 'disease', 'diseases', validate_phenotype_id)):
        hits = payload[label]; _require(type(hits) is list and len(hits) <= 3)
        selected = []; seen = set()
        for hit in hits:
            _closed(hit, ('id', 'type')); _identifier(hit['id']); _safe_text(hit['type'], 40)
            _require((hit['id'], hit['type']) not in seen)
            seen.add((hit['id'], hit['type']))
            if hit['type'] == kind:
                try: validator(hit['id'])
                except MCPError: raise _Problem('INVALID_RESPONSE') from None
                selected.append(hit['id'])
        result[field] = selected
    return result


def _release(data, exchange):
    if 'meta' not in data or data['meta'] is None:
        return None, None
    _closed(data['meta'], ('dataVersion',))
    value = data['meta']['dataVersion']
    if value is None:
        return None, None
    _closed(value, ('year', 'month', 'iteration'))
    _require(type(value['year']) is str and re.fullmatch(r'[0-9]{2,4}', value['year']) is not None)
    _require(type(value['month']) is str and re.fullmatch(r'[0-9]{1,2}', value['month']) is not None and 1 <= int(value['month']) <= 12)
    _require(value['iteration'] is None or type(value['iteration']) is str and
             re.fullmatch(r'[A-Za-z0-9._-]{1,30}', value['iteration']) is not None)
    path = '/result/structuredContent/data/meta/dataVersion'
    return copy.deepcopy(value), _field(exchange, 'release_if_supplied', path, value)


def _label_candidates(data, ids, exchange):
    _require(set(data) <= {'targets', 'diseases', 'meta'} and {'targets', 'diseases'} <= data.keys())
    result = {}
    for kind, label_field in (('targets', 'approvedSymbol'), ('diseases', 'name')):
        entries = data[kind]; _require(type(entries) is list and len(entries) <= 3)
        _require(len(entries) == len(ids[kind]), 'AMBIGUOUS_MAPPING')
        projected = []; seen = set()
        for index, entry in enumerate(entries):
            _closed(entry, ('id', label_field))
            _require(entry[label_field] is not None and entry[label_field] != '', 'AMBIGUOUS_MAPPING')
            _safe_text(entry[label_field])
            _require(entry['id'] in ids[kind] and entry['id'] not in seen, 'SCOPE_MISMATCH')
            seen.add(entry['id'])
            projected.append({'id': entry['id'], 'label': entry[label_field], 'provenance': [
                _field(exchange, 'id', _pointer('result', 'structuredContent', 'data', kind, index, 'id'), entry['id']),
                _field(exchange, 'label', _pointer('result', 'structuredContent', 'data', kind, index, label_field), entry[label_field])]})
        result[kind] = projected
    return result


def _select(candidates, query, explicit):
    if explicit is not None:
        chosen = next((item for item in candidates if item['id'] == explicit), None)
        if chosen is None:
            return None
        method = 'explicit_operator'
    else:
        if len(candidates) != 1 or candidates[0]['label'].casefold() != query.casefold():
            return None
        chosen = candidates[0]; method = 'unique_exact_label'
    return {'query': query, **copy.deepcopy(chosen), 'selection': method,
            'human_approved': False, 'search_is_exhaustive': False}


def _page(data, exchange, result, cursor):
    _require(set(data) <= {'target', 'disease', 'meta'} and {'target', 'disease'} <= data.keys())
    target, disease = data['target'], data['disease']
    _closed(target, ('id', 'approvedSymbol', 'evidences')); _closed(disease, ('id', 'name'))
    _require((target['id'], target['approvedSymbol']) == (result['target']['id'], result['target']['label']) and
             (disease['id'], disease['name']) == (result['phenotype']['id'], result['phenotype']['label']), 'SCOPE_MISMATCH')
    release, release_provenance = _release(data, exchange)
    if result['pagination']['pages']:
        _require(release == result['release_if_supplied'], 'RELEASE_CHANGED')
    elif release is not None and result['provenance']['label_release_if_supplied'] is not None:
        _require(release == result['provenance']['label_release_if_supplied'], 'RELEASE_CHANGED')
    evidence = _closed(target['evidences'], ('count', 'cursor', 'rows'))
    count, following, rows = evidence['count'], evidence['cursor'], evidence['rows']
    _require(type(count) is int and 0 <= count <= 2_147_483_647, 'PAGINATION_INVALID')
    _require(following is None or type(following) is str and 1 <= len(following) <= 4096 and
             all(32 <= ord(c) <= 126 for c in following), 'PAGINATION_INVALID')
    _require(following is None or following != cursor, 'PAGINATION_INVALID')
    _require(type(rows) is list and len(rows) <= 10, 'PAGINATION_INVALID')
    if result['pagination']['reported_total'] is not None:
        _require(count == result['pagination']['reported_total'], 'PAGINATION_INVALID')
    _require(count >= len(rows) + len(result['records']), 'PAGINATION_INVALID')
    seen = {item['id'] for item in result['records']}; projected = []
    for index, row in enumerate(rows):
        _closed(row, ('id', 'datasourceId', 'datatypeId', 'score', 'target', 'disease', 'literature'))
        for field in ('id', 'datasourceId', 'datatypeId'): _identifier(row[field])
        _require(row['id'] not in seen, 'PAGINATION_INVALID'); seen.add(row['id'])
        _require(type(row['score']) in (int, float) and math.isfinite(row['score']) and 0 <= row['score'] <= 1)
        _closed(row['target'], ('id',)); _closed(row['disease'], ('id',))
        _require(row['target']['id'] == target['id'] and row['disease']['id'] == disease['id'], 'SCOPE_MISMATCH')
        literature = row['literature']
        _require(literature is None or type(literature) is list and len(literature) <= 20)
        if literature is not None:
            for value in literature: _identifier(value)
            _require(len(literature) == len(set(literature)))
        prefix = ('result', 'structuredContent', 'data', 'target', 'evidences', 'rows', index)
        provenance = [_field(exchange, field, _pointer(*prefix, field), row[field])
                      for field in ('id', 'datasourceId', 'datatypeId', 'score', 'literature')]
        provenance += [_field(exchange, field + '.id', _pointer(*prefix, field, 'id'), row[field]['id'])
                       for field in ('target', 'disease')]
        projected.append({**copy.deepcopy(row), 'provenance': provenance})
    _require(len(result['records']) + len(projected) <= 20, 'PAGINATION_INVALID')
    if following is not None:
        _require(rows and count > len(result['records']) + len(rows), 'PAGINATION_INVALID')
    return projected, count, following, release, release_provenance


def _base(target_label, phenotype_label, selected_target_id, selected_phenotype_id):
    return {'schema_version': 'm14-diagnostic-v1', 'status': 'unavailable', 'complete': False,
        'error_code': None, 'warnings': [],
        'request': {'target_label': target_label, 'phenotype_label': phenotype_label,
                    'selected_target_id': selected_target_id, 'selected_phenotype_id': selected_phenotype_id},
        'target': None, 'phenotype': None, 'candidates': {'targets': [], 'diseases': []},
        'records': [], 'pagination': {'page_size': 10, 'max_pages': 2, 'pages': 0,
            'reported_total': None, 'returned': 0, 'next_cursor_present': False,
            'complete': False, 'reason': 'NOT_QUERIED'},
        'release_if_supplied': None, 'release_provenance': None,
        'independent_studies': None, 'unique_participants': None,
        'provenance': {'endpoint': ENDPOINT, 'protocol': None, 'server': None,
            'capabilities': None, 'tools': [], 'tool_schema_hashes': {},
            'graphql_schema_sha256': None, 'schema_exchange_index': None,
            'search_exchange_index': None, 'search_raw_sha256': None,
            'label_release_if_supplied': None, 'label_release_provenance': None,
            'schema_categories': copy.deepcopy(CONTRACT['schema_categories']),
            'templates': [], 'retrieved_at': None, 'cloud_trace': 'not_created_operator_diagnostic'},
        'usage': {'tool_calls': 0, 'http_requests': 0, 'provider_cost_usd': None,
                  'cost_status': 'unknown', 'generation_calls': 0}}


def run_diagnostic(client, *, target_label, phenotype_label, selected_target_id=None,
                   selected_phenotype_id=None):
    """Execute only fixed diagnostic operations; scientific outputs stay separate."""
    validate_label(target_label); validate_label(phenotype_label)
    if target_label == phenotype_label: raise MCPError('INVALID_REQUEST')
    if selected_target_id is not None: validate_target_id(selected_target_id)
    if selected_phenotype_id is not None: validate_phenotype_id(selected_phenotype_id)
    result = _base(target_label, phenotype_label, selected_target_id, selected_phenotype_id)
    try:
        initialized = client.rpc('initialize', copy.deepcopy(INITIALIZE_PARAMS))
        client.rpc('notifications/initialized', notification=True)
        listed = client.rpc('tools/list', {})
        server, capabilities, names, hashes = _capabilities(initialized, listed)
        result['provenance'].update(protocol=PROTOCOL, server=server, capabilities=capabilities,
                                    tools=names, tool_schema_hashes=hashes)
        searched, search_exchange = _tool(client, 'search_entities', {'query_strings': [target_label, phenotype_label]})
        ids = _search_candidates(searched, target_label, phenotype_label)
        result['provenance'].update(search_exchange_index=search_exchange['index'], search_raw_sha256=search_exchange['raw_sha256'])
        for field, query, kind in (('targets', target_label, 'target'), ('diseases', phenotype_label, 'disease')):
            result['candidates'][field] = [{'id': hit['id'], 'label': None, 'provenance': [
                _field(search_exchange, 'id', _pointer('result', 'structuredContent', query, index, 'id'), hit['id'])]}
                for index, hit in enumerate(searched[query]) if hit['type'] == kind]
        if not ids['targets'] or not ids['diseases']:
            result.update(status='needs_review', error_code='NO_MATCH'); return result
        schema, exchange = _tool(client, 'get_open_targets_graphql_schema',
                                 {'categories': copy.deepcopy(CONTRACT['schema_categories'])})
        fingerprint = sha256(schema['result'].encode()).hexdigest()
        _require(fingerprint == CONTRACT['graphql_schema_sha256'], 'SCHEMA_CHANGED')
        result['provenance'].update(graphql_schema_sha256=fingerprint, schema_exchange_index=exchange['index'])
        data, exchange = _query(client, LABEL_QUERY, ids, result)
        result['candidates'] = _label_candidates(data, ids, exchange)
        release, release_provenance = _release(data, exchange)
        result['provenance'].update(label_release_if_supplied=release, label_release_provenance=release_provenance)
        result['target'] = _select(result['candidates']['targets'], target_label, selected_target_id)
        result['phenotype'] = _select(result['candidates']['diseases'], phenotype_label, selected_phenotype_id)
        if result['target'] is None or result['phenotype'] is None:
            result.update(status='needs_review', error_code='AMBIGUOUS_MAPPING'); return result
        cursor = None
        for page_number in range(2):
            variables = {'target': result['target']['id'], 'disease': result['phenotype']['id'], 'size': 10, 'cursor': cursor}
            data, exchange = _query(client, EVIDENCE_QUERY, variables, result)
            rows, count, following, release, release_provenance = _page(data, exchange, result, cursor)
            result['records'].extend(rows)
            result['release_if_supplied'] = release; result['release_provenance'] = release_provenance
            result['pagination'].update(pages=page_number + 1, reported_total=count,
                returned=len(result['records']), next_cursor_present=following is not None)
            if following is None:
                complete = count == len(result['records'])
                result['pagination'].update(complete=complete, reason='COMPLETE' if complete else 'PAGINATION_INCOMPLETE')
                result.update(status=('complete' if count else 'empty') if complete else 'partial', complete=complete)
                if not complete: result['warnings'].append('PAGINATION_INCOMPLETE')
                break
            cursor = following
        else:
            result.update(status='partial')
            result['pagination']['reason'] = 'PAGE_LIMIT'; result['warnings'].append('PAGE_LIMIT')
    except (_Problem, MCPError) as error:
        code = error.code if error.code in ERROR_CODES else 'INVALID_RESPONSE'
        result.update(status='partial' if result['records'] else
                      'needs_review' if code in ('AMBIGUOUS_MAPPING', 'NO_MATCH') else
                      'schema_changed' if code == 'SCHEMA_CHANGED' else
                      'auth_required' if code == 'AUTH_REQUIRED' else 'unavailable', error_code=code)
        result['pagination'].update(complete=False, reason=code)
        result['warnings'].append(code)
    finally:
        try: client.finish()
        except MCPError as error:
            code = error.code if error.code in ERROR_CODES else 'INVALID_RESPONSE'
            result.update(status='partial' if result['records'] else 'unavailable', complete=False, error_code=code)
            result['pagination'].update(complete=False, reason=code)
            if code not in result['warnings']: result['warnings'].append(code)
        result['usage'].update(tool_calls=client.tool_calls, http_requests=client.http_requests)
        if client.exchanges: result['provenance']['retrieved_at'] = _last(client)['received_at']
    return result


class ReplayClient:
    """Offline exact transcript replay. Artifact corruption raises ValueError."""
    FIELDS = {'index', 'request', 'request_sha256', 'raw_response', 'raw_base64', 'raw_sha256',
        'parsed_response', 'parsed_sha256', 'status_code', 'content_type', 'received_at',
        'elapsed_ms', 'run_elapsed_ms', 'declared_bytes', 'raw_complete', 'error_code'}
    REJECTION_FIELDS = {'method', 'params', 'notification', 'request_sha256', 'error_code',
        'http_requests_before', 'tool_calls_before', 'redacted', 'state_before', 'run_elapsed_ms'}

    def __init__(self, exchanges, terminal_rejection=None):
        self._saved = copy.deepcopy(exchanges); self.exchanges = []
        self.http_requests = 0; self.tool_calls = 0; self._id = 0
        self.terminal_rejection = copy.deepcopy(terminal_rejection)
        self._rejection_consumed = False
        try:
            if type(exchanges) is not list or len(exchanges) > 9: raise ValueError()
            total = 0; rpc_id = 0; tool_calls = 0; prior_elapsed = 0
            for index, value in enumerate(exchanges, 1):
                if type(value) is not dict or set(value) != self.FIELDS or type(value['index']) is not int or value['index'] != index:
                    raise ValueError()
                request = value['request']
                if type(request) is not dict or request.get('jsonrpc') != '2.0' or request.get('method') not in ('initialize', 'notifications/initialized', 'tools/list', 'tools/call'):
                    raise ValueError()
                notification = request['method'] == 'notifications/initialized'
                if notification:
                    if set(request) != {'jsonrpc', 'method'}: raise ValueError()
                else:
                    rpc_id += 1
                    if set(request) != {'jsonrpc', 'id', 'method', 'params'} or type(request['id']) is not int or request['id'] != rpc_id:
                        raise ValueError()
                if request['method'] == 'tools/call':
                    tool_calls += 1
                    params = request['params']
                    if type(params) is not dict or set(params) != {'name', 'arguments'}: raise ValueError()
                    validate_tool_arguments(params['name'], params['arguments'])
                if tool_calls > 6 or digest(request) != value['request_sha256']: raise ValueError()
                raw64 = value['raw_base64']
                if type(raw64) is not str or len(raw64) > 1_398_104: raise ValueError()
                raw = base64.b64decode(raw64, validate=True); total += len(raw)
                if len(raw) > 1_048_576 or total > 4_194_304 or sha256(raw).hexdigest() != value['raw_sha256']: raise ValueError()
                try: text = raw.decode('utf-8')
                except UnicodeError: text = None
                if value['raw_response'] != text: raise ValueError()
                if type(value['raw_complete']) is not bool: raise ValueError()
                status = value['status_code']; code = value['error_code']
                if status is not None and (type(status) is not int or not 100 <= status <= 599): raise ValueError()
                if code is not None and code not in ERROR_CODES: raise ValueError()
                if code is None and (not value['raw_complete'] or status != (202 if notification else 200)): raise ValueError()
                if code == 'AUTH_REQUIRED' and status not in (401, 403): raise ValueError()
                if code == 'HTTP_ERROR' and (status is None or status in ((202 if notification else 200), 401, 403)): raise ValueError()
                if type(value['received_at']) is not str or len(value['received_at']) > 80 or datetime.fromisoformat(value['received_at'].replace('Z', '+00:00')).tzinfo is None:
                    raise ValueError()
                duration = value['elapsed_ms']
                if type(duration) not in (int, float) or not math.isfinite(duration) or duration < 0: raise ValueError()
                run_elapsed = value['run_elapsed_ms']
                if type(run_elapsed) not in (int, float) or not math.isfinite(run_elapsed) or run_elapsed < max(prior_elapsed, duration):
                    raise ValueError()
                prior_elapsed = run_elapsed
                declared = value['declared_bytes']
                if declared is not None and (type(declared) is not int or not 0 <= declared <= 9_999_999_999): raise ValueError()
                parsed = value['parsed_response']
                if value['parsed_sha256'] != (digest(parsed) if parsed is not None else None): raise ValueError()
                if value['raw_complete'] and status == (202 if notification else 200):
                    length_mismatch = declared is not None and declared != len(raw)
                    decoded = None; decode_error = None
                    try: decoded = decode_response(text, value['content_type'], None if notification else request['id'])
                    except MCPError as error: decode_error = error.code
                    if length_mismatch:
                        if code != 'PROTOCOL_ERROR' or parsed is not None: raise ValueError()
                    elif code == 'TIMEOUT':
                        # A fully received response can still miss the aggregate
                        # deadline while decoding or checking the final boundary.
                        if run_elapsed < 90_000 or parsed is not None and (decode_error or digest(parsed) != digest(decoded)): raise ValueError()
                    elif decode_error is not None:
                        if code != decode_error or parsed is not None: raise ValueError()
                    else:
                        if digest(parsed) != digest(decoded): raise ValueError()
                        if decoded is not None and 'error' in decoded:
                            if code != 'RPC_ERROR': raise ValueError()
                        elif code == 'PROTOCOL_ERROR':
                            # After wire parsing, only initialize contract checks
                            # can produce this specific transport error.
                            if request['method'] != 'initialize' or decoded is None: raise ValueError()
                            init = decoded['result']
                            invalid = (init.get('protocolVersion') != PROTOCOL or type(init.get('capabilities')) is not dict
                                or type(init['capabilities'].get('tools')) is not dict or type(init.get('serverInfo')) is not dict)
                            if not invalid: raise ValueError()
                        elif code is not None:
                            raise ValueError()
                elif parsed is not None or code == 'RPC_ERROR':
                    raise ValueError()
                if code is not None and index != len(exchanges): raise ValueError()
            if terminal_rejection is not None:
                rejection = terminal_rejection
                if type(rejection) is not dict or set(rejection) != self.REJECTION_FIELDS or rejection['redacted'] is not False:
                    raise ValueError()
                if (type(rejection['http_requests_before']) is not int or rejection['http_requests_before'] != len(exchanges)
                    or type(rejection['tool_calls_before']) is not int or rejection['tool_calls_before'] != tool_calls): raise ValueError()
                if exchanges and exchanges[-1]['error_code'] is not None: raise ValueError()
                intended = {key: rejection[key] for key in ('method', 'params', 'notification')}
                finalization = rejection['method'] is None
                if finalization:
                    if (rejection['params'] is not None or rejection['request_sha256'] is not None
                        or rejection['notification'] is not False or rejection['error_code'] != 'TIMEOUT'): raise ValueError()
                elif digest(intended) != rejection['request_sha256'] or type(rejection['notification']) is not bool: raise ValueError()
                elapsed = rejection['run_elapsed_ms']
                if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < prior_elapsed: raise ValueError()
                if rejection['error_code'] == 'TIMEOUT':
                    if elapsed < 90_000: raise ValueError()
                elif rejection['error_code'] == 'LIMIT_EXCEEDED':
                    if len(exchanges) < 9 and not (rejection['method'] == 'tools/call' and tool_calls >= 6): raise ValueError()
                else: raise ValueError()
                expected_state = 'open' if not exchanges else {'initialize': 'initialized', 'notifications/initialized': 'notified'}.get(exchanges[-1]['request']['method'], 'listed')
                if rejection['state_before'] != expected_state: raise ValueError()
        except (ValueError, TypeError, KeyError, OverflowError, MCPError):
            raise ValueError('Invalid M14 replay evidence') from None

    def rpc(self, method, params=None, *, notification=False):
        request = {'jsonrpc': '2.0', 'method': method}
        if not notification: request['id'] = self._id + 1
        if params is not None: request['params'] = copy.deepcopy(params)
        if self.http_requests >= len(self._saved):
            intended = {'method': method, 'params': params, 'notification': notification}
            rejection = self.terminal_rejection
            if (self._rejection_consumed or rejection is None or rejection['method'] is None
                or any(rejection[key] != value for key, value in intended.items())):
                raise ValueError('M14 replay is incomplete')
            self._rejection_consumed = True
            raise MCPError(rejection['error_code'])
        exchange = self._saved[self.http_requests]
        if exchange['request'] != request: raise ValueError('M14 replay request differs')
        self.http_requests += 1; self.tool_calls += method == 'tools/call'
        if not notification: self._id += 1
        self.exchanges.append(copy.deepcopy(exchange))
        if exchange['error_code'] is not None: raise MCPError(exchange['error_code'])
        parsed = exchange['parsed_response']
        return copy.deepcopy(parsed['result']) if parsed is not None else None

    def finish(self):
        """Consume only a finalization proof after its exact successful prefix."""
        if self.http_requests != len(self._saved):
            raise ValueError('M14 replay has unused exchanges')
        rejection = self.terminal_rejection
        if rejection is None or self._rejection_consumed: return
        if rejection['method'] is not None:
            raise ValueError('M14 replay has unused rejection')
        self._rejection_consumed = True
        raise MCPError('TIMEOUT')

    def assert_consumed(self):
        if self.http_requests != len(self._saved) or self.terminal_rejection is not None and not self._rejection_consumed:
            raise ValueError('M14 replay has unused exchanges')
