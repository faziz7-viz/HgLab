"""Explicit local Open Targets diagnostic. Existing evidence is replay-only.

No network or configuration is loaded on import. Offline replay reads only the
local workspace setting, without requiring provider credentials. Raw MCP
responses remain in an owner-only directory beneath this repository's .local.
"""
import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / '.local'
sys.path.insert(0, str(ROOT / 'services/api'))
from app.integrations.open_targets.contracts import (
    digest, MCPError, validate_label, validate_target_id, validate_phenotype_id,
)

MAX_FILE = 4 * 1024 * 1024
MAX_TOTAL = 20 * 1024 * 1024


def run_diagnostic(*args, **kwargs):
    from app.integrations.open_targets.service import run_diagnostic as run
    return run(*args, **kwargs)


def ReplayClient(exchanges, terminal_rejection=None):
    from app.integrations.open_targets.service import ReplayClient as Replay
    return Replay(exchanges, terminal_rejection=terminal_rejection)


class ArtifactError(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def strict_json(raw):
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result: raise ArtifactError('INVALID_ARTIFACT')
            result[key] = value
        return result
    try:
        return json.loads(raw, object_pairs_hook=pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(ArtifactError('INVALID_ARTIFACT')))
    except (ValueError, UnicodeError, RecursionError):
        raise ArtifactError('INVALID_ARTIFACT') from None


class RunStore:
    """Descriptor-relative bounded files: no traversal, symlink or FIFO reads."""
    def __init__(self, path, *, create=False):
        self.fd = self.parent_fd = None
        self.total_read = 0
        absolute = Path(os.path.abspath(path))
        if absolute.parent != Path(os.path.abspath(LOCAL)) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,80}', absolute.name):
            raise ArtifactError('INVALID_OUTPUT')
        self.path = absolute
        try:
            if create: LOCAL.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.parent_fd = os.open(LOCAL, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            if os.fstat(self.parent_fd).st_uid != os.getuid(): raise ArtifactError('INVALID_OUTPUT')
            if create:
                os.mkdir(absolute.name, mode=0o700, dir_fd=self.parent_fd)
                os.fsync(self.parent_fd)
            self.fd = os.open(absolute.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=self.parent_fd)
            info = os.fstat(self.fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o077: raise ArtifactError('INVALID_OUTPUT')
        except (OSError, ArtifactError):
            self.close(); raise ArtifactError('OUTPUT_UNAVAILABLE') from None

    def close(self):
        for field in ('fd', 'parent_fd'):
            value = getattr(self, field, None)
            if value is not None: os.close(value); setattr(self, field, None)

    def __enter__(self): return self
    def __exit__(self, *_): self.close()

    @staticmethod
    def name(value):
        if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,80}\.(json|raw)', value):
            raise ArtifactError('INVALID_ARTIFACT')
        return value

    def read_bytes(self, name, *, maximum=MAX_FILE):
        self.name(name)
        descriptor = None
        try:
            descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
            before = os.fstat(descriptor)
            if not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid() or before.st_mode & 0o077 or before.st_size > maximum:
                raise ArtifactError('INVALID_ARTIFACT')
            data = bytearray()
            while True:
                part = os.read(descriptor, min(65536, maximum + 1 - len(data)))
                if not part: break
                data.extend(part)
                if len(data) > maximum: raise ArtifactError('ARTIFACT_LIMIT')
            after = os.fstat(descriptor)
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise ArtifactError('ARTIFACT_CHANGED')
            self.total_read += len(data)
            if self.total_read > MAX_TOTAL: raise ArtifactError('ARTIFACT_LIMIT')
            return bytes(data)
        except OSError: raise ArtifactError('ARTIFACT_UNAVAILABLE') from None
        finally:
            if descriptor is not None: os.close(descriptor)

    def read(self, name, *, maximum=MAX_FILE):
        return strict_json(self.read_bytes(name, maximum=maximum))

    def write_bytes(self, name, raw, *, immutable=False):
        self.name(name)
        if not isinstance(raw, bytes) or len(raw) > MAX_FILE: raise ArtifactError('ARTIFACT_LIMIT')
        temp = None; descriptor = None
        try:
            if immutable:
                descriptor = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=self.fd)
            else:
                temp = '.write-' + uuid4().hex
                descriptor = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=self.fd)
            with os.fdopen(descriptor, 'wb') as output:
                descriptor = None
                output.write(raw); output.flush(); os.fsync(output.fileno())
            if temp:
                os.replace(temp, name, src_dir_fd=self.fd, dst_dir_fd=self.fd); temp = None
            os.fsync(self.fd)
        except OSError: raise ArtifactError('ARTIFACT_WRITE_FAILED') from None
        finally:
            if descriptor is not None: os.close(descriptor)
            if temp:
                try: os.unlink(temp, dir_fd=self.fd)
                except OSError: pass

    def write(self, name, value, *, immutable=False):
        try: raw = (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode()
        except (ValueError, TypeError, RecursionError): raise ArtifactError('INVALID_ARTIFACT') from None
        self.write_bytes(name, raw, immutable=immutable)


def wire_bytes(exchange):
    try:
        if 'raw_base64' in exchange:
            raw = base64.b64decode(exchange['raw_base64'], validate=True)
            if exchange.get('raw_response') is not None and raw.decode('utf-8') != exchange['raw_response']:
                raise ArtifactError('ARTIFACT_CHANGED')
        else: raw = exchange['raw_response'].encode('utf-8')
        if len(raw) > 1024 * 1024 or sha256(raw).hexdigest() != exchange['raw_sha256']:
            raise ArtifactError('ARTIFACT_CHANGED')
        return raw
    except (KeyError, ValueError, TypeError, UnicodeError): raise ArtifactError('INVALID_ARTIFACT') from None


def new_audit(request, workspace_id):
    return {'schema_version':'m14-local-audit-v1', 'id':str(uuid4()),
        'workspace_id':str(UUID(str(workspace_id))), 'started_at':now(),
        'request':request, 'status':'running', 'operations':[], 'events':[],
        'terminal_rejection':None,
        'human_approved':False, 'answer_enrichment_enabled':False,
        'cloud_trace_delivery':'not_applicable_standalone_local_diagnostic'}


def make_observer(store, audit):
    def observer(phase, event):
        if phase == 'rejected':
            if audit.get('terminal_rejection') is not None or type(event) is not dict:
                raise ArtifactError('INVALID_AUDIT')
            if len(json.dumps(event, allow_nan=False).encode()) > 40000:
                raise ArtifactError('INVALID_AUDIT')
            audit['terminal_rejection'] = event
            store.write('audit.json',audit)
            return
        index = event['index']
        if type(index) is not int or not 1 <= index <= 9: raise ArtifactError('INVALID_AUDIT')
        if phase == 'submitted':
            if index != len(audit['operations']) + 1 or event['request_sha256'] != digest(event['request']):
                raise ArtifactError('INVALID_AUDIT')
            audit['operations'].append({'index':index,'phase':'submitted','request':event['request'],
                'request_sha256':event['request_sha256'],'sent_at':event['sent_at']})
        elif phase == 'received':
            operation = audit['operations'][index - 1]
            if operation['phase'] != 'submitted' or operation['request'] != event['request'] or operation['request_sha256'] != event['request_sha256']:
                raise ArtifactError('INVALID_AUDIT')
            raw = wire_bytes(event)
            raw_name, exchange_name = f'response-{index:02d}.raw', f'exchange-{index:02d}.json'
            store.write_bytes(raw_name, raw, immutable=True)
            store.write(exchange_name, event, immutable=True)
            operation.update(phase='received', raw_artifact=raw_name, exchange_artifact=exchange_name,
                raw_sha256=sha256(raw).hexdigest(), exchange_sha256=digest(event))
        elif phase == 'failed':
            code = event.get('error_code', event.get('code'))
            if not isinstance(code,str) or not re.fullmatch(r'[A-Z_]{3,60}',code): raise ArtifactError('INVALID_AUDIT')
            if len(audit['events']) >= 9: raise ArtifactError('INVALID_AUDIT')
            audit['events'].append({'index':index,'error_code':code})
        else: raise ArtifactError('INVALID_AUDIT')
        store.write('audit.json',audit)
    return observer


def local_workspace_id():
    # Share the app's workspace defaults/env-file precedence without validating
    # unrelated database, model, graph or tracing credentials for offline use.
    from app.config import Settings
    from pydantic_settings import BaseSettings
    class WorkspaceSettings(BaseSettings):
        model_config = Settings.model_config
        workspace_id: UUID = Settings.model_fields['workspace_id'].default
    return WorkspaceSettings().workspace_id


def replay_saved(store, *, expected_workspace_id=None):
    audit = store.read('audit.json')
    if audit.get('schema_version') != 'm14-local-audit-v1' or audit.get('status') != 'completed':
        raise ArtifactError('INCOMPLETE_ATTEMPT')
    if audit.get('human_approved') is not False or audit.get('answer_enrichment_enabled') is not False:
        raise ArtifactError('INVALID_AUDIT')
    expected = local_workspace_id() if expected_workspace_id is None else UUID(str(expected_workspace_id))
    if UUID(audit['workspace_id']) != expected: raise ArtifactError('WRONG_WORKSPACE')
    UUID(audit['id'])
    result = store.read('result.json')
    if digest(result) != audit.get('result_sha256'): raise ArtifactError('ARTIFACT_CHANGED')
    operations = audit['operations']
    if (not isinstance(operations,list) or len(operations) > 9
        or not operations and audit.get('terminal_rejection') is None):
        raise ArtifactError('INVALID_AUDIT')
    exchanges = []
    for index, operation in enumerate(operations,1):
        if type(operation['index']) is not int or operation['index'] != index:
            raise ArtifactError('INVALID_AUDIT')
        if operation['request_sha256'] != digest(operation['request']):
            raise ArtifactError('ARTIFACT_CHANGED')
        if operation['phase'] == 'submitted':
            # A durable submitted intent may expire before egress. It is not an
            # HTTP exchange: accept only one trailing intent exactly bound to
            # the local timeout proof and the next request in this transcript.
            proof = audit.get('terminal_rejection')
            if (index != len(operations) or type(proof) is not dict
                or proof.get('error_code') != 'TIMEOUT' or proof.get('method') is None
                or proof.get('http_requests_before') != len(exchanges)
                or set(operation) != {'index','phase','request','request_sha256','sent_at'}):
                raise ArtifactError('INCOMPLETE_ATTEMPT')
            request = {'jsonrpc':'2.0','method':proof['method']}
            if not proof['notification']:
                request['id'] = 1 + sum('id' in value['request'] for value in exchanges)
            if proof['params'] is not None: request['params'] = proof['params']
            if operation['request'] != request or operation['request_sha256'] != digest(request):
                raise ArtifactError('ARTIFACT_CHANGED')
            stamp = operation['sent_at']
            if (type(stamp) is not str or len(stamp) > 80
                or datetime.fromisoformat(stamp.replace('Z','+00:00')).tzinfo is None):
                raise ArtifactError('INVALID_AUDIT')
            continue
        if operation['phase'] != 'received': raise ArtifactError('INCOMPLETE_ATTEMPT')
        if operation['exchange_artifact'] != f'exchange-{index:02d}.json' or operation['raw_artifact'] != f'response-{index:02d}.raw':
            raise ArtifactError('INVALID_AUDIT')
        exchange = store.read(operation['exchange_artifact'])
        raw = store.read_bytes(operation['raw_artifact'], maximum=1024*1024)
        if raw != wire_bytes(exchange) or sha256(raw).hexdigest() != operation['raw_sha256'] or digest(exchange) != operation['exchange_sha256']:
            raise ArtifactError('ARTIFACT_CHANGED')
        if operation['request'] != exchange['request'] or operation['request_sha256'] != digest(exchange['request']):
            raise ArtifactError('ARTIFACT_CHANGED')
        exchanges.append(exchange)
    client = ReplayClient(exchanges, audit.get('terminal_rejection'))
    replayed = run_diagnostic(client, **audit['request'])
    client.assert_consumed()
    if replayed != result: raise ArtifactError('ARTIFACT_CHANGED')
    return result


def summary(result):
    return {'status':result['status'], 'complete':result['complete'],
        'records':len(result.get('records',[])), 'usage':result.get('usage'),
        'answer_enrichment_enabled':False, 'human_approved':False}


def main(argv=None, *, client_factory=None, workspace_id=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--live',action='store_true')
    modes.add_argument('--replay',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--target',default='HSD17B13')
    parser.add_argument('--phenotype',default='non-alcoholic fatty liver')
    parser.add_argument('--target-id')
    parser.add_argument('--phenotype-id')
    args = parser.parse_args(argv)
    audit = store = None
    try:
        if not args.live:
            if not args.output.exists():
                print(json.dumps({'status':'not_started','code':'LIVE_OPT_IN_REQUIRED'})); return 2
            with RunStore(args.output) as store:
                if args.replay:
                    result = replay_saved(store, expected_workspace_id=workspace_id)
                    print(json.dumps({'replay':'passed',**summary(result)})); return 0
                saved = store.read('audit.json')
                if (saved.get('schema_version') != 'm14-local-audit-v1'
                    or saved.get('status') not in ('running','completed','failed')
                    or type(saved.get('operations')) is not list or len(saved['operations']) > 9):
                    raise ArtifactError('INVALID_AUDIT')
                print(json.dumps({'status':saved.get('status'),'operations':len(saved.get('operations',[])),
                    'network_calls':0,'instruction':'Use --replay to verify completed saved evidence.'})); return 0
        request = {'target_label':args.target,'phenotype_label':args.phenotype,
            'selected_target_id':args.target_id,'selected_phenotype_id':args.phenotype_id}
        validate_label(args.target); validate_label(args.phenotype)
        if args.target_id is not None: validate_target_id(args.target_id)
        if args.phenotype_id is not None: validate_phenotype_id(args.phenotype_id)
        if workspace_id is None:
            from app.config import Settings
            workspace_id = Settings().workspace_id
        with RunStore(args.output,create=True) as store:
            audit = new_audit(request,workspace_id); store.write('audit.json',audit)
            if client_factory is None:
                from app.integrations.open_targets.client import MCPClient
                client_factory = MCPClient
            try:
                with client_factory(observer=make_observer(store,audit)) as client:
                    result = run_diagnostic(client,**request)
                store.write('result.json',result,immutable=True)
                audit.update(status='completed',finished_at=now(),result_sha256=digest(result))
                store.write('audit.json',audit)
                replayed = replay_saved(store, expected_workspace_id=workspace_id)
                print(json.dumps({'replay':'passed',**summary(replayed)}))
                return 0 if result['status'] in ('complete','empty','partial','needs_review') else 1
            except (Exception,KeyboardInterrupt) as error:
                code = error.code if isinstance(error,MCPError) else 'INTERRUPTED' if isinstance(error,KeyboardInterrupt) else 'INTERNAL_ERROR'
                audit.update(status='failed',finished_at=now(),error_code=code)
                store.write('audit.json',audit)
                print(json.dumps({'status':'failed','code':code,'new_attempt_automatically_started':False})); return 1
    except (Exception,KeyboardInterrupt):
        print(json.dumps({'status':'failed','code':'ARTIFACT_OR_REQUEST_REJECTED','network_retry':False})); return 1


if __name__ == '__main__':
    raise SystemExit(main())
