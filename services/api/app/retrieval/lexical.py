"""Pinned PostgreSQL full-text projection; scores are ts_rank_cd, never BM25."""
import re
import unicodedata

from psycopg.types.json import Jsonb

from .filters import compile_sql, project_metadata
from .service import digest

LEXICAL_CONFIG = {
    'version': 'm06-lexical-v1', 'english_config': 'english',
    'identifier_config': 'simple', 'ranking': 'ts_rank_cd+exact-identifiers',
}
LEXICAL_CONFIG_HASH = digest(LEXICAL_CONFIG)
_HGVS_PREFIX = re.compile(r'(?:(?:[A-Za-z]{1,8}_?\d+(?:\.\d+)?):)?[cgmnrp]\.', re.IGNORECASE)
_GENE = re.compile(r'[A-Za-z][A-Za-z0-9]*')
_HYPHEN = re.compile(r'[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+')
_ATOM = re.compile(r'[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*')


def _identifier_atoms(text):
    """Scan HGVS atoms with balanced internal punctuation before ordinary tokens."""
    position = 0
    while position < len(text):
        prefix = _HGVS_PREFIX.match(text, position)
        if prefix:
            end = prefix.end()
            brackets = []
            while end < len(text):
                char = text[end]
                if char.isspace() or (not brackets and char in ',;/!?\"\'“”‘’:{}'):
                    break
                if char in '([':
                    brackets.append(')' if char == '(' else ']')
                elif char in ')]':
                    if not brackets or brackets[-1] != char:
                        break
                    brackets.pop()
                end += 1
            atom = text[position:end].rstrip('.')
            if not brackets and len(atom) > prefix.end() - position:
                yield atom, True
            position = end
            continue
        ordinary = _ATOM.match(text, position)
        if ordinary:
            yield ordinary.group(), False
            position = ordinary.end()
        else:
            position += 1


def identifiers(text, *, query=False):
    """Extract whole identifiers while retaining internal HGVS punctuation.

    Ordinary prose is deliberately absent from the exact-token path. The simple
    and English vectors still handle that text, including case-insensitive words.
    """
    normalized = ''.join('-' if unicodedata.category(char) == 'Pd' else char for char in text)
    found = set()
    for atom, hgvs in _identifier_atoms(normalized):
        if not 1 <= len(atom) <= 128:
            continue
        gene = bool(_GENE.fullmatch(atom)) and (atom.isupper() or (atom[0].isupper() and any(char.isdigit() for char in atom)))
        if re.fullmatch(r'rs\d+', atom, re.IGNORECASE) or hgvs or _HYPHEN.fullmatch(atom) or gene:
            found.add(atom.casefold())
    return sorted(found)[:32] if query else sorted(found)


def projection(item):
    chunk = item['chunk']
    title = item['member']['title']
    section = ' '.join(chunk['section_path'])
    body = chunk['text']
    result = {'chunk_id': chunk['id'], 'title': title, 'section': section, 'body': body,
              'metadata': project_metadata(item), 'identifiers': identifiers(' '.join((title, section, body)))}
    return {**result, 'projection_hash': digest({'version': LEXICAL_CONFIG['version'], **result})}


class LexicalIndex:
    def __init__(self, store):
        self.store = store

    def build(self, snapshot_id, items):
        with self.store.connect() as connection:
            for item in items:
                row = projection(item)
                connection.execute(
                    'INSERT INTO hybrid_lexical_rows(snapshot_id,workspace_id,chunk_id,title,section,body,metadata,identifiers,projection_hash) '
                    'VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                    (snapshot_id, self.store._workspace, row['chunk_id'], row['title'], row['section'], row['body'],
                     Jsonb(row['metadata']), row['identifiers'], row['projection_hash']),
                )

    def reconcile(self, snapshot_id, items):
        expected = {item['chunk']['id']: projection(item) for item in items}
        with self.store.connect() as connection:
            rows = connection.execute(
                "SELECT chunk_id,title,section,body,metadata,identifiers,projection_hash,"
                "english=(setweight(to_tsvector('english',title),'A') || setweight(to_tsvector('english',section),'B') || "
                "setweight(to_tsvector('english',body),'D')) AND simple=to_tsvector('simple',title || ' ' || section || ' ' || body) AS vectors_match "
                'FROM hybrid_lexical_rows WHERE workspace_id=%s AND snapshot_id=%s',
                (self.store._workspace, snapshot_id),
            ).fetchall()
        if {str(row['chunk_id']) for row in rows} != set(expected):
            return False
        for row in rows:
            actual = {key: value for key, value in row.items() if key != 'vectors_match'}
            actual['chunk_id'] = str(actual['chunk_id'])
            if not row['vectors_match'] or actual != expected[actual['chunk_id']]:
                return False
        return True

    def eligible_ids(self, snapshot_id, spec):
        predicate, parameters = compile_sql(spec)
        with self.store.connect() as connection:
            rows = connection.execute(
                'SELECT chunk_id FROM hybrid_lexical_rows WHERE workspace_id=%s AND snapshot_id=%s AND ' + predicate + ' ORDER BY chunk_id',
                [self.store._workspace, snapshot_id, *parameters],
            ).fetchall()
        return [str(row['chunk_id']) for row in rows]

    def search(self, snapshot_id, question, chunk_ids, limit):
        if not chunk_ids:
            return []
        tokens = identifiers(question, query=True)
        with self.store.connect() as connection:
            rows = connection.execute(
                "WITH q AS (SELECT websearch_to_tsquery('english',%s) AS en,websearch_to_tsquery('simple',%s) AS simple) "
                'SELECT chunk_id,ts_rank_cd(english,q.en)::double precision AS score,'
                'ts_rank_cd(hybrid_lexical_rows.simple,q.simple) AS simple_score,'
                '(SELECT count(*) FROM unnest(%s::text[]) token WHERE token=ANY(identifiers)) AS exact_match_count '
                'FROM hybrid_lexical_rows CROSS JOIN q WHERE workspace_id=%s AND snapshot_id=%s AND chunk_id=ANY(%s::uuid[]) '
                'AND (english @@ q.en OR hybrid_lexical_rows.simple @@ q.simple OR identifiers && %s::text[]) '
                'ORDER BY exact_match_count DESC,score DESC,simple_score DESC,chunk_id LIMIT %s',
                (question, question, tokens, self.store._workspace, snapshot_id, chunk_ids, tokens, limit),
            ).fetchall()
        return [{'chunk_id': str(row['chunk_id']), 'rank': rank, 'score': row['score'], 'exact_match_count': row['exact_match_count']}
                for rank, row in enumerate(rows, 1)]
