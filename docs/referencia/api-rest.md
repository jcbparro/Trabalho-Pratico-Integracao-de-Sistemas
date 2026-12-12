# Referência: API REST

Especificação completa dos endpoints, cabeçalhos de autenticação, contratos JSON, limites de validação e códigos HTTP expostos pela aplicação Flask (`main:criar_app()`).

## Especificações Gerais

- **Base URL padrão (Docker):** `http://127.0.0.1:${API_PORT:-5000}`
- **Fábrica WSGI:** `main:criar_app()` (executada pelo Gunicorn em `api/entrypoint.sh` com `--workers 2 --threads 4`)
- **Formato de corpo:** `application/json` em UTF-8
- **Tamanho máximo do payload (`MAX_CONTENT_LENGTH`):** `65536` bytes (`64 KiB`; excedentes retornam `413`)

---

## Autenticação e Autorização

1. **`X-API-Key`:** verificada globalmente em `@app.before_request` via `secrets.compare_digest`. A ausência ou divergência retorna `401` com `WWW-Authenticate: ApiKey realm="semaforos"`. Única rota isenta: `GET /health`.
2. **HTTP Basic (`Authorization: Basic`):** verificada via `Flask-HTTPAuth` contra `usuarios.senha_hash` (`pbkdf2:sha256:260000`). Obrigatória em todas as rotas exceto `GET /health` e `GET /`.
3. **Perfis RBAC válidos:** `admin`, `operador`, `provisionador`, `controlador`.
4. **Respostas anti-enumeração para `controlador`:** nas rotas `GET /sensores/<int:id_sensor>`, `GET /leituras/<int:id_leitura>` e `POST /leituras` (quando `id_sensor` é inteiro positivo inexistente ou pertence a outro cruzamento), um usuário `controlador` recebe `403` uniforme em vez de `404` ou `400`.

---

## Catálogo Completo das 28 Rotas

### Infraestrutura (2)

