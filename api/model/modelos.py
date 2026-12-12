import math
import re
from datetime import datetime

from core.definitions import (
    ESTADOS_VALIDOS,
    LIMIARES_ALERTA_CRITICO,
    MAPA_SENSOR_MEDICAO,
    PERFIS_SEM_CRUZAMENTO,
    PERFIS_VALIDOS,
    TAMANHO_MAX_LOGIN,
    TAMANHO_MAX_TEXTO,
    TEMPO_CICLO_MAX,
    TEMPO_CICLO_MIN,
    TIPOS_MEDICAO_VALIDOS,
    eh_id_valido,
)

PADRAO_TIMESTAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}$")


def _validar_texto_nao_vazio(valor, nome_campo, tamanho_max=TAMANHO_MAX_TEXTO):
    if not isinstance(valor, str) or not valor.strip():
        raise ValueError(f"{nome_campo} deve ser texto não vazio")
    if "\x00" in valor:
        raise ValueError(f"{nome_campo} contém caractere inválido")
    try:
        valor.encode("utf-8")
    except UnicodeEncodeError as erro:
        raise ValueError(f"{nome_campo} contém caractere Unicode inválido") from erro
    limpo = valor.strip()
    if len(limpo) > tamanho_max:
        raise ValueError(f"{nome_campo} excede o limite de {tamanho_max} caracteres")
    return limpo


def _validar_timestamp(timestamp):
    if not isinstance(timestamp, str) or not timestamp.strip():
        raise ValueError("timestamp deve ser texto não vazio")
    if not PADRAO_TIMESTAMP.fullmatch(timestamp):
        raise ValueError("timestamp deve estar no formato AAAA-MM-DD HH:MM:SS")
    try:
        datetime.strptime(timestamp, "%Y-%m-%d %H:%M:%S")
    except ValueError as erro:
        raise ValueError("timestamp deve estar no formato AAAA-MM-DD HH:MM:SS") from erro
    return timestamp


class Cruzamento:
    def __init__(self, id_cruzamento, via_principal, via_transversal, tempo_ciclo=60):
        if not eh_id_valido(id_cruzamento):
            raise ValueError("id_cruzamento deve ser inteiro positivo")
        self._id_cruzamento = id_cruzamento
        via_p = _validar_texto_nao_vazio(via_principal, "via_principal")
        via_t = _validar_texto_nao_vazio(via_transversal, "via_transversal")
        if via_p.casefold() == via_t.casefold():
            raise ValueError("via_principal e via_transversal devem ser diferentes")
        self._via_principal = via_p
        self._via_transversal = via_t
        self.tempo_ciclo = tempo_ciclo
        self._sensores = []

    @property
    def sensores(self):
        return tuple(self._sensores)

    @property
    def id_cruzamento(self):
        return self._id_cruzamento

    @property
    def via_principal(self):
        return self._via_principal

    @via_principal.setter
    def via_principal(self, valor):
        via = _validar_texto_nao_vazio(valor, "via_principal")
        if via.casefold() == self._via_transversal.casefold():
            raise ValueError("via_principal e via_transversal devem ser diferentes")
        self._via_principal = via

    @property
    def via_transversal(self):
        return self._via_transversal

    @via_transversal.setter
    def via_transversal(self, valor):
        via = _validar_texto_nao_vazio(valor, "via_transversal")
        if via.casefold() == self._via_principal.casefold():
            raise ValueError("via_principal e via_transversal devem ser diferentes")
        self._via_transversal = via

    @property
    def localizacao(self):
        return f"{self._via_principal} x {self._via_transversal}"

    @property
    def tempo_ciclo(self):
        return self._tempo_ciclo

    @tempo_ciclo.setter
    def tempo_ciclo(self, valor):
        if type(valor) is not int or not (TEMPO_CICLO_MIN <= valor <= TEMPO_CICLO_MAX):
            raise ValueError(f"tempo_ciclo deve ser inteiro entre {TEMPO_CICLO_MIN} e {TEMPO_CICLO_MAX}")
        self._tempo_ciclo = valor

    def adicionar_sensor(self, sensor):
        if not isinstance(sensor, Sensor):
            raise ValueError("sensor deve ser uma instância de Sensor")
        if any(s.id_sensor == sensor.id_sensor for s in self._sensores):
            return False
        if sensor._cruzamento is not None and sensor._cruzamento is not self:
            sensor._cruzamento.remover_sensor(sensor.id_sensor)
        self._sensores.append(sensor)
        sensor._cruzamento = self
        return True

    def remover_sensor(self, id_sensor):
        if not eh_id_valido(id_sensor):
            return False
        for idx, sensor in enumerate(self._sensores):
            if sensor.id_sensor == id_sensor:
                self._sensores.pop(idx)
                if sensor._cruzamento is self:
                    sensor._cruzamento = None
                return True
        return False

    def to_dict(self):
        return {
            "id_cruzamento": self.id_cruzamento,
            "via_principal": self.via_principal,
            "via_transversal": self.via_transversal,
            "localizacao": self.localizacao,
            "tempo_ciclo": self.tempo_ciclo,
        }

    def __repr__(self):
        return (
            f"Cruzamento(id={self.id_cruzamento}, "
            f"local={self.localizacao!r}, ciclo={self.tempo_ciclo}s, "
            f"sensores={len(self.sensores)})"
        )


