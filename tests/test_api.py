import math
import re

import psycopg2
import pytest

import core.banco as banco_api
import core.bootstrap as bootstrap_api
import main as api_main
from core.definitions import ID_INT_MAX, TAMANHO_MAX_SENHA
from model.dao import LeituraDAO, SensorDAO
from model.modelos import Cruzamento, Leitura, Sensor
from tests.conftest import API_KEY_TESTE, _FakeIntegrityError, auth_headers

PADRAO_TIMESTAMP_STR = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


def test_health_sem_api_key_e_falha_banco(client):
    resp_ok = client.get("/health")
    assert resp_ok.status_code == 200
    assert resp_ok.get_json() == {"status": "ok", "banco": "conectado"}

    def _provedor_quebrado():
        raise RuntimeError("falha simulada")

    banco_api.definir_provedor_teste(_provedor_quebrado)
    try:
        resp_erro = client.get("/health")
    finally:
        banco_api.definir_provedor_teste(None)

    assert resp_erro.status_code == 503
    assert resp_erro.get_json() == {"status": "indisponivel", "banco": "erro"}


def test_barreira_api_key_e_variavel_obrigatoria(client, monkeypatch):
    assert client.get("/").status_code == 401
    assert client.get("/", headers={"X-API-Key": "chave-errada"}).status_code == 401

    resp_ok = client.get("/", headers={"X-API-Key": API_KEY_TESTE})
    assert resp_ok.status_code == 200
    assert "/usuarios" in resp_ok.get_json()["recursos"]

    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **kw: False)
    monkeypatch.delenv("API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="API_KEY"):
        api_main.criar_app()


def test_bootstrap_idempotente_e_validacao_config(db_memoria, monkeypatch):
    monkeypatch.setenv("ADMIN_USER", "adm_b")
    monkeypatch.setenv("ADMIN_PASSWORD", "adm_s")
    monkeypatch.setenv("OPERADOR_USER", "opr_b")
    monkeypatch.setenv("OPERADOR_PASSWORD", "opr_s")
    monkeypatch.setenv("PROVISIONADOR_USER", "prv_b")
    monkeypatch.setenv("PROVISIONADOR_PASSWORD", "prv_s")

    criados = bootstrap_api.garantir_usuarios_iniciais()
    assert sorted(criados) == ["adm_b", "opr_b", "prv_b"]
    assert bootstrap_api.garantir_usuarios_iniciais() == []

    monkeypatch.setenv("OPERADOR_USER", "adm_b")
    with pytest.raises(RuntimeError, match="distintos"):
        bootstrap_api.garantir_usuarios_iniciais()

    monkeypatch.delenv("PROVISIONADOR_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="PROVISIONADOR_PASSWORD"):
        bootstrap_api.garantir_usuarios_iniciais()

    for var in ("POSTGRES_HOST", "POSTGRES_PORT", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(RuntimeError) as exc_info:
        banco_api._ler_config_postgres()
    assert "POSTGRES_DB" in str(exc_info.value)
    assert "POSTGRES_HOST" not in str(exc_info.value)

    monkeypatch.setenv("POSTGRES_DB", "semaforos")
    monkeypatch.setenv("POSTGRES_USER", "usr")
    monkeypatch.setenv("POSTGRES_PASSWORD", "pwd")
    cfg_padrao = banco_api._ler_config_postgres()
    assert cfg_padrao["host"] == "db"
    assert cfg_padrao["port"] == 5432

    monkeypatch.setenv("POSTGRES_HOST", "   ")
    monkeypatch.setenv("POSTGRES_PORT", "")
    cfg_vazio = banco_api._ler_config_postgres()
    assert cfg_vazio["host"] == "db"
    assert cfg_vazio["port"] == 5432

    monkeypatch.setenv("POSTGRES_HOST", "127.0.0.1")
    monkeypatch.setenv("POSTGRES_PORT", "5433")
    cfg_custom = banco_api._ler_config_postgres()
    assert cfg_custom["host"] == "127.0.0.1"
    assert cfg_custom["port"] == 5433

    monkeypatch.setenv("POSTGRES_HOST", "db")
    monkeypatch.setenv("POSTGRES_PORT", "abc")
    with pytest.raises(RuntimeError, match="POSTGRES_PORT"):
        banco_api._ler_config_postgres()

    monkeypatch.setenv("POSTGRES_PORT", "70000")
    with pytest.raises(RuntimeError, match="1 e 65535"):
        banco_api._ler_config_postgres()


def test_crud_completo_admin(client, cenario_populado):
    adm = auth_headers(*cenario_populado["admin"])

    resp_cruz = client.post(
        "/cruzamentos",
        json={
            "id_cruzamento": 10,
            "via_principal": "Av. Faria Lima",
            "via_transversal": "Rua Iguatemi",
            "tempo_ciclo": 90,
        },
        headers=adm,
    )
    assert resp_cruz.status_code == 201
    assert resp_cruz.headers["Location"].endswith("/cruzamentos/10")

    assert client.post(
        "/cruzamentos",
        json={
            "id_cruzamento": 10,
            "via_principal": "Av. Faria Lima",
            "via_transversal": "Rua Iguatemi",
            "tempo_ciclo": 90,
        },
        headers=adm,
    ).status_code == 409

    resp_lista = client.get("/cruzamentos?localizacao=faria", headers=adm)
    assert resp_lista.status_code == 200
    assert len(resp_lista.get_json()) == 1

    resp_put = client.put(
        "/cruzamentos/10",
        json={
            "via_principal": "Av. Faria Lima",
            "via_transversal": "Rua Iguatemi",
            "tempo_ciclo": 105,
        },
        headers=adm,
    )
    assert resp_put.status_code == 200
    assert resp_put.get_json()["tempo_ciclo"] == 105

    resp_sens = client.post(
        "/sensores",
        json={
            "id_sensor": 101,
            "id_cruzamento": 10,
            "tipo_sensor": "Sensor_Temperatura",
            "estado_operacao": "Ativo",
        },
        headers=adm,
    )
    assert resp_sens.status_code == 201
    assert client.delete("/cruzamentos/10", headers=adm).status_code == 409

    resp_leit = client.post(
        "/leituras",
        json={
            "id_sensor": 101,
            "tipo_medicao": "Temperatura",
            "valor": 78.2,
            "timestamp": "2026-12-01 11:00:00",
        },
        headers=adm,
    )
    assert resp_leit.status_code == 201
    id_auto = resp_leit.get_json()["id_leitura"]
    assert isinstance(id_auto, int) and id_auto > 0

    resp_leit_exp = client.post(
        "/leituras",
        json={
            "id_leitura": 500,
            "id_sensor": 101,
            "tipo_medicao": "Temperatura",
            "valor": 40.0,
            "timestamp": "2026-12-01 11:05:00",
        },
        headers=adm,
    )
    assert resp_leit_exp.status_code == 201
    assert client.post(
        "/leituras",
        json={
            "id_leitura": 500,
            "id_sensor": 101,
            "tipo_medicao": "Temperatura",
            "valor": 41.0,
            "timestamp": "2026-12-01 11:06:00",
        },
        headers=adm,
    ).status_code == 409

    assert client.put(
        "/sensores/101",
        json={
            "id_cruzamento": 10,
            "tipo_sensor": "Camera_Veiculos",
            "estado_operacao": "Ativo",
        },
        headers=adm,
    ).status_code == 409
    assert client.delete("/sensores/101", headers=adm).status_code == 409

    assert client.put(
        f"/leituras/{id_auto}",
        json={
            "id_sensor": 101,
            "tipo_medicao": "Temperatura",
            "valor": 79.0,
            "timestamp": "2026-12-01 11:01:00",
        },
        headers=adm,
    ).status_code == 200
    assert client.delete(f"/leituras/{id_auto}", headers=adm).status_code == 204
    assert client.delete("/leituras/500", headers=adm).status_code == 204
    assert client.delete("/sensores/101", headers=adm).status_code == 204
    assert client.delete("/cruzamentos/10", headers=adm).status_code == 204


def test_crud_usuarios_e_seguranca_hash(client, cenario_populado):
    adm = auth_headers(*cenario_populado["admin"])

    resp_lista = client.get("/usuarios", headers=adm)
    assert resp_lista.status_code == 200
    for item in resp_lista.get_json():
        assert "senha_hash" not in item
        assert "senha" not in item

    resp_novo = client.post(
        "/usuarios",
        json={"login": "operador_extra", "senha": "segredo_extra", "perfil": "operador"},
        headers=adm,
    )
    assert resp_novo.status_code == 201
    assert "senha_hash" not in resp_novo.get_json()

    assert client.post(
        "/usuarios",
        json={"login": "operador_extra", "senha": "segredo_extra", "perfil": "operador"},
        headers=adm,
    ).status_code == 409

    assert client.delete(f"/usuarios/{cenario_populado['admin'][0]}", headers=adm).status_code == 409
    assert client.delete("/usuarios/operador_extra", headers=adm).status_code == 204
    assert client.delete("/usuarios/inexistente", headers=adm).status_code == 404


def test_consultas_join_e_relatorios(client, cenario_populado):
    opr = auth_headers(*cenario_populado["operador"])

    assert client.get("/sensores?id_cruzamento=1", headers=opr).status_code == 200
    assert client.get("/sensores?estado_operacao=Falha", headers=opr).status_code == 200
    assert client.get("/sensores?id_cruzamento=1&estado_operacao=Ativo", headers=opr).status_code == 400
    assert client.get("/leituras?tipo_medicao=Temperatura", headers=opr).status_code == 200
    leituras_lista = client.get("/leituras", headers=opr).get_json()
    assert len(leituras_lista) == 6
    assert all(PADRAO_TIMESTAMP_STR.fullmatch(item["timestamp"]) for item in leituras_lista)

    leitura_1 = client.get("/leituras/1", headers=opr)
    assert leitura_1.status_code == 200
    assert PADRAO_TIMESTAMP_STR.fullmatch(leitura_1.get_json()["timestamp"])

    top = client.get("/leituras/top-temperaturas", headers=opr)
    assert top.status_code == 200
    assert top.get_json()[0]["temperatura_c"] == 81.5
    assert PADRAO_TIMESTAMP_STR.fullmatch(top.get_json()[0]["timestamp"])

    alertas = client.get("/leituras/alertas?valor_minimo=75", headers=opr)
    assert alertas.status_code == 200
    assert len(alertas.get_json()) == 1
    assert PADRAO_TIMESTAMP_STR.fullmatch(alertas.get_json()[0]["timestamp"])

    alto_fluxo = client.get("/leituras/alto-fluxo?valor_minimo=30", headers=opr)
    assert alto_fluxo.status_code == 200
    assert alto_fluxo.get_json()[0]["qtd_pedestres"] == 42.0
    assert PADRAO_TIMESTAMP_STR.fullmatch(alto_fluxo.get_json()[0]["timestamp"])

    recentes = client.get("/leituras/recentes?id_cruzamento=1", headers=opr)
    assert recentes.status_code == 200
    assert len(recentes.get_json()) == 4
    assert all(PADRAO_TIMESTAMP_STR.fullmatch(item["timestamp"]) for item in recentes.get_json())

    media_v = client.get("/relatorios/media-veiculos", headers=opr)
    assert media_v.status_code == 200
    assert len(media_v.get_json()) == 2

    resumo = client.get("/relatorios/resumo-medicoes", headers=opr)
    assert resumo.status_code == 200
    assert len(resumo.get_json()) == 3

    ciclo_longo = client.get("/relatorios/pedestres-ciclo-longo?tempo_ciclo=90", headers=opr)
    assert ciclo_longo.status_code == 200
    assert ciclo_longo.get_json()[0]["id_cruzamento"] == 1

    ativos = client.get("/relatorios/sensores-ativos", headers=opr)
    assert ativos.status_code == 200
    assert ativos.get_json()[0]["sensores_ativos"] == 3


def test_rbac_operador_e_provisionador(client, cenario_populado):
    opr = auth_headers(*cenario_populado["operador"])
    prv = auth_headers(*cenario_populado["provisionador"])

    # Operador bloqueado em escritas e /usuarios
    assert client.get("/usuarios", headers=opr).status_code == 403
    assert client.post("/cruzamentos", json={}, headers=opr).status_code == 403
    assert client.put("/cruzamentos/1", json={}, headers=opr).status_code == 403
    assert client.delete("/cruzamentos/1", headers=opr).status_code == 403
    assert client.post("/leituras", json={}, headers=opr).status_code == 403

    # Provisionador só cria cruzamentos, sensores e usuários com perfil controlador
    assert client.post(
        "/cruzamentos",
        json={"id_cruzamento": 20, "via_principal": "Av. A", "via_transversal": "Rua B", "tempo_ciclo": 60},
        headers=prv,
    ).status_code == 201
    assert client.post(
        "/cruzamentos",
        json={"id_cruzamento": 20, "via_principal": "Av. A", "via_transversal": "Rua B", "tempo_ciclo": 60},
        headers=prv,
    ).status_code == 409
    assert client.post(
        "/sensores",
        json={"id_sensor": 201, "id_cruzamento": 20, "tipo_sensor": "Camera_Veiculos", "estado_operacao": "Ativo"},
        headers=prv,
    ).status_code == 201
    assert client.post(
        "/usuarios",
        json={"login": "controlador_20", "senha": "ctrl_pass_tst", "perfil": "controlador", "id_cruzamento": 20},
        headers=prv,
    ).status_code == 201

    assert client.post(
        "/usuarios",
        json={"login": "tentativa_adm", "senha": "segredo", "perfil": "admin"},
        headers=prv,
    ).status_code == 403
    assert client.post(
        "/usuarios",
        json={"login": "tentativa_opr", "senha": "segredo", "perfil": "operador"},
        headers=prv,
    ).status_code == 403
    assert client.get("/cruzamentos", headers=prv).status_code == 403
    assert client.get("/sensores", headers=prv).status_code == 403
    assert client.get("/leituras", headers=prv).status_code == 403
    assert client.get("/usuarios", headers=prv).status_code == 403
    assert client.get("/relatorios/resumo-medicoes", headers=prv).status_code == 403
    assert client.put("/cruzamentos/20", json={}, headers=prv).status_code == 403
    assert client.delete("/cruzamentos/20", headers=prv).status_code == 403
    assert client.post(
        "/leituras",
        json={"id_sensor": 201, "tipo_medicao": "Fluxo_Veiculos", "valor": 10, "timestamp": "2026-12-01 12:00:00"},
        headers=prv,
    ).status_code == 403


def test_rbac_controlador_isolado(client, cenario_populado):
    c1 = auth_headers(*cenario_populado["controlador_1"])

    assert client.get("/cruzamentos/1", headers=c1).status_code == 200
    assert client.get("/cruzamentos/2", headers=c1).status_code == 403
    assert client.get("/cruzamentos", headers=c1).status_code == 403

    sens = client.get("/sensores", headers=c1)
    assert sens.status_code == 200
    assert all(s["id_cruzamento"] == 1 for s in sens.get_json())
    assert client.get("/sensores?id_cruzamento=1", headers=c1).status_code == 200
    assert client.get("/sensores?id_cruzamento=2", headers=c1).status_code == 403
    assert client.get("/sensores?estado_operacao=Ativo", headers=c1).status_code == 403
    assert client.get("/sensores/1", headers=c1).status_code == 200
    assert client.get("/sensores/4", headers=c1).status_code == 403

    assert client.get("/leituras/recentes?id_cruzamento=1", headers=c1).status_code == 200
    assert client.get("/leituras/recentes?id_cruzamento=2", headers=c1).status_code == 403
    assert client.get("/leituras", headers=c1).status_code == 403
    assert client.get("/relatorios/media-veiculos", headers=c1).status_code == 403
    assert client.get("/usuarios", headers=c1).status_code == 403

    assert client.post(
        "/leituras",
        json={"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 33, "timestamp": "2026-12-01 13:00:00"},
        headers=c1,
    ).status_code == 201
    assert client.post(
        "/leituras",
        json={"id_leitura": 999, "id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 33, "timestamp": "2026-12-01 13:01:00"},
        headers=c1,
    ).status_code == 403
    assert client.post(
        "/leituras",
        json={"id_sensor": 4, "tipo_medicao": "Fluxo_Veiculos", "valor": 33, "timestamp": "2026-12-01 13:02:00"},
        headers=c1,
    ).status_code == 403


def test_casos_de_borda_validacao(client, cenario_populado):
    adm = auth_headers(*cenario_populado["admin"])

    assert client.post(
        "/cruzamentos",
        json={"id_cruzamento": ID_INT_MAX + 1, "via_principal": "Av. X", "via_transversal": "Rua Y", "tempo_ciclo": 60},
        headers=adm,
    ).status_code == 400
    assert client.get(f"/cruzamentos/{ID_INT_MAX + 1}", headers=adm).status_code == 404
    assert client.delete(f"/sensores/{ID_INT_MAX + 1}", headers=adm).status_code == 404

    assert client.post(
        "/leituras",
        data='{"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 1e400, "timestamp": "2026-12-01 10:00:00"}',
        content_type="application/json",
        headers=adm,
    ).status_code == 400

    c = Cruzamento(1, "Av. A", "Rua B", 60)
    s = Sensor(1, "Sensor_Temperatura", "Ativo", c)
    for invalido in (float("nan"), float("inf"), float("-inf"), 10**400):
        with pytest.raises(ValueError):
            Leitura(None, s, "Temperatura", invalido, "2026-12-01 10:00:00")

    for ts_invalido in ("26-12-01 10:00:00", "２０２６-12-01 10:00:00", "2026-02-30 10:00:00", "2026-02-31 99:99:99"):
        assert client.post(
            "/leituras",
            json={"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 10, "timestamp": ts_invalido},
            headers=adm,
        ).status_code == 400

    assert client.post(
        "/cruzamentos",
        json={"id_cruzamento": 30, "via_principal": "Av.\x00Nul", "via_transversal": "Rua Y", "tempo_ciclo": 60},
        headers=adm,
    ).status_code == 400
    assert client.get("/cruzamentos?localizacao=Av%00Nul", headers=adm).status_code == 400
    assert client.get("/", headers=auth_headers("adm\x00nul", "segredo")).status_code == 200
    assert client.get("/cruzamentos", headers=auth_headers("adm\x00nul", "segredo")).status_code == 401
    assert client.delete("/usuarios/usr%00nul", headers=adm).status_code == 404

    for login_invalido in ("usr:dois", "usr/barra", "usr\nquebra", "usr\x00nul"):
        assert client.post(
            "/usuarios",
            json={"login": login_invalido, "senha": "segredo", "perfil": "operador"},
            headers=adm,
        ).status_code == 400


def test_encapsulamento_cruzamento_sensores_e_remover_sensor():
    c1 = Cruzamento(1, "Av. Paulista", "Rua Augusta", 60)
    c2 = Cruzamento(2, "Av. Brasil", "Av. Reboucas", 90)
    s1 = Sensor(1, "Camera_Veiculos", "Ativo", c1)

    assert isinstance(c1.sensores, tuple)
    assert c1.sensores == (s1,)
    with pytest.raises(AttributeError):
        c1.sensores = []
    with pytest.raises(AttributeError):
        c1.sensores.append(s1)

    # Boolean True nao pode remover sensor #1 (True == 1 em Python)
    assert c1.remover_sensor(True) is False
    assert c1.sensores == (s1,)
    assert s1.cruzamento is c1
    assert c1.remover_sensor(0) is False
    assert c1.remover_sensor("1") is False
    assert c1.remover_sensor(999) is False

    assert c1.remover_sensor(1) is True
    assert c1.sensores == ()
    assert s1.cruzamento is None

    s1.cruzamento = c1
    assert c1.sensores == (s1,)
    s1.cruzamento = c2
    assert c1.sensores == ()
    assert c2.sensores == (s1,)
    assert s1.cruzamento is c2
    s1.cruzamento = None
    assert c2.sensores == ()
    assert s1.cruzamento is None


def test_integridade_3nf_triggers_e_pgcode(client, cenario_populado, db_memoria, monkeypatch):
    adm = auth_headers(*cenario_populado["admin"])

    # Garante que a trigger do banco devolve 409 (pgcode 23514) mesmo sem o pre-check
    monkeypatch.setattr(SensorDAO, "possui_leituras", lambda _self, _id: False)
    resp_409 = client.put(
        "/sensores/1",
        json={"id_cruzamento": 1, "tipo_sensor": "Sensor_Temperatura", "estado_operacao": "Ativo"},
        headers=adm,
    )
    assert resp_409.status_code == 409

    # Diferencia pgcode 23503 (400) de 23514 (409)
    def _erro_fk(_self, _sensor):
        raise _FakeIntegrityError("fk cruzamento", pgcode="23503")

    monkeypatch.setattr(SensorDAO, "atualizar", _erro_fk)
    resp_400 = client.put(
        "/sensores/1",
        json={"id_cruzamento": 1, "tipo_sensor": "Camera_Veiculos", "estado_operacao": "Ativo"},
        headers=adm,
    )
    assert resp_400.status_code == 400

    # Prova direta das constraints e triggers 3NF no schema espelho
    cur = db_memoria.cursor()
    with pytest.raises(psycopg2.IntegrityError) as exc_neg:
        cur.execute(
            "INSERT INTO leituras (id_sensor, valor, timestamp) VALUES (?, ?, ?)",
            (1, -5.0, "2026-12-01 10:00:00"),
        )
    assert exc_neg.value.pgcode == "23514"

    with pytest.raises(psycopg2.IntegrityError) as exc_ts:
        cur.execute(
            "INSERT INTO leituras (id_sensor, valor, timestamp) VALUES (?, ?, ?)",
            (1, 10.0, "2026-02-31 99:99:99"),
        )
    assert exc_ts.value.pgcode == "23514"

    with pytest.raises(psycopg2.IntegrityError) as exc_usr:
        cur.execute(
            "INSERT INTO usuarios (login, senha_hash, id_perfil, id_cruzamento) VALUES (?, ?, 1, 1)",
            ("adm_cruz_invalido", "hash_valido"),
        )
    assert exc_usr.value.pgcode == "23514"

    # Trigger de mudanca de tipo nao mascara FK (23503) nem NOT NULL (23502)
    with pytest.raises(psycopg2.IntegrityError) as exc_fk_tipo:
        cur.execute("UPDATE sensores SET id_tipo_sensor = 999 WHERE id_sensor = 1")
    assert exc_fk_tipo.value.pgcode == "23503"

    with pytest.raises(psycopg2.IntegrityError) as exc_nn_tipo:
        cur.execute("UPDATE sensores SET id_tipo_sensor = NULL WHERE id_sensor = 1")
    assert exc_nn_tipo.value.pgcode == "23502"


def test_hardening_red_team_inputs_hostis_e_idor(client, cenario_populado, db_memoria):
    adm = auth_headers(*cenario_populado["admin"])
    c1 = auth_headers(*cenario_populado["controlador_1"])

    # Surrogates UTF-16, JSON aninhado, NUL em senha e limites retornam 400/413 (nunca 500)
    assert client.post(
        "/cruzamentos",
        data='{"id_cruzamento": 77, "via_principal": "Av. \\ud800", "via_transversal": "Rua C", "tempo_ciclo": 60}',
        content_type="application/json",
        headers=adm,
    ).status_code == 400
    assert client.post(
        "/usuarios",
        data='{"login": "op_sur", "senha": "\\ud800", "perfil": "operador"}',
        content_type="application/json",
        headers=adm,
    ).status_code == 400
    assert client.post(
        "/usuarios",
        json={"login": "op_nul", "senha": "ab\x00cd", "perfil": "operador"},
        headers=adm,
    ).status_code == 400
    assert client.post(
        "/cruzamentos",
        data="[" * 5000 + "]" * 5000,
        content_type="application/json",
        headers=adm,
    ).status_code == 400
    assert client.post(
        "/cruzamentos",
        json={"id_cruzamento": 78, "via_principal": "A" * 201, "via_transversal": "Rua B", "tempo_ciclo": 60},
        headers=adm,
    ).status_code == 400
    assert client.post(
        "/cruzamentos",
        data='{"via_principal": "' + ("X" * 70000) + '"}',
        content_type="application/json",
        headers=adm,
    ).status_code == 413

    # Escape de curingas ILIKE, inteiros estritos em query string e consistencia 404 nos PUTs
    assert client.get("/cruzamentos?localizacao=%25", headers=adm).get_json() == []
    assert client.get("/cruzamentos?localizacao=_", headers=adm).get_json() == []
    assert client.get("/sensores?id_cruzamento=1_0", headers=adm).status_code == 400
    assert client.get("/sensores?id_cruzamento=%D9%A1", headers=adm).status_code == 400
    assert client.get("/relatorios/pedestres-ciclo-longo?tempo_ciclo=1_0", headers=adm).status_code == 400

    assert client.put("/cruzamentos/0", json={"via_principal": "A", "via_transversal": "B", "tempo_ciclo": 60}, headers=adm).status_code == 404
    assert client.put(f"/cruzamentos/{ID_INT_MAX + 1}", json={"via_principal": "A", "via_transversal": "B", "tempo_ciclo": 60}, headers=adm).status_code == 404
    assert client.put("/sensores/9999", json={"id_cruzamento": 9999, "tipo_sensor": "Camera_Veiculos", "estado_operacao": "Ativo"}, headers=adm).status_code == 404
    assert client.put("/leituras/9999", json={"id_sensor": 9999, "tipo_medicao": "Fluxo_Veiculos", "valor": 10, "timestamp": "2026-12-01 10:00:00"}, headers=adm).status_code == 404

    # Sem oraculo IDOR para controlador (403 uniforme para outros cruzamentos e IDs inexistentes)
    assert client.get("/sensores/4", headers=c1).status_code == 403
    assert client.get("/sensores/9999", headers=c1).status_code == 403
    assert client.get("/leituras/5", headers=c1).status_code == 403
    assert client.get("/leituras/9999", headers=c1).status_code == 403
    assert client.post(
        "/leituras",
        json={"id_sensor": 9999, "tipo_medicao": "Fluxo_Veiculos", "valor": 1, "timestamp": "2026-12-01 10:00:00"},
        headers=c1,
    ).status_code == 403

    # Normalizacao de -0.0, definir_id encapsulado e limiar_alerta vindo do banco 3NF
    resp_zero = client.post(
        "/leituras",
        json={"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": -0.0, "timestamp": "2026-12-01 14:00:00"},
        headers=adm,
    )
    assert resp_zero.status_code == 201
    assert math.copysign(1.0, resp_zero.get_json()["valor"]) > 0

    c_obj = Cruzamento(1, "Av. A", "Rua B", 60)
    s_obj = Sensor(1, "Sensor_Temperatura", "Ativo", c_obj)
    l_obj = Leitura(None, s_obj, "Temperatura", 25.0, "2026-12-01 10:00:00")
    l_obj.definir_id(10)
    assert l_obj.id_leitura == 10
    with pytest.raises(ValueError):
        l_obj.definir_id(11)

    db_memoria.cursor().execute("UPDATE tipos_medicao SET limiar_alerta = 10.0 WHERE nome = 'Temperatura'")
    db_memoria.commit()
    leituras_temp = client.get("/leituras?tipo_medicao=Temperatura", headers=adm).get_json()
    assert all(item["alerta_critico"] is True for item in leituras_temp)


def test_bootstrap_rejeita_senha_longa_caracteres_invalidos_e_prefixo_controlador(monkeypatch):
    env_base = {
        "ADMIN_USER": "adm_ok",
        "ADMIN_PASSWORD": "a" * TAMANHO_MAX_SENHA,
        "OPERADOR_USER": "opr_ok",
        "OPERADOR_PASSWORD": "opr_password_ok",
        "PROVISIONADOR_USER": "prv_ok",
        "PROVISIONADOR_PASSWORD": "prv_password_ok",
    }
    monkeypatch.setattr(bootstrap_api.os, "environ", dict(env_base))
    assert bootstrap_api._ler_credencial("ADMIN_USER", "ADMIN_PASSWORD") == ("adm_ok", "a" * TAMANHO_MAX_SENHA)

    env_longa = {**env_base, "ADMIN_PASSWORD": "a" * (TAMANHO_MAX_SENHA + 1)}
    monkeypatch.setattr(bootstrap_api.os, "environ", env_longa)
    with pytest.raises(RuntimeError, match=str(TAMANHO_MAX_SENHA)):
        bootstrap_api.garantir_usuarios_iniciais()

    for invalido in ("abc\x00def", "abc\rdef", "abc\ndef"):
        monkeypatch.setattr(bootstrap_api.os, "environ", {**env_base, "OPERADOR_PASSWORD": invalido})
        with pytest.raises(RuntimeError, match="inválido"):
            bootstrap_api.garantir_usuarios_iniciais()

        monkeypatch.setattr(bootstrap_api.os, "environ", {**env_base, "ADMIN_USER": f"adm{invalido}"})
        with pytest.raises(RuntimeError, match="inválido"):
            bootstrap_api.garantir_usuarios_iniciais()

    for var_usuario in ("ADMIN_USER", "OPERADOR_USER", "PROVISIONADOR_USER"):
        monkeypatch.setattr(bootstrap_api.os, "environ", {**env_base, var_usuario: "controlador_1"})
        with pytest.raises(RuntimeError, match="controlador_"):
            bootstrap_api.garantir_usuarios_iniciais()


def test_pool_fake_banco_dreno_devolucao_e_sessao(monkeypatch, api_app):
    from psycopg2.extensions import TRANSACTION_STATUS_IDLE, TRANSACTION_STATUS_INTRANS

    class _FakeInfo:
        def __init__(self, status=TRANSACTION_STATUS_IDLE):
            self.transaction_status = status

    class _FakeCursorPool:
        def __init__(self, conn):
            self.conn = conn

        def __enter__(self):
            return self

        def __exit__(self, _exc_type, _exc, _tb):
            return False

        def execute(self, sql):
            self.conn.consultas.append(sql)
            if self.conn.falhar_select:
                raise psycopg2.OperationalError("conexao encerrada pelo servidor")

        def fetchone(self):
            return (1,)

    class _FakeConnPool:
        def __init__(self, falhar_select=False, status=TRANSACTION_STATUS_IDLE, falhar_rollback=False, falhar_close=False, closed=False):
            self.falhar_select = falhar_select
            self.info = _FakeInfo(status)
            self.falhar_rollback = falhar_rollback
            self.falhar_close = falhar_close
            self.closed = closed
            self.consultas = []
            self.rollbacks = 0
            self.closes = 0

        def cursor(self):
            return _FakeCursorPool(self)

        def rollback(self):
            self.rollbacks += 1
            if self.falhar_rollback:
                raise psycopg2.OperationalError("falha no rollback")
            self.info.transaction_status = TRANSACTION_STATUS_IDLE

        def close(self):
            self.closes += 1
            if self.falhar_close:
                raise psycopg2.OperationalError("falha no close")
            self.closed = True

    class _FakePool:
        def __init__(self, conexoes, maxconn=4, falhar_put_em=None):
            self.maxconn = maxconn
            self._fila = list(conexoes)
            self.devolvidas = []
            self.closed_all = False
            self._falhar_put_em = set(falhar_put_em or ())

        def getconn(self):
            return self._fila.pop(0)

        def putconn(self, conn, close=False):
            self.devolvidas.append((conn, close))
            if close:
                conn.closed = True
            if conn in self._falhar_put_em:
                raise psycopg2.OperationalError("falha no putconn")

        def closeall(self):
            self.closed_all = True

    monkeypatch.setattr(banco_api, "_provedor_teste", None)
    monkeypatch.setattr(banco_api, "_pool", None)

    # Criacao preguicosa do pool e fechamento via fechar_pool
    pool_instancias = []

    def _criar_pool_fake(minconn, maxconn, **kwargs):
        assert (minconn, maxconn) == (1, 10)
        assert kwargs["dbname"] == "semaforos_tst"
        p = _FakePool([], maxconn=maxconn)
        pool_instancias.append(p)
        return p

    monkeypatch.setenv("POSTGRES_DB", "semaforos_tst")
    monkeypatch.setenv("POSTGRES_USER", "usr_tst")
    monkeypatch.setenv("POSTGRES_PASSWORD", "pwd_tst")
    monkeypatch.setattr(banco_api, "ThreadedConnectionPool", _criar_pool_fake)
    pool_criado = banco_api._obter_pool()
    assert pool_criado is pool_instancias[0]
    assert banco_api._obter_pool() is pool_criado
    banco_api.fechar_pool()
    assert pool_criado.closed_all is True
    assert banco_api._pool is None

    # Drena mais de 2 conexoes mortas (>2) ate obter uma saudavel
    mortas = [_FakeConnPool(falhar_select=True) for _ in range(3)]
    saudavel = _FakeConnPool()
    pool_dreno = _FakePool([*mortas, saudavel], maxconn=4, falhar_put_em={mortas[1]})
    monkeypatch.setattr(banco_api, "_pool", pool_dreno)

    obtida = banco_api._obter_conexao_saudavel()
    assert obtida is saudavel
    assert saudavel.consultas == ["SELECT 1"]
    assert saudavel.rollbacks == 1
    assert [(c, f) for c, f in pool_dreno.devolvidas] == [(m, True) for m in mortas]

    # Falha definitiva apos drenar pool.maxconn + 1 conexoes mortas
    todas_mortas = [_FakeConnPool(falhar_select=True) for _ in range(4)]
    pool_morto = _FakePool(todas_mortas, maxconn=3)
    monkeypatch.setattr(banco_api, "_pool", pool_morto)
    with pytest.raises(psycopg2.OperationalError):
        banco_api._obter_conexao_saudavel()
    assert len(pool_morto.devolvidas) == 4
    assert all(fechada is True for _, fechada in pool_morto.devolvidas)

    # verificar_conexao sem SELECT 1 redundante em producao e False em erro
    conn_health = _FakeConnPool()
    pool_health = _FakePool([conn_health], maxconn=2)
    monkeypatch.setattr(banco_api, "_pool", pool_health)
    assert banco_api.verificar_conexao() is True
    assert conn_health.consultas == ["SELECT 1"]
    assert pool_health.devolvidas == [(conn_health, False)]

    pool_health_erro = _FakePool([_FakeConnPool(falhar_select=True) for _ in range(3)], maxconn=2)
    monkeypatch.setattr(banco_api, "_pool", pool_health_erro)
    assert banco_api.verificar_conexao() is False

    # _devolver_conexao com None, sem pool e com rollback/close/erro
    banco_api._devolver_conexao(None)
    monkeypatch.setattr(banco_api, "_pool", None)
    conn_avulsa = _FakeConnPool()
    banco_api._devolver_conexao(conn_avulsa)
    assert conn_avulsa.closes == 1

    conn_avulsa_erro = _FakeConnPool(falhar_close=True)
    banco_api._devolver_conexao(conn_avulsa_erro)
    assert conn_avulsa_erro.closes == 1

    conn_idle = _FakeConnPool(status=TRANSACTION_STATUS_IDLE)
    conn_intrans = _FakeConnPool(status=TRANSACTION_STATUS_INTRANS)
    conn_rb_erro = _FakeConnPool(status=TRANSACTION_STATUS_INTRANS, falhar_rollback=True)
    conn_fechada = _FakeConnPool(closed=True)
    conn_put_erro = _FakeConnPool(status=TRANSACTION_STATUS_IDLE)
    pool_dev = _FakePool([], maxconn=5, falhar_put_em={conn_put_erro})
    monkeypatch.setattr(banco_api, "_pool", pool_dev)

    banco_api._devolver_conexao(conn_idle)
    banco_api._devolver_conexao(conn_intrans)
    banco_api._devolver_conexao(conn_rb_erro)
    banco_api._devolver_conexao(conn_fechada)
    banco_api._devolver_conexao(conn_put_erro)
    assert conn_idle.rollbacks == 0
    assert conn_intrans.rollbacks == 1
    assert conn_rb_erro.rollbacks == 1
    assert conn_fechada.rollbacks == 0
    assert pool_dev.devolvidas == [
        (conn_idle, False),
        (conn_intrans, False),
        (conn_rb_erro, True),
        (conn_fechada, True),
        (conn_put_erro, False),
    ]

    # sessao_banco (normal e com excecao/rollback) e obter_conexao fora/dentro de contexto
    with pytest.raises(RuntimeError, match="sessao_banco"):
        banco_api.obter_conexao()

    conn_ctx_ok = _FakeConnPool()
    conn_ctx_exc = _FakeConnPool()
    conn_ctx_rb_err = _FakeConnPool()
    pool_ctx = _FakePool([conn_ctx_ok, conn_ctx_exc, conn_ctx_rb_err], maxconn=3)
    monkeypatch.setattr(banco_api, "_pool", pool_ctx)

    with banco_api.sessao_banco() as c_ativa:
        assert c_ativa is conn_ctx_ok
        assert banco_api.obter_conexao() is conn_ctx_ok

    with pytest.raises(ValueError, match="boom"):
        with banco_api.sessao_banco() as c_err:
            c_err.info.transaction_status = TRANSACTION_STATUS_INTRANS
            raise ValueError("boom")
    assert conn_ctx_exc.rollbacks == 2

    with pytest.raises(ValueError, match="boom2"):
        with banco_api.sessao_banco() as c_rb:
            c_rb.falhar_rollback = True
            c_rb.info.transaction_status = TRANSACTION_STATUS_INTRANS
            raise ValueError("boom2")
    assert pool_ctx.devolvidas[-1] == (conn_ctx_rb_err, True)

    # obter_conexao e fechar_conexao_requisicao dentro de app_context (incluindo reconexao)
    conn_req1 = _FakeConnPool()
    conn_req2 = _FakeConnPool()
    pool_req = _FakePool([conn_req1, conn_req2], maxconn=2)
    monkeypatch.setattr(banco_api, "_pool", pool_req)
    with api_app.app_context():
        assert banco_api.obter_conexao() is conn_req1
        assert banco_api.obter_conexao() is conn_req1
        conn_req1.closed = True
        assert banco_api.obter_conexao() is conn_req2
        banco_api.fechar_conexao_requisicao()
    assert pool_req.devolvidas == [(conn_req1, True), (conn_req2, False)]

    # sessao_banco com provedor de teste revertendo transacao em excecao
    conn_tst = _FakeConnPool(falhar_rollback=True)
    monkeypatch.setattr(banco_api, "_provedor_teste", lambda: conn_tst)
    with pytest.raises(RuntimeError, match="erro_teste"):
        with banco_api.sessao_banco():
            raise RuntimeError("erro_teste")
    assert conn_tst.rollbacks == 1


def test_atualizar_leitura_trava_sensor_e_rotas_validacao(client, cenario_populado, monkeypatch):
    adm = auth_headers(*cenario_populado["admin"])
    opr = auth_headers(*cenario_populado["operador"])

    # PUT /leituras/<id> busca sensor com travar=True uma unica vez e repassa para _validar_leitura
    chamadas_buscar = []
    buscar_original = SensorDAO.buscar

    def _espiao_buscar(self, id_sensor, travar=False):
        chamadas_buscar.append((id_sensor, travar))
        return buscar_original(self, id_sensor, travar=travar)

    monkeypatch.setattr(SensorDAO, "buscar", _espiao_buscar)
    resp_put = client.put(
        "/leituras/1",
        json={"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 48.0, "timestamp": "2026-12-01 11:30:00"},
        headers=adm,
    )
    assert resp_put.status_code == 200
    assert chamadas_buscar == [(1, True)]

    chamadas_buscar.clear()
    resp_sem_sensor = client.put(
        "/leituras/1",
        json={"id_sensor": 9999, "tipo_medicao": "Fluxo_Veiculos", "valor": 10.0, "timestamp": "2026-12-01 11:31:00"},
        headers=adm,
    )
    assert resp_sem_sensor.status_code == 400
    assert chamadas_buscar == [(9999, True)]

    monkeypatch.setattr(SensorDAO, "buscar", buscar_original)
    assert client.put("/leituras/1", data="nao-json", content_type="application/json", headers=adm).status_code == 400

    monkeypatch.setattr(LeituraDAO, "atualizar", lambda _s, _l: (_ for _ in ()).throw(_FakeIntegrityError("chk", pgcode="23514")))
    assert client.put(
        "/leituras/1",
        json={"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 10.0, "timestamp": "2026-12-01 11:32:00"},
        headers=adm,
    ).status_code == 400

    monkeypatch.setattr(LeituraDAO, "atualizar", lambda _s, _l: (_ for _ in ()).throw(_FakeIntegrityError("fk", pgcode="23503")))
    assert client.put(
        "/leituras/1",
        json={"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 10.0, "timestamp": "2026-12-01 11:33:00"},
        headers=adm,
    ).status_code == 400

    monkeypatch.setattr(LeituraDAO, "atualizar", lambda _s, _l: 0)
    assert client.put(
        "/leituras/1",
        json={"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 10.0, "timestamp": "2026-12-01 11:34:00"},
        headers=adm,
    ).status_code == 404

    # Cobertura de validacoes e filtros de rotas REST
    assert client.get("/rota-inexistente", headers=adm).status_code == 404
    assert client.patch("/cruzamentos", headers=adm).status_code == 405
    assert client.get("/cruzamentos", headers=opr).status_code == 200
    assert client.get("/cruzamentos/9999", headers=opr).status_code == 404
    assert client.get("/sensores", headers=opr).status_code == 200
    assert client.get("/sensores?id_cruzamento=9999", headers=opr).status_code == 404
    assert client.get("/sensores?estado_operacao=Invalido", headers=opr).status_code == 400
    assert client.get("/leituras?tipo_medicao=Invalido", headers=opr).status_code == 400
    assert client.get("/leituras/top-temperaturas?tipo_medicao=Fluxo_Veiculos", headers=opr).status_code == 400
    assert client.get("/leituras/alertas?valor_minimo=abc", headers=opr).status_code == 400
    assert client.get("/leituras/alertas?valor_minimo=9999", headers=opr).status_code == 404
    assert client.get("/leituras/alto-fluxo?valor_minimo=-1", headers=opr).status_code == 400
    assert client.get("/leituras/alto-fluxo?valor_minimo=9999", headers=opr).status_code == 404
    assert client.get("/leituras/recentes?id_cruzamento=abc", headers=opr).status_code == 400
    assert client.get("/leituras/recentes?id_cruzamento=9999", headers=opr).status_code == 404
    assert client.get("/relatorios/media-veiculos?tipo_medicao=Temperatura", headers=opr).status_code == 400
    assert client.get("/relatorios/pedestres-ciclo-longo?tempo_ciclo=9999", headers=opr).status_code == 404
    assert client.get("/relatorios/sensores-ativos?estado_operacao=Falha", headers=opr).status_code == 400
    assert client.delete("/cruzamentos/9999", headers=adm).status_code == 404
    assert client.delete("/sensores/9999", headers=adm).status_code == 404
    assert client.delete("/leituras/9999", headers=adm).status_code == 404
    assert client.post("/sensores", json={"id_sensor": 80, "id_cruzamento": 9999, "tipo_sensor": "Camera_Veiculos", "estado_operacao": "Ativo"}, headers=adm).status_code == 400
    assert client.post("/usuarios", json={"login": "u_longo", "senha": "x" * (TAMANHO_MAX_SENHA + 1), "perfil": "operador"}, headers=adm).status_code == 400
    assert client.post("/usuarios", json={"login": "ctrl_sem_cruz", "senha": "segredo_ok", "perfil": "controlador", "id_cruzamento": 9999}, headers=adm).status_code == 400


def test_dbl_max_sequencia_int_max_limiar_dinamico_e_cruzamento_sensor(client, cenario_populado, db_memoria, monkeypatch):
    adm = auth_headers(*cenario_populado["admin"])
    opr = auth_headers(*cenario_populado["operador"])

    # 1. DBL_MAX em relatorios agregados sem 500
    resp_dbl_v = client.post(
        "/leituras",
        json={"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 1.7976931348623157e+308, "timestamp": "2026-12-01 15:00:00"},
        headers=adm,
    )
    assert resp_dbl_v.status_code == 201
    resp_dbl_p = client.post(
        "/leituras",
        json={"id_sensor": 2, "tipo_medicao": "Fluxo_Pedestres", "valor": 1.7976931348623157e+308, "timestamp": "2026-12-01 15:01:00"},
        headers=adm,
    )
    assert resp_dbl_p.status_code == 201
    assert client.get("/relatorios/media-veiculos", headers=opr).status_code == 200
    assert client.get("/relatorios/pedestres-ciclo-longo?tempo_ciclo=90", headers=opr).status_code == 200
    assert client.get("/relatorios/resumo-medicoes", headers=opr).status_code == 200

    # 2. limiar_alerta dinamico refletido ja na resposta de POST e PUT /leituras
    db_memoria.cursor().execute("UPDATE tipos_medicao SET limiar_alerta = 10.0 WHERE nome = 'Temperatura'")
    db_memoria.commit()
    resp_post_lim = client.post(
        "/leituras",
        json={"id_sensor": 3, "tipo_medicao": "Temperatura", "valor": 25.0, "timestamp": "2026-12-01 15:02:00"},
        headers=adm,
    )
    assert resp_post_lim.status_code == 201
    assert resp_post_lim.get_json()["alerta_critico"] is True
    id_temp = resp_post_lim.get_json()["id_leitura"]
    resp_put_lim = client.put(
        f"/leituras/{id_temp}",
        json={"id_sensor": 3, "tipo_medicao": "Temperatura", "valor": 12.0, "timestamp": "2026-12-01 15:03:00"},
        headers=adm,
    )
    assert resp_put_lim.status_code == 200
    assert resp_put_lim.get_json()["alerta_critico"] is True

    # 3. PUT /sensores/<id> alterando id_cruzamento de sensor com leituras retorna 409 (pre-check e trigger)
    assert client.put(
        "/sensores/1",
        json={"id_cruzamento": 2, "tipo_sensor": "Camera_Veiculos", "estado_operacao": "Ativo"},
        headers=adm,
    ).status_code == 409
    monkeypatch.setattr(SensorDAO, "possui_leituras", lambda _self, _id: False)
    assert client.put(
        "/sensores/1",
        json={"id_cruzamento": 2, "tipo_sensor": "Camera_Veiculos", "estado_operacao": "Ativo"},
        headers=adm,
    ).status_code == 409
    cur = db_memoria.cursor()
    with pytest.raises(psycopg2.IntegrityError) as exc_fk_cruz:
        cur.execute("UPDATE sensores SET id_cruzamento = 999 WHERE id_sensor = 1")
    assert exc_fk_cruz.value.pgcode == "23503"
    with pytest.raises(psycopg2.IntegrityError) as exc_nn_cruz:
        cur.execute("UPDATE sensores SET id_cruzamento = NULL WHERE id_sensor = 1")
    assert exc_nn_cruz.value.pgcode == "23502"

    # 4. LeituraDAO.inserir: lock compartilhado no auto-insert e sem setval ao inserir ID_INT_MAX
    sqls = []

    class _CurEspiao:
        def __enter__(self):
            return self

        def __exit__(self, _et, _e, _tb):
            return False

        def execute(self, sql, params=None):
            sqls.append(sql.strip())

        def fetchone(self):
            return {"id_leitura": 777}

    class _ConnEspiao:
        def cursor(self, cursor_factory=None):
            return _CurEspiao()

        def commit(self):
            pass

        def rollback(self):
            pass

    dao_esp = LeituraDAO()
    monkeypatch.setattr(LeituraDAO, "conexao", property(lambda _self: _ConnEspiao()))
    c_obj = Cruzamento(1, "Av. A", "Rua B", 60)
    s_obj = Sensor(1, "Camera_Veiculos", "Ativo", c_obj)

    dao_esp.inserir(Leitura(ID_INT_MAX, s_obj, "Fluxo_Veiculos", 5.0, "2026-12-01 15:04:00"))
    assert any("pg_advisory_xact_lock(918273645)" in q for q in sqls)
    assert not any("setval(" in q for q in sqls)

    sqls.clear()
    auto_leit = Leitura(None, s_obj, "Fluxo_Veiculos", 6.0, "2026-12-01 15:05:00")
    dao_esp.inserir(auto_leit)
    assert auto_leit.id_leitura == 777
    assert any("pg_advisory_xact_lock_shared(918273645)" in q for q in sqls)