| Método | Rota | Autenticação / Perfis | Parâmetros e Regras | Códigos HTTP |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/health` | Pública (sem `X-API-Key`, sem Basic) | Executa `SELECT 1` no PostgreSQL | `200`, `503` |
| `GET` | `/` | `X-API-Key` (sem Basic) | Lista recursos disponíveis na API | `200`, `401` |

### Cruzamentos (5)

| Método | Rota | Perfis Permitidos | Parâmetros e Regras | Códigos HTTP |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/cruzamentos` | `admin`, `operador` | Query opcional `?localizacao=` (`ILIKE` com escape de `\`, `%` e `_`; rejeita `\x00`) | `200`, `400`, `401`, `403` |
| `GET` | `/cruzamentos/<int:id_cruzamento>` | `admin`, `operador`, `controlador` (próprio) | Verifica escopo antes de validar existência; `controlador` recebe `403` fora do próprio cruzamento | `200`, `401`, `403`, `404` |
| `POST` | `/cruzamentos` | `admin`, `provisionador` | Requer `id_cruzamento`, `via_principal`, `via_transversal`, `tempo_ciclo`; retorna cabeçalho `Location` | `201`, `400`, `401`, `403`, `409`, `413` |
| `PUT` | `/cruzamentos/<int:id_cruzamento>` | `admin` | Se `id_cruzamento` constar no JSON, deve coincidir em tipo (`int`) e valor com a URL | `200`, `400`, `401`, `403`, `404`, `413` |
| `DELETE` | `/cruzamentos/<int:id_cruzamento>` | `admin` | Bloqueado (`409`) por FK `RESTRICT` se houver sensores vinculados | `204`, `401`, `403`, `404`, `409` |

### Sensores (5)

| Método | Rota | Perfis Permitidos | Parâmetros e Regras | Códigos HTTP |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/sensores` | `admin`, `operador`, `controlador` | Query `?id_cruzamento=` e `?estado_operacao=` são mutuamente exclusivas (`400` se ambas); `controlador` sem filtros lista apenas os do próprio cruzamento e recebe `403` em `?estado_operacao=` | `200`, `400`, `401`, `403`, `404` |
| `GET` | `/sensores/<int:id_sensor>` | `admin`, `operador`, `controlador` (próprio) | `controlador` recebe `403` uniforme para ID inválido, inexistente ou de outro cruzamento | `200`, `401`, `403`, `404` |
| `POST` | `/sensores` | `admin`, `provisionador` | Requer `id_sensor`, `id_cruzamento`, `tipo_sensor`, `estado_operacao`; retorna `Location` | `201`, `400`, `401`, `403`, `409`, `413` |
| `PUT` | `/sensores/<int:id_sensor>` | `admin` | Se `id_sensor` constar no JSON, deve coincidir com a URL; retorna `409` ao alterar `tipo_sensor` ou `id_cruzamento` de sensor com leituras | `200`, `400`, `401`, `403`, `404`, `409`, `413` |
| `DELETE` | `/sensores/<int:id_sensor>` | `admin` | Bloqueado (`409`) por FK `RESTRICT` se houver leituras vinculadas | `204`, `401`, `403`, `404`, `409` |

### Leituras CRUD (5)

| Método | Rota | Perfis Permitidos | Parâmetros e Regras | Códigos HTTP |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/leituras` | `admin`, `operador` | Query opcional `?tipo_medicao=` (`Temperatura`, `Fluxo_Veiculos`, `Fluxo_Pedestres`) | `200`, `400`, `401`, `403` |
| `GET` | `/leituras/<int:id_leitura>` | `admin`, `operador`, `controlador` (próprio) | `controlador` recebe `403` uniforme para ID inválido, inexistente ou de outro cruzamento | `200`, `401`, `403`, `404` |
| `POST` | `/leituras` | `admin`, `controlador` (próprio) | `id_leitura` opcional para `admin` (`403` se enviado por `controlador`); valida compatibilidade `tipo_medicao` vs `tipo_sensor`; trava sensor com `FOR SHARE OF s` | `201`, `400`, `401`, `403`, `409`, `413` |
| `PUT` | `/leituras/<int:id_leitura>` | `admin` | Atualiza `id_sensor`, `valor` e `timestamp` de leitura existente; `tipo_medicao` deve corresponder ao sensor informado | `200`, `400`, `401`, `403`, `404`, `413` |
| `DELETE` | `/leituras/<int:id_leitura>` | `admin` | Remove leitura por ID | `204`, `401`, `403`, `404` |

### Consultas `JOIN` de Leituras (4)

| Método | Rota | Perfis Permitidos | Parâmetros e Regras | Códigos HTTP |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/leituras/top-temperaturas` | `admin`, `operador` | `?tipo_medicao=Temperatura` (default); outros valores retornam `400`; retorna até 5 maiores | `200`, `400`, `401`, `403`, `404` |
| `GET` | `/leituras/alertas` | `admin`, `operador` | Requer `?valor_minimo=` finito; `?tipo_medicao=Temperatura` (default); outros tipos retornam `400` | `200`, `400`, `401`, `403`, `404` |
| `GET` | `/leituras/alto-fluxo` | `admin`, `operador` | Requer `?valor_minimo=` finito `>= 0`; `?tipo_medicao=Fluxo_Pedestres` (default); outros tipos retornam `400` | `200`, `400`, `401`, `403`, `404` |
| `GET` | `/leituras/recentes` | `admin`, `operador`, `controlador` (próprio) | Requer `?id_cruzamento=` inteiro positivo; retorna até 5 leituras mais recentes | `200`, `400`, `401`, `403`, `404` |

### Relatórios Agregados `JOIN` (4)

| Método | Rota | Perfis Permitidos | Parâmetros e Regras | Códigos HTTP |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/relatorios/media-veiculos` | `admin`, `operador` | `?tipo_medicao=Fluxo_Veiculos` (default); outros tipos retornam `400` | `200`, `400`, `401`, `403`, `404` |
| `GET` | `/relatorios/resumo-medicoes` | `admin`, `operador` | Contagem e média (`ROUND(AVG(...::numeric), 2)`) agrupadas por `tipo_medicao` | `200`, `401`, `403`, `404` |
| `GET` | `/relatorios/pedestres-ciclo-longo` | `admin`, `operador` | Requer `?tempo_ciclo=` inteiro positivo; `?tipo_medicao=Fluxo_Pedestres` (default) | `200`, `400`, `401`, `403`, `404` |
| `GET` | `/relatorios/sensores-ativos` | `admin`, `operador` | `?estado_operacao=Ativo` (default); outros valores retornam `400` | `200`, `400`, `401`, `403`, `404` |

### Usuários (3)

| Método | Rota | Perfis Permitidos | Parâmetros e Regras | Códigos HTTP |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/usuarios` | `admin` | Lista `login`, `perfil` e `id_cruzamento` (nunca expõe `senha_hash`) | `200`, `401`, `403` |
| `POST` | `/usuarios` | `admin`, `provisionador` | `provisionador` só pode criar `perfil="controlador"` (`403` para outros perfis); exige `id_cruzamento` apenas para `controlador` | `201`, `400`, `401`, `403`, `409`, `413` |
| `DELETE` | `/usuarios/<login>` | `admin` | Bloqueia autoexclusão do usuário autenticado (`409`); `\x00` no caminho retorna `404` | `204`, `401`, `403`, `404`, `409` |

---

## Contratos JSON

### Entidades CRUD

- **`/health` (`200` / `503`):** `{"status": "ok"|"indisponivel", "banco": "conectado"|"erro"}`
- **`/` (`200`):** `{"mensagem": "API de Controle Semafórico Adaptativo", "recursos": ["/cruzamentos", "/sensores", "/leituras", "/relatorios", "/usuarios"]}`
- **Cruzamento (saída):** `{"id_cruzamento": int, "via_principal": str, "via_transversal": str, "localizacao": str, "tempo_ciclo": int}`
- **Sensor (saída):** `{"id_sensor": int, "id_cruzamento": int, "tipo_sensor": str, "estado_operacao": str, "operante": bool}`
- **Leitura (saída):** `{"id_leitura": int, "id_sensor": int, "tipo_medicao": str, "valor": float, "timestamp": "AAAA-MM-DD HH:MM:SS", "alerta_critico": bool}`
- **Usuário (saída):** `{"login": str, "perfil": str, "id_cruzamento": int|null}`
- **Erro padrão:** `{"erro": str}`

### Respostas dos Relatórios e `JOIN`s

| Rota | Campos retornados em cada item |
| :--- | :--- |
| `GET /sensores?id_cruzamento=` | `id_cruzamento`, `localizacao`, `tempo_ciclo`, `id_sensor`, `tipo_sensor`, `estado_operacao` |
| `GET /sensores?estado_operacao=` | `id_cruzamento`, `localizacao`, `id_sensor`, `tipo_sensor`, `estado_operacao` |
| `GET /leituras/top-temperaturas` | `id_leitura`, `cruzamento`, `id_sensor`, `tipo_sensor`, `temperatura_c`, `timestamp` |
| `GET /leituras/alertas` | `cruzamento`, `id_sensor`, `temperatura_c`, `timestamp` |
| `GET /leituras/alto-fluxo` | `cruzamento`, `id_sensor`, `qtd_pedestres`, `timestamp` |
| `GET /leituras/recentes` | `id_sensor`, `tipo_sensor`, `tipo_medicao`, `valor`, `timestamp` |
| `GET /relatorios/media-veiculos` | `id_cruzamento`, `localizacao`, `tempo_ciclo`, `qtd_leituras`, `media_veiculos` |
| `GET /relatorios/resumo-medicoes` | `tipo_medicao`, `quantidade_leituras`, `media_valor` |
| `GET /relatorios/pedestres-ciclo-longo` | `id_cruzamento`, `localizacao`, `tempo_ciclo`, `media_pedestres` |
| `GET /relatorios/sensores-ativos` | `id_cruzamento`, `localizacao`, `sensores_ativos` |

---

## Regras de Domínio e Limites de Validação

- **Mapeamento `tipo_sensor` -> `tipo_medicao`:**
  - `Camera_Veiculos` -> `Fluxo_Veiculos` (`valor >= 0`, `alerta_critico` quando `valor >= 50.0`)
  - `Camera_Pedestres` -> `Fluxo_Pedestres` (`valor >= 0`, `alerta_critico` quando `valor >= 30.0`)
  - `Sensor_Temperatura` -> `Temperatura` (aceita valores negativos, `alerta_critico` quando `valor >= 75.0`)
- **Estados de operação (`estado_operacao`):** `Ativo` (`operante: true`), `Manutencao` (`operante: false`), `Falha` (`operante: false`).
- **Identificadores (`eh_id_valido`):** inteiros estritamente entre `1` e `2147483647` (`ID_INT_MAX`); booleanos (`True`/`False`) são rejeitados.
- **Cruzamentos:** `via_principal` e `via_transversal` não vazios, com no máximo `200` caracteres e distintos sem distinção de maiúsculas/minúsculas (`casefold()`); `tempo_ciclo` inteiro entre `15` e `180`.
- **Leituras:** `valor` numérico finito (`NaN`, `Infinity`, `-Infinity` e `bool` rejeitados; `-0.0` normalizado para `0.0`); `timestamp` obrigatório no formato exato `AAAA-MM-DD HH:MM:SS` representando data/hora válida no calendário.
- **Usuários:** `login` não vazio com até `128` caracteres, sem `:`, `/` ou caracteres de controle; `senha` não vazia com até `256` caracteres e sem `\x00`; rejeição de `\x00` e surrogates UTF-16 em qualquer campo textual.
- **Relação `perfil` vs `id_cruzamento`:** `controlador` exige `id_cruzamento` inteiro positivo existente; `admin`, `operador` e `provisionador` exigem `id_cruzamento` ausente ou `null`.

---

## Códigos HTTP Padronizados

| Código | Significado na API |
| :--- | :--- |
| `200` | Consulta ou atualização concluída |
| `201` | Recurso criado (inclui cabeçalho `Location` em cruzamentos, sensores e leituras) |
| `204` | Exclusão concluída sem corpo |
| `400` | JSON ausente/malformado, parâmetro de query inválido, violação de domínio/timestamp ou FK `23503` em escrita |
| `401` | `X-API-Key` ausente/inválida ou credencial HTTP Basic inválida |
| `403` | Perfil sem permissão na rota, acesso fora do próprio cruzamento (`controlador`) ou `id_leitura` enviado por `controlador` |
| `404` | Recurso não encontrado, ID inválido em `GET`/`PUT`/`DELETE` (exceto `controlador`) ou consulta `JOIN`/relatório sem resultados |
| `405` | Método HTTP não suportado na rota |
| `409` | Chave duplicada (`23505`), FK `RESTRICT` (`23503`) em `DELETE`, troca de `tipo_sensor` ou `id_cruzamento` com leituras (`23514`) ou autoexclusão de `admin` |
| `413` | Payload superior a `64 KiB` (`65536` bytes) |
| `500` | Erro interno não tratado (mensagem genérica sem *stack trace*) |
| `503` | Banco PostgreSQL indisponível em `GET /health` |

---

## Exemplos de Chamada (HTTPie)

```bash
# Consulta pública e raiz autenticada por X-API-Key
http GET http://127.0.0.1:5000/health
http GET http://127.0.0.1:5000/ "X-API-Key: $API_KEY"

# Cadastro completo pelo administrador
http POST http://127.0.0.1:5000/cruzamentos "X-API-Key: $API_KEY" -a "$ADMIN_USER:$ADMIN_PASSWORD" \
  id_cruzamento:=10 via_principal="Av. Ipiranga" via_transversal="Av. São João" tempo_ciclo:=90

http POST http://127.0.0.1:5000/sensores "X-API-Key: $API_KEY" -a "$ADMIN_USER:$ADMIN_PASSWORD" \
  id_sensor:=100 id_cruzamento:=10 tipo_sensor=Sensor_Temperatura estado_operacao=Ativo

http POST http://127.0.0.1:5000/leituras "X-API-Key: $API_KEY" -a "$ADMIN_USER:$ADMIN_PASSWORD" \
  id_sensor:=100 tipo_medicao=Temperatura valor:=78.5 timestamp="2026-12-05 15:00:00"

# Consultas e relatórios JOIN como operador
http GET "http://127.0.0.1:5000/cruzamentos?localizacao=Paulista" "X-API-Key: $API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
http GET http://127.0.0.1:5000/leituras/top-temperaturas "X-API-Key: $API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
http GET "http://127.0.0.1:5000/leituras/alto-fluxo?valor_minimo=30" "X-API-Key: $API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
http GET http://127.0.0.1:5000/relatorios/sensores-ativos "X-API-Key: $API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
```
