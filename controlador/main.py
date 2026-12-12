# Orquestrador do controlador simulado de borda (SQLite local + Faker + HTTPie)
from dataclasses import dataclass
import logging
import math
import os
from pathlib import Path
import signal
import sys
import threading

from dotenv import load_dotenv

if __package__:
    from .banco_local import BancoLocal
    from .cliente_httpie import ClienteHTTPie
    from .gerador import GeradorTelemetria
else:
    from banco_local import BancoLocal
    from cliente_httpie import ClienteHTTPie
    from gerador import GeradorTelemetria

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("controlador")


@dataclass(frozen=True)
class ConfiguracaoControlador:
    api_url: str
    api_key: str
    sqlite_path: str
    provisionador_user: str
    provisionador_password: str
    controlador_password: str
    n_cruzamentos: int = 5
    leituras_iniciais: int = 30
    intervalo_segundos: float = 10.0
    seed: int | None = None


def _ler_obrigatoria(nome, preservar_espacos=False):
    bruto = os.environ.get(nome, "")
    valor = bruto if preservar_espacos else bruto.strip()
    if not valor.strip():
        raise RuntimeError(f"Defina {nome} no arquivo .env.controlador.")
    if "\x00" in valor:
        raise RuntimeError(f"{nome} contém caractere inválido.")
    return valor


def _ler_opcional(nome, padrao):
    valor = os.environ.get(nome, "").strip() or padrao
    if "\x00" in valor:
        raise RuntimeError(f"{nome} contém caractere inválido.")
    return valor


def _ler_inteiro(nome, padrao, minimo, maximo=None):
    bruto = os.environ.get(nome, "").strip()
    if not bruto:
        return padrao
    try:
        valor = int(bruto)
    except ValueError as erro:
        raise RuntimeError(f"{nome} deve ser um número inteiro válido.") from erro
    if valor < minimo:
        raise RuntimeError(f"{nome} deve ser maior ou igual a {minimo}.")
    if maximo is not None and valor > maximo:
        raise RuntimeError(f"{nome} deve ser menor ou igual a {maximo}.")
    return valor


def _ler_float_nao_negativo(nome, padrao):
    bruto = os.environ.get(nome, "").strip()
    if not bruto:
        return padrao
    try:
        valor = float(bruto)
    except ValueError as erro:
        raise RuntimeError(f"{nome} deve ser um número válido.") from erro
    if not math.isfinite(valor) or valor < 0:
        raise RuntimeError(f"{nome} deve ser um número finito maior ou igual a 0.")
    return valor


def carregar_configuracao():
    api_url = _ler_opcional("API_URL", "http://api:5000").rstrip("/")
    if not api_url.startswith(("http://", "https://")):
        raise RuntimeError("API_URL deve iniciar com http:// ou https://.")

    provisionador_user = _ler_obrigatoria("PROVISIONADOR_USER")
    if ":" in provisionador_user or "/" in provisionador_user or any(ord(c) < 32 or ord(c) == 127 for c in provisionador_user):
        raise RuntimeError("PROVISIONADOR_USER contém caractere inválido.")

    api_key = _ler_obrigatoria("API_KEY")
    if any(ord(c) < 32 or ord(c) == 127 for c in api_key):
        raise RuntimeError("API_KEY contém caractere inválido.")

    provisionador_password = _ler_obrigatoria("PROVISIONADOR_PASSWORD", preservar_espacos=True)
    controlador_password = _ler_obrigatoria("CONTROLADOR_PASSWORD", preservar_espacos=True)
    for nome_var, valor_var in (
        ("PROVISIONADOR_PASSWORD", provisionador_password),
        ("CONTROLADOR_PASSWORD", controlador_password),
    ):
        if any(ch in valor_var for ch in ("\r", "\n", "\x00")):
            raise RuntimeError(f"{nome_var} contém caractere inválido.")

    seed_texto = os.environ.get("CONTROLADOR_SEED", "").strip()
    seed = None
    if seed_texto:
        try:
            seed = int(seed_texto)
        except ValueError as erro:
            raise RuntimeError("CONTROLADOR_SEED deve ser um número inteiro ou vazio.") from erro

    return ConfiguracaoControlador(
        api_url=api_url,
        api_key=api_key,
        sqlite_path=_ler_opcional("SQLITE_PATH", "/data/controlador.db"),
        provisionador_user=provisionador_user,
        provisionador_password=provisionador_password,
        controlador_password=controlador_password,
        n_cruzamentos=_ler_inteiro("CONTROLADOR_N_CRUZAMENTOS", padrao=5, minimo=1, maximo=715_827_882),
        leituras_iniciais=_ler_inteiro("CONTROLADOR_LEITURAS_INICIAIS", padrao=30, minimo=0),
        intervalo_segundos=_ler_float_nao_negativo("CONTROLADOR_INTERVALO_SEGUNDOS", padrao=10.0),
        seed=seed,
    )


