import math
import re

from flask import Blueprint, request, url_for
from werkzeug.security import generate_password_hash

from autenticacao import auth, pode_acessar
from core.banco import IntegrityError
from core.definitions import (
    ESTADOS_VALIDOS,
    METODO_HASH_SENHA,
    TAMANHO_MAX_SENHA,
    TIPOS_MEDICAO_VALIDOS,
    eh_id_valido,
)
from model.dao import CruzamentoDAO, LeituraDAO, SensorDAO, UsuarioDAO
from model.modelos import Cruzamento, Leitura, Sensor, Usuario

api = Blueprint("api", __name__)
_NAO_BUSCADO = object()
_DIGITOS_ASCII = re.compile(r"^[0-9]+$")


def _ler_json():
    try:
        return request.get_json(silent=True)
    except RecursionError:
        return None


def _ler_int_query(nome):
    bruto = request.args.get(nome)
    if bruto is None or not _DIGITOS_ASCII.fullmatch(bruto):
        return None
    valor = int(bruto)
    return valor if eh_id_valido(valor) else None


def _validar_cruzamento(dados, id_url=None):
    if not isinstance(dados, dict):
        return None, "Corpo deve ser um objeto JSON"
    campos = ("via_principal", "via_transversal", "tempo_ciclo")
    if any(c not in dados for c in campos):
        return None, "Faltam via_principal, via_transversal ou tempo_ciclo"
    if id_url is None:
        if not eh_id_valido(dados.get("id_cruzamento")):
            return None, "id_cruzamento deve ser inteiro positivo"
        id_cruzamento = dados["id_cruzamento"]
    else:
        if "id_cruzamento" in dados and (
            type(dados["id_cruzamento"]) is not int
            or dados["id_cruzamento"] != id_url
        ):
            return None, "id_cruzamento no JSON difere da URL"
        id_cruzamento = id_url
    try:
        cruzamento = Cruzamento(
            id_cruzamento,
            dados["via_principal"],
            dados["via_transversal"],
            dados["tempo_ciclo"],
        )
    except ValueError as erro:
        return None, str(erro)
    return (cruzamento, None)


def _validar_sensor(dados, id_url=None):
    if not isinstance(dados, dict):
        return None, "Corpo deve ser um objeto JSON"
    campos = ("id_cruzamento", "tipo_sensor", "estado_operacao")
    if any(c not in dados for c in campos):
        return None, "Faltam id_cruzamento, tipo_sensor ou estado_operacao"
    if id_url is None:
        if not eh_id_valido(dados.get("id_sensor")):
            return None, "id_sensor deve ser inteiro positivo"
        id_sensor = dados["id_sensor"]
    else:
        if "id_sensor" in dados and (
            type(dados["id_sensor"]) is not int
            or dados["id_sensor"] != id_url
        ):
            return None, "id_sensor no JSON difere da URL"
        id_sensor = id_url
    if not eh_id_valido(dados["id_cruzamento"]):
        return None, "id_cruzamento deve ser inteiro positivo"
    cruzamento = CruzamentoDAO().buscar(dados["id_cruzamento"])
    if cruzamento is None:
        return None, "Cruzamento informado não encontrado"
    try:
        sensor = Sensor(
            id_sensor,
            dados["tipo_sensor"],
            dados["estado_operacao"],
            cruzamento,
        )
    except ValueError as erro:
        return None, str(erro)
    return (sensor, None)


