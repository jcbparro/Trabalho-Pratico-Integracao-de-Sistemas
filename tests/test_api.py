import pytest

import core.banco as banco_api
import core.bootstrap as bootstrap_api
import main as api_main
from core.definitions import ID_INT_MAX
from model.modelos import Cruzamento, Leitura, Sensor
from tests.conftest import API_KEY_TESTE, auth_headers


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

    top = client.get("/leituras/top-temperaturas", headers=opr)
    assert top.status_code == 200
    assert top.get_json()[0]["temperatura_c"] == 81.5

    alertas = client.get("/leituras/alertas?valor_minimo=75", headers=opr)
    assert alertas.status_code == 200
    assert len(alertas.get_json()) == 1

    alto_fluxo = client.get("/leituras/alto-fluxo?valor_minimo=30", headers=opr)
    assert alto_fluxo.status_code == 200
    assert alto_fluxo.get_json()[0]["qtd_pedestres"] == 42.0

    recentes = client.get("/leituras/recentes?id_cruzamento=1", headers=opr)
    assert recentes.status_code == 200
    assert len(recentes.get_json()) == 4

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

    for ts_invalido in ("26-12-01 10:00:00", "２０２６-12-01 10:00:00", "2026-02-30 10:00:00"):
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
