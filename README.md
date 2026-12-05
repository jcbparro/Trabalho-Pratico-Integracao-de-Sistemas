# Controle Semafórico Adaptativo — API REST, Controlador Simulado e Docker Compose

**Disciplina:** `0323225 – Fundamentos de Software e Arquitetura` (EPUSP/PSI)

**Integrantes:**
- Júlio Cesar Braga Parro — NUSP: `16879560`
- Arthur Londero da Silva — NUSP: `16855595`
- Igor Generoso Souza — NUSP: `17071888`

Sistema distribuído de telemetria e controle semafórico adaptativo composto por uma API REST em Flask servida com Gunicorn, um banco central PostgreSQL 17 e um controlador simulado de borda com persistência *store-and-forward* em SQLite, geração determinística com Faker e sincronização via CLI HTTPie em Docker Compose.

---

## Tecnologias Utilizadas

- **Linguagem e Runtime:** Python 3.12 (`python:3.12-slim`)
- **API REST e Autenticação:** Flask 3.1, Flask-HTTPAuth 4.8, Werkzeug, Gunicorn 23 (`2 workers x 4 threads`)
- **Persistência Central:** PostgreSQL 17 Alpine (`postgres:17-alpine`) e `psycopg2-binary` (SQL explícito com `ThreadedConnectionPool`, sem ORM)
- **Controlador de Borda:** SQLite local (`WAL` + `PRAGMA foreign_keys = ON`), `Faker` (`pt_BR`) e `httpie==3.2.4` (`setuptools<81`)
- **Infraestrutura e Testes:** Docker Compose, `python-dotenv` e `pytest`

---

## Estrutura de Diretórios

```text
16879560_16855595_17071888/
├── .env-example
├── .gitattributes
├── .gitignore
├── README.md
├── docker-compose.yml
├── run.sh
├── api/
│   ├── .dockerignore
│   ├── Dockerfile
│   ├── autenticacao.py
│   ├── entrypoint.sh
│   ├── main.py
│   ├── requirements.txt
│   ├── rotas.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── banco.py
│   │   ├── bootstrap.py
│   │   └── definitions.py
│   └── model/
│       ├── __init__.py
│       ├── dao.py
│       └── modelos.py
├── controlador/
│   ├── .dockerignore
│   ├── Dockerfile
│   ├── __init__.py
│   ├── banco_local.py
│   ├── cliente_httpie.py
│   ├── gerador.py
│   ├── main.py
│   └── requirements.txt
├── sql/
│   ├── schema_postgres.sql
│   └── schema_sqlite.sql
└── tests/
    ├── conftest.py
    ├── test_api.py
    ├── test_controlador.py
    ├── test_e2e_docker.py
    └── test_higiene.py
```

---

## Arquitetura, Rede e Volumes

Os 3 serviços executam na rede bridge dedicada `rede_semaforos`:

- **`db` (`postgres:17-alpine`):** banco relacional central, isolado na rede interna sem porta publicada no host. Monta `./sql/schema_postgres.sql` em `/docker-entrypoint-initdb.d/01_schema.sql:ro` para criação inicial do schema, persiste dados no volume nomeado `postgres_data` e possui healthcheck com `pg_isready -h 127.0.0.1`.
- **`api` (`./api/Dockerfile`, `USER app`):** expõe a API REST apenas em `127.0.0.1:${API_PORT:-5000}:5000`. O `api/entrypoint.sh` executa `python -m core.bootstrap` uma única vez antes do `exec gunicorn` para criar os usuários iniciais de forma idempotente sem condição de corrida entre workers. Utiliza pool `ThreadedConnectionPool(1, 10)` com `rollback()` preventivo por requisição e healthcheck em `GET /health`.
- **`controlador` (`./controlador/Dockerfile`, `USER app`):** opera em modelo *store-and-forward* gravando cruzamentos, sensores e leituras no volume nomeado `controlador_data:/data` (`/data/controlador.db`, com `sql/schema_sqlite.sql` montado `:ro`). Todas as chamadas HTTP (incluindo `/health`) utilizam o binário `http` (HTTPie 3.2.4) com JSON via `stdin` em UTF-8 e sanitização de segredos em logs. Suporta modo lote único (`CONTROLADOR_INTERVALO_SEGUNDOS=0`) e modo contínuo, com `stop_grace_period: 20s` e `restart: on-failure:5`.

---

## Configuração (`.env` e `.env-example`)

Crie o arquivo `.env` na raiz a partir do modelo `.env-example` antes de iniciar o ambiente (`cp .env-example .env`). Nunca versione o `.env` nem utilize credenciais fixas de demonstração.

### Variáveis de Ambiente (21 variáveis)

