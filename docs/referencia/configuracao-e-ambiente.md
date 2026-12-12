# Referência: Configuração e Ambiente

Catálogo completo das 27 variáveis distribuídas nos três arquivos de ambiente na raiz, regras de validação do `run.sh` e parâmetros dos contêineres Docker.

---

## Arquivos `.env.*` na Raiz (27 Entradas / 21 Nomes Distintos)

Cada serviço do `docker-compose.yml` recebe exclusivamente o seu próprio `env_file:`, sem bloco `environment:`.

### 1. `.env.db` (3 variáveis — serviço `db`)

| Variável | Obrigatória | Padrão | Regra / Observação |
| :--- | :--- | :--- | :--- |
| `POSTGRES_DB` | Sim | — | Nome do banco PostgreSQL; deve coincidir com `.env.api` |
| `POSTGRES_USER` | Sim | — | Usuário do PostgreSQL; não pode iniciar com `pg_`; deve coincidir com `.env.api` |
| `POSTGRES_PASSWORD` | Sim | — | Senha do banco PostgreSQL; deve coincidir com `.env.api` |

### 2. `.env.api` (14 variáveis — serviço `api`)

| Variável | Obrigatória | Padrão quando vazia | Regra / Observação |
| :--- | :--- | :--- | :--- |
| `POSTGRES_HOST` | Não | `db` | Host PostgreSQL lido em `api/core/banco.py` |
| `POSTGRES_PORT` | Não | `5432` | Inteiro `1..65535` lido em `api/core/banco.py` |
| `POSTGRES_DB` | Sim | — | Igual a `.env.db` |
| `POSTGRES_USER` | Sim | — | Igual a `.env.db` |
| `POSTGRES_PASSWORD` | Sim | — | Igual a `.env.db` |
| `API_KEY` | Sim | — | Chave global `X-API-Key`; deve coincidir com `.env.controlador` |
| `API_PORT` | Não | `5000` | Inteiro `1..65535` exportado pelo `./run.sh` para publicação `127.0.0.1:${API_PORT:-5000}:5000` |
| `FLASK_DEBUG` | Não | `false` | Usada apenas em execução direta `python api/main.py` (`1`, `true`, `sim`, `yes`) |
| `ADMIN_USER` | Sim | — | Login inicial `admin` (sem `:`, `/`, controle, prefixo `controlador_` ou repetição entre perfis iniciais) |
| `ADMIN_PASSWORD` | Sim | — | Senha inicial `admin` (até 256 caracteres, sem `\x00`, `\r` ou `\n`) |
| `OPERADOR_USER` | Sim | — | Login inicial `operador` (sem `:`, `/`, controle, prefixo `controlador_` ou repetição) |
| `OPERADOR_PASSWORD` | Sim | — | Senha inicial `operador` (até 256 caracteres, sem `\x00`, `\r` ou `\n`) |
| `PROVISIONADOR_USER` | Sim | — | Login inicial `provisionador` (sem prefixo `controlador_`); deve coincidir com `.env.controlador` |
| `PROVISIONADOR_PASSWORD` | Sim | — | Senha inicial `provisionador` (até 256 caracteres, sem `\x00`, `\r` ou `\n`); deve coincidir com `.env.controlador` |

### 3. `.env.controlador` (10 variáveis — serviço `controlador`)

| Variável | Obrigatória | Padrão quando vazia | Regra / Observação |
| :--- | :--- | :--- | :--- |
| `API_URL` | Não | `http://api:5000` | URL base da API (deve iniciar com `http://` ou `https://`) |
| `API_KEY` | Sim | — | Deve coincidir com `.env.api` (sem caracteres de controle) |
| `SQLITE_PATH` | Não | `/data/controlador.db` | Caminho do banco SQLite local no contêiner |
| `PROVISIONADOR_USER` | Sim | — | Deve coincidir com `.env.api` (sem `:`, `/` ou controle) |
| `PROVISIONADOR_PASSWORD` | Sim | — | Deve coincidir com `.env.api` (sem `\r`, `\n`, `\x00`) |
| `CONTROLADOR_PASSWORD` | Sim | — | Senha aplicada às contas `controlador_<id>` (sem `\r`, `\n`, `\x00`) |
| `CONTROLADOR_N_CRUZAMENTOS` | Não | `5` | Inteiro entre `1` e `715827882` |
| `CONTROLADOR_LEITURAS_INICIAIS` | Não | `30` | Inteiro `>= 0` |
| `CONTROLADOR_INTERVALO_SEGUNDOS` | Não | `10` | Número finito `>= 0` (`0` ativa modo lote único; `> 0` ativa modo contínuo) |
| `CONTROLADOR_SEED` | Não | `None` (vazio) | Semente inteira opcional para geração determinística com Faker |