def _validar_leitura(dados, id_url=None, sensor=_NAO_BUSCADO):
    if not isinstance(dados, dict):
        return None, "Corpo deve ser um objeto JSON"
    campos = ("id_sensor", "tipo_medicao", "valor", "timestamp")
    if any(c not in dados for c in campos):
        return None, "Faltam id_sensor, tipo_medicao, valor ou timestamp"
    if id_url is None:
        id_leitura = dados.get("id_leitura")
        if id_leitura is not None and not eh_id_valido(id_leitura):
            return None, "id_leitura deve ser inteiro positivo"
    else:
        if "id_leitura" in dados and (
            type(dados["id_leitura"]) is not int
            or dados["id_leitura"] != id_url
        ):
            return None, "id_leitura no JSON difere da URL"
        id_leitura = id_url
    if not eh_id_valido(dados["id_sensor"]):
        return None, "id_sensor deve ser inteiro positivo"
    if sensor is _NAO_BUSCADO:
        sensor = SensorDAO().buscar(dados["id_sensor"])
    if sensor is None:
        return None, "Sensor informado não encontrado"
    try:
        leitura = Leitura(
            id_leitura,
            sensor,
            dados["tipo_medicao"],
            dados["valor"],
            dados["timestamp"],
            limiar_alerta=sensor.limiar_alerta,
        )
    except ValueError as erro:
        return None, str(erro)
    return (leitura, None)


def _validar_usuario(dados, somente_controlador=False):
    if not isinstance(dados, dict):
        return None, "Corpo deve ser um objeto JSON", 400
    campos = ("login", "senha", "perfil")
    if any(c not in dados for c in campos):
        return None, "Faltam login, senha ou perfil", 400
    if somente_controlador and dados["perfil"] != "controlador":
        return None, "Acesso proibido", 403
    senha = dados["senha"]
    if not isinstance(senha, str) or not senha.strip():
        return None, "senha deve ser texto não vazio", 400
    if "\x00" in senha:
        return None, "senha contém caractere inválido", 400
    try:
        senha.encode("utf-8")
    except UnicodeEncodeError:
        return None, "senha contém caractere Unicode inválido", 400
    if len(senha) > TAMANHO_MAX_SENHA:
        return None, f"senha excede o limite de {TAMANHO_MAX_SENHA} caracteres", 400
    id_cruzamento = dados.get("id_cruzamento")
    try:
        Usuario(dados["login"], "validacao", dados["perfil"], id_cruzamento)
    except ValueError as erro:
        return None, str(erro), 400
    if dados["perfil"] == "controlador" and CruzamentoDAO().buscar(id_cruzamento) is None:
        return None, "Cruzamento informado não encontrado", 400
    usuario = Usuario(
        dados["login"],
        generate_password_hash(senha, method=METODO_HASH_SENHA),
        dados["perfil"],
        id_cruzamento,
    )
    return usuario, None, None


@api.get("/")
def inicio():
    return {
        "mensagem": "API de Controle Semafórico Adaptativo",
        "recursos": ["/cruzamentos", "/sensores", "/leituras", "/relatorios", "/usuarios"],
    }, 200


# Rotas de cruzamentos
@api.get("/cruzamentos")
@auth.login_required(role=["admin", "operador"])
def listar_cruzamentos():
    dao = CruzamentoDAO()
    localizacao = request.args.get("localizacao")
    if localizacao is not None and "\x00" in localizacao:
        return {"erro": "localizacao contém caractere inválido"}, 400
    return [cruzamento.to_dict() for cruzamento in dao.listar(localizacao)], 200


@api.get("/cruzamentos/<int:id_cruzamento>")
@auth.login_required(role=["admin", "operador", "controlador"])
def buscar_cruzamento(id_cruzamento):
    if not pode_acessar(id_cruzamento):
        return {"erro": "Acesso proibido"}, 403
    if not eh_id_valido(id_cruzamento):
        return {"erro": "Cruzamento não encontrado"}, 404
    cruzamento = CruzamentoDAO().buscar(id_cruzamento)
    if cruzamento is None:
        return {"erro": "Cruzamento não encontrado"}, 404
    return cruzamento.to_dict(), 200


