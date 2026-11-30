"""Validate the configured dense index; creation requires an explicit --create.

Run from services/api: uv run python ../../scripts/m05_index.py [--create]
Credentials come only from local settings, never command arguments. This command
does not replace indexes, change billing plans, or send research text.
"""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services' / 'api'))

from pydantic import ValidationError

from app.config import Settings
from app.retrieval.providers import PineconeIndex, RetrievalError


def main(argv=None):
    parser = argparse.ArgumentParser(description='Read-only dense index validation by default.')
    parser.add_argument('--create', action='store_true', help='Explicitly request a new Starter-compatible managed AWS us-east-1 dense index.')
    args = parser.parse_args(argv)
    try:
        index = PineconeIndex(Settings())
        if args.create:
            index.create_index()
            print('Index creation requested. Run this command without --create to check readiness.')
        else:
            index.validate_index()
            print('Configured dense index is compatible and ready.')
    except RetrievalError as error:
        print(f'Index setup failed: {error.code}', file=sys.stderr)
        return 1
    except ValidationError:
        print('Index setup failed: local_configuration_invalid', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
