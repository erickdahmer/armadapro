import os
import sqlite3
import uuid
from datetime import datetime, timezone

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None
    RealDictCursor = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SQLITE_PATH = os.environ.get('SQLITE_PATH', os.path.join(BASE_DIR, 'armadapro_local.db'))


def now_iso():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def new_uuid():
    return str(uuid.uuid4())


def get_database_url():
    url = (os.environ.get('DATABASE_URL') or '').strip()
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    return url


def is_postgres():
    return bool(get_database_url()) and psycopg2 is not None


def _adaptar_sql(query):
    if not is_postgres():
        return query
    return query.replace('?', '%s')


class DBConnectionWrapper:
    def __init__(self, raw_conn, pg=False):
        self._conn = raw_conn
        self._pg = pg

    def execute(self, query, params=()):
        sql = _adaptar_sql(query)
        sql_upper = sql.strip().upper()
        is_insert = self._pg and sql_upper.startswith('INSERT INTO')
        if is_insert and 'RETURNING' not in sql_upper:
            sql = f"{sql.rstrip().rstrip(';')} RETURNING id"
        cur = self._conn.cursor(cursor_factory=RealDictCursor) if self._pg else self._conn.cursor()
        try:
            cur.execute(sql, params)
        except Exception:
            self._conn.rollback()
            if self._pg and is_insert:
                sql_sem_ret = sql.rsplit(' RETURNING id', 1)[0]
                cur.execute(sql_sem_ret, params)
            else:
                raise
        return cur

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


def get_db():
    if is_postgres():
        raw = psycopg2.connect(get_database_url(), connect_timeout=10)
        return DBConnectionWrapper(raw, pg=True)
    raw = sqlite3.connect(SQLITE_PATH)
    raw.row_factory = sqlite3.Row
    raw.execute('PRAGMA foreign_keys = ON')
    return DBConnectionWrapper(raw, pg=False)


