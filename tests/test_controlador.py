import base64
import json
import sqlite3
import subprocess
import threading

import pytest

from controlador.banco_local import BancoLocal, resolver_caminho_schema
from controlador.cliente_httpie import ClienteHTTPie, FILTRO_WARNING_PKG, RespostaHTTP
from controlador.gerador import GeradorTelemetria
import controlador.main as ctrl_main


def test_banco_local_schema_fks_checks_e_store_and_forward(tmp_path):
    db_path = tmp_path / "controlador.db"
    with BancoLocal(db_path) as banco:
        modo = banco.conexao.execute("PRAGMA journal_mode").fetchone()[0]
        assert modo.lower() == "wal"

        tabelas = {
            linha["name"]
            for linha in banco.conexao.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
        assert {
            "tipos_medicao_locais",
            "tipos_sensores_locais",
            "estados_operacao_locais",
            "cruzamentos_locais",
            "sensores_locais",
            "leituras_locais",
        }.issubset(tabelas)

        colunas_leituras = {
            linha["name"]
            for linha in banco.conexao.execute("PRAGMA table_info(leituras_locais)").fetchall()
        }
        assert "tipo_medicao" not in colunas_leituras

        with pytest.raises(sqlite3.IntegrityError):
            banco.conexao.execute(
                "INSERT INTO sensores_locais (id_sensor, id_cruzamento, id_tipo_sensor, id_estado_operacao) "
                "VALUES (1, 999, 1, 1)"
            )

        with pytest.raises(sqlite3.IntegrityError):
            banco.conexao.execute(
                "INSERT INTO cruzamentos_locais (id_cruzamento, via_principal, via_transversal, tempo_ciclo, login_controlador) "
                "VALUES (1, 'Av. Igual', 'Av. Igual', 60, 'controlador_1')"
            )

        with pytest.raises(sqlite3.IntegrityError):
            banco.conexao.execute(
                "INSERT INTO cruzamentos_locais (id_cruzamento, via_principal, via_transversal, tempo_ciclo, login_controlador) "
                "VALUES (1, 'Av. A', 'Rua B', 60, 'controlador/1')"
            )

        with pytest.raises(sqlite3.IntegrityError):
            banco.conexao.execute(
                "INSERT INTO cruzamentos_locais (id_cruzamento, via_principal, via_transversal, tempo_ciclo, login_controlador) "
                "VALUES (1, 'Av. A', 'Rua B', 60, 'ctrl\n1')"
            )

        with pytest.raises(sqlite3.IntegrityError):
            banco.conexao.execute(
                "INSERT INTO cruzamentos_locais (id_cruzamento, via_principal, via_transversal, tempo_ciclo, login_controlador) "
                "VALUES (1, 'Av. A', 'Rua B', 10, 'controlador_1')"
            )

        gerador = GeradorTelemetria(seed=42)
        cruzamentos = gerador.gerar_cruzamentos(1)
        sensores = gerador.gerar_sensores(cruzamentos)
        leituras = gerador.gerar_leituras_iniciais(cruzamentos, sensores, 3)
        banco.salvar_topologia_inicial(cruzamentos, sensores, leituras)

        with pytest.raises(sqlite3.IntegrityError):
            banco.inserir_leitura(1, -1.0, "2026-12-01 10:00:00")

        with pytest.raises(sqlite3.IntegrityError):
            banco.inserir_leitura(1, 10.0, "2026-02-31 10:00:00")

        for invalido in (float("inf"), float("-inf"), float("nan")):
            with pytest.raises(sqlite3.IntegrityError):
                banco.inserir_leitura(1, invalido, "2026-12-01 10:00:00")

        with pytest.raises(sqlite3.IntegrityError):
            banco.conexao.execute("UPDATE sensores_locais SET id_tipo_sensor = 3 WHERE id_sensor = 1")

        # Sensor de temperatura (#3) aceita valor negativo
        id_temp_neg = banco.inserir_leitura(3, -2.5, "2026-12-01 10:02:00")
        assert id_temp_neg > 0

        assert banco.marcar_cruzamento_sincronizado(1) == 1
        assert banco.marcar_sensor_sincronizado(1) == 1
        pendentes = banco.listar_leituras_pendentes()
        assert pendentes[0]["tipo_medicao"] in ("Temperatura", "Fluxo_Veiculos", "Fluxo_Pedestres")
        id_local = pendentes[0]["id_local"]

        assert banco.registrar_falha_leitura(id_local, status_http=503, erro="indisponivel") == 1
        assert banco.marcar_leitura_enviada(id_local, 77, status_http=201, enviado_em="2026-12-01 10:10:00") == 1

        # Preserva registro já enviado mesmo com chamadas posteriores
        assert banco.marcar_leitura_enviada(id_local, 99, status_http=201, enviado_em="2026-12-01 10:15:00") == 0
        assert banco.registrar_falha_leitura(id_local, status_http=500, erro="tarde") == 0

        linha = banco.conexao.execute(
            "SELECT enviado, id_leitura_api, tentativas, ultimo_erro FROM leituras_locais WHERE id_local = ?",
            (id_local,),
        ).fetchone()
        assert linha["enviado"] == 1
        assert linha["id_leitura_api"] == 77
        assert linha["tentativas"] == 2
        assert linha["ultimo_erro"] is None

        # Limite de tentativas evita loop infinito em erros permanentes 400
        id_ruim = banco.inserir_leitura(1, 12.0, "2026-12-01 10:20:00")
        for _ in range(3):
            assert banco.registrar_falha_leitura(id_ruim, status_http=400, erro="payload invalido") == 1
        assert all(item["id_local"] != id_ruim for item in banco.listar_leituras_pendentes())


def test_gerador_telemetria_determinismo_e_limites():
    from datetime import datetime

    ref = datetime(2026, 12, 1, 12, 0, 0)
    g1 = GeradorTelemetria(seed=123)
    g2 = GeradorTelemetria(seed=123)

    c1 = g1.gerar_cruzamentos(3)
    s1 = g1.gerar_sensores(c1)
    l1 = g1.gerar_leituras_iniciais(c1, s1, 10, referencia=ref)

    c2 = g2.gerar_cruzamentos(3)
    s2 = g2.gerar_sensores(c2)
    l2 = g2.gerar_leituras_iniciais(c2, s2, 10, referencia=ref)

    assert c1 == c2 and s1 == s2 and l1 == l2
    assert c1[0]["tempo_ciclo"] >= 90
    assert all(s["estado_operacao"] == "Ativo" for s in s1 if s["id_cruzamento"] == 1)
    assert any(l["tipo_medicao"] == "Temperatura" and l["valor"] >= 75.0 for l in l1)
    assert any(l["tipo_medicao"] == "Fluxo_Pedestres" and l["valor"] >= 30.0 for l in l1)
    assert any(l["tipo_medicao"] == "Fluxo_Veiculos" and l["valor"] >= 50.0 for l in l1)

    g_min = GeradorTelemetria(seed=1)
    c_min = g_min.gerar_cruzamentos(1)
    s_min = g_min.gerar_sensores(c_min)
    assert len(s_min) == 3
    assert g_min.gerar_leituras_iniciais(c_min, s_min, 0, referencia=ref) == []
    assert len(g_min.gerar_leituras_iniciais(c_min, s_min, 1, referencia=ref)) == 1
    assert len(g_min.gerar_leituras_iniciais(c_min, s_min, 2, referencia=ref)) == 2

    with pytest.raises(ValueError):
        g_min.gerar_cruzamentos(0)
    with pytest.raises(ValueError):
        g_min.gerar_leituras_iniciais(c_min, s_min, -1)


def test_cliente_httpie_comando_parsing_e_sanitizacao(monkeypatch):
    chamadas = []
    sessoes_capturadas = []

    def fake_run(cmd, **kwargs):
        sessao_lida = None
        caminho_sessao = None
        for arg in cmd:
            if arg.startswith("--session-read-only="):
                caminho_sessao = arg.split("=", 1)[1]
                with open(caminho_sessao, "r", encoding="utf-8") as arq:
                    sessao_lida = json.load(arq)
        chamadas.append((cmd, kwargs, caminho_sessao))
        sessoes_capturadas.append(sessao_lida)
        if cmd[-2] == "GET":
            stdout = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{\"status\": \"ok\"}"
            return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="pkg_resources is deprecated\n")
        stdout = (
            "HTTP/1.1 100 Continue\r\n\r\n"
            "HTTP/1.1 201 Created\r\nContent-Type: application/json\r\n\r\n"
            "{\"id_leitura\": 12, \"via\": \"Av. São João\"}"
        )
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    cliente = ClienteHTTPie("http://api:5000", "=chave-secreta")

    saude = cliente.verificar_saude()
    assert saude == RespostaHTTP(200, {"status": "ok"}, None)
    cmd_get, kw_get, sess_get_path = chamadas[0]
    assert "--pretty=none" in cmd_get
    assert "--print=hb" in cmd_get
    assert "--ignore-stdin" in cmd_get
    assert sess_get_path is None
    assert all("=chave-secreta" not in arg for arg in cmd_get)
    assert FILTRO_WARNING_PKG in kw_get["env"]["PYTHONWARNINGS"]

    resp_post = cliente.enviar_leitura(
        {"id_sensor": 1, "tipo_medicao": "Temperatura", "valor": 30.0, "timestamp": "2026-12-01 10:00:00"},
        "controlador_1",
        "senha_super_secreta",
    )
    assert resp_post.status == 201
    assert resp_post.dados["id_leitura"] == 12
    cmd_post, kw_post, sess_post_path = chamadas[1]
    assert "--ignore-stdin" not in cmd_post
    # Credenciais e API Key nao vazam em argv; vao via sessao temporaria removida no finally
    assert all("senha_super_secreta" not in arg for arg in cmd_post)
    assert all("=chave-secreta" not in arg for arg in cmd_post)
    assert sess_post_path is not None
    assert not __import__("os").path.exists(sess_post_path)
    assert sessoes_capturadas[1]["auth"] == {"type": "basic", "raw_auth": "controlador_1:senha_super_secreta"}
    assert sessoes_capturadas[1]["headers"] == [{"name": "X-API-Key", "value": "=chave-secreta"}]
    assert json.loads(kw_post["input"])["id_sensor"] == 1

    # Sanitização de segredos e Base64 em erros
    par_b64 = base64.b64encode(b"prov:pwd_prov").decode("ascii")

    def fake_run_erro(cmd, **kwargs):
        return subprocess.CompletedProcess(
            cmd,
            1,
            stdout="",
            stderr=(
                "UserWarning: pkg_resources is deprecated\n"
                f"Falha com =chave-secreta, Basic {par_b64} e senha_ctrl_alvo"
            ),
        )

    monkeypatch.setattr(subprocess, "run", fake_run_erro)
    resp_err = cliente.criar_usuario_controlador("controlador_1", "senha_ctrl_alvo", 1, "prov", "pwd_prov")
    assert resp_err.status is None
    assert "pkg_resources" not in resp_err.erro
    assert "=chave-secreta" not in resp_err.erro
    assert par_b64 not in resp_err.erro
    assert "senha_ctrl_alvo" not in resp_err.erro
    assert "***" in resp_err.erro

    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired("http", 10)))
    assert "Timeout" in cliente.verificar_saude().erro

    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError()))
    assert "não encontrado" in cliente.verificar_saude().erro


