import base64
import concurrent.futures
import json
import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request

from dotenv import dotenv_values
import pytest
import urllib3

from controlador.cliente_httpie import ClienteHTTPie
from tests.conftest import API_KEY_TESTE

REPO_ROOT = Path(__file__).resolve().parents[1]
PADRAO_TIMESTAMP_STR = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
_OPENER_SEM_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))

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
        "CONTROLADOR_INTERVALO_SEGUNDOS",
        "SQLITE_PATH",
    ):
        val_env = os.environ.get(k)
        if k == "API_KEY" and val_env == API_KEY_TESTE:
            val_env = None
        env[k] = (val_env or arquivo_env.get(k) or "").strip()
    env["API_PORT"] = env["API_PORT"] or "5000"
    env["SQLITE_PATH"] = env["SQLITE_PATH"] or "/data/controlador.db"
    env["CONTROLADOR_N_CRUZAMENTOS"] = int(env["CONTROLADOR_N_CRUZAMENTOS"] or "5")
    env["CONTROLADOR_LEITURAS_INICIAIS"] = int(env["CONTROLADOR_LEITURAS_INICIAIS"] or "30")
    env["CONTROLADOR_INTERVALO_SEGUNDOS"] = float(env["CONTROLADOR_INTERVALO_SEGUNDOS"] or "10")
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
        with _OPENER_SEM_PROXY.open(req, timeout=10) as resp:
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

    st_put_cruz, _ = _requisitar_json(
        base_url,
        "PUT",
        "/sensores/1",
        api_key=key,
        auth=adm,
        payload={"id_cruzamento": 2, "tipo_sensor": "Camera_Veiculos", "estado_operacao": "Ativo"},
    )
    assert st_put_cruz == 409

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

        # Verifica resistencia a overflow 22003 no AVG(l.valor::numeric) com 1e308 e DBL_MAX no Postgres real
        for val_ext, ts_ext in ((1e308, "2026-12-01 15:31:00"), (1.7976931348623157e+308, "2026-12-01 15:32:00")):
            st_e, dados_e = _requisitar_json(
                base_url,
                "POST",
                "/leituras",
                api_key=key,
                auth=adm,
                payload={"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": val_ext, "timestamp": ts_ext},
            )
            assert st_e == 201
            ids_extremos.append(dados_e["id_leitura"])
        st_e_ped, dados_e_ped = _requisitar_json(
            base_url,
            "POST",
            "/leituras",
            api_key=key,
            auth=adm,
            payload={"id_sensor": 2, "tipo_medicao": "Fluxo_Pedestres", "valor": 1.7976931348623157e+308, "timestamp": "2026-12-01 15:32:30"},
        )
        assert st_e_ped == 201
        ids_extremos.append(dados_e_ped["id_leitura"])
        assert _requisitar_json(base_url, "GET", "/relatorios/resumo-medicoes", api_key=key, auth=adm)[0] == 200
        assert _requisitar_json(base_url, "GET", "/relatorios/media-veiculos", api_key=key, auth=adm)[0] == 200
        assert _requisitar_json(base_url, "GET", "/relatorios/pedestres-ciclo-longo?tempo_ciclo=90", api_key=key, auth=adm)[0] == 200

        # Insercao explicita de ID_INT_MAX nao esgota a sequencia para insercoes automaticas seguintes
        st_max, dados_max = _requisitar_json(
            base_url,
            "POST",
            "/leituras",
            api_key=key,
            auth=adm,
            payload={
                "id_leitura": 2147483647,
                "id_sensor": 1,
                "tipo_medicao": "Fluxo_Veiculos",
                "valor": 5.0,
                "timestamp": "2026-12-01 15:33:00",
            },
        )
        assert st_max == 201
        ids_extremos.append(dados_max["id_leitura"])
        st_auto, dados_auto = _requisitar_json(
            base_url,
            "POST",
            "/leituras",
            api_key=key,
            auth=adm,
            payload={"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 6.0, "timestamp": "2026-12-01 15:33:01"},
        )
        assert st_auto == 201 and dados_auto["id_leitura"] < 2147483647
        ids_extremos.append(dados_auto["id_leitura"])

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


def _rodar_compose(*args, timeout=60):
    return subprocess.run(
        ["docker", "compose", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        timeout=timeout,
    )


def _consultar_sqlite_controlador(sqlite_path):
    script = (
        "import json, sqlite3, sys; "
        "c = sqlite3.connect(sys.argv[1], timeout=15); "
        "c.execute('PRAGMA query_only = ON'); "
        "pend = c.execute('SELECT id_local, id_sensor, valor, timestamp, tentativas "
        "FROM leituras_locais WHERE enviado = 0 ORDER BY id_local ASC').fetchall(); "
        "env = c.execute('SELECT id_local, id_leitura_api, id_sensor, valor, timestamp "
        "FROM leituras_locais WHERE enviado = 1 ORDER BY id_local ASC').fetchall(); "
        "c.close(); "
        "print(json.dumps({'pendentes': pend, 'enviadas': env}))"
    )
    res = _rodar_compose("exec", "-T", "controlador", "python", "-c", script, sqlite_path, timeout=20)
    return json.loads(res.stdout)


def _consultar_postgres_json(sql):
    cmd_pg = 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t -A -c "$1"'
    res = _rodar_compose("exec", "-T", "db", "sh", "-c", cmd_pg, "--", sql, timeout=20)
    return res.stdout.strip()


def _headers_basicos(api_key, login, senha, com_json=False):
    token = base64.b64encode(f"{login}:{senha}".encode("utf-8")).decode("ascii")
    headers = {"X-API-Key": api_key, "Authorization": f"Basic {token}"}
    if com_json:
        headers["Content-Type"] = "application/json"
    return headers


def test_e2e_caos_store_and_forward(e2e_env):
    intervalo = e2e_env["CONTROLADOR_INTERVALO_SEGUNDOS"]
    if intervalo <= 0:
        pytest.skip("Requer CONTROLADOR_INTERVALO_SEGUNDOS > 0 para testar acúmulo contínuo.")

    sqlite_path = e2e_env["SQLITE_PATH"]
    base_url = e2e_env["BASE_URL"]
    n_leit = e2e_env["CONTROLADOR_LEITURAS_INICIAIS"]

    # Garante fila local drenada antes de derrubar a API
    prazo_base = time.monotonic() + max(25.0, intervalo + 15.0)
    while time.monotonic() < prazo_base:
        snap = _consultar_sqlite_controlador(sqlite_path)
        if not snap["pendentes"] and len(snap["enviadas"]) >= n_leit:
            break
        time.sleep(1.0)
    else:
        pytest.fail("Fila inicial do controlador não drenou antes do teste de caos.")

    pendentes_queda = {}
    try:
        _rodar_compose("stop", "api")

        prazo_acumulo = time.monotonic() + max(40.0, intervalo * 4.0)
        while time.monotonic() < prazo_acumulo:
            snap_queda = _consultar_sqlite_controlador(sqlite_path)
            if len(snap_queda["pendentes"]) >= 2:
                pendentes_queda = {
                    int(row[0]): (int(row[1]), float(row[2]), row[3])
                    for row in snap_queda["pendentes"]
                }
                break
            time.sleep(1.0)
        else:
            pytest.fail("Controlador não acumulou ao menos 2 leituras pendentes com a API parada.")

        _rodar_compose("start", "api")

        prazo_health = time.monotonic() + 30.0
        while time.monotonic() < prazo_health:
            try:
                st_h, _ = _requisitar_json(base_url, "GET", "/health")
                if st_h == 200:
                    break
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(0.5)
        else:
            pytest.fail("API não retornou /health 200 após start no teste de caos.")

        snap_final = None
        prazo_dreno = time.monotonic() + max(45.0, intervalo * 4.5)
        while time.monotonic() < prazo_dreno:
            snap_atual = _consultar_sqlite_controlador(sqlite_path)
            ids_enviados = {int(row[0]) for row in snap_atual["enviadas"]}
            if not snap_atual["pendentes"] and set(pendentes_queda).issubset(ids_enviados):
                snap_final = snap_atual
                break
            time.sleep(1.0)
        else:
            pytest.fail("Leituras acumuladas durante a queda não foram drenadas a tempo.")
    finally:
        try:
            st_check, _ = _requisitar_json(base_url, "GET", "/health")
        except (urllib.error.URLError, OSError):
            st_check = None
        if st_check != 200:
            _rodar_compose("start", "api")
            for _ in range(60):
                try:
                    if _requisitar_json(base_url, "GET", "/health")[0] == 200:
                        break
                except (urllib.error.URLError, OSError):
                    pass
                time.sleep(0.5)

    enviadas_por_local = {int(row[0]): row for row in snap_final["enviadas"]}
    assert set(pendentes_queda).issubset(enviadas_por_local)

    todos_ids_api = [row[1] for row in snap_final["enviadas"]]
    assert all(type(id_api) is int and id_api > 0 for id_api in todos_ids_api)
    assert len(todos_ids_api) == len(set(todos_ids_api))

    pg_rows = json.loads(
        _consultar_postgres_json(
            "SELECT COALESCE(json_agg(json_build_array("
            "id_leitura, id_sensor, valor, TO_CHAR(timestamp, 'YYYY-MM-DD HH24:MI:SS')"
            ")), '[]'::json) FROM leituras;"
        )
    )
    por_id_pg = {int(row[0]): row for row in pg_rows}

    for id_local, (sq_sensor, sq_valor, sq_ts) in pendentes_queda.items():
        row_sq = enviadas_por_local[id_local]
        id_api = int(row_sq[1])
        assert id_api in por_id_pg
        pg_row = por_id_pg[id_api]
        assert int(pg_row[1]) == sq_sensor
        assert pg_row[3] == sq_ts
        assert math.isclose(float(pg_row[2]), sq_valor, rel_tol=1e-9, abs_tol=1e-9)

        qtd_sqlite = sum(
            1
            for row in snap_final["enviadas"]
            if int(row[2]) == sq_sensor
            and row[4] == sq_ts
            and math.isclose(float(row[3]), sq_valor, rel_tol=1e-9, abs_tol=1e-9)
        )
        qtd_postgres = sum(
            1
            for row in pg_rows
            if int(row[1]) == sq_sensor
            and row[3] == sq_ts
            and math.isclose(float(row[2]), sq_valor, rel_tol=1e-9, abs_tol=1e-9)
        )
        assert qtd_sqlite >= 1
        assert qtd_postgres == qtd_sqlite

    logs_ctrl = _rodar_compose("logs", "--no-color", "controlador").stdout
    assert "database is locked" not in logs_ctrl
    assert "OperationalError" not in logs_ctrl

    print(
        f"[CAOS] acumuladas={len(pendentes_queda)} entregues={len(pendentes_queda)} "
        f"ids_api_unicos={len(todos_ids_api)} perda=0 duplicacao=0"
    )


def test_e2e_estresse_concorrencia_32_threads(e2e_env):
    base_url = e2e_env["BASE_URL"]
    key = e2e_env["API_KEY"]
    adm = (e2e_env["ADMIN_USER"], e2e_env["ADMIN_PASSWORD"])
    opr = (e2e_env["OPERADOR_USER"], e2e_env["OPERADOR_PASSWORD"])
    ctrl1 = ("controlador_1", e2e_env["CONTROLADOR_PASSWORD"])

    st_list, dados_list = _requisitar_json(base_url, "GET", "/leituras", api_key=key, auth=adm)
    assert st_list == 200 and isinstance(dados_list, list) and len(dados_list) >= 1
    id_existente = int(dados_list[0]["id_leitura"])

    hdr_adm = _headers_basicos(key, *adm, com_json=False)
    hdr_adm_json = _headers_basicos(key, *adm, com_json=True)
    hdr_opr = _headers_basicos(key, *opr, com_json=False)
    hdr_ctrl = _headers_basicos(key, *ctrl1, com_json=False)
    hdr_ctrl_json = _headers_basicos(key, *ctrl1, com_json=True)

    pool = urllib3.PoolManager(
        num_pools=4,
        maxsize=32,
        block=True,
        retries=False,
        timeout=urllib3.Timeout(connect=5.0, read=25.0),
    )

    body_post_valido = json.dumps(
        {"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 17.5, "timestamp": "2026-12-01 16:00:00"}
    ).encode("utf-8")
    body_cruz_dup = json.dumps(
        {"id_cruzamento": 1, "via_principal": "Av. Stress", "via_transversal": "Rua Stress", "tempo_ciclo": 60}
    ).encode("utf-8")
    body_leit_dup = json.dumps(
        {
            "id_leitura": id_existente,
            "id_sensor": 1,
            "tipo_medicao": "Fluxo_Veiculos",
            "valor": 19.0,
            "timestamp": "2026-12-01 16:01:00",
        }
    ).encode("utf-8")
    body_leit_neg = json.dumps(
        {"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": -10.0, "timestamp": "2026-12-01 16:02:00"}
    ).encode("utf-8")
    body_leit_ts_inv = json.dumps(
        {"id_sensor": 1, "tipo_medicao": "Fluxo_Veiculos", "valor": 10.0, "timestamp": "2026-02-31 99:99:99"}
    ).encode("utf-8")

    lock = threading.Lock()
    resultados = []
    latencias_ms = []
    ids_criados = []
    erros_transporte = []

    duracao_alvo = 10.0
    t_inicio = time.perf_counter()
    prazo = t_inicio + duracao_alvo

    def _trabalhador(worker_id):
        seq = 0
        while time.perf_counter() < prazo:
            op = (worker_id + seq) % 10
            seq += 1

            if op in (0, 3, 6):
                metodo, rota = "POST", "/leituras"
                hdrs = hdr_ctrl_json if op != 6 else hdr_adm_json
                body = body_post_valido
                esperado = 201
            elif op == 1:
                metodo, rota, hdrs, body, esperado = "GET", "/relatorios/resumo-medicoes", hdr_opr, None, 200
            elif op == 4:
                metodo, rota, hdrs, body, esperado = "GET", "/relatorios/media-veiculos", hdr_opr, None, 200
            elif op == 7:
                metodo, rota, hdrs, body, esperado = "GET", "/leituras/top-temperaturas", hdr_opr, None, 200
            elif op == 9:
                metodo, rota, hdrs, body, esperado = "GET", "/leituras/recentes?id_cruzamento=1", hdr_ctrl, None, 200
            elif op == 2:
                metodo, rota, hdrs, body, esperado = "POST", "/cruzamentos", hdr_adm_json, body_cruz_dup, 409
            elif op == 5:
                metodo, rota, hdrs, body, esperado = "DELETE", "/sensores/1", hdr_adm, None, 409
            else:
                sub = (worker_id + seq) % 3
                if sub == 0:
                    metodo, rota, hdrs, body, esperado = "POST", "/leituras", hdr_adm_json, body_leit_dup, 409
                elif sub == 1:
                    metodo, rota, hdrs, body, esperado = "POST", "/leituras", hdr_ctrl_json, body_leit_neg, 400
                else:
                    metodo, rota, hdrs, body, esperado = "POST", "/leituras", hdr_ctrl_json, body_leit_ts_inv, 400

            t0 = time.perf_counter()
            try:
                resp = pool.request(metodo, f"{base_url}{rota}", body=body, headers=hdrs)
                t1 = time.perf_counter()
                id_novo = None
                if resp.status == 201:
                    dados = json.loads(resp.data.decode("utf-8"))
                    id_novo = dados.get("id_leitura")
                with lock:
                    resultados.append((metodo, rota, esperado, resp.status))
                    latencias_ms.append((t1 - t0) * 1000.0)
                    if id_novo is not None:
                        ids_criados.append(id_novo)
            except Exception as exc:
                with lock:
                    erros_transporte.append(f"{metodo} {rota}: {exc}")

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=32) as executor:
            futuros = [executor.submit(_trabalhador, wid) for wid in range(32)]
            for fut in futuros:
                fut.result()
        duracao_real = time.perf_counter() - t_inicio

        assert erros_transporte == [], f"Falhas de transporte no estresse: {erros_transporte[:5]}"
        status_5xx = [r for r in resultados if r[3] >= 500]
        assert status_5xx == [], f"Respostas >= 500 detectadas: {status_5xx[:5]}"
        divergencias = [r for r in resultados if r[2] != r[3]]
        assert divergencias == [], f"Status inesperado: {divergencias[:5]}"
        assert len(resultados) >= 40
        assert len(ids_criados) >= 10
        assert len(ids_criados) == len(set(ids_criados))

        assert _requisitar_json(base_url, "GET", "/health")[0] == 200

        pg_ids = set(
            json.loads(
                _consultar_postgres_json("SELECT COALESCE(json_agg(id_leitura), '[]'::json) FROM leituras;")
            )
        )
        assert set(ids_criados).issubset(pg_ids)

        stats_pg = json.loads(
            _consultar_postgres_json(
                "SELECT json_build_object("
                "'abortadas', (SELECT COUNT(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND state = 'idle in transaction (aborted)'), "
                "'ativas', (SELECT COUNT(*) FROM pg_stat_activity WHERE datname = current_database())"
                ");"
            )
        )
        assert stats_pg["abortadas"] == 0
        assert stats_pg["ativas"] <= 25

        logs_api = _rodar_compose("logs", "--no-color", "api").stdout
        assert "PoolError" not in logs_api
        assert "Traceback" not in logs_api

        logs_ctrl = _rodar_compose("logs", "--no-color", "controlador").stdout
        assert "database is locked" not in logs_ctrl
        assert "OperationalError" not in logs_ctrl

        lat_ord = sorted(latencias_ms)
        p50 = lat_ord[min(len(lat_ord) - 1, math.ceil(0.50 * len(lat_ord)) - 1)]
        p95 = lat_ord[min(len(lat_ord) - 1, math.ceil(0.95 * len(lat_ord)) - 1)]
        throughput = len(resultados) / duracao_real
        print(
            f"[ESTRESSE-32T] total={len(resultados)} criadas={len(ids_criados)} 5xx=0 "
            f"duracao={duracao_real:.2f}s throughput={throughput:.2f} req/s "
            f"p50={p50:.1f}ms p95={p95:.1f}ms max={lat_ord[-1]:.1f}ms"
        )
    finally:
        if ids_criados:
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as limpeza:
                list(
                    limpeza.map(
                        lambda id_l: pool.request("DELETE", f"{base_url}/leituras/{id_l}", headers=hdr_adm),
                        ids_criados,
                    )
                )
        pool.clear()
