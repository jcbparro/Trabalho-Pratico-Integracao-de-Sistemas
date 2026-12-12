# Controle Semafórico Adaptativo: API REST, Controlador Simulado e Docker Compose

**Disciplina:** `0323225 – Fundamentos de Software e Arquitetura` (EPUSP/PSI)

**Integrantes:**
- Júlio Cesar Braga Parro (NUSP: `16879560`)
- Arthur Londero da Silva (NUSP: `16855595`)
- Igor Generoso Souza (NUSP: `17071888`)

Este sistema de software monitora cruzamentos viários com ciclos semafóricos de 15 s a 180 s. Um controlador simulado de borda gera telemetria de sensores de fluxo de veículos (`Camera_Veiculos`), fluxo de pedestres (`Camera_Pedestres`) e temperatura (`Sensor_Temperatura`) com Faker e persiste a fila localmente em SQLite (*store-and-forward*). O envio contínuo ocorre via CLI HTTPie para uma API REST em Flask servida com Gunicorn (`main:criar_app()`), protegida por `X-API-Key` e HTTP Basic com RBAC. A API grava os registros em PostgreSQL 17 em 3ª Forma Normal (3NF) com SQL explícito parametrizado e expõe relatórios analíticos via consultas `JOIN`, com todos os serviços orquestrados em Docker Compose.

---

## Estrutura do Repositório

