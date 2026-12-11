import base64
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.request

from dotenv import dotenv_values
import pytest

from controlador.cliente_httpie import ClienteHTTPie
from tests.conftest import API_KEY_TESTE

REPO_ROOT = Path(__file__).resolve().parents[1]
PADRAO_TIMESTAMP_STR = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_E2E") != "1",
    reason="Defina RUN_E2E=1 para executar os testes integrados contra o Docker.",
)


def _carregar_env_e2e():
    arquivo_env = {}
    for nome_env in (".env.db", ".env.api", ".env.controlador"):
        for chave, valor in dotenv_values(REPO_ROOT / nome_env).items():
            if valor is not None and valor.strip():
                arquivo_env[chave] = valor
    env = {}
    for k in (
        "API_PORT",
        "API_KEY",
        "ADMIN_USER",
        "ADMIN_PASSWORD",
        "OPERADOR_USER",
        "OPERADOR_PASSWORD",
        "PROVISIONADOR_USER",
        "PROVISIONADOR_PASSWORD",
        "CONTROLADOR_PASSWORD",
        "CONTROLADOR_N_CRUZAMENTOS",
        "CONTROLADOR_LEITURAS_INICIAIS",
    ):
        val_env = os.environ.get(k)
        if k == "API_KEY" and val_env == API_KEY_TESTE:
            val_env = None
        env[k] = (val_env or arquivo_env.get(k) or "").strip()
    env["API_PORT"] = env["API_PORT"] or "5000"
    env["CONTROLADOR_N_CRUZAMENTOS"] = int(env["CONTROLADOR_N_CRUZAMENTOS"] or "5")
    env["CONTROLADOR_LEITURAS_INICIAIS"] = int(env["CONTROLADOR_LEITURAS_INICIAIS"] or "30")
    for obrigatoria in (
        "API_KEY",
        "ADMIN_USER",
        "ADMIN_PASSWORD",
        "OPERADOR_USER",
        "OPERADOR_PASSWORD",
        "PROVISIONADOR_USER",
        "PROVISIONADOR_PASSWORD",
        "CONTROLADOR_PASSWORD",
    ):
        assert env[obrigatoria], f"Defina {obrigatoria} nos arquivos .env.* ou ambiente para RUN_E2E=1."
    return env