@api.post("/cruzamentos")
@auth.login_required(role=["admin", "provisionador"])
def criar_cruzamento():
    cruzamento, erro = _validar_cruzamento(_ler_json())
    if erro:
        return {"erro": erro}, 400
    try:
        CruzamentoDAO().inserir(cruzamento)
    except IntegrityError:
        return {"erro": "id_cruzamento já cadastrado"}, 409
    return (
        cruzamento.to_dict(),
        201,
        {
            "Location": url_for(
                "api.buscar_cruzamento",
                id_cruzamento=cruzamento.id_cruzamento,
            )
        },
    )


# Exemplo 13: Método PUT - Atualizar o tempo de ciclo de um cruzamento no BD
@api.put("/cruzamentos/<int:id_cruzamento>")
@auth.login_required(role="admin")
def atualizar_cruzamento(id_cruzamento):
    if not eh_id_valido(id_cruzamento):
        return {"erro": "Cruzamento não encontrado"}, 404
    cruzamento, erro = _validar_cruzamento(_ler_json(), id_url=id_cruzamento)
    if erro:
        return {"erro": erro}, 400
    if CruzamentoDAO().atualizar(cruzamento) == 0:
        return {"erro": "Cruzamento não encontrado"}, 404
    return cruzamento.to_dict(), 200


@api.delete("/cruzamentos/<int:id_cruzamento>")
@auth.login_required(role="admin")
def excluir_cruzamento(id_cruzamento):
    if not eh_id_valido(id_cruzamento):
        return {"erro": "Cruzamento não encontrado"}, 404
    try:
        removidos = CruzamentoDAO().excluir(id_cruzamento)
    except IntegrityError:
        return {"erro": "Cruzamento possui sensores vinculados"}, 409
    if removidos == 0:
        return {"erro": "Cruzamento não encontrado"}, 404
    return "", 204


# Rotas de sensores
@api.get("/sensores")
@auth.login_required(role=["admin", "operador", "controlador"])
def listar_sensores():
    dao = SensorDAO()
    usuario = auth.current_user()

    if "id_cruzamento" in request.args and "estado_operacao" in request.args:
        return {
            "erro": "Informe apenas id_cruzamento ou estado_operacao por consulta"
        }, 400

    # Exemplo 1: Consulta JOIN 1 - Sensores no cruzamento #1 (GET /sensores?id_cruzamento=1)
    if "id_cruzamento" in request.args:
        id_cruzamento = _ler_int_query("id_cruzamento")
        if id_cruzamento is None:
            return {"erro": "id_cruzamento deve ser inteiro positivo"}, 400
        if not pode_acessar(id_cruzamento):
            return {"erro": "Acesso proibido"}, 403
        resultados = dao.listar_detalhes_cruzamento(id_cruzamento)
        if not resultados:
            return {"erro": "Nenhum sensor encontrado para este cruzamento"}, 404
        return resultados, 200

    # Exemplo 4: Consulta JOIN 4 - Sensores com falha de operação (GET /sensores?estado_operacao=Falha)
    if "estado_operacao" in request.args:
        if usuario.perfil == "controlador":
            return {"erro": "Acesso proibido"}, 403
        estado = request.args.get("estado_operacao")
        if estado not in ESTADOS_VALIDOS:
            return {"erro": "Estado de operação inválido"}, 400
        resultados = dao.listar_por_estado(estado)
        if not resultados:
            return {"erro": "Nenhum sensor encontrado nesse estado"}, 404
        return resultados, 200

    if usuario.perfil == "controlador":
        sensores = dao.listar_por_cruzamento(usuario.id_cruzamento)
        return [sensor.to_dict() for sensor in sensores], 200

    return [sensor.to_dict() for sensor in dao.listar()], 200