```text
Trabalho-Pratico-Integracao-de-Sistemas/
├── .env.api-example
├── .env.controlador-example
├── .env.db-example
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
├── docs/
│   ├── explicacao/
│   │   └── arquitetura-e-decisoes.md
│   ├── guias/
│   │   ├── executar-testes.md
│   │   └── operar-rbac-e-simular-falhas.md
│   ├── referencia/
│   │   ├── api-rest.md
│   │   ├── banco-de-dados.md
│   │   └── configuracao-e-ambiente.md
│   └── tutoriais/
│       └── primeiros-passos.md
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

## Tecnologias Utilizadas

- **Linguagem e runtime:** Python 3.12 (`python:3.12-slim`)
- **API REST e WSGI:** `Flask==3.1.3`, `Flask-HTTPAuth==4.8.1`, `gunicorn==23.0.0` (`2 workers x 4 threads`, factory `main:criar_app()`), `python-dotenv==1.2.4`
- **Banco central:** PostgreSQL 17 (`postgres:17-alpine`) e `psycopg2-binary==2.9.13` (`ThreadedConnectionPool(1, 10)`, SQL explícito sem ORM)
- **Controlador de borda:** SQLite 3 (`PRAGMA foreign_keys = ON` e `journal_mode = WAL`), `Faker==40.69.0` (`pt_BR`), `httpie==3.2.4` e `setuptools==80.10.2`
- **Infraestrutura e testes:** Docker Compose (`env_file:` isolado por serviço), `pytest` e `pytest-cov`

---

## Pré-requisitos e Início Rápido

- Docker em execução (com o **Docker Desktop** aberto e inicializado no Windows/macOS) e plugin `docker compose`. Para executar o script de validação `./run.sh`, é necessário um shell POSIX (`sh`) — no Windows, use **Git Bash** ou **WSL** com uma distro Linux (ex.: Ubuntu); no PowerShell, os contêineres podem ser subidos diretamente com `docker compose up --build -d`.
- Em hosts Linux, confirme permissão de leitura (`chmod 644 sql/*.sql`), pois `./sql/schema_postgres.sql` e `./sql/schema_sqlite.sql` são montados com `:ro` e o serviço `controlador` executa com usuário não privilegiado (`USER app`).
- Python 3.12+ e `httpie` local apenas se quiser rodar os testes ou executar chamadas diretas a partir do host.

Copie os três modelos de ambiente na raiz do projeto (deixando opcionais em branco para usar os defaults internos do Docker):

```bash
cp .env.db-example .env.db
cp .env.api-example .env.api
cp .env.controlador-example .env.controlador
```

O script `./run.sh` valida obrigatoriedade, bloqueia valores com `$` fora de aspas simples e verifica regras de formato (sem prefixo `pg_` em `POSTGRES_USER`, e sem `:`, `/`, prefixo `controlador_` ou logins repetidos em `ADMIN_USER`, `OPERADOR_USER` e `PROVISIONADOR_USER`), exporta `API_PORT` se informada em `.env.api` e confere igualdade exata das 6 variáveis compartilhadas:

| Variável compartilhada | Arquivos que devem coincidir |
| :--- | :--- |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | `.env.db` e `.env.api` |
| `API_KEY`, `PROVISIONADOR_USER`, `PROVISIONADOR_PASSWORD` | `.env.api` e `.env.controlador` |

Defaults aplicados automaticamente quando variáveis opcionais ficam vazias nos `.env.*`: `POSTGRES_HOST=db`, `POSTGRES_PORT=5432`, `API_PORT=5000`, `FLASK_DEBUG=false`, `API_URL=http://api:5000`, `SQLITE_PATH=/data/controlador.db`, `CONTROLADOR_N_CRUZAMENTOS=5`, `CONTROLADOR_LEITURAS_INICIAIS=30`, `CONTROLADOR_INTERVALO_SEGUNDOS=10` (`0` executa modo lote único) e `CONTROLADOR_SEED` vazio.

Para construir as imagens, subir os contêineres e acompanhar os logs (Linux, macOS, Git Bash ou WSL com distro Linux):

```bash
./run.sh -d
docker compose ps
docker compose logs -f --tail=40
```

No **Windows PowerShell**, não execute `./run.sh` diretamente (nem `bash ./run.sh`, que pode acionar a distro interna `docker-desktop` do WSL e falhar por não ter `/bin/bash`). Após criar e conferir os três arquivos `.env.*`, suba o stack diretamente com `docker compose` (se alterar `API_PORT`, defina `$env:API_PORT = "<porta>"` antes):

```powershell
docker compose up --build -d
docker compose ps
docker compose logs -f --tail=40
```

Ao rotacionar credenciais nos `.env.*` ou precisar recriar os bancos do zero, remova os volumes antes de subir novamente:

```bash
docker compose down -v
```

---

## Resumo da Modelagem 3NF e Segurança (RBAC)

- **Banco central (PostgreSQL, 8 tabelas em 3NF):** `tipos_medicao`, `tipos_sensores`, `estados_operacao`, `perfis_usuario`, `cruzamentos`, `sensores`, `leituras` (sem coluna `tipo_medicao`/`id_tipo_medicao`, eliminando dependência transitiva) e `usuarios`. As sementes de domínio são idempotentes (`ON CONFLICT DO NOTHING`) e as FKs usam `ON DELETE RESTRICT` (exceto `usuarios.id_cruzamento`, com `ON DELETE CASCADE`).
- **Banco local do controlador (SQLite, 6 tabelas em 3NF):** `tipos_medicao_locais`, `tipos_sensores_locais`, `estados_operacao_locais`, `cruzamentos_locais`, `sensores_locais` e `leituras_locais` (também sem `tipo_medicao`), com `CHECK`s contra `NaN`/`Infinity`, barras `/` em `login_controlador` e datas impossíveis (`datetime(...) = ...`).
- **Timestamps e integridade no SGBD:** `leituras.timestamp` é `TIMESTAMP NOT NULL` restrito à granularidade de segundo (`AAAA-MM-DD HH:MM:SS`) e formatado nas leituras/relatórios via `TO_CHAR(l.timestamp, 'YYYY-MM-DD HH24:MI:SS')`. Três triggers PL/pgSQL bloqueiam com `ERRCODE = '23514'` fluxo negativo (`validar_valor_leitura`), alteração de tipo ou cruzamento em sensor com leituras (`bloquear_mudanca_tipo_sensor_com_leituras`) e incoerência entre perfil e `id_cruzamento` (`validar_usuario_perfil_cruzamento`).
- **Autenticação em duas camadas:** cabeçalho global `X-API-Key` validado com `secrets.compare_digest` (única exceção em `GET /health`) e HTTP Basic com hash `pbkdf2:sha256:260000` (usando `HASH_FICTICIO` contra *timing attack*).

| Perfil | Escopo | Permissões |
| :--- | :--- | :--- |
| `admin` | Global | Acesso completo às 28 rotas (CRUD, relatórios `JOIN` e gestão de `/usuarios`; `409` na autoexclusão) |
| `operador` | Global | Somente leitura (`GET`) em cruzamentos, sensores, leituras e relatórios (`403` em escritas e `/usuarios`) |
| `provisionador` | Global | Cadastro inicial aditivo apenas em `POST /cruzamentos`, `POST /sensores` e `POST /usuarios` (`perfil="controlador"`) |
| `controlador` | Próprio `id_cruzamento` | Consulta recursos do próprio cruzamento e envia `POST /leituras` sem `id_leitura` explícito (`403` fora do escopo) |

---

## Exemplos Rápidos com HTTPie

Carregue as variáveis de `.env.api` e `.env.controlador` na sessão atual do shell POSIX (sem conflito, pois as 3 variáveis compartilhadas são validadas como idênticas pelo `./run.sh`; valores com `$` ou metacaracteres de shell devem ficar entre aspas simples `'...'`):

```bash
set -a
. ./.env.api
. ./.env.controlador
set +a
```

Com o stack sincronizado (`./run.sh -d`):

```bash
http GET http://127.0.0.1:5000/health
http GET http://127.0.0.1:5000/ "X-API-Key: $API_KEY"
http -a "$OPERADOR_USER:$OPERADOR_PASSWORD" GET http://127.0.0.1:5000/cruzamentos "X-API-Key: $API_KEY"
http -a "$OPERADOR_USER:$OPERADOR_PASSWORD" GET "http://127.0.0.1:5000/sensores?estado_operacao=Falha" "X-API-Key: $API_KEY"
http -a "$OPERADOR_USER:$OPERADOR_PASSWORD" GET http://127.0.0.1:5000/relatorios/resumo-medicoes "X-API-Key: $API_KEY"
http -a "controlador_1:$CONTROLADOR_PASSWORD" POST http://127.0.0.1:5000/leituras "X-API-Key: $API_KEY" \
  id_sensor:=1 tipo_medicao=Fluxo_Veiculos valor:=48.0 timestamp="2026-12-05 16:30:00"
http -a "$ADMIN_USER:$ADMIN_PASSWORD" PUT http://127.0.0.1:5000/cruzamentos/1 "X-API-Key: $API_KEY" \
  via_principal="Av. Paulista" via_transversal="Rua Augusta" tempo_ciclo:=105
```

Para executar os testes automatizados offline e de higiene (29 testes; suíte completa com E2E detalhada nos guias):

```bash
pytest -v
```

---

## Documentação (`docs/`)

A documentação técnica em `docs/` segue o modelo [Diátaxis](https://diataxis.fr/):

| Tipo | Documento | Finalidade |
| :--- | :--- | :--- |
| **Tutorial** | [docs/tutoriais/primeiros-passos.md](docs/tutoriais/primeiros-passos.md) | Passo a passo linear para configurar `.env.*`, subir o stack com `./run.sh`, observar a sincronização e consultar a API |
| **Guia prático** | [docs/guias/executar-testes.md](docs/guias/executar-testes.md) | Execução dos testes offline, cobertura (`pytest-cov`), higiene, caos E2E e estresse concorrente (32 threads) |
| **Guia prático** | [docs/guias/operar-rbac-e-simular-falhas.md](docs/guias/operar-rbac-e-simular-falhas.md) | Operação por perfil RBAC, simulação de queda/recuperação da API e verificação das triggers `23514` |
| **Referência** | [docs/referencia/api-rest.md](docs/referencia/api-rest.md) | Especificação completa das 28 rotas, contratos JSON, limites de entrada e códigos HTTP |
| **Referência** | [docs/referencia/banco-de-dados.md](docs/referencia/banco-de-dados.md) | Schemas 3NF PostgreSQL (8 tabelas) e SQLite (6 tabelas), FKs, `CHECK`s, triggers e índices |
| **Referência** | [docs/referencia/configuracao-e-ambiente.md](docs/referencia/configuracao-e-ambiente.md) | Catálogo das 27 variáveis nos 3 `.env.*`, validações do `./run.sh`, rede, volumes e Gunicorn |
| **Explicação** | [docs/explicacao/arquitetura-e-decisoes.md](docs/explicacao/arquitetura-e-decisoes.md) | Topologia Mermaid, motivação da 3NF, menor privilégio (`provisionador`), SQL explícito e *at-least-once* |