def init_db():
    conn = get_db()
    pg = is_postgres()
    pk = 'SERIAL PRIMARY KEY' if pg else 'INTEGER PRIMARY KEY AUTOINCREMENT'
    bool_true = 'TRUE' if pg else '1'
    bool_false = 'FALSE' if pg else '0'

    try:
        conn.execute(f'''
            CREATE TABLE IF NOT EXISTS usuarios (
                id {pk},
                uuid TEXT UNIQUE NOT NULL,
                nome TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                senha_hash TEXT NOT NULL,
                perfil TEXT NOT NULL DEFAULT 'admin',
                ativo BOOLEAN NOT NULL DEFAULT {bool_true},
                updated_at TEXT NOT NULL,
                synced BOOLEAN NOT NULL DEFAULT {bool_false}
            )
        ''')

        conn.execute(f'''
            CREATE TABLE IF NOT EXISTS rodeios (
                id {pk},
                uuid TEXT UNIQUE NOT NULL,
                nome TEXT NOT NULL,
                tipo_rodeio TEXT NOT NULL DEFAULT 'Rodeio Crioulo',
                parque TEXT,
                cidade TEXT,
                uf TEXT DEFAULT 'RS',
                data_inicio TEXT,
                data_fim TEXT,
                observacoes_regulamento TEXT,
                status TEXT NOT NULL DEFAULT 'em_andamento',
                updated_at TEXT NOT NULL,
                synced BOOLEAN NOT NULL DEFAULT {bool_false}
            )
        ''')

        conn.execute(f'''
            CREATE TABLE IF NOT EXISTS modalidades (
                id {pk},
                uuid TEXT UNIQUE NOT NULL,
                rodeio_uuid TEXT NOT NULL,
                nome TEXT NOT NULL,
                integrantes_por_equipe INTEGER NOT NULL DEFAULT 2,
                valor_inscricao REAL NOT NULL DEFAULT 0,
                armadas_classificatoria INTEGER NOT NULL DEFAULT 4,
                voltas_mata_mata INTEGER NOT NULL DEFAULT 2,
                criterio_desempate TEXT NOT NULL DEFAULT 'armadas_seguidas',
                ativa BOOLEAN NOT NULL DEFAULT {bool_true},
                updated_at TEXT NOT NULL,
                synced BOOLEAN NOT NULL DEFAULT {bool_false}
            )
        ''')

        conn.execute(f'''
            CREATE TABLE IF NOT EXISTS regras_forca (
                id {pk},
                uuid TEXT UNIQUE NOT NULL,
                modalidade_uuid TEXT NOT NULL,
                nome_forca TEXT NOT NULL,
                ordem_forca INTEGER NOT NULL DEFAULT 1,
                armadas_min INTEGER NOT NULL,
                armadas_max INTEGER NOT NULL,
                voltas_mata_mata INTEGER,
                premiacao_descricao TEXT,
                updated_at TEXT NOT NULL,
                synced BOOLEAN NOT NULL DEFAULT {bool_false}
            )
        ''')

        conn.execute(f'''
            CREATE TABLE IF NOT EXISTS competidores (
                id {pk},
                uuid TEXT UNIQUE NOT NULL,
                nome TEXT NOT NULL,
                apelido TEXT,
                documento TEXT,
                cidade TEXT,
                ctg_piquete TEXT,
                telefone TEXT,
                updated_at TEXT NOT NULL,
                synced BOOLEAN NOT NULL DEFAULT {bool_false}
            )
        ''')

        conn.execute(f'''
            CREATE TABLE IF NOT EXISTS inscricoes (
                id {pk},
                uuid TEXT UNIQUE NOT NULL,
                rodeio_uuid TEXT NOT NULL,
                modalidade_uuid TEXT NOT NULL,
                numero_ordem INTEGER NOT NULL,
                nome_equipe TEXT NOT NULL,
                integrantes_json TEXT NOT NULL,
                valor_pago REAL NOT NULL DEFAULT 0,
                status_pagamento TEXT NOT NULL DEFAULT 'pendente',
                forma_pagamento TEXT,
                forca_classificada TEXT,
                status_competicao TEXT NOT NULL DEFAULT 'inscrito',
                updated_at TEXT NOT NULL,
                synced BOOLEAN NOT NULL DEFAULT {bool_false}
            )
        ''')

        conn.execute(f'''
            CREATE TABLE IF NOT EXISTS mangueira_chamadas (
                id {pk},
                uuid TEXT UNIQUE NOT NULL,
                rodeio_uuid TEXT NOT NULL,
                modalidade_uuid TEXT NOT NULL,
                inscricao_uuid TEXT NOT NULL,
                fase TEXT NOT NULL DEFAULT 'classificatoria',
                forca_nome TEXT,
                volta_numero INTEGER NOT NULL DEFAULT 1,
                ordem_chamada INTEGER NOT NULL,
                status_mangueira TEXT NOT NULL DEFAULT 'aguardando',
                updated_at TEXT NOT NULL,
                synced BOOLEAN NOT NULL DEFAULT {bool_false}
            )
        ''')

        conn.execute(f'''
            CREATE TABLE IF NOT EXISTS armadas (
                id {pk},
                uuid TEXT UNIQUE NOT NULL,
                rodeio_uuid TEXT NOT NULL,
                modalidade_uuid TEXT NOT NULL,
                inscricao_uuid TEXT NOT NULL,
                competidor_nome TEXT,
                fase TEXT NOT NULL DEFAULT 'classificatoria',
                volta_numero INTEGER NOT NULL DEFAULT 1,
                armada_numero INTEGER NOT NULL DEFAULT 1,
                resultado TEXT NOT NULL,
                observacao TEXT,
                operador_nome TEXT,
                updated_at TEXT NOT NULL,
                synced BOOLEAN NOT NULL DEFAULT {bool_false}
            )
        ''')

        conn.execute(f'''
            CREATE TABLE IF NOT EXISTS sync_log (
                id {pk},
                direcao TEXT NOT NULL,
                registros_enviados INTEGER NOT NULL DEFAULT 0,
                registros_recebidos INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                detalhe TEXT,
                executado_em TEXT NOT NULL
            )
        ''')

        if pg:
            for tbl in (
                'usuarios',
                'rodeios',
                'modalidades',
                'regras_forca',
                'competidores',
                'inscricoes',
                'mangueira_chamadas',
                'armadas',
                'sync_log',
            ):
                seq_name = f"{tbl}_id_seq"
                conn.execute(f"CREATE SEQUENCE IF NOT EXISTS {seq_name}")
                conn.execute(
                    f"ALTER TABLE {tbl} ALTER COLUMN id SET DEFAULT nextval('{seq_name}')"
                )
                conn.execute(f"ALTER SEQUENCE {seq_name} OWNED BY {tbl}.id")
                conn.execute(
                    f"SELECT setval('{seq_name}', COALESCE((SELECT MAX(id) FROM {tbl}), 1), true)"
                )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()