@api.get("/sensores/<int:id_sensor>")
@auth.login_required(role=["admin", "operador", "controlador"])
def buscar_sensor(id_sensor):
    eh_controlador = auth.current_user().perfil == "controlador"
    if not eh_id_valido(id_sensor):
        return ({"erro": "Acesso proibido"}, 403) if eh_controlador else ({"erro": "Sensor não encontrado"}, 404)
    sensor = SensorDAO().buscar(id_sensor)
    if sensor is None:
        return ({"erro": "Acesso proibido"}, 403) if eh_controlador else ({"erro": "Sensor não encontrado"}, 404)
    id_cruz = sensor.cruzamento.id_cruzamento if sensor.cruzamento else None
    if not pode_acessar(id_cruz):
        return {"erro": "Acesso proibido"}, 403
    return sensor.to_dict(), 200


@api.post("/sensores")
@auth.login_required(role=["admin", "provisionador"])
def criar_sensor():
    sensor, erro = _validar_sensor(_ler_json())
    if erro:
        return {"erro": erro}, 400
    try:
        SensorDAO().inserir(sensor)
    except IntegrityError as erro:
        if getattr(erro, "pgcode", None) == "23503":
            return {"erro": "Cruzamento informado não encontrado"}, 400
        return {"erro": "id_sensor já cadastrado"}, 409
    return (
        sensor.to_dict(),
        201,
        {"Location": url_for("api.buscar_sensor", id_sensor=sensor.id_sensor)},
    )


@api.put("/sensores/<int:id_sensor>")
@auth.login_required(role="admin")
def atualizar_sensor(id_sensor):
    if not eh_id_valido(id_sensor):
        return {"erro": "Sensor não encontrado"}, 404
    dao = SensorDAO()
    atual = dao.buscar(id_sensor)
    if atual is None:
        return {"erro": "Sensor não encontrado"}, 404
    sensor, erro = _validar_sensor(_ler_json(), id_url=id_sensor)
    if erro:
        return {"erro": erro}, 400
    id_cruz_atual = atual.cruzamento.id_cruzamento if atual.cruzamento else None
    id_cruz_novo = sensor.cruzamento.id_cruzamento if sensor.cruzamento else None
    if (atual.tipo_sensor != sensor.tipo_sensor or id_cruz_atual != id_cruz_novo) and dao.possui_leituras(id_sensor):
        return {
            "erro": "Não é possível alterar tipo_sensor ou id_cruzamento de sensor com leituras vinculadas"
        }, 409
    try:
        atualizados = dao.atualizar(sensor)
    except IntegrityError as erro:
        pgcode = getattr(erro, "pgcode", None)
        if pgcode == "23514":
            return {
                "erro": "Não é possível alterar tipo_sensor ou id_cruzamento de sensor com leituras vinculadas"
            }, 409
        if pgcode == "23503":
            return {"erro": "Cruzamento informado não encontrado"}, 400
        return {"erro": "Dados do sensor violam restrição de integridade"}, 400
    if atualizados == 0:
        return {"erro": "Sensor não encontrado"}, 404
    return sensor.to_dict(), 200


# Exemplo 12: Método DELETE - Remover um sensor do BD
@api.delete("/sensores/<int:id_sensor>")
@auth.login_required(role="admin")
def excluir_sensor(id_sensor):
    if not eh_id_valido(id_sensor):
        return {"erro": "Sensor não encontrado"}, 404
    try:
        removidos = SensorDAO().excluir(id_sensor)
    except IntegrityError:
        return {"erro": "Sensor possui leituras vinculadas"}, 409
    if removidos == 0:
        return {"erro": "Sensor não encontrado"}, 404
    return "", 204


# Rotas de leituras
@api.get("/leituras")
@auth.login_required(role=["admin", "operador"])
def listar_leituras():
    dao = LeituraDAO()
    tipo = request.args.get("tipo_medicao")
    if tipo is not None and tipo not in TIPOS_MEDICAO_VALIDOS:
        return {"erro": "Tipo de medição inválido"}, 400
    leituras = dao.listar_por_tipo_medicao(tipo) if tipo else dao.listar()
    return [leitura.to_dict() for leitura in leituras], 200


