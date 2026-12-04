import math
import sqlite3

from flask import Blueprint, request, url_for

from autenticacao import auth, pode_acessar
from core.banco import BancoSQLite
from core.definitions import ESTADOS_VALIDOS, TIPOS_MEDICAO_VALIDOS
from model.dao import CruzamentoDAO, LeituraDAO, SensorDAO
from model.modelos import Cruzamento, Leitura, Sensor

api = Blueprint("api", __name__)


def _validar_cruzamento(dados, id_url=None):
    if not isinstance(dados, dict):
        return None, "Corpo deve ser um objeto JSON"
    campos = ("via_principal", "via_transversal", "tempo_ciclo")
    if any(c not in dados for c in campos):
        return None, "Faltam via_principal, via_transversal ou tempo_ciclo"
    if id_url is None:
        if type(dados.get("id_cruzamento")) is not int or dados["id_cruzamento"] <= 0:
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
        if type(dados.get("id_sensor")) is not int or dados["id_sensor"] <= 0:
            return None, "id_sensor deve ser inteiro positivo"
        id_sensor = dados["id_sensor"]
    else:
        if "id_sensor" in dados and (
            type(dados["id_sensor"]) is not int
            or dados["id_sensor"] != id_url
        ):
            return None, "id_sensor no JSON difere da URL"
        id_sensor = id_url
    if type(dados["id_cruzamento"]) is not int or dados["id_cruzamento"] <= 0:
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


def _validar_leitura(dados, id_url=None, sensor=None):
    if not isinstance(dados, dict):
        return None, "Corpo deve ser um objeto JSON"
    campos = ("id_sensor", "tipo_medicao", "valor", "timestamp")
    if any(c not in dados for c in campos):
        return None, "Faltam id_sensor, tipo_medicao, valor ou timestamp"
    if id_url is None:
        id_leitura = dados.get("id_leitura")
        if id_leitura is not None and (
            type(id_leitura) is not int or id_leitura <= 0
        ):
            return None, "id_leitura deve ser inteiro positivo"
    else:
        if "id_leitura" in dados and (
            type(dados["id_leitura"]) is not int
            or dados["id_leitura"] != id_url
        ):
            return None, "id_leitura no JSON difere da URL"
        id_leitura = id_url
    if type(dados["id_sensor"]) is not int or dados["id_sensor"] <= 0:
        return None, "id_sensor deve ser inteiro positivo"
    if sensor is None:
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
        )
    except ValueError as erro:
        return None, str(erro)
    return (leitura, None)


@api.get("/")
def inicio():
    return {
        "mensagem": "API de Controle Semafórico Adaptativo",
        "recursos": ["/cruzamentos", "/sensores", "/leituras", "/relatorios"],
    }, 200


# --- Rotas de CRUZAMENTOS ---
@api.get("/cruzamentos")
@auth.login_required(role=["admin", "operador"])
def listar_cruzamentos():
    dao = CruzamentoDAO()
    localizacao = request.args.get("localizacao")
    return [cruzamento.to_dict() for cruzamento in dao.listar(localizacao)], 200


@api.get("/cruzamentos/<int:id_cruzamento>")
@auth.login_required
def buscar_cruzamento(id_cruzamento):
    if not pode_acessar(id_cruzamento):
        return {"erro": "Acesso proibido"}, 403
    cruzamento = CruzamentoDAO().buscar(id_cruzamento)
    if cruzamento is None:
        return {"erro": "Cruzamento não encontrado"}, 404
    return cruzamento.to_dict(), 200


@api.post("/cruzamentos")
@auth.login_required(role="admin")
def criar_cruzamento():
    cruzamento, erro = _validar_cruzamento(request.get_json(silent=True))
    if erro:
        return {"erro": erro}, 400
    try:
        CruzamentoDAO().inserir(cruzamento)
    except sqlite3.IntegrityError:
        BancoSQLite().conexao.rollback()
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
    cruzamento, erro = _validar_cruzamento(
        request.get_json(silent=True),
        id_url=id_cruzamento,
    )
    if erro:
        return {"erro": erro}, 400
    if CruzamentoDAO().atualizar(cruzamento) == 0:
        return {"erro": "Cruzamento não encontrado"}, 404
    return cruzamento.to_dict(), 200


@api.delete("/cruzamentos/<int:id_cruzamento>")
@auth.login_required(role="admin")
def excluir_cruzamento(id_cruzamento):
    try:
        removidos = CruzamentoDAO().excluir(id_cruzamento)
    except sqlite3.IntegrityError:
        BancoSQLite().conexao.rollback()
        return {"erro": "Cruzamento possui sensores vinculados"}, 409
    if removidos == 0:
        return {"erro": "Cruzamento não encontrado"}, 404
    return "", 204