def test_carregar_configuracao_controlador(monkeypatch):
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **kw: False)
    for var in (
        "API_URL",
        "API_KEY",
        "SQLITE_PATH",
        "PROVISIONADOR_USER",
        "PROVISIONADOR_PASSWORD",
        "CONTROLADOR_PASSWORD",
        "CONTROLADOR_N_CRUZAMENTOS",
        "CONTROLADOR_LEITURAS_INICIAIS",
        "CONTROLADOR_INTERVALO_SEGUNDOS",
        "CONTROLADOR_SEED",
    ):
        monkeypatch.delenv(var, raising=False)

    with pytest.raises(RuntimeError, match="PROVISIONADOR_USER"):
        ctrl_main.carregar_configuracao()

    monkeypatch.setenv("PROVISIONADOR_USER", "prov")
    monkeypatch.setenv("PROVISIONADOR_PASSWORD", "p_pass")
    monkeypatch.setenv("CONTROLADOR_PASSWORD", "c_pass")
    with pytest.raises(RuntimeError, match="API_KEY"):
        ctrl_main.carregar_configuracao()

    monkeypatch.setenv("API_KEY", "chave-local")
    cfg_padrao = ctrl_main.carregar_configuracao()
    assert cfg_padrao.api_url == "http://api:5000"
    assert cfg_padrao.sqlite_path == "/data/controlador.db"

    monkeypatch.setenv("API_URL", "   ")
    monkeypatch.setenv("SQLITE_PATH", "")
    cfg_vazio = ctrl_main.carregar_configuracao()
    assert cfg_vazio.api_url == "http://api:5000"
    assert cfg_vazio.sqlite_path == "/data/controlador.db"

    monkeypatch.setenv("API_URL", "ftp://api:5000")
    with pytest.raises(RuntimeError, match="API_URL"):
        ctrl_main.carregar_configuracao()

    monkeypatch.setenv("API_URL", "http://127.0.0.1:5000/")
    monkeypatch.setenv("SQLITE_PATH", "/tmp/ctrl.db")
    monkeypatch.setenv("PROVISIONADOR_USER", "prov:invalido")
    with pytest.raises(RuntimeError, match="PROVISIONADOR_USER"):
        ctrl_main.carregar_configuracao()

    monkeypatch.setenv("PROVISIONADOR_USER", "prov")
    monkeypatch.setenv("CONTROLADOR_INTERVALO_SEGUNDOS", "0")
    monkeypatch.setenv("CONTROLADOR_SEED", "7")
    cfg = ctrl_main.carregar_configuracao()
    assert cfg.api_url == "http://127.0.0.1:5000"
    assert cfg.sqlite_path == "/tmp/ctrl.db"
    assert cfg.intervalo_segundos == 0.0
    assert cfg.seed == 7