| Variável | Obrigatória | Padrão Docker | Descrição |
| :--- | :--- | :--- | :--- |
| `POSTGRES_DB` | Sim (`:?`) | — | Nome do banco de dados no PostgreSQL |
| `POSTGRES_USER` | Sim (`:?`) | — | Usuário do PostgreSQL |
| `POSTGRES_PASSWORD` | Sim (`:?`) | — | Senha do usuário PostgreSQL |
| `POSTGRES_HOST` | Não (`:-`) | `db` | Host do PostgreSQL usado pela API |
| `POSTGRES_PORT` | Não (`:-`) | `5432` | Porta TCP do PostgreSQL |
| `API_KEY` | Sim (`:?`) | — | Chave compartilhada exigida no cabeçalho `X-API-Key` |
| `API_PORT` | Não (`:-`) | `5000` | Porta publicada em `127.0.0.1` no host |
| `FLASK_DEBUG` | Não (`:-`) | `false` | Modo debug (apenas execução local direta com `python api/main.py`) |
| `ADMIN_USER` | Sim (`:?`) | — | Login da conta inicial com perfil `admin` |
| `ADMIN_PASSWORD` | Sim (`:?`) | — | Senha da conta `admin` |
| `OPERADOR_USER` | Sim (`:?`) | — | Login da conta inicial com perfil `operador` |
| `OPERADOR_PASSWORD` | Sim (`:?`) | — | Senha da conta `operador` |
| `PROVISIONADOR_USER` | Sim (`:?`) | — | Login da conta inicial com perfil `provisionador` |
| `PROVISIONADOR_PASSWORD` | Sim (`:?`) | — | Senha da conta `provisionador` |
| `API_URL` | Não (`:-`) | `http://api:5000` | URL base da API consumida pelo contêiner `controlador` |
| `SQLITE_PATH` | Não (`:-`) | `/data/controlador.db` | Caminho do arquivo SQLite local no contêiner `controlador` |
| `CONTROLADOR_PASSWORD` | Sim (`:?`) | — | Senha atribuída às contas `controlador_<id_cruzamento>` |
| `CONTROLADOR_N_CRUZAMENTOS` | Não (`:-`) | `5` | Quantidade inicial de cruzamentos gerados localmente |
| `CONTROLADOR_LEITURAS_INICIAIS` | Não (`:-`) | `30` | Quantidade inicial de leituras geradas no SQLite |
| `CONTROLADOR_INTERVALO_SEGUNDOS` | Não (`:-`) | `10` | Intervalo entre ciclos contínuos (`0` ativa modo lote único) |
| `CONTROLADOR_SEED` | Não (`:-`) | vazio | Semente inteira opcional para geração determinística com Faker |

**Cuidados operacionais:**
- Ao executar no Docker Compose, deixe `POSTGRES_HOST`, `POSTGRES_PORT`, `API_URL` e `SQLITE_PATH` em branco no `.env` (ou informe explicitamente `db`, `5432`, `http://api:5000` e `/data/controlador.db`).
- Não use `:`, `/`, caracteres de controle ou prefixo `controlador_` nos logins iniciais (`ADMIN_USER`, `OPERADOR_USER`, `PROVISIONADOR_USER`), que devem ser distintos entre si.
- Não use prefixo `pg_` em `POSTGRES_USER`, pois o PostgreSQL 17 reserva `pg_` para papéis internos e recusa inicializar o banco.
- Evite o caractere `$` sem escape em senhas no `.env` para não sofrer interpolação no Docker Compose.
- Sempre execute `docker compose down -v` ao rotacionar senhas ou resetar os volumes persistentes.

---

## Autenticação e Autorização (RBAC)

A API aplica defesa em profundidade em duas camadas:

1. **Camada 1 (`X-API-Key`):** validada globalmente em `@app.before_request` com `secrets.compare_digest` (`401` se ausente ou inválida). A única exceção é `GET /health`, permitindo o healthcheck do contêiner sem expor a chave no comando de verificação.
2. **Camada 2 (HTTP Basic + RBAC):** autenticação via `Flask-HTTPAuth` com hashes `werkzeug.security` armazenados em `usuarios` e verificação de hash fictício (`HASH_FICTICIO`) para mitigar *timing attack* em logins inexistentes.

