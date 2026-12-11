# Cliente REST baseado obrigatoriamente no CLI HTTPie (subprocess)
import base64
from dataclasses import dataclass
import json
import math
import os
import re
import subprocess
import tempfile
from typing import Any

PADRAO_STATUS_HTTP = re.compile(r"^HTTP/\S+\s+(\d{3})\b")
FILTRO_WARNING_PKG = "ignore:pkg_resources is deprecated:UserWarning"


@dataclass(frozen=True)
class RespostaHTTP:
    status: int | None
    dados: Any = None
    erro: str | None = None


def _contem_controle(texto):
    return any(ord(c) < 32 or ord(c) == 127 for c in texto)


def _sanitizar_texto(texto, segredos):
    limpo = str(texto or "")
    for segredo in sorted({s for s in segredos if s}, key=len, reverse=True):
        limpo = limpo.replace(segredo, "***")
    return " ".join(limpo.split())[:300]


def _extrair_erro_stderr(stderr, returncode):
    linhas = [
        ln.strip()
        for ln in (stderr or "").splitlines()
        if ln.strip() and "pkg_resources is deprecated" not in ln
    ]
    if linhas:
        return " | ".join(linhas[-3:])
    if stderr and stderr.strip():
        return stderr.strip()
    return f"Falha HTTPie (código {returncode})"


def _interpretar_saida(stdout, stderr, returncode, segredos):
    texto = (stdout or "").replace("\r\n", "\n")
    if not texto.lstrip().startswith("HTTP/"):
        detalhe = _extrair_erro_stderr(stderr, returncode)
        return RespostaHTTP(None, None, _sanitizar_texto(detalhe, segredos))

    bloco = texto.lstrip()
    cabecalho = bloco
    corpo = ""
    while "\n\n" in bloco:
        parte_cab, resto = bloco.split("\n\n", 1)
        cabecalho = parte_cab
        corpo = resto
        if resto.lstrip().startswith("HTTP/"):
            bloco = resto.lstrip()
            cabecalho = bloco
            corpo = ""
        else:
            break

    primeira_linha = cabecalho.splitlines()[0] if cabecalho else ""
    match = PADRAO_STATUS_HTTP.match(primeira_linha)
    if not match:
        return RespostaHTTP(None, None, "Cabeçalho HTTP inválido na saída do HTTPie")

    status = int(match.group(1))
    dados = None
    corpo_limpo = corpo.strip()
    if corpo_limpo:
        try:
            dados = json.loads(corpo_limpo)
        except json.JSONDecodeError:
            dados = None

    erro = None
    if status >= 400:
        if isinstance(dados, dict) and dados.get("erro"):
            erro = _sanitizar_texto(dados["erro"], segredos)
        else:
            erro = f"HTTP {status}"
    return RespostaHTTP(status, dados, erro)


