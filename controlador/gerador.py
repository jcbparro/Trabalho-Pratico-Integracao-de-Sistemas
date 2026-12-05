# Geração determinística de cruzamentos, sensores e leituras com Faker
from datetime import datetime, timedelta
import random

from faker import Faker

CATALOGO_SENSORES = (
    ("Camera_Veiculos", "Fluxo_Veiculos"),
    ("Camera_Pedestres", "Fluxo_Pedestres"),
    ("Sensor_Temperatura", "Temperatura"),
)
MAPA_SENSOR_MEDICAO = dict(CATALOGO_SENSORES)
TEMPOS_CICLO = (45, 60, 75, 90, 120)


def _formatar_timestamp(instante):
    return (
        f"{instante.year:04d}-{instante.month:02d}-{instante.day:02d} "
        f"{instante.hour:02d}:{instante.minute:02d}:{instante.second:02d}"
    )


class GeradorTelemetria:
    def __init__(self, seed=None):
        self.faker = Faker("pt_BR")
        self.rng = random.Random(seed)
        if seed is not None:
            self.faker.seed_instance(seed)

    def _nome_via(self, fallback):
        for _ in range(5):
            nome = self.faker.street_name().replace("\x00", "").strip()
            if nome:
                return nome
        return fallback

    def gerar_cruzamentos(self, quantidade):
        if type(quantidade) is not int or quantidade < 1:
            raise ValueError("quantidade de cruzamentos deve ser inteiro positivo")

        cruzamentos = []
        for idx in range(1, quantidade + 1):
            via_principal = self._nome_via(f"Av. Principal {idx}")
            via_transversal = self._nome_via(f"Rua Transversal {idx}")
            for tentativa in range(1, 6):
                if via_transversal.casefold() != via_principal.casefold():
                    break
                via_transversal = self._nome_via(f"Rua Transversal {idx}-{tentativa}")
            if via_transversal.casefold() == via_principal.casefold():
                via_transversal = f"Rua Transversal {idx}"

            # Garante ao menos um cruzamento com ciclo longo (>= 90s)
            tempo_ciclo = self.rng.choice((90, 120)) if idx == 1 else self.rng.choice(TEMPOS_CICLO)
            cruzamentos.append(
                {
                    "id_cruzamento": idx,
                    "via_principal": via_principal,
                    "via_transversal": via_transversal,
                    "tempo_ciclo": tempo_ciclo,
                    "login_controlador": f"controlador_{idx}",
                }
            )
        return cruzamentos

    def gerar_sensores(self, cruzamentos):
        sensores = []
        id_sensor = 1
        for pos, cruzamento in enumerate(cruzamentos):
            for tipo_sensor, _ in CATALOGO_SENSORES:
                if pos == 0:
                    # Primeiro cruzamento sempre com os 3 tipos de sensor ativos
                    estado = "Ativo"
                elif pos == 1 and tipo_sensor == "Sensor_Temperatura":
                    estado = "Falha"
                elif pos == 1 and tipo_sensor == "Camera_Pedestres":
                    estado = "Manutencao"
                else:
                    estado = self.rng.choices(("Ativo", "Manutencao", "Falha"), weights=(80, 10, 10), k=1)[0]
                sensores.append(
                    {
                        "id_sensor": id_sensor,
                        "id_cruzamento": cruzamento["id_cruzamento"],
                        "tipo_sensor": tipo_sensor,
                        "estado_operacao": estado,
                    }
                )
                id_sensor += 1
        return sensores

    def _gerar_valor(self, tipo_medicao, critico=False):
        if tipo_medicao == "Temperatura":
            if critico or self.rng.random() < 0.15:
                return round(self.rng.uniform(76.0, 88.0), 1)
            return round(self.rng.uniform(22.0, 74.0), 1)
        if tipo_medicao == "Fluxo_Pedestres":
            if critico or self.rng.random() < 0.20:
                return float(self.rng.randint(32, 55))
            return float(self.rng.randint(0, 29))
        if critico:
            return float(self.rng.randint(52, 95))
        return float(self.rng.randint(0, 75))

    @staticmethod
    def _escolher_sensor_por_tipo(sensores, tipo_sensor, cruzamentos_preferidos=None):
        candidatos = [s for s in sensores if s["tipo_sensor"] == tipo_sensor]
        if cruzamentos_preferidos:
            filtrados = [s for s in candidatos if s["id_cruzamento"] in cruzamentos_preferidos]
            if filtrados:
                candidatos = filtrados
        ativos = [s for s in candidatos if s["estado_operacao"] == "Ativo"]
        if ativos:
            return ativos[0]
        return candidatos[0] if candidatos else None

    def gerar_leituras_iniciais(self, cruzamentos, sensores, quantidade, referencia=None):
        if type(quantidade) is not int or quantidade < 0:
            raise ValueError("quantidade de leituras iniciais deve ser inteiro não negativo")
        if quantidade == 0 or not sensores:
            return []

        base_tempo = referencia or datetime.now()
        cruz_ciclo_longo = {c["id_cruzamento"] for c in cruzamentos if c["tempo_ciclo"] >= 90}
        pool_sensores = [s for s in sensores if s["estado_operacao"] == "Ativo"] or list(sensores)

        # Leituras garantidas para cobrir alertas críticos e relatórios da API
        especiais = [
            (self._escolher_sensor_por_tipo(sensores, "Sensor_Temperatura"), True),
            (self._escolher_sensor_por_tipo(sensores, "Camera_Pedestres", cruz_ciclo_longo), True),
            (self._escolher_sensor_por_tipo(sensores, "Camera_Veiculos"), True),
        ]
        plano = [(sensor, critico) for sensor, critico in especiais if sensor is not None][:quantidade]
        while len(plano) < quantidade:
            plano.append((self.rng.choice(pool_sensores), False))

        leituras = []
        total = len(plano)
        for idx, (sensor, critico) in enumerate(plano):
            tipo_medicao = MAPA_SENSOR_MEDICAO[sensor["tipo_sensor"]]
            instante = base_tempo - timedelta(minutes=(total - idx))
            leituras.append(
                {
                    "id_sensor": sensor["id_sensor"],
                    "tipo_medicao": tipo_medicao,
                    "valor": self._gerar_valor(tipo_medicao, critico=critico),
                    "timestamp": _formatar_timestamp(instante),
                }
            )
        return leituras

    def gerar_leitura_atual(self, sensor, instante=None):
        tipo_medicao = MAPA_SENSOR_MEDICAO[sensor["tipo_sensor"]]
        return {
            "id_sensor": sensor["id_sensor"],
            "tipo_medicao": tipo_medicao,
            "valor": self._gerar_valor(tipo_medicao, critico=False),
            "timestamp": _formatar_timestamp(instante or datetime.now()),
        }