def preparar_dados_locais(banco, gerador, config):
    if banco.possui_topologia():
        logger.info("Topologia local já existe no SQLite; preservando histórico.")
        return False

    cruzamentos = gerador.gerar_cruzamentos(config.n_cruzamentos)
    sensores = gerador.gerar_sensores(cruzamentos)
    leituras = gerador.gerar_leituras_iniciais(cruzamentos, sensores, config.leituras_iniciais)
    banco.salvar_topologia_inicial(cruzamentos, sensores, leituras)
    logger.info(
        "Dados locais gerados: %d cruzamentos, %d sensores, %d leituras iniciais.",
        len(cruzamentos),
        len(sensores),
        len(leituras),
    )
    return True


def aguardar_api(cliente, evento_parada, max_tentativas=30, intervalo=2.0):
    for tentativa in range(1, max_tentativas + 1):
        if evento_parada.is_set():
            return False
        resposta = cliente.verificar_saude()
        if resposta.status == 200:
            logger.info("API disponível em %s (tentativa %d).", cliente.api_url, tentativa)
            return True
        logger.warning(
            "API indisponível (%d/%d): status=%s erro=%s",
            tentativa,
            max_tentativas,
            resposta.status,
            resposta.erro,
        )
        if tentativa < max_tentativas and evento_parada.wait(intervalo):
            return False
    return False


def _erro_fatal_lote(status):
    return status is None or status >= 500 or status in (401, 403)


def sincronizar_topologia(banco, cliente, config, evento_parada=None):
    cruz_sinc = 0
    falha_transporte = False
    for cruzamento in banco.listar_cruzamentos_pendentes():
        if evento_parada is not None and evento_parada.is_set():
            break
        resp_cruz = cliente.criar_cruzamento(
            cruzamento,
            config.provisionador_user,
            config.provisionador_password,
        )
        if resp_cruz.status not in (201, 409):
            logger.warning(
                "Falha ao sincronizar cruzamento #%d: status=%s erro=%s",
                cruzamento["id_cruzamento"],
                resp_cruz.status,
                resp_cruz.erro,
            )
            if _erro_fatal_lote(resp_cruz.status):
                falha_transporte = True
                break
            continue

        resp_user = cliente.criar_usuario_controlador(
            cruzamento["login_controlador"],
            config.controlador_password,
            cruzamento["id_cruzamento"],
            config.provisionador_user,
            config.provisionador_password,
        )
        if resp_user.status not in (201, 409):
            logger.warning(
                "Falha ao provisionar usuário %s: status=%s erro=%s",
                cruzamento["login_controlador"],
                resp_user.status,
                resp_user.erro,
            )
            if _erro_fatal_lote(resp_user.status):
                falha_transporte = True
                break
            continue

        banco.marcar_cruzamento_sincronizado(cruzamento["id_cruzamento"])
        cruz_sinc += 1

    sens_sinc = 0
    if not falha_transporte:
        for sensor in banco.listar_sensores_pendentes():
            if evento_parada is not None and evento_parada.is_set():
                break
            resp_sens = cliente.criar_sensor(
                sensor,
                config.provisionador_user,
                config.provisionador_password,
            )
            if resp_sens.status in (201, 409):
                banco.marcar_sensor_sincronizado(sensor["id_sensor"])
                sens_sinc += 1
            else:
                logger.warning(
                    "Falha ao sincronizar sensor #%d: status=%s erro=%s",
                    sensor["id_sensor"],
                    resp_sens.status,
                    resp_sens.erro,
                )
                if _erro_fatal_lote(resp_sens.status):
                    break

    return {"cruzamentos": cruz_sinc, "sensores": sens_sinc}


