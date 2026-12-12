# Explicação: Arquitetura e Decisões de Projeto

Este documento explica as escolhas estruturais, de modelagem de dados, segurança, concorrência e resiliência adotadas no sistema.

---

## 1. Topologia de Contêineres e Isolamento de Segredos

```mermaid
flowchart LR
    U["Cliente / Avaliador (HTTPie / Browser)"] -->|"HTTP REST 127.0.0.1:5000 (X-API-Key + Basic)"| A
    subgraph R["Rede Interna Docker: rede_semaforos"]
        EC[".env.controlador (env_file)"] -.-> C
        C["controlador (Python 3.12 / USER app / HTTPie 3.2.4 + Faker)"] -->|"HTTP POST (provisionador e controlador_N)"| A["api (Python 3.12 / USER app / Gunicorn 2w x 4t)"]
        EA[".env.api (env_file)"] -.-> A
        C -->|"SQLite WAL + FK ON (3NF)"| VS[("controlador_data:/data/controlador.db")]
        SS["./sql/schema_sqlite.sql (:ro)"] -.->|"Inicializa schema"| C
        A -->|"TCP 5432 (psycopg2 Pool, SQL explícito)"| D["db (postgres:17-alpine, sem porta no host)"]
        ED[".env.db (env_file)"] -.-> D
        D --> VP[("postgres_data")]
        SP["./sql/schema_postgres.sql (:ro)"] -.->|"initdb 3NF + triggers"| D
    end
```

### Por que três arquivos `.env.*` na raiz em vez de dentro de `api/` e `controlador/`

Os arquivos `.env.db`, `.env.api` e `.env.controlador` permanecem na raiz do repositório por três razões operacionais:

1. **Segurança no build Docker:** os *build contexts* ficam em `./api` e `./controlador`. Manter segredos fora dessas pastas evita risco de vazamento via `COPY . .` em camadas de imagem, mesmo com `.dockerignore`.
2. **Isolamento real entre serviços:** no `docker-compose.yml`, cada serviço recebe apenas o próprio `env_file:`. O contêiner `controlador` nunca recebe `POSTGRES_*`, `ADMIN_*` nem `OPERADOR_*`, e o banco `db` recebe apenas as três variáveis do PostgreSQL.
3. **Empacotamento e defaults no `env_file:`:** variáveis opcionais deixadas em branco chegam aos processos Python como strings vazias (`""`), exigindo fallback explícito em `api/core/banco.py` (`db`, `5432`) e `controlador/main.py` (`http://api:5000`, `/data/controlador.db`). Além disso, como `env_file:` não alimenta a interpolação `${API_PORT:-5000}` do Compose, `run.sh` valida os três arquivos, confere igualdade das 6 variáveis compartilhadas e exporta `API_PORT` antes do `exec docker compose up --build`.

---

## 2. Normalização Relacional em 3NF Estrita

### Eliminação da dependência transitiva em `leituras`

Na modelagem inicial, a tabela `leituras` armazenava `tipo_medicao` diretamente ao lado de `id_sensor`. Contudo, `id_sensor` determina funcionalmente `id_tipo_sensor` (`sensores -> tipos_sensores`), que por sua vez determina unicamente `id_tipo_medicao` (`tipos_sensores -> tipos_medicao`). Por transitividade, `id_sensor -> tipo_medicao`, configurando violação clássica da 3ª Forma Normal (3NF) e abrindo espaço para anomalia de divergência entre sensor e leitura no banco.

Ao extrair as quatro tabelas de domínio no PostgreSQL (`tipos_medicao`, `tipos_sensores`, `estados_operacao`, `perfis_usuario`) e as três equivalentes locais no SQLite, `leituras` (e `leituras_locais`) passa a manter apenas `(id_leitura, id_sensor, valor, timestamp)`. O campo `tipo_medicao` continua exigido no JSON de `POST /leituras` apenas como confirmação explícita da aplicação contra o sensor cadastrado, preservando integralmente o contrato das 28 rotas. A coluna `tipos_medicao.unidade` permanece no banco como metadado relacional de domínio sem alterar os retornos JSON atuais.

### `TIMESTAMP` nativo, triggers `23514` e `RESTRICT` vs `CASCADE`

- **`TIMESTAMP NOT NULL` e `TO_CHAR`:** armazenar `timestamp` como texto apenas validado por expressão regular aceitava datas impossíveis no banco (como `2026-02-31 99:99:99`). O tipo nativo `TIMESTAMP` com `CHECK (timestamp = date_trunc('second', timestamp) AND EXTRACT(YEAR FROM timestamp) BETWEEN 1 AND 9999)` no PostgreSQL e `datetime(...) = ...` no SQLite impede calendários inválidos direto no SGBD, enquanto `TO_CHAR(l.timestamp, 'YYYY-MM-DD HH24:MI:SS')` preserva a string padronizada nas respostas da API.
- **Regras entre tabelas em triggers `23514`:** checagens que dependem de junções (`validar_valor_leitura`, `bloquear_mudanca_tipo_sensor_com_leituras` e `validar_usuario_perfil_cruzamento`) vivem em triggers `BEFORE INSERT OR UPDATE` para proteger o banco mesmo contra escrita direta via SQL. Todas guardam explicitamente `IF FOUND` / existência em catálogo antes de lançar `23514` para nunca mascarar violações nativas de FK (`23503`) ou `NOT NULL` (`23502`).
- **Política de exclusão:** `cruzamentos -> sensores -> leituras` usa `ON DELETE RESTRICT` para impedir remoção acidental de histórico de telemetria (`409` na API). Já `usuarios.id_cruzamento` usa `ON DELETE CASCADE` porque a conta `controlador_<id>` existe apenas vinculada ao ciclo de vida do cruzamento correspondente.

