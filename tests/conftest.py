import base64
import os
import re
import sqlite3
import sys
from pathlib import Path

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
    tipo_sensor TEXT NOT NULL CHECK (
        tipo_sensor IN ('Camera_Veiculos', 'Camera_Pedestres', 'Sensor_Temperatura')
    ),
    estado_operacao TEXT NOT NULL CHECK (
        estado_operacao IN ('Ativo', 'Manutencao', 'Falha')
    ),
    FOREIGN KEY (id_cruzamento) REFERENCES cruzamentos(id_cruzamento)
        ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS leituras (
    id_leitura INTEGER PRIMARY KEY AUTOINCREMENT,
    id_sensor INTEGER NOT NULL,
    tipo_medicao TEXT NOT NULL CHECK (
        tipo_medicao IN ('Temperatura', 'Fluxo_Veiculos', 'Fluxo_Pedestres')
    ),
    valor REAL NOT NULL,
    timestamp TEXT NOT NULL CHECK (
        timestamp GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]'
    ),
    CHECK (tipo_medicao = 'Temperatura' OR valor >= 0),
    FOREIGN KEY (id_sensor) REFERENCES sensores(id_sensor)
        ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS usuarios (
    login TEXT PRIMARY KEY CHECK (
        LENGTH(TRIM(login)) > 0
        AND login = TRIM(login)
        AND INSTR(login, ':') = 0
        AND INSTR(login, '/') = 0
    ),
    senha_hash TEXT NOT NULL CHECK (LENGTH(TRIM(senha_hash)) > 0),
    perfil TEXT NOT NULL CHECK (
        perfil IN ('admin', 'operador', 'provisionador', 'controlador')
    ),
    id_cruzamento INTEGER UNIQUE,
    CHECK (
        (perfil = 'controlador' AND id_cruzamento IS NOT NULL AND id_cruzamento > 0)
        OR (perfil IN ('admin', 'operador', 'provisionador') AND id_cruzamento IS NULL)
    ),
    FOREIGN KEY (id_cruzamento) REFERENCES cruzamentos(id_cruzamento)
        ON DELETE CASCADE
);
"""


def _traduzir_sql_postgres_para_sqlite(sql):
    texto = sql.strip()
    if texto.upper().startswith("SELECT SETVAL("):
        return "SELECT 1"
    texto = texto.replace("%s", "?")
    texto = re.sub(r"\bILIKE\b", "LIKE", texto, flags=re.IGNORECASE)
    texto = texto.replace("::numeric", "").replace("::double precision", "")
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
        import psycopg2

        query = _traduzir_sql_postgres_para_sqlite(sql)
        try:
            if query == "SELECT 1" and "setval" in sql.lower():
                self._cursor.execute(query)
            elif params is None:
                self._cursor.execute(query)
            else:
                self._cursor.execute(query, params)
        except sqlite3.IntegrityError as erro:
            raise psycopg2.IntegrityError(str(erro)) from erro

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

        UsuarioDAO().inserir(Usuario("controlador_1", generate_password_hash("ctrl_pass_tst"), "controlador", 1))
        UsuarioDAO().inserir(Usuario("controlador_2", generate_password_hash("ctrl_pass_tst"), "controlador", 2))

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