@api.get("/leituras/<int:id_leitura>")
@auth.login_required(role=["admin", "operador", "controlador"])
def buscar_leitura(id_leitura):
    eh_controlador = auth.current_user().perfil == "controlador"
    if not eh_id_valido(id_leitura):
        return ({"erro": "Acesso proibido"}, 403) if eh_controlador else ({"erro": "Leitura não encontrada"}, 404)
    leitura = LeituraDAO().buscar(id_leitura)
    if leitura is None:
        return ({"erro": "Acesso proibido"}, 403) if eh_controlador else ({"erro": "Leitura não encontrada"}, 404)
    id_cruz = (
        leitura.sensor.cruzamento.id_cruzamento
        if leitura.sensor.cruzamento
        else None
    )
    if not pode_acessar(id_cruz):
        return {"erro": "Acesso proibido"}, 403
    return leitura.to_dict(), 200


# Exemplo 11: Método POST - Inserir uma nova leitura no BD
@api.post("/leituras")
@auth.login_required(role=["admin", "controlador"])
def criar_leitura():
    dados = _ler_json()
    eh_controlador = auth.current_user().perfil == "controlador"
    if (
        eh_controlador
        and isinstance(dados, dict)
        and dados.get("id_leitura") is not None
    ):
        return {"erro": "Acesso proibido"}, 403
    sensor = _NAO_BUSCADO
    if isinstance(dados, dict) and eh_id_valido(dados.get("id_sensor")):
        sensor = SensorDAO().buscar(dados["id_sensor"], travar=True)
        if sensor is None:
            if eh_controlador:
                return {"erro": "Acesso proibido"}, 403
        else:
            id_cruz = (
                sensor.cruzamento.id_cruzamento
                if sensor.cruzamento
                else None
            )
            if not pode_acessar(id_cruz):
                return {"erro": "Acesso proibido"}, 403

    leitura, erro = _validar_leitura(dados, sensor=sensor)
    if erro:
        return {"erro": erro}, 400
    try:
        LeituraDAO().inserir(leitura)
    except IntegrityError as erro:
        pgcode = getattr(erro, "pgcode", None)
        if pgcode == "23503":
            return {"erro": "Sensor informado não encontrado"}, 400
        if pgcode == "23514":
            return {"erro": "Valor inválido para o tipo de medição do sensor"}, 400
        return {"erro": "id_leitura já cadastrado"}, 409
    return (
        leitura.to_dict(),
        201,
        {"Location": url_for("api.buscar_leitura", id_leitura=leitura.id_leitura)},
    )


@api.put("/leituras/<int:id_leitura>")
@auth.login_required(role="admin")
def atualizar_leitura(id_leitura):
    if not eh_id_valido(id_leitura) or LeituraDAO().buscar(id_leitura) is None:
        return {"erro": "Leitura não encontrada"}, 404
    dados = _ler_json()
    sensor = _NAO_BUSCADO
    if isinstance(dados, dict) and eh_id_valido(dados.get("id_sensor")):
        sensor = SensorDAO().buscar(dados["id_sensor"], travar=True)
    leitura, erro = _validar_leitura(dados, id_url=id_leitura, sensor=sensor)
    if erro:
        return {"erro": erro}, 400
    try:
        atualizados = LeituraDAO().atualizar(leitura)
    except IntegrityError as erro:
        if getattr(erro, "pgcode", None) == "23514":
            return {"erro": "Valor inválido para o tipo de medição do sensor"}, 400
        return {"erro": "Sensor informado não encontrado"}, 400
    if atualizados == 0:
        return {"erro": "Leitura não encontrada"}, 404
    return leitura.to_dict(), 200


@api.delete("/leituras/<int:id_leitura>")
@auth.login_required(role="admin")
def excluir_leitura(id_leitura):
    if not eh_id_valido(id_leitura):
        return {"erro": "Leitura não encontrada"}, 404
    if LeituraDAO().excluir(id_leitura) == 0:
        return {"erro": "Leitura não encontrada"}, 404
    return "", 204


