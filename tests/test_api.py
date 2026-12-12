import math
import re

import psycopg2
import pytest

import core.banco as banco_api
import core.bootstrap as bootstrap_api
import main as api_main
from core.definitions import ID_INT_MAX
from model.dao import SensorDAO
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
