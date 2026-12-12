import base64
import os
import re
import sqlite3
import sys
from pathlib import Path

import psycopg2
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
API_DIR = REPO_ROOT / "api"

# Mantém api/ no sys.path para os imports internos da API sem colidir com controlador.main
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

API_KEY_TESTE = "chave-teste-api-offline"
os.environ.setdefault("API_KEY", API_KEY_TESTE)

SCHEMA_SQLITE_API = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tipos_medicao (
    id_tipo_medicao INTEGER PRIMARY KEY CHECK (id_tipo_medicao > 0),
    nome TEXT NOT NULL UNIQUE CHECK (LENGTH(TRIM(nome)) > 0),
    unidade TEXT NOT NULL CHECK (LENGTH(TRIM(unidade)) > 0),
    limiar_alerta REAL NOT NULL CHECK (
        TYPEOF(limiar_alerta) IN ('integer', 'real')
        AND limiar_alerta = limiar_alerta
        AND ABS(limiar_alerta) < 1e309
    ),
    permite_negativo INTEGER NOT NULL CHECK (permite_negativo IN (0, 1))
);

INSERT OR IGNORE INTO tipos_medicao (id_tipo_medicao, nome, unidade, limiar_alerta, permite_negativo) VALUES
    (1, 'Temperatura', '°C', 75.0, 1),
    (2, 'Fluxo_Veiculos', 'veiculos', 50.0, 0),
    (3, 'Fluxo_Pedestres', 'pedestres', 30.0, 0);

CREATE TABLE IF NOT EXISTS tipos_sensores (
    id_tipo_sensor INTEGER PRIMARY KEY CHECK (id_tipo_sensor > 0),
    nome TEXT NOT NULL UNIQUE CHECK (LENGTH(TRIM(nome)) > 0),
    id_tipo_medicao INTEGER NOT NULL,
    FOREIGN KEY (id_tipo_medicao) REFERENCES tipos_medicao(id_tipo_medicao)
        ON DELETE RESTRICT
);

INSERT OR IGNORE INTO tipos_sensores (id_tipo_sensor, nome, id_tipo_medicao) VALUES
    (1, 'Camera_Veiculos', 2),
    (2, 'Camera_Pedestres', 3),
    (3, 'Sensor_Temperatura', 1);

CREATE TABLE IF NOT EXISTS estados_operacao (
    id_estado_operacao INTEGER PRIMARY KEY CHECK (id_estado_operacao > 0),
    nome TEXT NOT NULL UNIQUE CHECK (LENGTH(TRIM(nome)) > 0),
    operante INTEGER NOT NULL CHECK (operante IN (0, 1))
);

INSERT OR IGNORE INTO estados_operacao (id_estado_operacao, nome, operante) VALUES
    (1, 'Ativo', 1),
    (2, 'Manutencao', 0),
    (3, 'Falha', 0);

CREATE TABLE IF NOT EXISTS perfis_usuario (
    id_perfil INTEGER PRIMARY KEY CHECK (id_perfil > 0),
    nome TEXT NOT NULL UNIQUE CHECK (LENGTH(TRIM(nome)) > 0),
    exige_cruzamento INTEGER NOT NULL CHECK (exige_cruzamento IN (0, 1))
);

INSERT OR IGNORE INTO perfis_usuario (id_perfil, nome, exige_cruzamento) VALUES
    (1, 'admin', 0),
    (2, 'operador', 0),
    (3, 'provisionador', 0),
    (4, 'controlador', 1);

CREATE TABLE IF NOT EXISTS cruzamentos (
    id_cruzamento INTEGER PRIMARY KEY CHECK (id_cruzamento > 0),
    via_principal TEXT NOT NULL CHECK (LENGTH(TRIM(via_principal)) > 0),
    via_transversal TEXT NOT NULL CHECK (LENGTH(TRIM(via_transversal)) > 0),
    tempo_ciclo INTEGER NOT NULL CHECK (tempo_ciclo BETWEEN 15 AND 180),
    CHECK (LOWER(TRIM(via_principal)) <> LOWER(TRIM(via_transversal)))
);