# JOINs de leituras (Exemplos 2, 5, 6 e 10)
# Exemplo 2: Consulta JOIN 2 - 5 maiores temperaturas registradas
@api.get("/leituras/top-temperaturas")
@auth.login_required(role=["admin", "operador"])
def leituras_top_temperaturas():
    tipo = request.args.get("tipo_medicao", default="Temperatura")
    if tipo != "Temperatura":
        return {"erro": "Esta rota aceita apenas tipo_medicao=Temperatura"}, 400
    retornos = LeituraDAO().top_temperaturas(tipo)
    if not retornos:
        return {"erro": "Não há leituras para esse tipo de medição"}, 404
    return retornos, 200


# Exemplo 5: Consulta JOIN 5 - Alertas críticos de temperatura no hardware
@api.get("/leituras/alertas")
@auth.login_required(role=["admin", "operador"])
def leituras_alertas():
    tipo = request.args.get("tipo_medicao", default="Temperatura")
    minimo = request.args.get("valor_minimo", type=float)
    if tipo != "Temperatura" or minimo is None or not math.isfinite(minimo):
        return {"erro": "Informe tipo_medicao=Temperatura e valor_minimo válido"}, 400
    retornos = LeituraDAO().alertas_criticos(tipo, minimo)
    if not retornos:
        return {"erro": "Não há leituras acima dessa faixa"}, 404
    return retornos, 200


# Exemplo 6: Consulta JOIN 6 - Registros de alto fluxo de pedestres
@api.get("/leituras/alto-fluxo")
@auth.login_required(role=["admin", "operador"])
def leituras_alto_fluxo():
    tipo = request.args.get("tipo_medicao", default="Fluxo_Pedestres")
    minimo = request.args.get("valor_minimo", type=float)
    if (
        tipo != "Fluxo_Pedestres"
        or minimo is None
        or not math.isfinite(minimo)
        or minimo < 0
    ):
        return {
            "erro": "Informe tipo_medicao=Fluxo_Pedestres e valor_minimo não negativo"
        }, 400
    retornos = LeituraDAO().alertas_criticos(
        tipo, minimo, alias_valor="qtd_pedestres"
    )
    if not retornos:
        return {"erro": "Não há leituras acima dessa faixa"}, 404
    return retornos, 200


# Exemplo 10: Consulta JOIN 10 - Últimas 5 leituras registradas no Cruzamento #1
@api.get("/leituras/recentes")
@auth.login_required(role=["admin", "operador", "controlador"])
def leituras_recentes():
    cruzamento = _ler_int_query("id_cruzamento")
    if cruzamento is None:
        return {"erro": "Informe id_cruzamento inteiro positivo"}, 400
    if not pode_acessar(cruzamento):
        return {"erro": "Acesso proibido"}, 403
    retornos = LeituraDAO().recentes_por_cruzamento(cruzamento)
    if not retornos:
        return {"erro": "Não há leituras nesse cruzamento"}, 404
    return retornos, 200


# Rotas de relatórios (Exemplos 3, 7, 8 e 9)
# Exemplo 3: Consulta JOIN 3 - Média do fluxo de veículos por cruzamento
@api.get("/relatorios/media-veiculos")
@auth.login_required(role=["admin", "operador"])
def relatorio_media_veiculos():
    tipo = request.args.get("tipo_medicao", default="Fluxo_Veiculos")
    if tipo != "Fluxo_Veiculos":
        return {"erro": "Esta rota aceita apenas tipo_medicao=Fluxo_Veiculos"}, 400
    retornos = LeituraDAO().media_veiculos(tipo)
    if not retornos:
        return {"erro": "Não há leituras desse tipo"}, 404
    return retornos, 200


