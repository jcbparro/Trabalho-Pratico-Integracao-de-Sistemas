import random

from faker import Faker
from werkzeug.security import generate_password_hash

from core.banco import BancoSQLite
from core.definitions import CATALOGO_SENSORES, TEMPOS_CICLO_POPULACAO
from model.dao import CruzamentoDAO, LeituraDAO, SensorDAO, UsuarioDAO
from model.modelos import Cruzamento, Sensor, Usuario

SEED = 42
N_CRUZAMENTOS = 10

ESTADOS_OPERACAO = ["Ativo", "Ativo", "Ativo", "Ativo", "Manutencao", "Falha"]


def gerar_dados(n_cruzamentos=N_CRUZAMENTOS):
    fake = Faker("pt_BR")
    fake.seed_instance(SEED)
    rng = random.Random(SEED)

    cruzamentos = []
    sensores = []
    leituras = []

    proximo_id_sensor = 101
    proximo_id_leitura = 1

    for i in range(1, n_cruzamentos + 1):
        via_principal = fake.street_name()
        via_transversal = fake.street_name()
        while via_transversal.casefold() == via_principal.casefold():
            via_transversal = fake.street_name()

        tempo_ciclo = rng.choice(TEMPOS_CICLO_POPULACAO)
        cruzamento = Cruzamento(
            id_cruzamento=i,
            via_principal=via_principal,
            via_transversal=via_transversal,
            tempo_ciclo=tempo_ciclo,
        )
        cruzamentos.append(cruzamento)

        qtd_sensores = rng.randint(2, 3)
        tipos_sorteados = rng.sample(CATALOGO_SENSORES, k=qtd_sensores)

        for tipo_sensor, tipo_medicao in tipos_sorteados:
            estado = rng.choice(ESTADOS_OPERACAO)
            sensor = Sensor(
                id_sensor=proximo_id_sensor,
                tipo_sensor=tipo_sensor,
                estado_operacao=estado,
                cruzamento=cruzamento,
            )
            sensores.append(sensor)
            proximo_id_sensor += 1

            qtd_leituras = rng.randint(4, 8)
            for _ in range(qtd_leituras):
                if tipo_medicao == "Temperatura":
                    valor = round(rng.uniform(22.0, 82.0), 2)
                elif tipo_medicao == "Fluxo_Pedestres":
                    valor = float(rng.randint(0, 45))
                else:
                    valor = float(rng.randint(2, 60))

                dt = fake.date_time_between(start_date="-7d", end_date="now")
                timestamp = dt.strftime("%Y-%m-%d %H:%M:%S")

                leitura = sensor.gerar_leitura(
                    id_leitura=proximo_id_leitura,
                    tipo_medicao=tipo_medicao,
                    valor=valor,
                    timestamp=timestamp,
                )
                leituras.append(leitura)
                proximo_id_leitura += 1

    return cruzamentos, sensores, leituras


def popular_banco():
    cruzamentos, sensores, leituras = gerar_dados(N_CRUZAMENTOS)

    conexao = BancoSQLite().conexao
    cruzamento_dao = CruzamentoDAO()
    sensor_dao = SensorDAO()
    leitura_dao = LeituraDAO()
    usuario_dao = UsuarioDAO()

    # Limpa registros anteriores caso o script seja executado mais de uma vez
    conexao.execute("DELETE FROM leituras")
    conexao.execute("DELETE FROM sensores")
    conexao.execute("DELETE FROM usuarios")
    conexao.execute("DELETE FROM cruzamentos")
    conexao.commit()

    for cruzamento in cruzamentos:
        cruzamento_dao.inserir(cruzamento)

    for sensor in sensores:
        sensor_dao.inserir(sensor)

    for leitura in leituras:
        leitura_dao.inserir(leitura)

    # Usuários de demonstração (administrador, operador e controladores por cruzamento)
    usuario_dao.inserir(
        Usuario(
            login="admin",
            senha_hash=generate_password_hash("1234"),
            perfil="admin",
            id_cruzamento=None,
        )
    )
    usuario_dao.inserir(
        Usuario(
            login="operador",
            senha_hash=generate_password_hash("1234"),
            perfil="operador",
            id_cruzamento=None,
        )
    )
    for cruzamento in cruzamentos:
        login = f"controlador_{cruzamento.id_cruzamento}"
        usuario_dao.inserir(
            Usuario(
                login=login,
                senha_hash=generate_password_hash(login),
                perfil="controlador",
                id_cruzamento=cruzamento.id_cruzamento,
            )
        )

    print("Dados gravados no banco com sucesso.")
    for tabela in ("cruzamentos", "sensores", "leituras", "usuarios"):
        quantidade = conexao.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]
        print(f"Total na tabela '{tabela}': {quantidade}")


if __name__ == "__main__":
    popular_banco()