class _ClienteFalso:
    def __init__(self, modo="ok"):
        self.api_url = "http://api:5000"
        self.modo = modo
        self.chamadas_leitura = 0
        self._seq_id = 100

    def verificar_saude(self):
        if self.modo == "offline":
            return RespostaHTTP(None, None, "sem rede")
        return RespostaHTTP(200, {"status": "ok"}, None)

    def criar_cruzamento(self, cruzamento, usuario, senha):
        if self.modo == "409":
            return RespostaHTTP(409, {"erro": "ja existe"}, "ja existe")
        return RespostaHTTP(201, cruzamento, None)

    def criar_usuario_controlador(self, login, senha_ctrl, id_cruzamento, usuario, senha):
        if self.modo == "409":
            return RespostaHTTP(409, {"erro": "ja existe"}, "ja existe")
        return RespostaHTTP(201, {"login": login, "perfil": "controlador", "id_cruzamento": id_cruzamento}, None)

    def criar_sensor(self, sensor, usuario, senha):
        if self.modo == "409":
            return RespostaHTTP(409, {"erro": "ja existe"}, "ja existe")
        return RespostaHTTP(201, sensor, None)

    def enviar_leitura(self, leitura, login_controlador, senha_controlador):
        self.chamadas_leitura += 1
        if self.modo.startswith("falha_"):
            status = int(self.modo.split("_", 1)[1])
            return RespostaHTTP(status, {"erro": "falha"}, "falha")
        self._seq_id += 1
        return RespostaHTTP(201, {"id_leitura": self._seq_id}, None)


