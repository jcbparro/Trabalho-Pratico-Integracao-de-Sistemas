from pathlib import Path

NOME_BANCO = "semaforos.db"
ARQUIVO_BANCO = Path(__file__).resolve().parents[1] / NOME_BANCO
DEBUG = True

# Catálogos e limites de domínio
CATALOGO_SENSORES = (
    ("Camera_Veiculos", "Fluxo_Veiculos"),
    ("Camera_Pedestres", "Fluxo_Pedestres"),
    ("Sensor_Temperatura", "Temperatura"),
)
MAPA_SENSOR_MEDICAO = dict(CATALOGO_SENSORES)
ESTADOS_VALIDOS = ("Ativo", "Manutencao", "Falha")
TIPOS_MEDICAO_VALIDOS = ("Temperatura", "Fluxo_Veiculos", "Fluxo_Pedestres")

LIMIARES_ALERTA_CRITICO = {
    "Temperatura": 75.0,
    "Fluxo_Pedestres": 30.0,
    "Fluxo_Veiculos": 50.0,
}

TEMPO_CICLO_MIN = 15
TEMPO_CICLO_MAX = 180
TEMPOS_CICLO_POPULACAO = (45, 60, 75, 90, 120)

# Perfis válidos na autenticação
PERFIS_VALIDOS = ("admin", "operador", "controlador")
