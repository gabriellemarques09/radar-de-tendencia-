"""Backend de armazenamento: PostgreSQL em producao; SQLite apenas localmente."""
import os
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATABASE_URL = os.getenv('DATABASE_URL', '').strip()
POSTGRES = bool(DATABASE_URL)

class PgCursor:
    def __init__(self, cursor, lastrowid=None):
        self.cursor = cursor
        self.lastrowid = lastrowid
        self.rowcount = cursor.rowcount
    def fetchone(self): return self.cursor.fetchone()
    def fetchall(self): return self.cursor.fetchall()

class PgConnection:
    def __init__(self):
        import psycopg
        from psycopg.rows import dict_row
        self.db = psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=12)
    def __enter__(self):
        self.db.__enter__()
        return self
    def __exit__(self, *args):
        return self.db.__exit__(*args)
    def execute(self, query, params=()):
        query = query.replace('?', '%s')
        if re.search(r'\bINSERT\s+OR\s+IGNORE\s+INTO\b', query, re.I):
            query = re.sub(r'\bINSERT\s+OR\s+IGNORE\s+INTO\b', 'INSERT INTO', query, flags=re.I)
            query += ' ON CONFLICT DO NOTHING'
        insert = bool(re.match(r'\s*INSERT\s+INTO\s+', query, re.I))
        # Existing code reads lastrowid from INSERT; Postgres needs RETURNING.
        if insert and 'RETURNING' not in query.upper() and 'ON CONFLICT' not in query.upper():
            query += ' RETURNING id'
        cur = self.db.execute(query, params)
        last_id = None
        if insert and 'RETURNING id' in query:
            record = cur.fetchone()
            if record: last_id = record['id']
        return PgCursor(cur, last_id)
    def executescript(self, script):
        # DDL scripts contain no semicolons inside quoted strings.
        for statement in script.split(';'):
            if statement.strip(): self.db.execute(statement)

def conn():
    if POSTGRES:
        return PgConnection()
    db = sqlite3.connect(os.getenv('RADAR_DB', str(ROOT / 'radar.sqlite3')), timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db

def initialize():
    if POSTGRES:
        with conn() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS themes(id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE, category TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '', sensitive INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS daily_rankings(day TEXT NOT NULL, theme_id BIGINT NOT NULL REFERENCES themes(id), position INTEGER NOT NULL CHECK(position BETWEEN 1 AND 10), mentions INTEGER NOT NULL DEFAULT 0 CHECK(mentions>=0), growth DOUBLE PRECISION, score DOUBLE PRECISION, finalized INTEGER NOT NULL DEFAULT 0, updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(day,theme_id), UNIQUE(day,position));
            CREATE TABLE IF NOT EXISTS references_manual(id BIGSERIAL PRIMARY KEY, theme_id BIGINT NOT NULL REFERENCES themes(id), day TEXT NOT NULL, brand TEXT NOT NULL, platform TEXT NOT NULL, description TEXT NOT NULL, url TEXT NOT NULL, created_by TEXT NOT NULL, created_by_email TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS posts(id BIGSERIAL PRIMARY KEY, theme_id BIGINT NOT NULL REFERENCES themes(id), day TEXT NOT NULL, platform TEXT NOT NULL, author TEXT, description TEXT, url TEXT, engagement INTEGER, source TEXT);
            CREATE TABLE IF NOT EXISTS audit_log(id BIGSERIAL PRIMARY KEY, action TEXT NOT NULL, reference_id BIGINT, actor_name TEXT NOT NULL, actor_email TEXT NOT NULL, details TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS news_articles(id BIGSERIAL PRIMARY KEY, url_key TEXT UNIQUE NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', source TEXT NOT NULL, published_at TEXT NOT NULL, collected_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS collection_runs(id BIGSERIAL PRIMARY KEY, started_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP, finished_at TIMESTAMPTZ, articles_new INTEGER NOT NULL DEFAULT 0, sources_ok INTEGER NOT NULL DEFAULT 0, sources_failed INTEGER NOT NULL DEFAULT 0, errors TEXT NOT NULL DEFAULT '');
            CREATE INDEX IF NOT EXISTS idx_news_published ON news_articles(published_at);
            ''')
            # API REST do Supabase nao e utilizada. RLS habilitado para todas as tabelas;
            # nenhuma policy publica. Backend usa conexao Postgres privada.
            for table in ('themes','daily_rankings','references_manual','posts','audit_log','news_articles','collection_runs'):
                c.execute(f'ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY')
    else:
        with conn() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS themes(id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '', sensitive INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS daily_rankings(day TEXT NOT NULL, theme_id INTEGER NOT NULL REFERENCES themes(id), position INTEGER NOT NULL CHECK(position BETWEEN 1 AND 10), mentions INTEGER NOT NULL DEFAULT 0 CHECK(mentions>=0), growth REAL, score REAL, finalized INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(day,theme_id), UNIQUE(day,position));
            CREATE TABLE IF NOT EXISTS references_manual(id INTEGER PRIMARY KEY, theme_id INTEGER NOT NULL REFERENCES themes(id), day TEXT NOT NULL, brand TEXT NOT NULL, platform TEXT NOT NULL, description TEXT NOT NULL, url TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY, theme_id INTEGER NOT NULL REFERENCES themes(id), day TEXT NOT NULL, platform TEXT NOT NULL, author TEXT, description TEXT, url TEXT, engagement INTEGER, source TEXT);
            CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY, action TEXT NOT NULL, reference_id INTEGER, actor_name TEXT NOT NULL, actor_email TEXT NOT NULL, details TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            ''')
            cols={r['name'] for r in c.execute('PRAGMA table_info(references_manual)')}
            if 'created_by_email' not in cols: c.execute('ALTER TABLE references_manual ADD COLUMN created_by_email TEXT')
