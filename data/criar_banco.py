from core.banco import BancoSQLite


def criar_tabelas():
    banco = BancoSQLite()
    conexao = banco.conexao

    conexao.execute("DROP TABLE IF EXISTS leituras")
    conexao.execute("DROP TABLE IF EXISTS sensores")
    conexao.execute("DROP TABLE IF EXISTS usuarios")
    conexao.execute("DROP TABLE IF EXISTS cruzamentos")

    sql_cruzamentos = """
    CREATE TABLE IF NOT EXISTS cruzamentos (
        id_cruzamento INTEGER PRIMARY KEY CHECK (id_cruzamento > 0),
        via_principal TEXT NOT NULL CHECK (LENGTH(TRIM(via_principal)) > 0),
        via_transversal TEXT NOT NULL CHECK (LENGTH(TRIM(via_transversal)) > 0),
        tempo_ciclo INTEGER NOT NULL CHECK (tempo_ciclo BETWEEN 15 AND 180),
        CHECK (LOWER(TRIM(via_principal)) <> LOWER(TRIM(via_transversal)))
    )
    """

    sql_sensores = """
    CREATE TABLE IF NOT EXISTS sensores (
        id_sensor INTEGER PRIMARY KEY CHECK (id_sensor > 0),
        id_cruzamento INTEGER NOT NULL,
        tipo_sensor TEXT NOT NULL CHECK (
            tipo_sensor IN ('Camera_Veiculos', 'Camera_Pedestres', 'Sensor_Temperatura')
        ),
        estado_operacao TEXT NOT NULL CHECK (
            estado_operacao IN ('Ativo', 'Manutencao', 'Falha')
        ),
        FOREIGN KEY (id_cruzamento) REFERENCES cruzamentos(id_cruzamento)
    )
    """

    sql_leituras = """
    CREATE TABLE IF NOT EXISTS leituras (
        id_leitura INTEGER PRIMARY KEY CHECK (id_leitura > 0),
        id_sensor INTEGER NOT NULL,
        tipo_medicao TEXT NOT NULL CHECK (
            tipo_medicao IN ('Temperatura', 'Fluxo_Veiculos', 'Fluxo_Pedestres')
        ),
        valor REAL NOT NULL,
        timestamp TEXT NOT NULL CHECK (
            timestamp GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]'
        ),
        CHECK (tipo_medicao = 'Temperatura' OR valor >= 0),
        FOREIGN KEY (id_sensor) REFERENCES sensores(id_sensor)
    )
    """

    sql_usuarios = """
    CREATE TABLE IF NOT EXISTS usuarios (
        login TEXT PRIMARY KEY CHECK (
            LENGTH(TRIM(login)) > 0
            AND login = TRIM(login)
            AND INSTR(login, ':') = 0
        ),
        senha_hash TEXT NOT NULL CHECK (LENGTH(TRIM(senha_hash)) > 0),
        perfil TEXT NOT NULL CHECK (
            perfil IN ('admin', 'operador', 'controlador')
        ),
        id_cruzamento INTEGER UNIQUE,
        CHECK (
            (perfil = 'controlador' AND id_cruzamento IS NOT NULL AND id_cruzamento > 0)
            OR (perfil IN ('admin', 'operador') AND id_cruzamento IS NULL)
        ),
        FOREIGN KEY (id_cruzamento) REFERENCES cruzamentos(id_cruzamento)
            ON DELETE CASCADE
    )
    """

    conexao.execute(sql_cruzamentos)
    conexao.execute(sql_sensores)
    conexao.execute(sql_leituras)
    conexao.execute(sql_usuarios)
    conexao.commit()
    print("Tabelas criadas com sucesso.")

    sql = "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
    for linha in conexao.execute(sql).fetchall():
        print(linha["name"])


if __name__ == "__main__":
    criar_tabelas()