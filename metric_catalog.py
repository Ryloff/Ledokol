"""Validated metric catalog and local multilingual embeddings stored in pgvector."""
import json
import logging
import os
import re
from functools import lru_cache
from pathlib import Path

import psycopg
from metric_sql import ALLOWED_SQL

MODEL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
DIMENSIONS = 384
SEED = Path(__file__).with_name('metrics.seed.json')
log = logging.getLogger(__name__)


def validated_metrics(records):
    result = {}
    for row in records:
        if not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', row['id']) or row['id'] in result:
            raise ValueError('Invalid or duplicate metric ID')
        if row['sql'] not in ALLOWED_SQL:
            raise ValueError('Metric SQL has not been approved by the server')
        for field in ('name', 'unit', 'pattern', 'description', 'example'):
            if not isinstance(row[field], str) or not 1 <= len(row[field]) <= 2000:
                raise ValueError('Invalid metric metadata')
        re.compile(row['pattern'])
        result[row['id']] = tuple(row[k] for k in ('name', 'unit', 'pattern', 'sql', 'description', 'example'))
    if not result:
        raise ValueError('Empty metric catalog')
    return result


def load_metrics():
    source = os.environ.get('BI_METRICS_SOURCE', 'file')
    if source == 'file':  # Bootstrap and compatibility with the original local installation.
        return validated_metrics(json.loads(SEED.read_text(encoding='utf-8')))
    if source != 'postgres':
        raise ValueError('BI_METRICS_SOURCE must be file or postgres')
    with psycopg.connect(os.environ['BI_DATABASE_URL'], connect_timeout=5) as db:
        db.read_only = True
        rows = db.execute('SELECT metadata FROM catalog.metrics ORDER BY ordinal').fetchall()
    return validated_metrics([r[0] for r in rows])


@lru_cache(maxsize=1)
def encoder():
    from fastembed import TextEmbedding
    return TextEmbedding(model_name=MODEL, cache_dir=os.environ.get('BI_EMBEDDING_CACHE', '.local/models'), threads=2)


def vector_text(vector):
    return '[' + ','.join(str(float(v)) for v in vector) + ']'


def search_metrics(question, limit=3):
    """Return candidates, never permission to execute a model-provided SQL statement."""
    if os.environ.get('BI_METRICS_SOURCE', 'file') != 'postgres':
        return []
    if not 1 <= limit <= 10:
        raise ValueError('Search limit must be between 1 and 10')
    embedding = next(iter(encoder().query_embed(question)))
    with psycopg.connect(os.environ['BI_DATABASE_URL'], connect_timeout=5,
                        options='-c statement_timeout=5000') as db:
        db.read_only = True
        rows = db.execute('''SELECT metadata, 1 - (embedding <=> %s::vector) AS similarity
            FROM catalog.metrics WHERE embedding_model = %s
            ORDER BY embedding <=> %s::vector, ordinal LIMIT %s''',
            (vector_text(embedding), MODEL, vector_text(embedding), limit)).fetchall()
    return [dict(id=r['id'], name=r['name'], description=r['description'], similarity=float(score))
            for r, score in rows]


def candidate_hints(question):
    try:
        return search_metrics(question)
    except Exception:
        log.warning('Vector search unavailable; using validated full metric catalog', exc_info=False)
        return []


def seed_vector_catalog():
    records = json.loads(SEED.read_text(encoding='utf-8'))
    validated_metrics(records)
    texts = [". ".join([r["name"], *r.get("synonyms", []), r["description"], r["example"]]) for r in records]
    vectors = list(encoder().passage_embed(texts))
    with psycopg.connect(os.environ['BI_BOOTSTRAP_DATABASE_URL']) as db:
        db.execute('CREATE EXTENSION IF NOT EXISTS vector')
        db.execute('CREATE SCHEMA IF NOT EXISTS catalog')
        db.execute('''CREATE TABLE IF NOT EXISTS catalog.metrics (
            id text PRIMARY KEY, ordinal integer NOT NULL, metadata jsonb NOT NULL,
            embedding vector(384) NOT NULL, embedding_model text NOT NULL)''')
        from psycopg.types.json import Jsonb
        for i, (row, embedding) in enumerate(zip(records, vectors)):
            db.execute('''INSERT INTO catalog.metrics VALUES (%s, %s, %s, %s::vector, %s)
                ON CONFLICT (id) DO UPDATE SET ordinal=excluded.ordinal, metadata=excluded.metadata,
                embedding=excluded.embedding, embedding_model=excluded.embedding_model''',
                (row['id'], i, Jsonb(row), vector_text(embedding), MODEL))
        # Ten metrics use exact nearest-neighbour search; ANN index is unnecessary.
        db.execute('GRANT USAGE ON SCHEMA catalog TO bi_app')
        db.execute('GRANT SELECT ON catalog.metrics TO bi_app')
    print(f'Vector catalog ready: {len(records)} metrics, {MODEL}, {DIMENSIONS} dimensions')


if __name__ == '__main__':
    seed_vector_catalog()