def drenar_leituras_pendentes(banco, cliente, config, evento_parada=None):
    enviadas = 0
    falhas = 0
    for leitura in banco.listar_leituras_pendentes():
        if evento_parada is not None and evento_parada.is_set():
            break
        resp = cliente.enviar_leitura(
            leitura,
            leitura["login_controlador"],
            config.controlador_password,
        )
        id_api = resp.dados.get("id_leitura") if isinstance(resp.dados, dict) else None
        if resp.status == 201 and type(id_api) is int and id_api > 0:
            banco.marcar_leitura_enviada(leitura["id_local"], id_api, status_http=resp.status)
            enviadas += 1
        else:
            erro = resp.erro or "Resposta inesperada da API ao enviar leitura"
            banco.registrar_falha_leitura(leitura["id_local"], status_http=resp.status, erro=erro)
            falhas += 1
            logger.warning(
                "Falha ao enviar leitura local #%d (sensor #%d): status=%s erro=%s",
                leitura["id_local"],
                leitura["id_sensor"],
                resp.status,
                erro,
            )
            if _erro_fatal_lote(resp.status):
                break
    return {"enviadas": enviadas, "falhas": falhas}


def executar(config=None, cliente=None, evento_parada=None, instalar_sinais=True):
    if config is None:
        load_dotenv(Path(__file__).resolve().parents[1] / ".env.controlador", override=False)
        config = carregar_configuracao()

    cliente_api = cliente or ClienteHTTPie(config.api_url, config.api_key)
    gerador = GeradorTelemetria(seed=config.seed)

    parar = evento_parada or threading.Event()
    sinal_recebido = [None]
    sinais_anteriores = {}
    if instalar_sinais and threading.current_thread() is threading.main_thread():
        def _tratar_sinal(signum, _frame):
            sinal_recebido[0] = signum
            parar.set()

        for sig in (signal.SIGINT, signal.SIGTERM):
            sinais_anteriores[sig] = signal.signal(sig, _tratar_sinal)

    try:
        with BancoLocal(config.sqlite_path) as banco:
            preparar_dados_locais(banco, gerador, config)

            if not aguardar_api(cliente_api, parar):
                if parar.is_set():
                    logger.info("Encerramento solicitado antes da conexão com a API.")
                    return 0
                logger.error("API não respondeu a tempo em %s.", config.api_url)
                return 1

            sinc = sincronizar_topologia(banco, cliente_api, config, evento_parada=parar)
            lote = drenar_leituras_pendentes(banco, cliente_api, config, evento_parada=parar)
            logger.info(
                "Sincronização inicial: +%d cruzamentos, +%d sensores, %d leituras enviadas, %d falhas.",
                sinc["cruzamentos"],
                sinc["sensores"],
                lote["enviadas"],
                lote["falhas"],
            )

            if config.intervalo_segundos == 0:
                resumo = banco.resumo()
                if parar.is_set():
                    logger.info("Modo lote único interrompido por solicitação de encerramento. Resumo local: %s", resumo)
                    return 0
                incompleto = (
                    resumo["cruzamentos_sincronizados"] < resumo["cruzamentos_total"]
                    or resumo["sensores_sincronizados"] < resumo["sensores_total"]
                    or resumo["leituras_pendentes"] > 0
                )
                if incompleto:
                    logger.error("Modo lote único encerrado com pendências: %s", resumo)
                    return 1
                logger.info("Modo lote único concluído. Resumo local: %s", resumo)
                return 0

            logger.info("Iniciando modo contínuo (intervalo=%gs).", config.intervalo_segundos)
            while not parar.is_set():
                if parar.wait(config.intervalo_segundos):
                    break
                sincronizar_topologia(banco, cliente_api, config, evento_parada=parar)
                sensores = banco.listar_sensores_para_geracao()
                if sensores:
                    sensor = gerador.rng.choice(sensores)
                    nova = gerador.gerar_leitura_atual(sensor)
                    banco.inserir_leitura(
                        nova["id_sensor"],
                        nova["valor"],
                        nova["timestamp"],
                    )
                ciclo = drenar_leituras_pendentes(banco, cliente_api, config, evento_parada=parar)
                if ciclo["enviadas"] or ciclo["falhas"]:
                    logger.info("Ciclo contínuo: %d enviadas, %d falhas.", ciclo["enviadas"], ciclo["falhas"])

            if sinal_recebido[0] is not None:
                logger.info("Sinal %d recebido; controlador encerrado.", sinal_recebido[0])
            logger.info("Resumo local final: %s", banco.resumo())
        return 0
    finally:
        for sig, handler_anterior in sinais_anteriores.items():
            signal.signal(sig, handler_anterior)


if __name__ == "__main__":
    sys.exit(executar())