def _requisitar_json(base_url, metodo, rota, api_key=None, auth=None, payload=None):
    headers = {}
    if api_key is not None:
        headers["X-API-Key"] = api_key
    if auth is not None:
        token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {token}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(f"{base_url}{rota}", data=data, headers=headers, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            corpo = resp.read().decode("utf-8")
            return resp.status, (json.loads(corpo) if corpo.strip() else None)
    except urllib.error.HTTPError as err:
        corpo = err.read().decode("utf-8", errors="replace")
        try:
            dados = json.loads(corpo) if corpo.strip() else None
        except json.JSONDecodeError:
            dados = corpo
        return err.code, dados


@pytest.fixture(scope="module")
def e2e_env():
    env = _carregar_env_e2e()
    base_url = f"http://127.0.0.1:{env['API_PORT']}"
    adm = (env["ADMIN_USER"], env["ADMIN_PASSWORD"])

    # Aguarda API saudável e sincronização inicial completa do controlador no Postgres
    n_cruz = env["CONTROLADOR_N_CRUZAMENTOS"]
    n_leit = env["CONTROLADOR_LEITURAS_INICIAIS"]
    for _ in range(60):
        try:
            status, _ = _requisitar_json(base_url, "GET", "/health")
            if status == 200:
                st_c, dados_c = _requisitar_json(base_url, "GET", "/cruzamentos", api_key=env["API_KEY"], auth=adm)
                st_s, dados_s = _requisitar_json(base_url, "GET", "/sensores", api_key=env["API_KEY"], auth=adm)
                st_res, dados_res = _requisitar_json(base_url, "GET", "/relatorios/resumo-medicoes", api_key=env["API_KEY"], auth=adm)
                cruz_ok = st_c == 200 and isinstance(dados_c, list) and len(dados_c) >= n_cruz
                sens_ok = st_s == 200 and isinstance(dados_s, list) and len(dados_s) >= n_cruz * 3
                leit_ok = (
                    st_res == 200
                    and isinstance(dados_res, list)
                    and len(dados_res) >= 3
                    and sum(item["quantidade_leituras"] for item in dados_res) >= n_leit
                )
                if cruz_ok and sens_ok and leit_ok:
                    break
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(1)
    else:
        pytest.fail("Stack Docker não respondeu ou não concluiu a sincronização inicial a tempo.")

    return {**env, "BASE_URL": base_url}


def test_e2e_health_e_api_key(e2e_env):
    base_url = e2e_env["BASE_URL"]
    assert _requisitar_json(base_url, "GET", "/health") == (200, {"status": "ok", "banco": "conectado"})
    assert _requisitar_json(base_url, "GET", "/")[0] == 401
    assert _requisitar_json(base_url, "GET", "/", api_key=e2e_env["API_KEY"])[0] == 200


def test_e2e_rbac_postgres_real(e2e_env):
    base_url = e2e_env["BASE_URL"]
    key = e2e_env["API_KEY"]
    adm = (e2e_env["ADMIN_USER"], e2e_env["ADMIN_PASSWORD"])
    opr = (e2e_env["OPERADOR_USER"], e2e_env["OPERADOR_PASSWORD"])
    prv = (e2e_env["PROVISIONADOR_USER"], e2e_env["PROVISIONADOR_PASSWORD"])
    ctrl1 = ("controlador_1", e2e_env["CONTROLADOR_PASSWORD"])

    assert _requisitar_json(base_url, "DELETE", f"/usuarios/{adm[0]}", api_key=key, auth=adm)[0] == 409
    assert _requisitar_json(base_url, "GET", "/usuarios", api_key=key, auth=opr)[0] == 403
    assert _requisitar_json(base_url, "GET", "/cruzamentos", api_key=key, auth=prv)[0] == 403
    assert _requisitar_json(
        base_url,
        "POST",
        "/usuarios",
        api_key=key,
        auth=prv,
        payload={"login": "teste_blk_adm", "senha": "segredo_e2e", "perfil": "admin"},
    )[0] == 403

    assert _requisitar_json(base_url, "GET", "/cruzamentos/1", api_key=key, auth=ctrl1)[0] == 200
    assert _requisitar_json(base_url, "GET", "/cruzamentos/2", api_key=key, auth=ctrl1)[0] == 403
    assert _requisitar_json(
        base_url,
        "POST",
        "/leituras",
        api_key=key,
        auth=ctrl1,
        payload={
            "id_leitura": 990001,
            "id_sensor": 1,
            "tipo_medicao": "Fluxo_Veiculos",
            "valor": 15,
            "timestamp": "2026-12-01 14:00:00",
        },
    )[0] == 403

    id_leitura_criada = None
    try:
        st_l, dados_l = _requisitar_json(
            base_url,
            "POST",
            "/leituras",
            api_key=key,
            auth=ctrl1,
            payload={
                "id_sensor": 1,
                "tipo_medicao": "Fluxo_Veiculos",
                "valor": 22.0,
                "timestamp": "2026-12-01 14:05:00",
            },
        )
        assert st_l == 201
        id_leitura_criada = dados_l["id_leitura"]

        st_c, _ = _requisitar_json(
            base_url,
            "POST",
            "/cruzamentos",
            api_key=key,
            auth=prv,
            payload={"id_cruzamento": 99001, "via_principal": "Av. E2E", "via_transversal": "Rua E2E", "tempo_ciclo": 75},
        )
        assert st_c == 201
        st_u, _ = _requisitar_json(
            base_url,
            "POST",
            "/usuarios",
            api_key=key,
            auth=prv,
            payload={"login": "controlador_99001", "senha": e2e_env["CONTROLADOR_PASSWORD"], "perfil": "controlador", "id_cruzamento": 99001},
        )
        assert st_u == 201
    finally:
        if id_leitura_criada is not None:
            _requisitar_json(base_url, "DELETE", f"/leituras/{id_leitura_criada}", api_key=key, auth=adm)
        _requisitar_json(base_url, "DELETE", "/cruzamentos/99001", api_key=key, auth=adm)


def test_e2e_relatorios_join_postgres(e2e_env):
    base_url = e2e_env["BASE_URL"]
    key = e2e_env["API_KEY"]
    opr = (e2e_env["OPERADOR_USER"], e2e_env["OPERADOR_PASSWORD"])

    for rota in (
        "/sensores?id_cruzamento=1",
        "/sensores?estado_operacao=Falha",
        "/leituras/top-temperaturas",
        "/leituras/alertas?valor_minimo=75",
        "/leituras/alto-fluxo?valor_minimo=30",
        "/leituras/recentes?id_cruzamento=1",
        "/relatorios/media-veiculos",
        "/relatorios/resumo-medicoes",
        "/relatorios/pedestres-ciclo-longo?tempo_ciclo=90",
        "/relatorios/sensores-ativos",
    ):
        status, dados = _requisitar_json(base_url, "GET", rota, api_key=key, auth=opr)
        assert status == 200, f"Falha na rota {rota}: status={status} dados={dados}"
        assert isinstance(dados, list) and len(dados) >= 1

    _, media_v = _requisitar_json(base_url, "GET", "/relatorios/media-veiculos", api_key=key, auth=opr)
    assert isinstance(media_v[0]["media_veiculos"], (int, float))

    for rota_ts in (
        "/leituras",
        "/leituras/top-temperaturas",
        "/leituras/alertas?valor_minimo=75",
        "/leituras/alto-fluxo?valor_minimo=30",
        "/leituras/recentes?id_cruzamento=1",
    ):
        st_ts, dados_ts = _requisitar_json(base_url, "GET", rota_ts, api_key=key, auth=opr)
        assert st_ts == 200
        assert all(PADRAO_TIMESTAMP_STR.fullmatch(item["timestamp"]) for item in dados_ts)


def test_e2e_integridade_3nf_e_timestamp(e2e_env):
    base_url = e2e_env["BASE_URL"]
    key = e2e_env["API_KEY"]
    adm = (e2e_env["ADMIN_USER"], e2e_env["ADMIN_PASSWORD"])

    st_put, _ = _requisitar_json(
        base_url,
        "PUT",
        "/sensores/1",
        api_key=key,
        auth=adm,
        payload={"id_cruzamento": 1, "tipo_sensor": "Sensor_Temperatura", "estado_operacao": "Ativo"},
    )
    assert st_put == 409

    st_ts_bad, _ = _requisitar_json(
        base_url,
        "POST",
        "/leituras",
        api_key=key,
        auth=adm,
        payload={
            "id_sensor": 1,
            "tipo_medicao": "Fluxo_Veiculos",
            "valor": 10.0,
            "timestamp": "2026-02-31 99:99:99",
        },
    )
    assert st_ts_bad == 400

    id_criada = None
    ids_extremos = []
    try:
        st_post, dados_post = _requisitar_json(
            base_url,
            "POST",
            "/leituras",
            api_key=key,
            auth=adm,
            payload={
                "id_sensor": 1,
                "tipo_medicao": "Fluxo_Veiculos",
                "valor": 18.5,
                "timestamp": "2026-12-01 15:30:00",
            },
        )
        assert st_post == 201
        assert dados_post["timestamp"] == "2026-12-01 15:30:00"
        id_criada = dados_post["id_leitura"]

        st_get, dados_get = _requisitar_json(base_url, "GET", f"/leituras/{id_criada}", api_key=key, auth=adm)
        assert st_get == 200
        assert dados_get["timestamp"] == "2026-12-01 15:30:00"
        assert PADRAO_TIMESTAMP_STR.fullmatch(dados_get["timestamp"])

        # Verifica resistencia a overflow 22003 no AVG(l.valor::numeric) no Postgres real
        for ts_ext in ("2026-12-01 15:31:00", "2026-12-01 15:32:00"):
            st_e, dados_e = _requisitar_json(
                base_url,
                "POST",
                "/leituras",
                api_key=key,
                auth=adm,
                payload={"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 1e308, "timestamp": ts_ext},
            )
            assert st_e == 201
            ids_extremos.append(dados_e["id_leitura"])
        st_res_ext, _ = _requisitar_json(base_url, "GET", "/relatorios/resumo-medicoes", api_key=key, auth=adm)
        assert st_res_ext == 200

        # Escape de curinga ILIKE no Postgres real
        st_pct, dados_pct = _requisitar_json(base_url, "GET", "/cruzamentos?localizacao=%25", api_key=key, auth=adm)
        assert st_pct == 200 and dados_pct == []
    finally:
        if id_criada is not None:
            _requisitar_json(base_url, "DELETE", f"/leituras/{id_criada}", api_key=key, auth=adm)
        for id_ext in ids_extremos:
            _requisitar_json(base_url, "DELETE", f"/leituras/{id_ext}", api_key=key, auth=adm)


def test_e2e_cliente_httpie_real_utf8(e2e_env):
    cliente = ClienteHTTPie(e2e_env["BASE_URL"], e2e_env["API_KEY"])
    assert cliente.verificar_saude().status == 200

    adm = (e2e_env["ADMIN_USER"], e2e_env["ADMIN_PASSWORD"])
    prv = (e2e_env["PROVISIONADOR_USER"], e2e_env["PROVISIONADOR_PASSWORD"])
    try:
        resp = cliente.criar_cruzamento(
            {
                "id_cruzamento": 99002,
                "via_principal": "Av. São João",
                "via_transversal": "Rua Conceição",
                "tempo_ciclo": 60,
            },
            prv[0],
            prv[1],
        )
        assert resp.status == 201
        assert resp.dados["via_principal"] == "Av. São João"
        assert resp.dados["via_transversal"] == "Rua Conceição"
    finally:
        _requisitar_json(e2e_env["BASE_URL"], "DELETE", "/cruzamentos/99002", api_key=e2e_env["API_KEY"], auth=adm)