# Exemplo 7: Consulta JOIN 7 - Média e total de leituras por tipo de medição
@api.get("/relatorios/resumo-medicoes")
@auth.login_required(role=["admin", "operador"])
def relatorio_resumo_medicoes():
    retornos = LeituraDAO().resumo_medicoes()
    if not retornos:
        return {"erro": "Não há leituras cadastradas"}, 404
    return retornos, 200


# Exemplo 8: Consulta JOIN 8 - Média de pedestres em cruzamentos de ciclo longo
@api.get("/relatorios/pedestres-ciclo-longo")
@auth.login_required(role=["admin", "operador"])
def relatorio_pedestres_ciclo_longo():
    tipo = request.args.get("tipo_medicao", default="Fluxo_Pedestres")
    tempo = _ler_int_query("tempo_ciclo")
    if tipo != "Fluxo_Pedestres" or tempo is None:
        return {
            "erro": "Informe tipo_medicao=Fluxo_Pedestres e tempo_ciclo inteiro positivo"
        }, 400
    retornos = LeituraDAO().pedestres_ciclo_longo(tipo, tempo)
    if not retornos:
        return {"erro": "Não há leituras acima desse tempo de ciclo"}, 404
    return retornos, 200


# Exemplo 9: Consulta JOIN 9 - Sensores ativos por cruzamento
@api.get("/relatorios/sensores-ativos")
@auth.login_required(role=["admin", "operador"])
def relatorio_sensores_ativos():
    estado = request.args.get("estado_operacao", default="Ativo")
    if estado != "Ativo":
        return {"erro": "Esta rota aceita apenas estado_operacao=Ativo"}, 400
    retornos = SensorDAO().contar_ativos_por_cruzamento(estado)
    if not retornos:
        return {"erro": "Não há sensores ativos"}, 404
    return retornos, 200


# Rotas de usuários
@api.get("/usuarios")
@auth.login_required(role="admin")
def listar_usuarios():
    return [usuario.to_dict() for usuario in UsuarioDAO().listar()], 200


@api.post("/usuarios")
@auth.login_required(role=["admin", "provisionador"])
def criar_usuario():
    somente_controlador = auth.current_user().perfil == "provisionador"
    usuario, erro, status = _validar_usuario(
        _ler_json(),
        somente_controlador=somente_controlador,
    )
    if erro:
        return {"erro": erro}, status
    try:
        UsuarioDAO().inserir(usuario)
    except IntegrityError as erro:
        pgcode = getattr(erro, "pgcode", None)
        if pgcode == "23503":
            return {"erro": "Cruzamento informado não encontrado"}, 400
        if pgcode in ("23514", "23502"):
            return {"erro": "Relação entre perfil e id_cruzamento inválida"}, 400
        return {"erro": "login ou id_cruzamento já cadastrado"}, 409
    return usuario.to_dict(), 201


@api.delete("/usuarios/<login>")
@auth.login_required(role="admin")
def excluir_usuario(login):
    if "\x00" in login:
        return {"erro": "Usuário não encontrado"}, 404
    if auth.current_user().login == login:
        return {"erro": "Não é permitido excluir o próprio usuário autenticado"}, 409
    if UsuarioDAO().excluir(login) == 0:
        return {"erro": "Usuário não encontrado"}, 404
    return "", 204


@api.app_errorhandler(404)
def erro_nao_encontrado(_erro):
    return {"erro": "Recurso não encontrado"}, 404


@api.app_errorhandler(405)
def erro_metodo_nao_permitido(_erro):
    return {"erro": "Método HTTP não permitido para esta rota"}, 405


@api.app_errorhandler(413)
def erro_payload_grande(_erro):
    return {"erro": "Corpo da requisição excede o limite permitido"}, 413


@api.app_errorhandler(500)
def erro_interno(_erro):
    return {"erro": "Erro interno do servidor"}, 500