class Sensor:
    def __init__(self, id_sensor, tipo_sensor, estado_operacao="Ativo", cruzamento=None, operante=None, limiar_alerta=None):
        if not eh_id_valido(id_sensor):
            raise ValueError("id_sensor deve ser inteiro positivo")
        if not isinstance(tipo_sensor, str) or tipo_sensor not in MAPA_SENSOR_MEDICAO:
            raise ValueError("tipo_sensor inválido")
        self._id_sensor = id_sensor
        self._tipo_sensor = tipo_sensor
        self._operante = None
        self._limiar_alerta = (
            float(limiar_alerta)
            if (type(limiar_alerta) in (int, float) and math.isfinite(limiar_alerta))
            else None
        )
        self.estado_operacao = estado_operacao
        if operante is not None:
            self._operante = bool(operante)
        self._cruzamento = None
        self.cruzamento = cruzamento

    @property
    def cruzamento(self):
        return self._cruzamento

    @cruzamento.setter
    def cruzamento(self, novo_cruzamento):
        if novo_cruzamento is not None and not isinstance(novo_cruzamento, Cruzamento):
            raise ValueError("cruzamento deve ser uma instância de Cruzamento ou None")
        if self._cruzamento is novo_cruzamento:
            return
        if novo_cruzamento is not None and any(s.id_sensor == self.id_sensor for s in novo_cruzamento._sensores):
            raise ValueError(f"Cruzamento #{novo_cruzamento.id_cruzamento} já possui sensor #{self.id_sensor}")
        if self._cruzamento is not None:
            self._cruzamento.remover_sensor(self.id_sensor)
            self._cruzamento = None
        if novo_cruzamento is not None:
            novo_cruzamento.adicionar_sensor(self)

    @property
    def id_sensor(self):
        return self._id_sensor

    @property
    def tipo_sensor(self):
        return self._tipo_sensor

    @property
    def estado_operacao(self):
        return self._estado_operacao

    @estado_operacao.setter
    def estado_operacao(self, valor):
        if not isinstance(valor, str) or valor not in ESTADOS_VALIDOS:
            raise ValueError("estado_operacao deve ser Ativo, Manutencao ou Falha")
        self._estado_operacao = valor
        self._operante = None

    @property
    def operante(self):
        if self._operante is not None:
            return self._operante
        return self.estado_operacao == "Ativo"

    @property
    def limiar_alerta(self):
        return self._limiar_alerta

    def to_dict(self):
        id_cruz = self.cruzamento.id_cruzamento if self.cruzamento else None
        return {
            "id_sensor": self.id_sensor,
            "id_cruzamento": id_cruz,
            "tipo_sensor": self.tipo_sensor,
            "estado_operacao": self.estado_operacao,
            "operante": self.operante,
        }

    def __repr__(self):
        id_cruz = self.cruzamento.id_cruzamento if self.cruzamento else None
        return (
            f"Sensor(id={self.id_sensor}, tipo={self.tipo_sensor!r}, "
            f"cruzamento={id_cruz}, estado={self.estado_operacao!r})"
        )