---

## 3. Segurança em Profundidade e Menor Privilégio

A autenticação combina duas barreiras complementares:

1. **`X-API-Key` global:** bloqueia chamadas não autorizadas no `@app.before_request` usando `secrets.compare_digest` em tempo constante. Apenas `GET /health` fica isento para viabilizar o *healthcheck* do Docker sem expor a chave na inspeção do processo de verificação.
2. **HTTP Basic + RBAC e conta `provisionador` (menor privilégio):** o controlador simulado executa fora do núcleo administrativo e, portanto, não possui credenciais `admin` nem `operador`. Ele usa a conta `provisionador` apenas para o cadastro aditivo inicial (cruzamentos, sensores e contas `controlador_<id>`), trocando imediatamente para a conta individual do cruzamento ao enviar telemetria.
3. **Resistência a enumeração e vazamento local:** a verificação de senha executa `pbkdf2:sha256:260000` contra `HASH_FICTICIO` quando o login não existe para atenuar medição de tempo; rotas de consulta/escrita de `controlador` retornam `403` uniforme para recursos inexistentes ou de outro cruzamento (evitando oráculo de IDOR); e `ClienteHTTPie` entrega `X-API-Key` e credenciais Basic por arquivo temporário de sessão `0600` (`--session-read-only`), removido no `finally`, evitando exposição em `/proc/<pid>/cmdline`.

---

## 4. SQL Explícito, Concorrência e Encapsulamento OO

- **DAOs em SQL explícito parametrizado:** não há camada ORM (`Peewee`/`SQLAlchemy`); cada operação executa consultas `JOIN` explícitas com parâmetros posicionais em `psycopg2`, evitando consultas N+1 e aplicando *clamp* seguro em `LEAST(GREATEST(ROUND(AVG(l.valor::numeric), 2), -1.797693134862315e+308), 1.797693134862315e+308)::double precision` contra *overflow* (`22003`) em agregações extremas.
- **Gunicorn `2w x 4t`, fábrica WSGI e bootstrap pré-fork:** `api/main.py` expõe `criar_app()` sem instanciar a aplicação na importação, evitando falha quando `API_KEY` ainda não foi carregada (por exemplo em testes unitários) e seguindo o padrão *application factory* com `"main:criar_app()"` no `api/entrypoint.sh`. O comando `python -m core.bootstrap` roda antes do `exec gunicorn` justamente para eliminar corrida entre os dois workers na inserção das contas iniciais.
- **Pool resiliente e travas transacionais:** cada worker mantém `ThreadedConnectionPool(1, 10)` com teste `SELECT 1` + `rollback()` no *checkout* (`_obter_conexao_saudavel`) para descartar soquetes obsoletos após reinício do PostgreSQL, limpeza garantida via `rollback()` em falhas e `putconn()` em `finally`. Na inserção de leituras, `SensorDAO.buscar(..., travar=True)` usa `FOR SHARE OF s` para impedir mudança concorrente de tipo durante a validação; inserções automáticas adquirem `pg_advisory_xact_lock_shared` enquanto inserções com `id_leitura` explícito adquirem `pg_advisory_xact_lock` e ajustam a sequência com `GREATEST(...)` quando `id_leitura < 2147483647`.
- **Modelo de domínio encapsulado:** `Cruzamento` protege `_sensores` expondo `@property sensores` como `tuple` imutável, exige `eh_id_valido(id_sensor)` em `remover_sensor()` (impedindo que `True == 1` remova o sensor `#1` em Python) e desfaz a referência bidirecional em `Sensor._cruzamento`.

---

## 5. *Store-and-Forward* Contínuo e Semântica *At-Least-Once*

O controlador de borda grava toda leitura no SQLite em modo `WAL` antes de tentar o envio HTTP via HTTPie. Erros de transporte, `5xx`, `401` e `403` interrompem imediatamente o lote sem desperdiçar tentativas até o próximo ciclo, preservando a ordem cronológica local (`ORDER BY id_local ASC`). Erros permanentes por registro (`4xx` exceto `401`, `403`, `408` e `429`) são contabilizados e filtrados após `tentativas >= 3` para impedir travamento infinito da fila por um único item corrompido.

A entrega resultante é deliberadamente **at-least-once**: caso ocorra queda abrupta do processo ou timeout exatamente entre o `commit` `201` da API no PostgreSQL e a marcação `enviado = 1` no SQLite local, o registro pode ser reenviado na retomada. Essa escolha evita adicionar coluna `idempotency_key` ou restrição `UNIQUE(id_sensor, timestamp)` na tabela `leituras`, preservando o schema 3NF enxuto de 4 colunas, o contrato atual das 28 rotas e o suporte a múltiplas leituras válidas de um mesmo sensor dentro do mesmo segundo.
