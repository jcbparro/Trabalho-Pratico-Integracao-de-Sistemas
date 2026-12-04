-- Schema do Banco Local de Borda (SQLite) - Armazenamento Local e Sincronização via HTTPie

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS cruzamentos_locais (
    id_cruzamento INTEGER PRIMARY KEY CHECK (id_cruzamento > 0),
    via_principal TEXT NOT NULL CHECK (LENGTH(TRIM(via_principal)) > 0),
    via_transversal TEXT NOT NULL CHECK (LENGTH(TRIM(via_transversal)) > 0),
    tempo_ciclo INTEGER NOT NULL CHECK (tempo_ciclo BETWEEN 15 AND 180),
    login_controlador TEXT NOT NULL UNIQUE CHECK (
        LENGTH(TRIM(login_controlador)) > 0
        AND login_controlador = TRIM(login_controlador)
        AND INSTR(login_controlador, ':') = 0
    ),
    sincronizado INTEGER NOT NULL DEFAULT 0 CHECK (sincronizado IN (0, 1)),
    CHECK (LOWER(TRIM(via_principal)) <> LOWER(TRIM(via_transversal)))
);

CREATE TABLE IF NOT EXISTS sensores_locais (
    id_sensor INTEGER PRIMARY KEY CHECK (id_sensor > 0),
    id_cruzamento INTEGER NOT NULL,
    tipo_sensor TEXT NOT NULL CHECK (
        tipo_sensor IN ('Camera_Veiculos', 'Camera_Pedestres', 'Sensor_Temperatura')
    ),
    estado_operacao TEXT NOT NULL CHECK (
        estado_operacao IN ('Ativo', 'Manutencao', 'Falha')
    ),
    sincronizado INTEGER NOT NULL DEFAULT 0 CHECK (sincronizado IN (0, 1)),
    FOREIGN KEY (id_cruzamento) REFERENCES cruzamentos_locais(id_cruzamento)
        ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS leituras_locais (
    id_local INTEGER PRIMARY KEY AUTOINCREMENT,
    id_sensor INTEGER NOT NULL,
    tipo_medicao TEXT NOT NULL CHECK (
        tipo_medicao IN ('Temperatura', 'Fluxo_Veiculos', 'Fluxo_Pedestres')
    ),
    valor REAL NOT NULL,
    timestamp TEXT NOT NULL CHECK (
        timestamp GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]'
    ),
    enviado INTEGER NOT NULL DEFAULT 0 CHECK (enviado IN (0, 1)),
    id_leitura_api INTEGER CHECK (id_leitura_api IS NULL OR id_leitura_api > 0),
    enviado_em TEXT CHECK (
        enviado_em IS NULL
        OR enviado_em GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]'
    ),
    tentativas INTEGER NOT NULL DEFAULT 0 CHECK (tentativas >= 0),
    ultimo_status_http INTEGER CHECK (
        ultimo_status_http IS NULL OR ultimo_status_http BETWEEN 100 AND 599
    ),
    ultimo_erro TEXT,
    CHECK (tipo_medicao = 'Temperatura' OR valor >= 0),
    CHECK (
        (enviado = 0 AND id_leitura_api IS NULL AND enviado_em IS NULL)
        OR (enviado = 1 AND id_leitura_api IS NOT NULL AND enviado_em IS NOT NULL)
    ),
    FOREIGN KEY (id_sensor) REFERENCES sensores_locais(id_sensor)
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_sensores_locais_cruzamento
    ON sensores_locais (id_cruzamento);

CREATE INDEX IF NOT EXISTS idx_leituras_locais_enviado
    ON leituras_locais (enviado, id_local);

CREATE INDEX IF NOT EXISTS idx_leituras_locais_sensor
    ON leituras_locais (id_sensor);
