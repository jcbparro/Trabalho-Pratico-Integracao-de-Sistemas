-- Schema do Banco Local de Borda (SQLite) em 3NF - Store-and-Forward

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tipos_medicao_locais (
    id_tipo_medicao INTEGER PRIMARY KEY CHECK (id_tipo_medicao > 0),
    nome TEXT NOT NULL UNIQUE CHECK (LENGTH(TRIM(nome)) > 0),
    permite_negativo INTEGER NOT NULL CHECK (permite_negativo IN (0, 1))
);

INSERT OR IGNORE INTO tipos_medicao_locais (id_tipo_medicao, nome, permite_negativo) VALUES
    (1, 'Temperatura', 1),
    (2, 'Fluxo_Veiculos', 0),
    (3, 'Fluxo_Pedestres', 0);

CREATE TABLE IF NOT EXISTS tipos_sensores_locais (
    id_tipo_sensor INTEGER PRIMARY KEY CHECK (id_tipo_sensor > 0),
    nome TEXT NOT NULL UNIQUE CHECK (LENGTH(TRIM(nome)) > 0),
    id_tipo_medicao INTEGER NOT NULL,
    FOREIGN KEY (id_tipo_medicao) REFERENCES tipos_medicao_locais(id_tipo_medicao)
        ON DELETE RESTRICT
);

INSERT OR IGNORE INTO tipos_sensores_locais (id_tipo_sensor, nome, id_tipo_medicao) VALUES
    (1, 'Camera_Veiculos', 2),
    (2, 'Camera_Pedestres', 3),
    (3, 'Sensor_Temperatura', 1);

CREATE TABLE IF NOT EXISTS estados_operacao_locais (
    id_estado_operacao INTEGER PRIMARY KEY CHECK (id_estado_operacao > 0),
    nome TEXT NOT NULL UNIQUE CHECK (LENGTH(TRIM(nome)) > 0),
    operante INTEGER NOT NULL CHECK (operante IN (0, 1))
);

INSERT OR IGNORE INTO estados_operacao_locais (id_estado_operacao, nome, operante) VALUES
    (1, 'Ativo', 1),
    (2, 'Manutencao', 0),
    (3, 'Falha', 0);

CREATE TABLE IF NOT EXISTS cruzamentos_locais (
    id_cruzamento INTEGER PRIMARY KEY CHECK (id_cruzamento > 0),
    via_principal TEXT NOT NULL CHECK (LENGTH(TRIM(via_principal)) > 0),
    via_transversal TEXT NOT NULL CHECK (LENGTH(TRIM(via_transversal)) > 0),
    tempo_ciclo INTEGER NOT NULL CHECK (tempo_ciclo BETWEEN 15 AND 180),
    login_controlador TEXT NOT NULL UNIQUE CHECK (
        LENGTH(TRIM(login_controlador)) > 0
        AND login_controlador = TRIM(login_controlador)
        AND INSTR(login_controlador, ':') = 0
        AND INSTR(login_controlador, '/') = 0
        AND NOT (login_controlador GLOB '*[' || char(1) || '-' || char(31) || char(127) || ']*')
        AND INSTR(login_controlador, char(0)) = 0
    ),
    sincronizado INTEGER NOT NULL DEFAULT 0 CHECK (sincronizado IN (0, 1)),
    CHECK (LOWER(TRIM(via_principal)) <> LOWER(TRIM(via_transversal)))
);

