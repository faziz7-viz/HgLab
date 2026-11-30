"""Local lifecycle safety tests; no database processes or external services."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def helper():
    path = Path(__file__).resolve().parents[3] / 'scripts/local_neo4j.py'
    assert path.is_file(), 'project-local Neo4j lifecycle helper is missing'
    spec = importlib.util.spec_from_file_location('local_neo4j', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def instance(helper, tmp_path, monkeypatch):
    (tmp_path / '.env').write_text('DATABASE_URL=keep-me\nOTHER_SETTING=unchanged')
    instance = helper.LocalNeo4j(tmp_path)
    monkeypatch.setattr(instance, 'command_env', lambda: {})
    return instance


def test_fresh_setup_appends_private_env_and_isolates_files(instance, monkeypatch):
    calls = []
    monkeypatch.setattr(instance, 'run', lambda *args, **kwargs: calls.append((args, kwargs)))
    instance.prepare()
    settings = instance.read_settings()
    assert settings['NEO4J_PASSWORD']
    assert settings['NEO4J_URI'] == 'bolt://127.0.0.1:17687'
    assert settings['NEO4J_ENABLED'] == 'true'
    assert instance.env.read_text().startswith('DATABASE_URL=keep-me\nOTHER_SETTING=unchanged\n')
    assert instance.env.stat().st_mode & 0o777 == 0o600
    assert instance.base.stat().st_mode & 0o777 == 0o700
    config = instance.conf.read_text()
    assert 'server.bolt.listen_address=127.0.0.1:17687' in config
    assert 'server.http.listen_address=127.0.0.1:17474' in config
    assert 'server.https.enabled=false' in config
    assert 'dbms.usage_report.enabled=false' in config
    assert 'dbms.fleet_manager.enabled=false' in config
    assert 'server.fleet_discovery.enabled=false' in config
    assert settings['NEO4J_PASSWORD'] not in repr(calls)
    assert not list(instance.base.glob('*password*'))


def test_repeat_setup_preserves_password_env_and_data(instance, monkeypatch):
    monkeypatch.setattr(instance, 'run', lambda *args, **kwargs: '')
    instance.prepare()
    old = instance.env.read_bytes()
    sentinel = instance.base / 'data' / 'retained'
    sentinel.write_text('existing graph')
    monkeypatch.setattr(instance, 'run', lambda *args, **kwargs: pytest.fail('must not reset authentication'))
    instance.prepare()
    assert instance.env.read_bytes() == old
    assert sentinel.read_text() == 'existing graph'


@pytest.mark.parametrize('existing', ['NEO4J_URI=bolt://elsewhere:7687\n', 'NEO4J_ENABLED=false\n'])
def test_existing_neo4j_settings_are_never_overwritten(instance, existing):
    instance.env.write_text(existing)
    with pytest.raises(RuntimeError):
        instance.prepare()
    assert instance.env.read_text() == existing
    assert not instance.base.exists()


def test_unowned_directory_is_never_adopted(instance):
    instance.base.mkdir(parents=True)
    sentinel = instance.base / 'data'
    sentinel.write_text('unowned')
    with pytest.raises(RuntimeError):
        instance.prepare()
    assert sentinel.read_text() == 'unowned'


def test_changed_configuration_refuses_start(instance, monkeypatch):
    monkeypatch.setattr(instance, 'run', lambda *args, **kwargs: '')
    instance.prepare()
    instance.conf.write_text(instance.conf.read_text() + '\nserver.default_listen_address=0.0.0.0\n')
    with pytest.raises(RuntimeError):
        instance.start()


def test_pid_for_another_process_cannot_be_stopped(instance, monkeypatch):
    monkeypatch.setattr(instance, 'run', lambda *args, **kwargs: '')
    instance.prepare()
    (instance.base / 'run' / 'neo4j.pid').write_text('12345')
    monkeypatch.setattr(instance, 'process_args', lambda pid: ['unrelated-process'])
    with pytest.raises(RuntimeError):
        instance.stop()


def test_symlinked_private_data_is_refused(instance, monkeypatch, tmp_path):
    monkeypatch.setattr(instance, 'run', lambda *args, **kwargs: '')
    instance.prepare()
    data = instance.base / 'data'
    data.rmdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    data.symlink_to(outside, target_is_directory=True)
    with pytest.raises(RuntimeError):
        instance.prepare()


def test_failed_admin_command_never_emits_credentials(helper, instance, monkeypatch, capsys):
    monkeypatch.setattr(instance, 'binary', lambda name: Path('/fake') / name)
    monkeypatch.setattr(instance, 'command_env', lambda: {})
    monkeypatch.setattr(helper.subprocess, 'run', lambda *a, **kw: SimpleNamespace(returncode=1, stdout='private-value', stderr='private-value'))
    with pytest.raises(RuntimeError) as caught:
        instance.run('neo4j-admin', ['dbms', 'set-initial-password', '@/private/file'])
    assert 'private-value' not in str(caught.value)
    assert capsys.readouterr().out == ''


def test_initialization_failure_preserves_env_and_removes_password_file(instance, monkeypatch):
    old = instance.env.read_bytes()
    def fail(*args, **kwargs):
        raise RuntimeError('initialization failed')
    monkeypatch.setattr(instance, 'run', fail)
    with pytest.raises(RuntimeError):
        instance.prepare()
    assert instance.env.read_bytes() == old
    assert not (instance.base / 'initial-password.args').exists()
    assert not instance.marker.exists()


def test_lifecycle_controls_only_its_validated_process(helper, instance, monkeypatch):
    pidfile = instance.base / 'run' / 'neo4j.pid'
    actions = []
    def command(name, args):
        if name == 'neo4j-admin':
            return ''
        if args == ['start']:
            actions.append('start')
            pidfile.write_text('54321')
        elif args == ['stop']:
            actions.append('stop')
            pidfile.unlink()
        else:
            pytest.fail('unexpected external command')
        return ''
    monkeypatch.setattr(instance, 'run', command)
    monkeypatch.setattr(instance, 'process_args', lambda pid: ['java', 'org.neo4j.server.Neo4jCommunity', '--config-dir=' + str(instance.conf.parent)])
    monkeypatch.setattr(instance, 'ports_available', lambda: None)
    class Connection:
        def __enter__(self): return self
        def __exit__(self, *args): return False
    monkeypatch.setattr(helper.socket, 'create_connection', lambda *a, **k: Connection())
    assert instance.running() is False
    instance.start()
    instance.start()
    assert instance.running() is True
    instance.stop()
    instance.stop()
    assert instance.running() is False
    assert actions == ['start', 'stop']


def test_mismatched_env_never_controls_project_process(instance, monkeypatch):
    monkeypatch.setattr(instance, 'run', lambda *args, **kwargs: '')
    instance.prepare()
    prior = instance.env.read_text()
    instance.env.write_text(prior.replace('bolt://127.0.0.1:17687', 'bolt://remote.example:7687'))
    with pytest.raises(RuntimeError):
        instance.start()
    with pytest.raises(RuntimeError):
        instance.stop()
    assert 'bolt://remote.example:7687' in instance.env.read_text()


def test_daemon_launch_detaches_from_invoking_shell(helper, instance, monkeypatch):
    options = []
    monkeypatch.setattr(instance, 'binary', lambda name: Path('/fake') / name)
    def launcher(*args, **kwargs):
        options.append(kwargs)
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(helper.subprocess, 'run', launcher)
    instance.run('neo4j', ['start'])
    assert options[0].get('start_new_session') is True
    assert options[0].get('umask') == 0o077


def test_recently_closed_socket_does_not_block_restart(helper):
    # Model Neo4j's listener leaving accepted sockets in TIME_WAIT after stop.
    with helper.socket.socket() as listener:
        listener.setsockopt(helper.socket.SOL_SOCKET, helper.socket.SO_REUSEADDR, 1)
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
        listener.listen()
        with helper.socket.create_connection(('127.0.0.1', port)) as client:
            accepted, _ = listener.accept()
            accepted.close()
            client.recv(1)
    helper.LocalNeo4j.ports_available((port,))


def test_live_listener_is_never_treated_as_available(helper):
    with helper.socket.socket() as listener:
        listener.setsockopt(helper.socket.SOL_SOCKET, helper.socket.SO_REUSEADDR, 1)
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        with pytest.raises(RuntimeError):
            helper.LocalNeo4j.ports_available((listener.getsockname()[1],))


@pytest.mark.parametrize('entrypoint,config_suffix', [
    ('org.neo4j.server.Neo4jCommunity', '-backup'),
    ('org.neo4j.server.Neo4jCommunityUnrelated', ''),
])
def test_process_identity_requires_exact_config_and_entrypoint(instance, monkeypatch, entrypoint, config_suffix):
    monkeypatch.setattr(instance, 'run', lambda *a, **k: '')
    instance.prepare()
    (instance.base / 'run' / 'neo4j.pid').write_text('12345')
    command = ['java', entrypoint, f'--config-dir={instance.conf.parent}{config_suffix}']
    monkeypatch.setattr(instance, 'process_args', lambda pid: command)
    commands = []
    monkeypatch.setattr(instance, 'run', lambda *a, **k: commands.append(a))
    with pytest.raises(RuntimeError):
        instance.stop()
    assert commands == []


@pytest.mark.parametrize('action', ['running', 'stop'])
@pytest.mark.parametrize('relocated_tree', [True, False])
def test_every_control_path_refuses_symlinked_local_ancestor(instance, monkeypatch, action, relocated_tree):
    monkeypatch.setattr(instance, 'run', lambda *a, **k: '')
    instance.prepare()
    (instance.base / 'run' / 'neo4j.pid').write_text('12345')
    local = instance.base.parent
    relocated = instance.root / 'relocated-local'
    local.rename(relocated)
    local.symlink_to(relocated if relocated_tree else instance.root / 'missing-local', target_is_directory=True)
    monkeypatch.setattr(instance, 'process_args', lambda pid: ['java', 'org.neo4j.server.Neo4jCommunity', f'--config-dir={instance.conf.parent}'])
    commands = []
    monkeypatch.setattr(instance, 'run', lambda *a, **k: commands.append(a))
    with pytest.raises(RuntimeError):
        getattr(instance, action)()
    assert commands == []


def test_kernel_argument_decode_preserves_spaces_and_excludes_environment(helper):
    data = (4).to_bytes(4, helper.sys.byteorder, signed=True)
    data += (b'/opt/java\0\0\0java\0org.neo4j.server.Neo4jCommunity\0'
             b'--config-dir=/project with spaces/.local/neo4j/conf\0\0'
             b'PRIVATE_ENV=must-not-be-returned\0')
    assert helper.LocalNeo4j.decode_process_args(data) == [
        'java', 'org.neo4j.server.Neo4jCommunity',
        '--config-dir=/project with spaces/.local/neo4j/conf', '',
    ]


@pytest.mark.parametrize('raw', [b'', b'\x01\x00\x00\x00unterminated',
                                b'\x01\x00\x00\x00/executable\0\0unterminated'])
def test_incomplete_kernel_argument_data_is_refused(helper, raw):
    with pytest.raises(RuntimeError):
        helper.LocalNeo4j.decode_process_args(raw)


@pytest.mark.parametrize('split_config', [False, True])
def test_exact_process_arguments_accept_workspace_spaces(helper, tmp_path, split_config):
    instance = helper.LocalNeo4j(tmp_path / 'project with spaces')
    args = ['/opt/java/bin/java', '-cp', '/library with spaces/*',
            '-Dfile.encoding=UTF-8', '-Xmx512m', 'org.neo4j.server.Neo4jCommunity']
    args += (['--config-dir', str(instance.conf.parent)] if split_config
             else ['--config-dir=' + str(instance.conf.parent)])
    assert instance.owns_process_args(args) is True


@pytest.mark.parametrize('kind', ['duplicate_config', 'config_in_property', 'entrypoint_in_classpath',
                                 'entrypoint_after_another_main', 'class_named_jar'])
def test_process_identity_ignores_decoy_arguments(instance, kind):
    main = 'org.neo4j.server.Neo4jCommunity'
    config = '--config-dir=' + str(instance.conf.parent)
    args = {
        'duplicate_config': ['java', main, config, config],
        'config_in_property': ['java', '-Ddecoy=' + config, main, '--config-dir=/different'],
        'entrypoint_in_classpath': ['java', '-cp', main, 'UnrelatedMain', config],
        'entrypoint_after_another_main': ['java', 'UnrelatedMain', main, config],
        'class_named_jar': ['java', '-jar', main, config],
    }[kind]
    assert instance.owns_process_args(args) is False