def test_orquestracao_store_and_forward_lote_e_continuo(tmp_path):
    assert all(ctrl_main._erro_fatal_lote(st) for st in (None, 500, 503, 401, 403))
    assert not any(ctrl_main._erro_fatal_lote(st) for st in (400, 404, 409))

    db_path = tmp_path / "orq.db"
    cfg_lote = ctrl_main.ConfiguracaoControlador(
        api_url="http://api:5000",
        api_key="chave-local",
        sqlite_path=str(db_path),
        provisionador_user="prov",
        provisionador_password="p_pass",
        controlador_password="c_pass",
        n_cruzamentos=1,
        leituras_iniciais=3,
        intervalo_segundos=0.0,
        seed=5,
    )

    # Falhas fatais (503, 401 e 403) interrompem rápido preservando pendências
    for modo_falha in ("falha_503", "falha_401", "falha_403"):
        cliente_falha = _ClienteFalso(modo=modo_falha)
        assert ctrl_main.executar(config=cfg_lote, cliente=cliente_falha, instalar_sinais=False) == 1
        assert cliente_falha.chamadas_leitura == 1

    with BancoLocal(db_path) as banco:
        resumo = banco.resumo()
        assert resumo["cruzamentos_sincronizados"] == 1
        assert resumo["sensores_sincronizados"] == 3
        assert resumo["leituras_pendentes"] == 3

    # 2a execução recupera tudo de forma idempotente (409 na topologia + 201 nas leituras)
    cliente_ok = _ClienteFalso(modo="409")
    assert ctrl_main.executar(config=cfg_lote, cliente=cliente_ok, instalar_sinais=False) == 0
    assert cliente_ok.chamadas_leitura == 3

    with BancoLocal(db_path) as banco:
        resumo = banco.resumo()
        assert resumo["leituras_enviadas"] == 3
        assert resumo["leituras_pendentes"] == 0

    # Modo contínuo gera ciclo e encerra via Event
    evento = threading.Event()

    class _ClienteContinuo(_ClienteFalso):
        def enviar_leitura(self, leitura, login_controlador, senha_controlador):
            resp = super().enviar_leitura(leitura, login_controlador, senha_controlador)
            evento.set()
            return resp

    cfg_cont = ctrl_main.ConfiguracaoControlador(
        api_url="http://api:5000",
        api_key="chave-local",
        sqlite_path=str(tmp_path / "cont.db"),
        provisionador_user="prov",
        provisionador_password="p_pass",
        controlador_password="c_pass",
        n_cruzamentos=1,
        leituras_iniciais=0,
        intervalo_segundos=0.01,
        seed=5,
    )
    assert ctrl_main.executar(config=cfg_cont, cliente=_ClienteContinuo(), evento_parada=evento, instalar_sinais=False) == 0