CREATE TABLE IF NOT EXISTS sensores_locais (
    id_sensor INTEGER PRIMARY KEY CHECK (id_sensor > 0),
    id_cruzamento INTEGER NOT NULL,
    id_tipo_sensor INTEGER NOT NULL,
    id_estado_operacao INTEGER NOT NULL,
    sincronizado INTEGER NOT NULL DEFAULT 0 CHECK (sincronizado IN (0, 1)),
    FOREIGN KEY (id_cruzamento) REFERENCES cruzamentos_locais(id_cruzamento)
        ON DELETE RESTRICT,
    FOREIGN KEY (id_tipo_sensor) REFERENCES tipos_sensores_locais(id_tipo_sensor)
        ON DELETE RESTRICT,
    FOREIGN KEY (id_estado_operacao) REFERENCES estados_operacao_locais(id_estado_operacao)
        ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS leituras_locais (
    id_local INTEGER PRIMARY KEY AUTOINCREMENT CHECK (id_local > 0),
    id_sensor INTEGER NOT NULL,
    valor REAL NOT NULL CHECK (
        TYPEOF(valor) IN ('integer', 'real')
        AND valor = valor
        AND ABS(valor) < 1e309
    ),
    timestamp TEXT NOT NULL CHECK (
        timestamp GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]'
        AND datetime(timestamp) IS NOT NULL
        AND datetime(timestamp) = timestamp
    ),
    enviado INTEGER NOT NULL DEFAULT 0 CHECK (enviado IN (0, 1)),
    id_leitura_api INTEGER CHECK (id_leitura_api IS NULL OR id_leitura_api > 0),
    enviado_em TEXT CHECK (
        enviado_em IS NULL
        OR (
            enviado_em GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]'
            AND datetime(enviado_em) IS NOT NULL
            AND datetime(enviado_em) = enviado_em
        )
    ),
    tentativas INTEGER NOT NULL DEFAULT 0 CHECK (tentativas >= 0),
    ultimo_status_http INTEGER CHECK (
        ultimo_status_http IS NULL OR ultimo_status_http BETWEEN 100 AND 599
    ),
    ultimo_erro TEXT,
    CHECK (
        (enviado = 0 AND id_leitura_api IS NULL AND enviado_em IS NULL)
        OR (enviado = 1 AND id_leitura_api IS NOT NULL AND enviado_em IS NOT NULL)
    ),
    FOREIGN KEY (id_sensor) REFERENCES sensores_locais(id_sensor)
        ON DELETE RESTRICT
);

-- Triggers locais de validação de valor negativo e imutabilidade de tipo com leituras
DROP TRIGGER IF EXISTS trg_leituras_locais_valor_insert;
CREATE TRIGGER trg_leituras_locais_valor_insert
BEFORE INSERT ON leituras_locais
FOR EACH ROW
WHEN NEW.valor < 0
    AND EXISTS (
        SELECT 1
        FROM sensores_locais AS s
        JOIN tipos_sensores_locais AS ts
            ON s.id_tipo_sensor = ts.id_tipo_sensor
        JOIN tipos_medicao_locais AS tm
            ON ts.id_tipo_medicao = tm.id_tipo_medicao
        WHERE s.id_sensor = NEW.id_sensor
          AND tm.permite_negativo = 0
    )
BEGIN
    SELECT RAISE(ABORT, 'Valor negativo não permitido para este tipo de medição');
END;

DROP TRIGGER IF EXISTS trg_leituras_locais_valor_update;
CREATE TRIGGER trg_leituras_locais_valor_update
BEFORE UPDATE OF id_sensor, valor ON leituras_locais
FOR EACH ROW
WHEN NEW.valor < 0
    AND EXISTS (
        SELECT 1
        FROM sensores_locais AS s
        JOIN tipos_sensores_locais AS ts
            ON s.id_tipo_sensor = ts.id_tipo_sensor
        JOIN tipos_medicao_locais AS tm
            ON ts.id_tipo_medicao = tm.id_tipo_medicao
        WHERE s.id_sensor = NEW.id_sensor
          AND tm.permite_negativo = 0
    )
BEGIN
    SELECT RAISE(ABORT, 'Valor negativo não permitido para este tipo de medição');
END;

DROP TRIGGER IF EXISTS trg_sensores_locais_mudanca_tipo;
CREATE TRIGGER trg_sensores_locais_mudanca_tipo
BEFORE UPDATE OF id_tipo_sensor ON sensores_locais
FOR EACH ROW
WHEN NEW.id_tipo_sensor IS NOT NULL
    AND NEW.id_tipo_sensor <> OLD.id_tipo_sensor
    AND EXISTS (SELECT 1 FROM tipos_sensores_locais WHERE id_tipo_sensor = NEW.id_tipo_sensor)
    AND EXISTS (SELECT 1 FROM leituras_locais WHERE id_sensor = OLD.id_sensor)
BEGIN
    SELECT RAISE(ABORT, 'Não é possível alterar o tipo de sensor com leituras vinculadas');
END;

CREATE INDEX IF NOT EXISTS idx_tipos_sensores_locais_medicao
    ON tipos_sensores_locais (id_tipo_medicao);

CREATE INDEX IF NOT EXISTS idx_sensores_locais_cruzamento
    ON sensores_locais (id_cruzamento);

CREATE INDEX IF NOT EXISTS idx_sensores_locais_tipo
    ON sensores_locais (id_tipo_sensor);

CREATE INDEX IF NOT EXISTS idx_sensores_locais_estado
    ON sensores_locais (id_estado_operacao);

CREATE INDEX IF NOT EXISTS idx_leituras_locais_enviado
    ON leituras_locais (enviado, id_local);

CREATE INDEX IF NOT EXISTS idx_leituras_locais_sensor
    ON leituras_locais (id_sensor);