class Leitura:
    def __init__(self, id_leitura, sensor, tipo_medicao, valor, timestamp, limiar_alerta=None):
        if id_leitura is not None and not eh_id_valido(id_leitura):
            raise ValueError("id_leitura deve ser inteiro positivo")
        if not isinstance(sensor, Sensor):
            raise ValueError("sensor deve ser uma instância de Sensor")
        if not isinstance(tipo_medicao, str) or tipo_medicao not in TIPOS_MEDICAO_VALIDOS:
            raise ValueError("tipo_medicao inválido")
        if tipo_medicao != MAPA_SENSOR_MEDICAO.get(sensor.tipo_sensor):
            raise ValueError(f"Sensor {sensor.tipo_sensor} não aceita medição do tipo {tipo_medicao}")

        self._id_leitura = id_leitura
        self._sensor = sensor
        self._tipo_medicao = tipo_medicao
        self._limiar_alerta = float(limiar_alerta) if (type(limiar_alerta) in (int, float) and math.isfinite(limiar_alerta)) else None
        self.valor = valor
        self.timestamp = timestamp

    def definir_id(self, id_leitura):
        if self._id_leitura is not None:
            raise ValueError("id_leitura já definido")
        if not eh_id_valido(id_leitura):
            raise ValueError("id_leitura deve ser inteiro positivo")
        self._id_leitura = id_leitura

    @property
    def id_leitura(self):
        return self._id_leitura

    @property
    def sensor(self):
        return self._sensor

    @property
    def tipo_medicao(self):
        return self._tipo_medicao

    @property
    def valor(self):
        return self._valor

    @valor.setter
    def valor(self, novo_valor):
        if type(novo_valor) not in (int, float):
            raise ValueError("valor deve ser numérico finito")
        try:
            valor_float = float(novo_valor)
        except OverflowError as erro:
            raise ValueError("valor deve ser numérico finito") from erro
        if not math.isfinite(valor_float):
            raise ValueError("valor deve ser numérico finito")
        if self._tipo_medicao in ("Fluxo_Veiculos", "Fluxo_Pedestres") and valor_float < 0:
            raise ValueError("valor de fluxo não pode ser negativo")
        if valor_float == 0.0:
            valor_float = 0.0
        self._valor = valor_float

    @property
    def timestamp(self):
        return self._timestamp

    @timestamp.setter
    def timestamp(self, novo_timestamp):
        self._timestamp = _validar_timestamp(novo_timestamp)

    @property
    def alerta_critico(self):
        limiar = self._limiar_alerta if self._limiar_alerta is not None else LIMIARES_ALERTA_CRITICO.get(self._tipo_medicao)
        return limiar is not None and self._valor >= limiar

    def to_dict(self):
        return {
            "id_leitura": self.id_leitura,
            "id_sensor": self.sensor.id_sensor,
            "tipo_medicao": self.tipo_medicao,
            "valor": self.valor,
            "timestamp": self.timestamp,
            "alerta_critico": self.alerta_critico,
        }

    def __repr__(self):
        return (
            f"Leitura(id={self.id_leitura}, sensor={self.sensor.id_sensor}, "
            f"tipo={self.tipo_medicao!r}, valor={self.valor})"
        )


class Usuario:
    def __init__(self, login, senha_hash, perfil, id_cruzamento=None):
        if not isinstance(perfil, str) or perfil not in PERFIS_VALIDOS:
            raise ValueError(f"perfil deve ser um de: {', '.join(PERFIS_VALIDOS)}")
        if perfil == "controlador" and not eh_id_valido(id_cruzamento):
            raise ValueError("controlador deve ter id_cruzamento inteiro e positivo")
        if perfil in PERFIS_SEM_CRUZAMENTO and id_cruzamento is not None:
            raise ValueError("não deve informar id_cruzamento para esse tipo de perfil")
        login_limpo = _validar_texto_nao_vazio(login, "login", tamanho_max=TAMANHO_MAX_LOGIN)
        if ":" in login_limpo:
            raise ValueError("login não pode conter ':'")
        if "/" in login_limpo or any(ord(c) < 32 or ord(c) == 127 for c in login_limpo):
            raise ValueError("login contém caractere inválido")
        self._login = login_limpo
        self._senha_hash = _validar_texto_nao_vazio(senha_hash, "senha_hash", tamanho_max=512)
        self._perfil = perfil
        self._id_cruzamento = id_cruzamento

    @property
    def login(self):
        return self._login

    @property
    def senha_hash(self):
        return self._senha_hash

    @property
    def perfil(self):
        return self._perfil

    @property
    def id_cruzamento(self):
        return self._id_cruzamento

    def to_dict(self):
        return {
            "login": self.login,
            "perfil": self.perfil,
            "id_cruzamento": self.id_cruzamento,
        }

    def __repr__(self):
        return (
            f"Usuario(login={self.login!r}, perfil={self.perfil!r}, "
            f"id_cruzamento={self.id_cruzamento})"
        )