---

## Variáveis Compartilhadas (6)

| Variável | Origem | Destino verificado por `run.sh` |
| :--- | :--- | :--- |
| `POSTGRES_DB` | `.env.db` | `.env.api` |
| `POSTGRES_USER` | `.env.db` | `.env.api` |
| `POSTGRES_PASSWORD` | `.env.db` | `.env.api` |
| `API_KEY` | `.env.api` | `.env.controlador` |
| `PROVISIONADOR_USER` | `.env.api` | `.env.controlador` |
| `PROVISIONADOR_PASSWORD` | `.env.api` | `.env.controlador` |

---

## Validações Executadas pelo `run.sh`

1. Verifica existência dos 3 arquivos `.env.db`, `.env.api` e `.env.controlador` na raiz.
2. Analisa cada `.env.*` removendo BOM UTF-8, `\r`, aspas envolvendo valores e comentários inline (` #`) fora de aspas, preservando espaços em valores entre aspas.
3. Rejeita valores contendo `$` fora de aspas simples (`'...'`) para evitar divergência de interpolação entre o `run.sh` e o `env_file:` do Docker Compose.
4. Exige preenchimento não vazio das 3 variáveis de `.env.db`, 10 obrigatórias de `.env.api` e 4 obrigatórias de `.env.controlador`.
5. Garante igualdade exata das 6 variáveis compartilhadas sem imprimir nenhum valor no terminal.
6. Rejeita `POSTGRES_USER` iniciado por `pg_`.
7. Rejeita `:`, `/` ou prefixo `controlador_` em `ADMIN_USER`, `OPERADOR_USER` e `PROVISIONADOR_USER` e exige que os três logins sejam distintos entre si.
8. Se `API_PORT` estiver preenchida em `.env.api`, normaliza zeros à esquerda, valida intervalo `1..65535` e exporta `API_PORT` para o processo `docker compose up --build`.
9. Verifica disponibilidade do plugin `docker compose` antes do `exec`.

---

## Parâmetros dos Contêineres (`docker-compose.yml` e `api/entrypoint.sh`)

| Serviço | Imagem / Build | Usuário | Rede e Portas | Volumes / Mounts `:ro` | Saúde / Reinício |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `db` | `postgres:17-alpine` | Padrão `postgres` | `rede_semaforos` (sem porta no host) | `postgres_data:/var/lib/postgresql/data`, `./sql/schema_postgres.sql:/docker-entrypoint-initdb.d/01_schema.sql:ro` | `pg_isready -h 127.0.0.1` (`5s`, `retries: 10`), `unless-stopped` |
| `api` | `./api` (`python:3.12-slim`) | `app` (non-root) | `rede_semaforos`, `127.0.0.1:${API_PORT:-5000}:5000` | Nenhum volume persistente | `GET http://127.0.0.1:5000/health` (`5s`, `retries: 10`), `stop_grace_period: 35s`, `unless-stopped` |
| `controlador` | `./controlador` (`python:3.12-slim`) | `app` (non-root) | `rede_semaforos` | `controlador_data:/data`, `./sql/schema_sqlite.sql:/app/sql/schema_sqlite.sql:ro` | `depends_on: api (healthy)`, `stop_grace_period: 20s`, `on-failure:5` |

- **Execução WSGI da API (`api/entrypoint.sh`):** executa `python -m core.bootstrap` uma única vez antes do servidor HTTP e sobe `gunicorn --bind 0.0.0.0:5000 --workers 2 --threads 4 "main:criar_app()"`, com `ThreadedConnectionPool(1, 10)` por worker em `api/core/banco.py`.
- **Permissão de arquivos SQL em Linux:** como `./sql/schema_postgres.sql` e `./sql/schema_sqlite.sql` são montados com `:ro` e o serviço `controlador` roda como `USER app`, os arquivos em `sql/` precisam manter permissão de leitura (`chmod 644 sql/*.sql`).
