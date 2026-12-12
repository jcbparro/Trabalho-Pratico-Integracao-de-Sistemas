# Guia: Executar Testes, Cobertura, Caos e Estresse

Este guia mostra como preparar o ambiente Python local e executar as suítes offline, de higiene, de cobertura e integradas E2E contra os contêineres Docker.

---

## Preparar o ambiente virtual local

Crie um ambiente virtual Python 3.12+ na raiz do projeto e instale as dependências dos serviços junto com `pytest` e `pytest-cov`.

No Linux ou macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r api/requirements.txt -r controlador/requirements.txt pytest pytest-cov
```

No Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r api\requirements.txt -r controlador\requirements.txt pytest pytest-cov
```

---

## Executar a suíte offline e higiene (28 testes)

Os testes offline validam a API sobre o adaptador SQLite em memória (`tests/conftest.py`), o controlador local e as regras estáticas de higiene, pulando automaticamente os 7 testes E2E quando `RUN_E2E` não é `1`:

```bash
pytest -v
```

Para executar apenas a verificação de higiene do repositório (`LF` estrito, ausência de artefatos temporários e isolamento dos `.env.*-example`):

```bash
pytest -v tests/test_higiene.py
```

---

## Medir cobertura de código sem sujar o repositório

Aponte `COVERAGE_FILE` para fora da pasta versionada ao gerar o relatório para `api/` e `controlador/`.

No Linux ou macOS:

```bash
COVERAGE_FILE=/tmp/.coverage pytest -v --cov=api --cov=controlador --cov-report=term-missing
```

No Windows (PowerShell):

```powershell
$env:COVERAGE_FILE = "$env:TEMP\.coverage"
.\.venv\Scripts\pytest.exe -v --cov=api --cov=controlador --cov-report=term-missing
```

> Observação: `api/core/banco.py` apresenta cobertura menor nos testes offline porque `ThreadedConnectionPool` é substituído pelo provedor de teste em memória; o pool real e as conexões PostgreSQL são exercitados pela suíte E2E.

---

## Executar a suíte E2E no Docker (`RUN_E2E=1`, 7 testes)

### Pré-requisitos

1. Os arquivos `.env.db`, `.env.api` e `.env.controlador` devem estar preenchidos na raiz.
2. O stack deve estar ativo e sincronizado via `./run.sh -d`.
3. O executável `http` (HTTPie `3.2.4`) do `.venv` precisa estar no `PATH` para o teste `test_e2e_cliente_httpie_real_utf8`.
4. Se o host utilizar proxy HTTP global, defina `NO_PROXY=127.0.0.1,localhost`.
5. Para executar o teste de caos (`test_e2e_caos_store_and_forward`), mantenha `CONTROLADOR_INTERVALO_SEGUNDOS` maior que `0` (o padrão vazio equivale a `10` segundos).

### Comandos

No Linux ou macOS (com o `.venv` ativado):

```bash
RUN_E2E=1 NO_PROXY=127.0.0.1,localhost pytest -v -s tests/test_e2e_docker.py
```

No Windows (PowerShell):

```powershell
$env:RUN_E2E = "1"
$env:NO_PROXY = "127.0.0.1,localhost"
$env:no_proxy = "127.0.0.1,localhost"
$env:PATH = "$PWD\.venv\Scripts;$env:PATH"
.\.venv\Scripts\pytest.exe -v -s tests\test_e2e_docker.py
```

A flag `-s` exibe no terminal os resumos impressos pelos dois testes finais:

- **`test_e2e_caos_store_and_forward`:** derruba o contêiner `api` (`docker compose stop api`), aguarda o controlador acumular pelo menos 2 leituras pendentes no SQLite local, religa `api` (`docker compose start api`) e confirma entrega 100% no PostgreSQL com `id_leitura_api` únicos, zero perda, zero duplicação e ausência de erros de lock no SQLite.
- **`test_e2e_estresse_concorrencia_32_threads`:** dispara `ThreadPoolExecutor(max_workers=32)` por ~10 segundos combinando `POST /leituras`, relatórios `JOIN` e requisições inválidas (`400` e `409`) que forçam `rollback()` concorrente, validando ausência de HTTP `5xx`, `PoolError`, transações `idle in transaction (aborted)` no PostgreSQL e locks no SQLite, além de imprimir throughput (`req/s`) e latências `p50`/`p95`.

---

## Executar tudo em uma única rodada (35 testes)

Com o ambiente virtual ativo e o Docker em execução:

```bash
RUN_E2E=1 NO_PROXY=127.0.0.1,localhost pytest -v -s
```