# --- Rotas de SENSORES ---
@api.get("/sensores")
@auth.login_required
def listar_sensores():
    dao = SensorDAO()
    usuario = auth.current_user()

    if "id_cruzamento" in request.args and "estado_operacao" in request.args:
        return {
            "erro": "Informe apenas id_cruzamento ou estado_operacao por consulta"
        }, 400

    # Exemplo 1: Consulta JOIN 1 - Sensores no cruzamento #1 (GET /sensores?id_cruzamento=1)
    if "id_cruzamento" in request.args:
        id_cruzamento = request.args.get("id_cruzamento", type=int)
        if id_cruzamento is None or id_cruzamento <= 0:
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
@auth.login_required
def buscar_sensor(id_sensor):
    sensor = SensorDAO().buscar(id_sensor)
    if sensor is None:
        return {"erro": "Sensor não encontrado"}, 404
    id_cruz = sensor.cruzamento.id_cruzamento if sensor.cruzamento else None
    if not pode_acessar(id_cruz):
        return {"erro": "Acesso proibido"}, 403
    return sensor.to_dict(), 200


@api.post("/sensores")
@auth.login_required(role="admin")
def criar_sensor():
    sensor, erro = _validar_sensor(request.get_json(silent=True))
    if erro:
        return {"erro": erro}, 400
    try:
        SensorDAO().inserir(sensor)
    except sqlite3.IntegrityError:
        BancoSQLite().conexao.rollback()
        return {"erro": "id_sensor já cadastrado"}, 409
    return (
        sensor.to_dict(),
        201,
        {"Location": url_for("api.buscar_sensor", id_sensor=sensor.id_sensor)},
    )


@api.put("/sensores/<int:id_sensor>")
@auth.login_required(role="admin")
def atualizar_sensor(id_sensor):
    sensor, erro = _validar_sensor(
        request.get_json(silent=True),
        id_url=id_sensor,
    )
    if erro:
        return {"erro": erro}, 400
    dao = SensorDAO()
    atual = dao.buscar(id_sensor)
    if atual is None:
        return {"erro": "Sensor não encontrado"}, 404
    if atual.tipo_sensor != sensor.tipo_sensor and dao.possui_leituras(id_sensor):
        return {
            "erro": "Não é possível alterar tipo_sensor de sensor com leituras vinculadas"
        }, 409
    dao.atualizar(sensor)
    return sensor.to_dict(), 200


# Exemplo 12: Método DELETE - Remover um sensor do BD
@api.delete("/sensores/<int:id_sensor>")
@auth.login_required(role="admin")
def excluir_sensor(id_sensor):
    try:
        removidos = SensorDAO().excluir(id_sensor)
    except sqlite3.IntegrityError:
        BancoSQLite().conexao.rollback()
        return {"erro": "Sensor possui leituras vinculadas"}, 409
    if removidos == 0:
        return {"erro": "Sensor não encontrado"}, 404
    return "", 204


# --- Rotas de LEITURAS ---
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
@auth.login_required
def buscar_leitura(id_leitura):
    leitura = LeituraDAO().buscar(id_leitura)
    if leitura is None:
        return {"erro": "Leitura não encontrada"}, 404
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
    dados = request.get_json(silent=True)
    sensor = None
    if (
        isinstance(dados, dict)
        and type(dados.get("id_sensor")) is int
        and dados["id_sensor"] > 0
    ):
        sensor = SensorDAO().buscar(dados["id_sensor"])
        if sensor is not None:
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
    except sqlite3.IntegrityError:
        BancoSQLite().conexao.rollback()
        return {"erro": "id_leitura já cadastrado"}, 409
    return (
        leitura.to_dict(),
        201,
        {"Location": url_for("api.buscar_leitura", id_leitura=leitura.id_leitura)},
    )


@api.put("/leituras/<int:id_leitura>")
@auth.login_required(role="admin")
def atualizar_leitura(id_leitura):
    leitura, erro = _validar_leitura(
        request.get_json(silent=True),
        id_url=id_leitura,
    )
    if erro:
        return {"erro": erro}, 400
    if LeituraDAO().atualizar(leitura) == 0:
        return {"erro": "Leitura não encontrada"}, 404
    return leitura.to_dict(), 200


@api.delete("/leituras/<int:id_leitura>")
@auth.login_required(role="admin")
def excluir_leitura(id_leitura):
    if LeituraDAO().excluir(id_leitura) == 0:
        return {"erro": "Leitura não encontrada"}, 404
    return "", 204


# --- JOINs de LEITURAS (Exemplos 2, 5, 6 e 10) ---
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
@auth.login_required
def leituras_recentes():
    cruzamento = request.args.get("id_cruzamento", type=int)
    if cruzamento is None or cruzamento <= 0:
        return {"erro": "Informe id_cruzamento inteiro positivo"}, 400
    if not pode_acessar(cruzamento):
        return {"erro": "Acesso proibido"}, 403
    retornos = LeituraDAO().recentes_por_cruzamento(cruzamento)
    if not retornos:
        return {"erro": "Não há leituras nesse cruzamento"}, 404
    return retornos, 200


# --- Rotas de RELATÓRIOS (Exemplos 3, 7, 8 e 9) ---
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
    tempo = request.args.get("tempo_ciclo", type=int)
    if tipo != "Fluxo_Pedestres" or tempo is None or tempo <= 0:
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


@api.app_errorhandler(404)
def erro_nao_encontrado(_erro):
    return {"erro": "Recurso não encontrado"}, 404


@api.app_errorhandler(405)
def erro_metodo_nao_permitido(_erro):
    return {"erro": "Método HTTP não permitido para esta rota"}, 405


@api.app_errorhandler(500)
def erro_interno(_erro):
    return {"erro": "Erro interno do servidor"}, 500
