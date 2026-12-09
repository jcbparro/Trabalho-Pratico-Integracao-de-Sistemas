# Gerenciamento de pool de conexões PostgreSQL por requisição
from contextlib import contextmanager
from contextvars import ContextVar
import os
from pathlib import Path
import threading

from dotenv import load_dotenv
from flask import g, has_app_context
import psycopg2
from psycopg2.extensions import TRANSACTION_STATUS_IDLE
from psycopg2.pool import ThreadedConnectionPool

IntegrityError = psycopg2.IntegrityError

_pool = None
_pool_lock = threading.Lock()
_provedor_teste = None
_conexao_ctx = ContextVar("conexao_postgres_ctx", default=None)


def _ler_config_postgres():
    obrigatorias = ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD")
    valores = {chave: os.environ.get(chave, "").strip() for chave in obrigatorias}
    faltantes = [chave for chave, valor in valores.items() if not valor]
    if faltantes:
        raise RuntimeError(f"Defina as variáveis de banco no .env.api: {', '.join(faltantes)}")

    host = os.environ.get("POSTGRES_HOST", "").strip() or "db"
    porta_texto = os.environ.get("POSTGRES_PORT", "").strip() or "5432"
    try:
        porta = int(porta_texto)
    except ValueError as erro:
        raise RuntimeError("POSTGRES_PORT deve ser um número inteiro válido.") from erro
    if not (1 <= porta <= 65535):
        raise RuntimeError("POSTGRES_PORT deve estar entre 1 e 65535.")

    return {
        "host": host,
        "port": porta,
        "dbname": valores["POSTGRES_DB"],
        "user": valores["POSTGRES_USER"],
        "password": os.environ["POSTGRES_PASSWORD"],
        "connect_timeout": 5,
    }


def _obter_pool():
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = ThreadedConnectionPool(1, 10, **_ler_config_postgres())
    return _pool


def _devolver_conexao(conexao):
    if conexao is None:
        return
    pool = _pool
    if pool is None:
        try:
            if not getattr(conexao, "closed", False):
                conexao.close()
        except psycopg2.Error:
            pass
        return

    fechar = bool(getattr(conexao, "closed", False))
    if not fechar:
        try:
            if conexao.info.transaction_status != TRANSACTION_STATUS_IDLE:
                conexao.rollback()
        except psycopg2.Error:
            fechar = True
    try:
        pool.putconn(conexao, close=fechar)
    except psycopg2.Error:
        pass


def obter_conexao():
    if _provedor_teste is not None:
        return _provedor_teste()

    conexao_ctx = _conexao_ctx.get()
    if conexao_ctx is not None:
        return conexao_ctx

    if has_app_context():
        conexao = getattr(g, "_conexao_db", None)
        if conexao is None or getattr(conexao, "closed", False):
            if conexao is not None:
                _devolver_conexao(conexao)
            conexao = _obter_pool().getconn()
            g._conexao_db = conexao
        return conexao

    raise RuntimeError("Nenhuma sessão de banco ativa. Use sessao_banco() fora de requisições Flask.")


def fechar_conexao_requisicao(_exc=None):
    if _provedor_teste is not None:
        return
    conexao = g.pop("_conexao_db", None)
    if conexao is not None:
        _devolver_conexao(conexao)


@contextmanager
def sessao_banco():
    if _provedor_teste is not None:
        yield _provedor_teste()
        return

    conexao = _obter_pool().getconn()
    token = _conexao_ctx.set(conexao)
    try:
        yield conexao
    finally:
        _conexao_ctx.reset(token)
        _devolver_conexao(conexao)


def rollback_conexao():
    if _provedor_teste is not None:
        conexao = _provedor_teste()
    else:
        conexao = _conexao_ctx.get()
        if conexao is None and has_app_context():
            conexao = getattr(g, "_conexao_db", None)
    if conexao is None or getattr(conexao, "closed", False):
        return
    try:
        conexao.rollback()
    except psycopg2.Error:
        pass


def verificar_conexao():
    try:
        with sessao_banco() as conexao:
            with conexao.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        return True
    except (psycopg2.Error, RuntimeError, OSError):
        return False


def fechar_pool():
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.closeall()
            _pool = None


def definir_provedor_teste(provedor):
    global _provedor_teste
    _provedor_teste = provedor


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[2] / ".env.api", override=False)
    with sessao_banco() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT version()")
            versao = cur.fetchone()[0]
    print(f"Conexão ativa com PostgreSQL: {versao}")