| Perfil | Escopo | Permissões |
| :--- | :--- | :--- |
| `admin` | Global (`id_cruzamento = NULL`) | CRUD completo em `/cruzamentos`, `/sensores`, `/leituras`, `/usuarios` (`409` na autoexclusão) e todos os relatórios |
| `operador` | Global (`id_cruzamento = NULL`) | Somente leitura (`GET`) em `/cruzamentos`, `/sensores`, `/leituras` e relatórios; recebe `403` em escritas e `/usuarios` |
| `provisionador` | Global (`id_cruzamento = NULL`) | Restrito exclusivamente a `POST /cruzamentos`, `POST /sensores` e `POST /usuarios` com `perfil="controlador"`; recebe `403` em qualquer `GET`, `PUT`, `DELETE`, `POST /leituras` ou criação de outros perfis |
| `controlador` | Próprio `id_cruzamento` | Consulta apenas cruzamento, sensores e leituras recentes do próprio `id_cruzamento` e envia leituras via `POST /leituras` sem definir `id_leitura` explícito (`403` caso envie `id_leitura` ou acesse outro cruzamento) |

**Decisão de menor privilégio (`provisionador`):** o contêiner `controlador` nunca recebe `ADMIN_*`, `OPERADOR_*` nem `POSTGRES_*` no `docker-compose.yml`. Ele utiliza `PROVISIONADOR_*` somente para o cadastro aditivo inicial da topologia e das contas `controlador_<id>`, passando a autenticar cada telemetria com a conta individual do cruzamento correspondente.

---

## Endpoints da API (28 Rotas)

| Método | Rota | Perfis Permitidos | Filtros / Observações |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Público (sem `X-API-Key`) | Testa `SELECT 1` (`200` ou `503`) |
| `GET` | `/` | `X-API-Key` (sem Basic) | Lista recursos disponíveis (`200`) |
| `GET` | `/cruzamentos` | `admin`, `operador` | Filtro opcional `?localizacao=` (`ILIKE`) |
| `GET` | `/cruzamentos/<int:id_cruzamento>` | `admin`, `operador`, `controlador` (próprio) | `403` para outro cruzamento, `404` se inexistente |
| `POST` | `/cruzamentos` | `admin`, `provisionador` | Retorna `201` + `Location` ou `409` se duplicado |
| `PUT` | `/cruzamentos/<int:id_cruzamento>` | `admin` | Atualiza `via_principal`, `via_transversal`, `tempo_ciclo` (`15..180`) |
| `DELETE` | `/cruzamentos/<int:id_cruzamento>` | `admin` | `204` ou `409` se houver sensores vinculados |
| `GET` | `/sensores` | `admin`, `operador`, `controlador` (próprio) | Filtros mutuamente exclusivos `?id_cruzamento=` ou `?estado_operacao=` |
| `GET` | `/sensores/<int:id_sensor>` | `admin`, `operador`, `controlador` (próprio) | `403` para sensor de outro cruzamento |
| `POST` | `/sensores` | `admin`, `provisionador` | Retorna `201` + `Location` ou `409` se duplicado |
| `PUT` | `/sensores/<int:id_sensor>` | `admin` | `409` ao alterar `tipo_sensor` de sensor com leituras |
| `DELETE` | `/sensores/<int:id_sensor>` | `admin` | `204` ou `409` se houver leituras vinculadas |
| `GET` | `/leituras` | `admin`, `operador` | Filtro opcional `?tipo_medicao=` |
| `GET` | `/leituras/<int:id_leitura>` | `admin`, `operador`, `controlador` (próprio) | `403` para leitura de outro cruzamento |
| `POST` | `/leituras` | `admin`, `controlador` (próprio, sem `id_leitura`) | `id_leitura` opcional (autoincremento) para `admin`; proibido para `controlador` (`403`) |
| `PUT` | `/leituras/<int:id_leitura>` | `admin` | Atualiza leitura existente (`200` ou `404`) |
| `DELETE` | `/leituras/<int:id_leitura>` | `admin` | Remove leitura (`204` ou `404`) |
| `GET` | `/leituras/top-temperaturas` | `admin`, `operador` | Aceita apenas `?tipo_medicao=Temperatura` (top 5) |
| `GET` | `/leituras/alertas` | `admin`, `operador` | Requer `?valor_minimo=` (`?tipo_medicao=Temperatura`) |
| `GET` | `/leituras/alto-fluxo` | `admin`, `operador` | Requer `?valor_minimo=` não negativo (`?tipo_medicao=Fluxo_Pedestres`) |
| `GET` | `/leituras/recentes` | `admin`, `operador`, `controlador` (próprio) | Requer `?id_cruzamento=` (últimas 5 leituras) |
| `GET` | `/relatorios/media-veiculos` | `admin`, `operador` | Média de `Fluxo_Veiculos` por cruzamento (`JOIN`) |
| `GET` | `/relatorios/resumo-medicoes` | `admin`, `operador` | Contagem e média agrupadas por `tipo_medicao` |
| `GET` | `/relatorios/pedestres-ciclo-longo` | `admin`, `operador` | Requer `?tempo_ciclo=` inteiro positivo |
| `GET` | `/relatorios/sensores-ativos` | `admin`, `operador` | Contagem de sensores com `?estado_operacao=Ativo` |
| `GET` | `/usuarios` | `admin` | Lista contas cadastradas sem expor `senha_hash` |
| `POST` | `/usuarios` | `admin`, `provisionador` (só `controlador`) | `403` se `provisionador` tentar criar outro perfil; `409` se duplicado |
| `DELETE` | `/usuarios/<login>` | `admin` | `204` ou `409` ao tentar excluir o próprio usuário autenticado |

