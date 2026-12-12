# Tutorial: Primeiros Passos

Este tutorial guia você da configuração inicial até a primeira consulta e envio de leitura contra o ambiente rodando em Docker Compose.

## Pré-requisitos

- Docker em execução (com o **Docker Desktop** aberto e inicializado no Windows/macOS) e plugin `docker compose` ativo.
- Shell POSIX (`sh`) para executar `./run.sh` (no Windows, use o **Git Bash** ou **WSL** com uma distro Linux; no PowerShell, use `docker compose up --build -d` diretamente).
- Cliente CLI `http` (HTTPie `3.2.4`) disponível no terminal para as consultas finais (`pip install httpie==3.2.4 setuptools==80.10.2` em um ambiente virtual Python, se ainda não tiver).
- Em sistemas Linux, garanta permissão de leitura nos scripts SQL montados como `:ro` antes de subir os contêineres:

```bash
chmod 644 sql/*.sql
```

---

## 1. Criar e preencher os três arquivos de ambiente

Na raiz do repositório, crie os arquivos `.env.db`, `.env.api` e `.env.controlador` a partir dos modelos:

```bash
cp .env.db-example .env.db
cp .env.api-example .env.api
cp .env.controlador-example .env.controlador
```

Preencha os três arquivos mantendo **idênticos** `POSTGRES_DB`, `POSTGRES_USER` e `POSTGRES_PASSWORD` entre `.env.db` e `.env.api`, e **idênticos** `API_KEY`, `PROVISIONADOR_USER` e `PROVISIONADOR_PASSWORD` entre `.env.api` e `.env.controlador`. Deixe as variáveis de rede e ajuste opcionais em branco para usar os valores internos do Docker.

Exemplo para `.env.db`:

```dotenv
POSTGRES_DB=semaforos_db
POSTGRES_USER=app_semaforos
POSTGRES_PASSWORD=troque_senha_postgres_forte
```

Exemplo para `.env.api`:

```dotenv
POSTGRES_HOST=
POSTGRES_PORT=
POSTGRES_DB=semaforos_db
POSTGRES_USER=app_semaforos
POSTGRES_PASSWORD=troque_senha_postgres_forte
API_KEY=troque_chave_api_compartilhada
API_PORT=
FLASK_DEBUG=
ADMIN_USER=admin_semaforos
ADMIN_PASSWORD=troque_senha_admin_forte
OPERADOR_USER=operador_semaforos
OPERADOR_PASSWORD=troque_senha_operador_forte
PROVISIONADOR_USER=prov_semaforos
PROVISIONADOR_PASSWORD=troque_senha_prov_forte
```

Exemplo para `.env.controlador`:

```dotenv
API_URL=
API_KEY=troque_chave_api_compartilhada
SQLITE_PATH=
PROVISIONADOR_USER=prov_semaforos
PROVISIONADOR_PASSWORD=troque_senha_prov_forte
CONTROLADOR_PASSWORD=troque_senha_controlador_forte
CONTROLADOR_N_CRUZAMENTOS=
CONTROLADOR_LEITURAS_INICIAIS=
CONTROLADOR_INTERVALO_SEGUNDOS=
CONTROLADOR_SEED=
```

> Substitua os valores de exemplo por credenciais próprias. Não utilize prefixo `pg_` em `POSTGRES_USER` nem os caracteres `:` ou `/` nos nomes de usuário.

---

## 2. Construir e iniciar os serviços

Execute o script de inicialização em modo destacado (Linux, macOS, Git Bash ou WSL com distro Linux):

```bash
./run.sh -d
```

No **Windows PowerShell**, não execute `./run.sh` nem `bash ./run.sh` (o PowerShell não interpreta `.sh` diretamente, e `bash` pode acionar a distro interna `docker-desktop` do WSL, que não possui `/bin/bash`). Com os três `.env.*` preenchidos, execute diretamente (definindo `$env:API_PORT = "<porta>"` antes, se usar porta diferente de `5000`):

```powershell
docker compose up --build -d
```

Verifique se os três contêineres subiram e ficaram saudáveis:

```bash
docker compose ps
```

Você verá `db` (`healthy`), `api` (`healthy`) e `controlador` (`Up`).

---

## 3. Acompanhar a sincronização inicial do controlador

Observe os logs do contêiner `controlador`:

```bash
docker compose logs -f --tail=30 controlador
```

Nas primeiras linhas após a subida da API, o controlador grava os dados locais no SQLite e sincroniza a carga inicial:

```text
Dados locais gerados: 5 cruzamentos, 15 sensores, 30 leituras iniciais.
API disponível em http://api:5000 (tentativa 1).
Sincronização inicial: +5 cruzamentos, +15 sensores, 30 leituras enviadas, 0 falhas.
Iniciando modo contínuo (intervalo=10s).
```

Pressione `Ctrl+C` para sair do acompanhamento de logs quando aparecer `Sincronização inicial`.

---

## 4. Consultar e enviar dados pelo HTTPie

Carregue as variáveis de `.env.api` e `.env.controlador` na sessão atual do shell para não digitar credenciais em linha de comando:

```bash
set -a
. ./.env.api
. ./.env.controlador
set +a
```

> Se alguma senha contiver metacaracteres de shell (`$`, `&`, `;` ou espaços), envolva o valor em aspas simples (`'...'`) antes de carregar com `. ./.env.*`.

Se o seu sistema operacional usa proxy HTTP para saída externa, defina antes das chamadas locais:

```bash
export NO_PROXY=127.0.0.1,localhost
```

1. Verifique a saúde da API e da conexão com o PostgreSQL (isento de `X-API-Key`):

```bash
http GET http://127.0.0.1:5000/health
```

Saída esperada: `HTTP/1.1 200 OK` com `{"banco": "conectado", "status": "ok"}`.

2. Consulte a raiz da API enviando apenas a chave global:

```bash
http GET http://127.0.0.1:5000/ "X-API-Key: $API_KEY"
```

3. Liste os 5 cruzamentos sincronizados usando a conta de operador:

```bash
http GET http://127.0.0.1:5000/cruzamentos "X-API-Key: $API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
```

4. Consulte o resumo agregado por tipo de medição:

```bash
http GET http://127.0.0.1:5000/relatorios/resumo-medicoes "X-API-Key: $API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
```

5. Envie uma leitura manual autenticando-se como o controlador do cruzamento `1`:

```bash
http POST http://127.0.0.1:5000/leituras "X-API-Key: $API_KEY" -a "controlador_1:$CONTROLADOR_PASSWORD" \
  id_sensor:=1 tipo_medicao=Fluxo_Veiculos valor:=42.0 timestamp="2026-12-05 16:30:00"
```

A API responde `HTTP/1.1 201 Created`, cabeçalho `Location: /leituras/<id>` e o objeto JSON criado com `alerta_critico` calculado.

---

## 5. Encerrar e limpar o ambiente

Quando terminar a execução, derrube os contêineres e remova os volumes locais:

```bash
docker compose down -v
```

---

## Próximos passos

- Para rodar testes automatizados, caos e estresse de concorrência: [docs/guias/executar-testes.md](../guias/executar-testes.md)
- Para operar cada perfil RBAC e simular falhas de rede: [docs/guias/operar-rbac-e-simular-falhas.md](../guias/operar-rbac-e-simular-falhas.md)
- Para consultar contratos completos das 28 rotas: [docs/referencia/api-rest.md](../referencia/api-rest.md)
- Para entender as escolhas de arquitetura e modelagem: [docs/explicacao/arquitetura-e-decisoes.md](../explicacao/arquitetura-e-decisoes.md)
