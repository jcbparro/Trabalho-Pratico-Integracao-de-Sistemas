import os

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
ID_INT_MAX = 2_147_483_647
TAMANHO_MAX_TEXTO = 200
TAMANHO_MAX_LOGIN = 128
TAMANHO_MAX_SENHA = 256
METODO_HASH_SENHA = "pbkdf2:sha256:260000"

# Perfis válidos na autenticação
PERFIS_SEM_CRUZAMENTO = ("admin", "operador", "provisionador")
PERFIS_VALIDOS = (*PERFIS_SEM_CRUZAMENTO, "controlador")


def eh_id_valido(valor):
    return type(valor) is int and 1 <= valor <= ID_INT_MAX


def obter_debug():
    valor = os.environ.get("FLASK_DEBUG", "false").strip().lower()
    return valor in ("1", "true", "sim", "yes")
