"""Manage only this project's private Neo4j Community instance (Homebrew Java 21)."""
import argparse
import ctypes
import errno
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


class LocalNeo4j:
    """Refuse unknown state rather than adopt an installation or reset its data."""

    fixed_settings = {
        'NEO4J_ENABLED': 'true',
        'NEO4J_URI': 'bolt://127.0.0.1:17687',
        'NEO4J_USERNAME': 'neo4j',
        'NEO4J_DATABASE': 'neo4j',
    }
    directories = ('conf', 'data', 'logs', 'run', 'plugins', 'import', 'certificates', 'licenses')

    def __init__(self, root=ROOT):
        self.root = Path(root).resolve()
        self.base = self.root / '.local' / 'neo4j'
        self.env = self.root / '.env'
        self.conf = self.base / 'conf' / 'neo4j.conf'
        self.marker = self.base / '.project-owner'

    def binary(self, name):
        for prefix in ('/opt/homebrew', '/usr/local'):
            path = Path(prefix) / 'opt' / 'neo4j' / 'libexec' / 'bin' / name
            if path.is_file():
                return path
        raise RuntimeError('Neo4j Community tools missing. Install with brew install neo4j.')

    def command_env(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith('NEO4J_') and key not in ('JAVA_HOME', 'JAVA_OPTS', 'JDK_JAVA_OPTIONS', 'JAVA_TOOL_OPTIONS', '_JAVA_OPTIONS')}
        for prefix in ('/opt/homebrew', '/usr/local'):
            java_home = Path(prefix) / 'opt' / 'openjdk@21' / 'libexec' / 'openjdk.jdk' / 'Contents' / 'Home'
            if (java_home / 'bin' / 'java').is_file():
                env.update(JAVA_HOME=str(java_home), NEO4J_HOME=str(self.binary('neo4j').parents[1]), NEO4J_CONF=str(self.conf.parent))
                return env
        raise RuntimeError('Homebrew openjdk@21 is missing; no system Java settings changed.')

    def run(self, name, args):
        result = subprocess.run([str(self.binary(name)), *args], env=self.command_env(), capture_output=True, text=True, start_new_session=True, umask=0o077)
        if result.returncode:
            raise RuntimeError('Neo4j command failed. Inspect private .local/neo4j/logs locally; credentials suppressed.')
        return result.stdout

    def config_text(self):
        lines = [f'server.directories.{key}={self.base / key}' for key in self.directories if key not in ('conf', 'certificates')]
        lines += [
            'server.default_listen_address=127.0.0.1',
            'server.default_advertised_address=127.0.0.1',
            'server.bolt.enabled=true',
            'server.bolt.listen_address=127.0.0.1:17687',
            'server.bolt.advertised_address=127.0.0.1:17687',
            'server.http.enabled=true',
            'server.http.listen_address=127.0.0.1:17474',
            'server.http.advertised_address=127.0.0.1:17474',
            'server.https.enabled=false',
            'dbms.security.auth_enabled=true',
            'dbms.usage_report.enabled=false',
            'server.bolt.telemetry.enabled=false',
            'dbms.fleet_manager.enabled=false',
            'server.fleet_discovery.enabled=false',
            'server.memory.heap.initial_size=256m',
            'server.memory.heap.max_size=512m',
            'server.memory.pagecache.size=256m',
        ]
        return '\n'.join(lines) + '\n'

    def read_settings(self):
        if self.env.is_symlink():
            raise RuntimeError('Symlinked .env refused; existing configuration left unchanged.')
        values = {}
        if self.env.exists():
            for line in self.env.read_text().splitlines():
                line = line.strip()
                if line.startswith('export '):
                    line = line[7:].lstrip()
                key, sep, value = line.partition('=')
                key = key.strip()
                if sep and key.startswith('NEO4J_'):
                    if key in values:
                        raise RuntimeError('Duplicate Neo4j settings refused; .env left unchanged.')
                    values[key] = value.strip()
        return values

    def validate_paths(self):
        paths = [self.base.parent, self.base, self.marker, self.conf, *[self.base / key for key in self.directories]]
        if any(path.is_symlink() for path in paths):
            raise RuntimeError('Symlinked Neo4j state refused; existing files left unchanged.')

    def validate_owned(self):
        self.validate_paths()
        if not self.marker.is_file() or self.marker.read_text() != str(self.root) + '\n':
            raise RuntimeError('Existing Neo4j directory is not owned by this helper; left unchanged.')
        if not self.conf.is_file() or self.conf.read_text() != self.config_text():
            raise RuntimeError('Project Neo4j configuration differs; left unchanged for manual review.')
        values = self.read_settings()
        if any(values.get(key) != value for key, value in self.fixed_settings.items()) or not values.get('NEO4J_PASSWORD'):
            raise RuntimeError('Existing .env does not match project Neo4j; credentials and data left unchanged.')

    @staticmethod
    def private_write(path, text):
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(text)

    def prepare(self):
        self.validate_paths()
        if self.base.exists() or self.base.is_symlink():
            self.validate_owned()
            return
        if self.read_settings():
            raise RuntimeError('Existing Neo4j settings found; .env left unchanged. This helper will not adopt another instance.')
        # Validate all prerequisites before creating private state.
        self.command_env()
        password = secrets.token_urlsafe(32)
        self.base.mkdir(parents=True, mode=0o700)
        for directory in self.directories:
            (self.base / directory).mkdir(mode=0o700)
        self.private_write(self.conf, self.config_text())
        password_file = self.base / 'initial-password.args'
        self.private_write(password_file, password + '\n')
        try:
            # Neo4j's picocli @argument-file support keeps credentials off argv.
            self.run('neo4j-admin', ['dbms', 'set-initial-password', '@' + str(password_file)])
        finally:
            password_file.unlink(missing_ok=True)
        # Append only; never rewrite the pre-existing local stack settings.
        prior = self.env.read_bytes() if self.env.exists() else b''
        suffix = ('' if not prior or prior.endswith(b'\n') else '\n')
        settings = {**self.fixed_settings, 'NEO4J_PASSWORD': password}
        suffix += ''.join(f'{key}={value}\n' for key, value in settings.items())
        descriptor = os.open(self.env, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(suffix)
        self.private_write(self.marker, str(self.root) + '\n')

    @staticmethod
    def decode_process_args(data):
        """Decode macOS KERN_PROCARGS2, stopping before environment entries."""
        width = ctypes.sizeof(ctypes.c_int)
        if len(data) < width:
            raise RuntimeError('Process argument data is incomplete; no processes changed.')
        count = int.from_bytes(data[:width], sys.byteorder, signed=True)
        executable_end = data.find(b'\0', width)
        if count < 1 or executable_end == -1:
            raise RuntimeError('Process argument data is invalid; no processes changed.')
        offset = executable_end + 1
        while offset < len(data) and data[offset] == 0:
            offset += 1
        args = []
        for _ in range(count):
            end = data.find(b'\0', offset)
            if end == -1:
                raise RuntimeError('Process argument data is incomplete; no processes changed.')
            args.append(os.fsdecode(data[offset:end]))
            offset = end + 1
        return args

    def process_args(self, pid):
        # ps flattens argv, losing boundaries for paths such as "Week2 RAG project".
        # Read the kernel's actual argv and never log its environment payload.
        if sys.platform != 'darwin':
            raise RuntimeError('Exact process ownership inspection requires macOS; no processes changed.')
        libc = ctypes.CDLL(None, use_errno=True)
        sysctl = libc.sysctl
        sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p,
                          ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
        sysctl.restype = ctypes.c_int
        argmax = ctypes.c_int()
        size = ctypes.c_size_t(ctypes.sizeof(argmax))
        if sysctl((ctypes.c_int * 2)(1, 8), 2, ctypes.byref(argmax), ctypes.byref(size), None, 0):
            raise RuntimeError('Cannot inspect process arguments; no processes changed.')
        if argmax.value <= 0:
            raise RuntimeError('Invalid process argument limit; no processes changed.')
        buffer = ctypes.create_string_buffer(argmax.value)
        size = ctypes.c_size_t(len(buffer))
        if sysctl((ctypes.c_int * 3)(1, 49, pid), 3, buffer, ctypes.byref(size), None, 0):
            if ctypes.get_errno() == errno.ESRCH:
                return []
            raise RuntimeError('Cannot inspect process arguments; no processes changed.')
        return self.decode_process_args(buffer.raw[:size.value])

    def owns_process_args(self, args):
        if not args or Path(args[0]).name != 'java':
            return False
        tokens = iter(args[1:])
        for token in tokens:
            if token in ('-cp', '-classpath', '--class-path'):
                if next(tokens, None) is None:
                    return False
            elif token.startswith(('-D', '-X', '--class-path=', '--add-opens=',
                                   '--add-exports=', '--enable-native-access=')):
                continue
            else:
                if token != 'org.neo4j.server.Neo4jCommunity':
                    return False
                break
        else:
            return False
        configs = []
        for token in tokens:
            if token == '--config-dir':
                configs.append(next(tokens, None))
            elif token.startswith('--config-dir='):
                configs.append(token.partition('=')[2])
        return configs == [str(self.conf.parent)]

    def running(self):
        self.validate_paths()
        if not self.base.exists():
            return False
        self.validate_owned()
        pidfile = self.base / 'run' / 'neo4j.pid'
        if pidfile.is_symlink():
            raise RuntimeError('Symlinked Neo4j PID refused.')
        if not pidfile.exists():
            return False
        try:
            pid = int(pidfile.read_text().strip())
        except ValueError:
            raise RuntimeError('Invalid project Neo4j PID; no processes changed.') from None
        if pid <= 1:
            raise RuntimeError('Invalid project Neo4j PID; no processes changed.')
        args = self.process_args(pid)
        if not args:
            return False
        if not self.owns_process_args(args):
            raise RuntimeError('Project PID belongs to another process; no processes changed.')
        return True

    @staticmethod
    def ports_available(ports=(17687, 17474)):
        for port in ports:
            with socket.socket() as check:
                # Permit restart after closed connections enter TIME_WAIT;
                # an active listener still prevents this bind.
                check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    check.bind(('127.0.0.1', port))
                except OSError:
                    raise RuntimeError('Project Neo4j port is already in use; existing service left unchanged.') from None

    def start(self):
        if not self.base.exists():
            self.ports_available()
        self.prepare()
        if not self.running():
            self.ports_available()
            self.run('neo4j', ['start'])
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if not self.running():
                raise RuntimeError('Project Neo4j did not remain running; inspect its private logs.')
            try:
                with socket.create_connection(('127.0.0.1', 17687), timeout=1):
                    return
            except OSError:
                time.sleep(0.5)
        raise RuntimeError('Project Neo4j readiness timed out; inspect its private logs.')

    def stop(self):
        if self.running():
            self.run('neo4j', ['stop'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['start', 'stop', 'status'])
    action = parser.parse_args().action
    instance = LocalNeo4j()
    os.umask(0o077)
    try:
        if action == 'start':
            instance.start()
            print('Project Neo4j ready at 127.0.0.1:17687; private settings in ignored .env.')
        elif action == 'stop':
            instance.stop()
            print('Project Neo4j stopped; data retained.')
        else:
            print('Project Neo4j is running.' if instance.running() else 'Project Neo4j is stopped.')
    except (RuntimeError, OSError, ValueError) as error:
        # Never emit raw exceptions, command output, or environment values.
        print(str(error) if isinstance(error, RuntimeError) else 'Local Neo4j action failed; configuration values suppressed.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