CREATE TABLE IF NOT EXISTS sensores (
    id_sensor INTEGER PRIMARY KEY CHECK (id_sensor > 0),
    id_cruzamento INTEGER NOT NULL,
    id_tipo_sensor INTEGER NOT NULL,
    id_estado_operacao INTEGER NOT NULL,
    FOREIGN KEY (id_cruzamento) REFERENCES cruzamentos(id_cruzamento)
        ON DELETE RESTRICT,
    FOREIGN KEY (id_tipo_sensor) REFERENCES tipos_sensores(id_tipo_sensor)
        ON DELETE RESTRICT,
    FOREIGN KEY (id_estado_operacao) REFERENCES estados_operacao(id_estado_operacao)
        ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS leituras (
    id_leitura INTEGER PRIMARY KEY AUTOINCREMENT CHECK (id_leitura > 0),
    id_sensor INTEGER NOT NULL,
    valor REAL NOT NULL CHECK (
        TYPEOF(valor) IN ('integer', 'real')
        AND valor = valor
        AND ABS(valor) < 1e309
    ),
    timestamp TEXT NOT NULL CHECK (
        timestamp GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]'
        AND datetime(timestamp) IS NOT NULL
        AND datetime(timestamp) = timestamp
    ),
    FOREIGN KEY (id_sensor) REFERENCES sensores(id_sensor)
        ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS usuarios (
    login TEXT PRIMARY KEY CHECK (
        LENGTH(TRIM(login)) > 0
        AND login = TRIM(login)
        AND INSTR(login, ':') = 0
        AND INSTR(login, '/') = 0
        AND NOT (login GLOB '*[' || char(1) || '-' || char(31) || char(127) || ']*')
        AND INSTR(login, char(0)) = 0
    ),
    senha_hash TEXT NOT NULL CHECK (LENGTH(TRIM(senha_hash)) > 0),
    id_perfil INTEGER NOT NULL,
    id_cruzamento INTEGER UNIQUE CHECK (id_cruzamento IS NULL OR id_cruzamento > 0),
    FOREIGN KEY (id_perfil) REFERENCES perfis_usuario(id_perfil)
        ON DELETE RESTRICT,
    FOREIGN KEY (id_cruzamento) REFERENCES cruzamentos(id_cruzamento)
        ON DELETE CASCADE
);

CREATE TRIGGER IF NOT EXISTS trg_validar_valor_leitura_insert
BEFORE INSERT ON leituras
FOR EACH ROW
WHEN NEW.valor < 0
    AND EXISTS (
        SELECT 1
        FROM sensores AS s
        JOIN tipos_sensores AS ts
            ON s.id_tipo_sensor = ts.id_tipo_sensor
        JOIN tipos_medicao AS tm
            ON ts.id_tipo_medicao = tm.id_tipo_medicao
        WHERE s.id_sensor = NEW.id_sensor
          AND tm.permite_negativo = 0
    )
BEGIN
    SELECT RAISE(ABORT, 'Valor negativo não permitido para este tipo de medição');
END;

CREATE TRIGGER IF NOT EXISTS trg_validar_valor_leitura_update
BEFORE UPDATE OF id_sensor, valor ON leituras
FOR EACH ROW
WHEN NEW.valor < 0
    AND EXISTS (
        SELECT 1
        FROM sensores AS s
        JOIN tipos_sensores AS ts
            ON s.id_tipo_sensor = ts.id_tipo_sensor
        JOIN tipos_medicao AS tm
            ON ts.id_tipo_medicao = tm.id_tipo_medicao
        WHERE s.id_sensor = NEW.id_sensor
          AND tm.permite_negativo = 0
    )
BEGIN
    SELECT RAISE(ABORT, 'Valor negativo não permitido para este tipo de medição');
END;

CREATE TRIGGER IF NOT EXISTS trg_bloquear_mudanca_tipo_sensor_com_leituras
BEFORE UPDATE OF id_tipo_sensor, id_cruzamento ON sensores
FOR EACH ROW
WHEN (
    (
        NEW.id_tipo_sensor IS NOT NULL
        AND NEW.id_tipo_sensor <> OLD.id_tipo_sensor
        AND EXISTS (SELECT 1 FROM tipos_sensores WHERE id_tipo_sensor = NEW.id_tipo_sensor)
    )
    OR (
        NEW.id_cruzamento IS NOT NULL
        AND NEW.id_cruzamento <> OLD.id_cruzamento
        AND EXISTS (SELECT 1 FROM cruzamentos WHERE id_cruzamento = NEW.id_cruzamento)
    )
)
    AND EXISTS (SELECT 1 FROM leituras WHERE id_sensor = OLD.id_sensor)
BEGIN
    SELECT RAISE(ABORT, 'Não é possível alterar tipo_sensor ou id_cruzamento de sensor com leituras vinculadas');
END;

CREATE TRIGGER IF NOT EXISTS trg_validar_usuario_perfil_cruzamento_insert
BEFORE INSERT ON usuarios
FOR EACH ROW
WHEN EXISTS (
    SELECT 1
    FROM perfis_usuario AS p
    WHERE p.id_perfil = NEW.id_perfil
      AND (
          (p.exige_cruzamento = 1 AND (NEW.id_cruzamento IS NULL OR NEW.id_cruzamento <= 0))
          OR (p.exige_cruzamento = 0 AND NEW.id_cruzamento IS NOT NULL)
      )
)
BEGIN
    SELECT RAISE(ABORT, 'Relação entre perfil e id_cruzamento inválida');
END;

CREATE TRIGGER IF NOT EXISTS trg_validar_usuario_perfil_cruzamento_update
BEFORE UPDATE OF id_perfil, id_cruzamento ON usuarios
FOR EACH ROW
WHEN EXISTS (
    SELECT 1
    FROM perfis_usuario AS p
    WHERE p.id_perfil = NEW.id_perfil
      AND (
          (p.exige_cruzamento = 1 AND (NEW.id_cruzamento IS NULL OR NEW.id_cruzamento <= 0))
          OR (p.exige_cruzamento = 0 AND NEW.id_cruzamento IS NOT NULL)
      )
)
BEGIN
    SELECT RAISE(ABORT, 'Relação entre perfil e id_cruzamento inválida');
END;
"""


class _FakeIntegrityError(psycopg2.IntegrityError):
    def __init__(self, mensagem, pgcode=None):
        super().__init__(mensagem)
        self._pgcode = pgcode

    @property
    def pgcode(self):
        return self._pgcode


def _mapear_pgcode_sqlite(erro):
    nome = getattr(erro, "sqlite_errorname", "") or ""
    if nome in ("SQLITE_CONSTRAINT_PRIMARYKEY", "SQLITE_CONSTRAINT_UNIQUE"):
        return "23505"
    if nome == "SQLITE_CONSTRAINT_FOREIGNKEY":
        return "23503"
    if nome == "SQLITE_CONSTRAINT_NOTNULL":
        return "23502"
    if nome in ("SQLITE_CONSTRAINT_CHECK", "SQLITE_CONSTRAINT_TRIGGER"):
        return "23514"
    msg = str(erro)
    if "UNIQUE" in msg or "PRIMARY KEY" in msg:
        return "23505"
    if "FOREIGN KEY" in msg:
        return "23503"
    if "NOT NULL" in msg:
        return "23502"
    return "23514"


def _traduzir_sql_postgres_para_sqlite(sql):
    texto = sql.strip()
    upper = texto.upper()
    if upper.startswith(("SELECT SETVAL(", "SELECT PG_ADVISORY_XACT_LOCK(", "SELECT PG_ADVISORY_XACT_LOCK_SHARED(")):
        return "SELECT 1"
    texto = texto.replace("%s", "?")
    texto = re.sub(r"\bILIKE\b", "LIKE", texto, flags=re.IGNORECASE)
    texto = re.sub(r"\bFOR\s+SHARE(?:\s+OF\s+\w+)?\b", "", texto, flags=re.IGNORECASE)
    texto = re.sub(r"\bLEAST\(", "MIN(", texto, flags=re.IGNORECASE)
    texto = re.sub(r"\bGREATEST\(", "MAX(", texto, flags=re.IGNORECASE)
    texto = texto.replace("::numeric", "").replace("::double precision", "")
    texto = re.sub(
        r"TO_CHAR\(\s*([^,]+?)\s*,\s*'YYYY-MM-DD HH24:MI:SS'\s*\)",
        r"\1",
        texto,
        flags=re.IGNORECASE,
    )
    return texto


class FakeCursor:
    def __init__(self, conn_sqlite, cursor_factory=None):
        self._cursor = conn_sqlite.cursor()
        self._dict_mode = cursor_factory is not None

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc, _tb):
        self.close()

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def execute(self, sql, params=None):
        query = _traduzir_sql_postgres_para_sqlite(sql)
        try:
            if query == "SELECT 1" and ("setval" in sql.lower() or "pg_advisory_xact_lock" in sql.lower()):
                self._cursor.execute(query)
            elif params is None:
                self._cursor.execute(query)
            else:
                self._cursor.execute(query, params)
        except sqlite3.IntegrityError as erro:
            raise _FakeIntegrityError(str(erro), pgcode=_mapear_pgcode_sqlite(erro)) from erro

    def fetchone(self):
        row = self._cursor.fetchone()
        if row is None:
            return None
        return dict(row) if self._dict_mode else tuple(row)

    def fetchall(self):
        rows = self._cursor.fetchall()
        if self._dict_mode:
            return [dict(r) for r in rows]
        return [tuple(r) for r in rows]

    def close(self):
        self._cursor.close()


class FakeConn:
    def __init__(self):
        self._sqlite = sqlite3.connect(":memory:", check_same_thread=False)
        self._sqlite.row_factory = sqlite3.Row
        self._sqlite.execute("PRAGMA foreign_keys = ON")
        self._sqlite.executescript(SCHEMA_SQLITE_API)
        self._sqlite.execute("PRAGMA foreign_keys = ON")
        self.closed = False

    def cursor(self, cursor_factory=None):
        return FakeCursor(self._sqlite, cursor_factory=cursor_factory)

    def commit(self):
        self._sqlite.commit()

    def rollback(self):
        self._sqlite.rollback()

    def close(self):
        if not self.closed:
            self._sqlite.close()
            self.closed = True


def auth_headers(login, senha, api_key=API_KEY_TESTE):
    token = base64.b64encode(f"{login}:{senha}".encode("utf-8")).decode("ascii")
    headers = {"Authorization": f"Basic {token}"}
    if api_key is not None:
        headers["X-API-Key"] = api_key
    return headers


@pytest.fixture
def db_memoria():
    import core.banco as banco_api

    conn = FakeConn()
    banco_api.definir_provedor_teste(lambda: conn)
    try:
        yield conn
    finally:
        banco_api.definir_provedor_teste(None)
        conn.close()


@pytest.fixture
def api_app(db_memoria, monkeypatch):
    from core.bootstrap import garantir_usuarios_iniciais
    import main as api_main

    monkeypatch.setenv("API_KEY", API_KEY_TESTE)
    monkeypatch.setenv("ADMIN_USER", "admin_tst")
    monkeypatch.setenv("ADMIN_PASSWORD", "adm_pass_tst")
    monkeypatch.setenv("OPERADOR_USER", "operador_tst")
    monkeypatch.setenv("OPERADOR_PASSWORD", "opr_pass_tst")
    monkeypatch.setenv("PROVISIONADOR_USER", "prov_tst")
    monkeypatch.setenv("PROVISIONADOR_PASSWORD", "prv_pass_tst")

    app = api_main.criar_app()
    app.config["TESTING"] = True
    garantir_usuarios_iniciais()
    return app


@pytest.fixture
def client(api_app):
    return api_app.test_client()


@pytest.fixture
def cenario_populado(client):
    from model.dao import CruzamentoDAO, LeituraDAO, SensorDAO, UsuarioDAO
    from model.modelos import Cruzamento, Leitura, Sensor, Usuario
    from werkzeug.security import generate_password_hash

    with client.application.app_context():
        c1 = Cruzamento(1, "Av. Paulista", "Rua Augusta", 120)
        c2 = Cruzamento(2, "Av. Brasil", "Av. Reboucas", 60)
        CruzamentoDAO().inserir(c1)
        CruzamentoDAO().inserir(c2)

        s1 = Sensor(1, "Camera_Veiculos", "Ativo", c1)
        s2 = Sensor(2, "Camera_Pedestres", "Ativo", c1)
        s3 = Sensor(3, "Sensor_Temperatura", "Ativo", c1)
        s4 = Sensor(4, "Camera_Veiculos", "Falha", c2)
        s5 = Sensor(5, "Camera_Pedestres", "Manutencao", c2)
        for sensor in (s1, s2, s3, s4, s5):
            SensorDAO().inserir(sensor)

        from core.definitions import METODO_HASH_SENHA
        UsuarioDAO().inserir(Usuario("controlador_1", generate_password_hash("ctrl_pass_tst", method=METODO_HASH_SENHA), "controlador", 1))
        UsuarioDAO().inserir(Usuario("controlador_2", generate_password_hash("ctrl_pass_tst", method=METODO_HASH_SENHA), "controlador", 2))

        leituras = [
            Leitura(None, s1, "Fluxo_Veiculos", 65.0, "2026-12-01 10:00:00"),
            Leitura(None, s2, "Fluxo_Pedestres", 42.0, "2026-12-01 10:01:00"),
            Leitura(None, s3, "Temperatura", 81.5, "2026-12-01 10:02:00"),
            Leitura(None, s3, "Temperatura", 38.0, "2026-12-01 10:03:00"),
            Leitura(None, s4, "Fluxo_Veiculos", 25.0, "2026-12-01 10:04:00"),
            Leitura(None, s5, "Fluxo_Pedestres", 12.0, "2026-12-01 10:05:00"),
        ]
        for leitura in leituras:
            LeituraDAO().inserir(leitura)

    return {
        "admin": ("admin_tst", "adm_pass_tst"),
        "operador": ("operador_tst", "opr_pass_tst"),
        "provisionador": ("prov_tst", "prv_pass_tst"),
        "controlador_1": ("controlador_1", "ctrl_pass_tst"),
        "controlador_2": ("controlador_2", "ctrl_pass_tst"),
    }