def test_quarentena_4xx_permanente_e_bordas_banco_local(tmp_path):
    with pytest.raises(FileNotFoundError):
        resolver_caminho_schema(tmp_path / "inexistente.sql")

    db_path = tmp_path / "quarentena.db"
    with BancoLocal(db_path) as banco:
        gerador = GeradorTelemetria(seed=9)
        cruzamentos = gerador.gerar_cruzamentos(1)
        sensores = gerador.gerar_sensores(cruzamentos)
        banco.salvar_topologia_inicial(cruzamentos, sensores, [])
        banco.marcar_cruzamento_sincronizado(1)
        banco.marcar_sensor_sincronizado(1)

        id_422 = banco.inserir_leitura(1, 15.0, "2026-12-01 11:00:00")
        id_413 = banco.inserir_leitura(1, 16.0, "2026-12-01 11:01:00")
        id_retentaveis = {}
        for idx, status in enumerate((401, 403, 408, 429, 503, None), start=2):
            id_retentaveis[status] = banco.inserir_leitura(1, 20.0 + idx, f"2026-12-01 11:0{idx}:00")

        assert len(banco.listar_leituras_pendentes(limite=1)) == 1

        # Erros 4xx permanentes (422 e 413) entram em quarentena na 3a falha
        for _ in range(2):
            banco.registrar_falha_leitura(id_422, status_http=422, erro="entidade improcessavel")
            banco.registrar_falha_leitura(id_413, status_http=413, erro="payload grande")
        pendentes_2 = {item["id_local"] for item in banco.listar_leituras_pendentes()}
        assert id_422 in pendentes_2 and id_413 in pendentes_2

        banco.registrar_falha_leitura(id_422, status_http=422, erro="entidade improcessavel")
        banco.registrar_falha_leitura(id_413, status_http=413, erro="payload grande")
        for status, id_local in id_retentaveis.items():
            for _ in range(4):
                banco.registrar_falha_leitura(id_local, status_http=status, erro="transitorio")

        pendentes_finais = {item["id_local"] for item in banco.listar_leituras_pendentes()}
        assert id_422 not in pendentes_finais
        assert id_413 not in pendentes_finais
        assert set(id_retentaveis.values()).issubset(pendentes_finais)

        with pytest.raises(ValueError):
            banco.marcar_leitura_enviada(id_422, 0)

        # Fallback de listar_sensores_para_geracao quando nenhum sensor esta operante
        banco.conexao.execute("UPDATE sensores_locais SET id_estado_operacao = 3")
        banco.conexao.commit()
        assert len(banco.listar_sensores_para_geracao()) == 3