class ClienteHTTPie:
    def __init__(self, api_url, api_key, timeout=10, executavel="http"):
        url_limpa = str(api_url or "").strip().rstrip("/")
        if not url_limpa.startswith(("http://", "https://")):
            raise ValueError("api_url deve iniciar com http:// ou https://")
        chave_limpa = str(api_key or "").strip()
        if not chave_limpa or _contem_controle(chave_limpa):
            raise ValueError("api_key deve ser texto válido e não vazio")
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout deve ser número positivo")

        self.api_url = url_limpa
        self.api_key = chave_limpa
        self.timeout = float(timeout)
        self.executavel = executavel

    def _coletar_segredos(self, usuario=None, senha=None, segredos_extras=()):
        segredos = [self.api_key]
        if senha:
            segredos.append(senha)
        if usuario and senha:
            par = f"{usuario}:{senha}"
            segredos.append(par)
            segredos.append(base64.b64encode(par.encode("utf-8")).decode("ascii"))
            try:
                segredos.append(base64.b64encode(par.encode("latin-1")).decode("ascii"))
            except UnicodeEncodeError:
                pass
        for extra in segredos_extras:
            if extra:
                segredos.append(str(extra))
        return tuple(segredos)

    def _criar_sessao_temporaria(self, enviar_api_key, usuario, senha):
        sessao = {
            "__meta__": {"about": "HTTPie session file", "httpie": "3.2.4"},
            "auth": {"type": None, "raw_auth": None},
            "cookies": [],
            "headers": [],
        }
        if enviar_api_key:
            sessao["headers"].append({"name": "X-API-Key", "value": self.api_key})
        if usuario is not None and senha is not None:
            sessao["auth"] = {"type": "basic", "raw_auth": f"{usuario}:{senha}"}

        fd, caminho = tempfile.mkstemp(prefix="httpie_", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as arq:
                json.dump(sessao, arq, ensure_ascii=False)
        except Exception:
            try:
                os.unlink(caminho)
            except OSError:
                pass
            raise
        return caminho

    def _requisitar(
        self,
        metodo,
        rota,
        payload=None,
        usuario=None,
        senha=None,
        enviar_api_key=True,
        segredos_extras=(),
    ):
        if usuario is not None and (":" in usuario or _contem_controle(usuario)):
            raise ValueError("usuario contém caractere inválido")
        if senha is not None and any(ch in senha for ch in ("\r", "\n", "\x00")):
            raise ValueError("senha contém caractere inválido")

        url = f"{self.api_url}/{rota.lstrip('/')}"
        segredos = self._coletar_segredos(usuario, senha, segredos_extras=segredos_extras)

        cmd = [self.executavel, "--pretty=none", "--print=hb", f"--timeout={self.timeout:g}"]
        if payload is None:
            cmd.append("--ignore-stdin")

        caminho_sessao = None
        if enviar_api_key or (usuario is not None and senha is not None):
            caminho_sessao = self._criar_sessao_temporaria(enviar_api_key, usuario, senha)
            cmd.append(f"--session-read-only={caminho_sessao}")

        cmd.extend([metodo.upper(), url])

        entrada = None
        if payload is not None:
            cmd.append("Content-Type: application/json")
            entrada = json.dumps(payload, ensure_ascii=False)

        env = os.environ.copy()
        warnings_atual = env.get("PYTHONWARNINGS", "").strip()
        if FILTRO_WARNING_PKG not in warnings_atual:
            env["PYTHONWARNINGS"] = f"{warnings_atual},{FILTRO_WARNING_PKG}" if warnings_atual else FILTRO_WARNING_PKG

        try:
            proc = subprocess.run(
                cmd,
                input=entrada,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout + 5,
                env=env,
                check=False,
            )
        except FileNotFoundError:
            return RespostaHTTP(None, None, f"Executável HTTPie não encontrado: {self.executavel}")
        except subprocess.TimeoutExpired:
            return RespostaHTTP(None, None, f"Timeout ao chamar {metodo.upper()} {rota}")
        except OSError as erro:
            return RespostaHTTP(None, None, _sanitizar_texto(f"Erro ao executar HTTPie: {erro}", segredos))
        finally:
            if caminho_sessao is not None:
                try:
                    os.unlink(caminho_sessao)
                except OSError:
                    pass

        return _interpretar_saida(proc.stdout, proc.stderr, proc.returncode, segredos)

    def verificar_saude(self):
        return self._requisitar("GET", "/health", enviar_api_key=False)

    def criar_cruzamento(self, cruzamento, usuario, senha):
        payload = {
            "id_cruzamento": cruzamento["id_cruzamento"],
            "via_principal": cruzamento["via_principal"],
            "via_transversal": cruzamento["via_transversal"],
            "tempo_ciclo": cruzamento["tempo_ciclo"],
        }
        return self._requisitar("POST", "/cruzamentos", payload=payload, usuario=usuario, senha=senha)

    def criar_sensor(self, sensor, usuario, senha):
        payload = {
            "id_sensor": sensor["id_sensor"],
            "id_cruzamento": sensor["id_cruzamento"],
            "tipo_sensor": sensor["tipo_sensor"],
            "estado_operacao": sensor["estado_operacao"],
        }
        return self._requisitar("POST", "/sensores", payload=payload, usuario=usuario, senha=senha)

    def criar_usuario_controlador(self, login, senha_controlador, id_cruzamento, usuario, senha):
        payload = {
            "login": login,
            "senha": senha_controlador,
            "perfil": "controlador",
            "id_cruzamento": id_cruzamento,
        }
        return self._requisitar(
            "POST",
            "/usuarios",
            payload=payload,
            usuario=usuario,
            senha=senha,
            segredos_extras=(senha_controlador,),
        )

    def enviar_leitura(self, leitura, login_controlador, senha_controlador):
        payload = {
            "id_sensor": leitura["id_sensor"],
            "tipo_medicao": leitura["tipo_medicao"],
            "valor": leitura["valor"],
            "timestamp": leitura["timestamp"],
        }
        return self._requisitar(
            "POST",
            "/leituras",
            payload=payload,
            usuario=login_controlador,
            senha=senha_controlador,
        )