Códigos HTTP padronizados: `200` (OK), `201` (Created), `204` (No Content), `400` (payload/filtro inválido, `NaN`/`Infinity`, `ID_INT_MAX`, timestamp fora de `AAAA-MM-DD HH:MM:SS`), `401` (`X-API-Key` ou Basic inválido), `403` (perfil/escopo proibido), `404` (recurso inexistente), `409` (chave duplicada, FK `RESTRICT` ou autoexclusão de admin) e `503` (banco indisponível em `/health`).

---

## Como Reproduzir e Testar

### 1. Subir o Stack Docker

```bash
cp .env-example .env
# Preencha as 11 variáveis obrigatórias no .env (deixe POSTGRES_HOST, POSTGRES_PORT, API_URL e SQLITE_PATH em branco)
./run.sh -d
docker compose ps
docker compose logs -f --tail=40
```

Para encerrar e limpar completamente os volumes (`postgres_data` e `controlador_data`):

```bash
docker compose down -v
```

### 2. Executar a Suíte de Testes (`pytest`)

Instale as dependências em um ambiente virtual Python 3.12+ (`api/requirements.txt`, `controlador/requirements.txt` e `pytest`):

```bash
# Testes offline rápidos (API com adaptador SQLite em memória, controlador e higiene do repositório)
pytest -v

# Testes E2E integrados contra os contêineres Docker ativos e .env preenchido
RUN_E2E=1 pytest -v tests/test_e2e_docker.py

# Suíte completa (offline + E2E)
RUN_E2E=1 pytest -v
```

---

## Exemplos de Requisições com HTTPie

Os exemplos abaixo assumem variáveis carregadas do `.env` (`$API_KEY`, `$ADMIN_USER`, `$ADMIN_PASSWORD`, `$OPERADOR_USER`, `$OPERADOR_PASSWORD`, `$PROVISIONADOR_USER`, `$PROVISIONADOR_PASSWORD`, `$CONTROLADOR_PASSWORD`):

```bash
# Healthcheck público (sem X-API-Key)
http GET http://127.0.0.1:5000/health

# Raiz da API (exige apenas X-API-Key)
http GET http://127.0.0.1:5000/ "X-API-Key:$API_KEY"

# Listagens e JOINs (operador ou admin)
http GET http://127.0.0.1:5000/cruzamentos "X-API-Key:$API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
http GET "http://127.0.0.1:5000/sensores?id_cruzamento=1" "X-API-Key:$API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
http GET "http://127.0.0.1:5000/leituras/alertas?valor_minimo=75" "X-API-Key:$API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
http GET http://127.0.0.1:5000/relatorios/media-veiculos "X-API-Key:$API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
http GET http://127.0.0.1:5000/relatorios/resumo-medicoes "X-API-Key:$API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
http GET "http://127.0.0.1:5000/relatorios/pedestres-ciclo-longo?tempo_ciclo=90" "X-API-Key:$API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"

# Envio de telemetria pelo controlador do cruzamento 1 (sem id_leitura explícito)
http POST http://127.0.0.1:5000/leituras "X-API-Key:$API_KEY" -a "controlador_1:$CONTROLADOR_PASSWORD" \
  id_sensor:=1 tipo_medicao=Fluxo_Veiculos valor:=48.0 timestamp="2026-12-05 16:30:00"

# Respostas de segurança esperadas (401, 403 e 409)
http GET http://127.0.0.1:5000/cruzamentos                                                      # 401 sem X-API-Key
http GET http://127.0.0.1:5000/cruzamentos "X-API-Key:$API_KEY" -a "$PROVISIONADOR_USER:$PROVISIONADOR_PASSWORD"  # 403
http GET http://127.0.0.1:5000/cruzamentos/2 "X-API-Key:$API_KEY" -a "controlador_1:$CONTROLADOR_PASSWORD"        # 403
http DELETE "http://127.0.0.1:5000/usuarios/$ADMIN_USER" "X-API-Key:$API_KEY" -a "$ADMIN_USER:$ADMIN_PASSWORD"    # 409
```