def test_validacoes_config_sincronizacao_e_cliente_httpie(tmp_path, monkeypatch):
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **kw: False)
    env_ok = {
        "API_URL": "http://api:5000",
        "API_KEY": "chave-local",
        "PROVISIONADOR_USER": "prov",
        "PROVISIONADOR_PASSWORD": "p_pass",
        "CONTROLADOR_PASSWORD": "c_pass",
    }

    for var, valor in (
        ("API_KEY", "chave\ninvalida"),
        ("PROVISIONADOR_PASSWORD", "senha\ninvalida"),
        ("CONTROLADOR_N_CRUZAMENTOS", "abc"),
        ("CONTROLADOR_N_CRUZAMENTOS", "0"),
        ("CONTROLADOR_N_CRUZAMENTOS", "999999999"),
        ("CONTROLADOR_INTERVALO_SEGUNDOS", "abc"),
        ("CONTROLADOR_INTERVALO_SEGUNDOS", "-1"),
        ("CONTROLADOR_INTERVALO_SEGUNDOS", "nan"),
        ("CONTROLADOR_SEED", "abc"),
        ("API_KEY", "chave\x00nul"),
        ("SQLITE_PATH", "/tmp/a\x00b.db"),
    ):
        monkeypatch.setattr(ctrl_main.os, "environ", {**env_ok, var: valor})
        with pytest.raises(RuntimeError):
            ctrl_main.carregar_configuracao()

    # aguardar_api: sucesso apos retentativa, esgotamento e parada imediata
    evento_parado = threading.Event()
    evento_parado.set()
    assert ctrl_main.aguardar_api(_ClienteFalso("offline"), evento_parado, max_tentativas=2, intervalo=0.0) is False
    assert ctrl_main.aguardar_api(_ClienteFalso("offline"), threading.Event(), max_tentativas=2, intervalo=0.0) is False

    # sincronizar_topologia tratando falhas nao fatais (400) e fatais (503)
    cfg = ctrl_main.ConfiguracaoControlador(
        api_url="http://api:5000",
        api_key="chave-local",
        sqlite_path=str(tmp_path / "sinc.db"),
        provisionador_user="prov",
        provisionador_password="p_pass",
        controlador_password="c_pass",
        n_cruzamentos=1,
        leituras_iniciais=0,
        intervalo_segundos=0.0,
        seed=3,
    )

    class _ClienteFalhasTopologia(_ClienteFalso):
        def __init__(self, st_cruz=201, st_usr=201, st_sens=201):
            super().__init__()
            self.st_cruz = st_cruz
            self.st_usr = st_usr
            self.st_sens = st_sens

        def criar_cruzamento(self, cruzamento, usuario, senha):
            return RespostaHTTP(self.st_cruz, None, "erro cruz")

        def criar_usuario_controlador(self, login, senha_ctrl, id_cruzamento, usuario, senha):
            return RespostaHTTP(self.st_usr, None, "erro usr")

        def criar_sensor(self, sensor, usuario, senha):
            return RespostaHTTP(self.st_sens, None, "erro sens")

    with BancoLocal(cfg.sqlite_path) as banco:
        ctrl_main.preparar_dados_locais(banco, GeradorTelemetria(seed=3), cfg)
        assert ctrl_main.sincronizar_topologia(banco, _ClienteFalhasTopologia(st_cruz=400), cfg) == {"cruzamentos": 0, "sensores": 0}
        assert ctrl_main.sincronizar_topologia(banco, _ClienteFalhasTopologia(st_cruz=503), cfg) == {"cruzamentos": 0, "sensores": 0}
        assert ctrl_main.sincronizar_topologia(banco, _ClienteFalhasTopologia(st_usr=400), cfg) == {"cruzamentos": 0, "sensores": 0}
        assert ctrl_main.sincronizar_topologia(banco, _ClienteFalhasTopologia(st_usr=503), cfg) == {"cruzamentos": 0, "sensores": 0}
        assert ctrl_main.sincronizar_topologia(banco, _ClienteFalhasTopologia(st_sens=400), cfg) == {"cruzamentos": 1, "sensores": 0}
        assert ctrl_main.sincronizar_topologia(banco, _ClienteFalhasTopologia(st_sens=503), cfg) == {"cruzamentos": 0, "sensores": 0}

    # Validacoes e erros do ClienteHTTPie
    with pytest.raises(ValueError):
        ClienteHTTPie("ftp://api:5000", "chave")
    with pytest.raises(ValueError):
        ClienteHTTPie("http://api:5000", "chave\ninvalida")
    with pytest.raises(ValueError):
        ClienteHTTPie("http://api:5000", "chave", timeout=0)

    cliente = ClienteHTTPie("http://api:5000", "chave-teste")
    with pytest.raises(ValueError):
        cliente._requisitar("GET", "/", usuario="u:invalido", senha="ok")
    with pytest.raises(ValueError):
        cliente._requisitar("GET", "/", usuario="u", senha="s\ninvalida")

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(
            cmd,
            0,
            stdout="HTTP/1.1 422 Unprocessable Entity\r\n\r\n{\"erro\": \"invalido\"}",
            stderr="",
        ),
    )
    resp_cruz = cliente.criar_cruzamento(
        {"id_cruzamento": 1, "via_principal": "Av. A", "via_transversal": "Rua B", "tempo_ciclo": 60},
        "prov",
        "pwd",
    )
    assert resp_cruz.status == 422 and resp_cruz.erro == "invalido"
    resp_sens = cliente.criar_sensor(
        {"id_sensor": 1, "id_cruzamento": 1, "tipo_sensor": "Camera_Veiculos", "estado_operacao": "Ativo"},
        "prov",
        "pwd",
    )
    assert resp_sens.status == 422

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout="HTTP/1.1 500 Err\r\n\r\nnao-json", stderr=""),
    )
    assert cliente.verificar_saude() == RespostaHTTP(500, None, "HTTP 500")

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout="HTTP/invalido\r\n\r\n", stderr=""),
    )
    assert cliente.verificar_saude().status is None

    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(OSError("falha so")))
    assert "falha so" in cliente.verificar_saude().erro
