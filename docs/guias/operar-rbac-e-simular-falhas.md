# Guia: Operar Perfis RBAC e Simular Falhas

Este guia reúne procedimentos operacionais para exercitar os quatro perfis RBAC, simular queda da API durante o *store-and-forward* e testar manualmente as triggers `23514` no PostgreSQL.

## Preparar a sessão do terminal

Com o stack ativo (`./run.sh -d`), carregue as credenciais dos arquivos `.env.*` na sessão do shell:

```bash
set -a
. ./.env.api
. ./.env.controlador
set +a
export NO_PROXY=127.0.0.1,localhost
```

> Se alguma senha contiver metacaracteres de shell (`$`, `&`, `;` ou espaços), envolva o valor em aspas simples (`'...'`) antes de carregar com `. ./.env.*`.

---

## Verificar o comportamento de cada perfil RBAC

### Perfil `admin`

Possui acesso completo e exclusivo a `PUT`, `DELETE`, `GET /usuarios` e gerenciamento de contas não controladoras:

```bash
# Criar, atualizar e remover um cruzamento temporário (201 -> 200 -> 204)
http POST http://127.0.0.1:5000/cruzamentos "X-API-Key: $API_KEY" -a "$ADMIN_USER:$ADMIN_PASSWORD" \
  id_cruzamento:=901 via_principal="Av. Teste" via_transversal="Rua Guia" tempo_ciclo:=60

http PUT http://127.0.0.1:5000/cruzamentos/901 "X-API-Key: $API_KEY" -a "$ADMIN_USER:$ADMIN_PASSWORD" \
  via_principal="Av. Teste" via_transversal="Rua Guia" tempo_ciclo:=90

http DELETE http://127.0.0.1:5000/cruzamentos/901 "X-API-Key: $API_KEY" -a "$ADMIN_USER:$ADMIN_PASSWORD"

# Bloqueio de alteração de tipo em sensor com leituras (esperado 409)
http PUT http://127.0.0.1:5000/sensores/1 "X-API-Key: $API_KEY" -a "$ADMIN_USER:$ADMIN_PASSWORD" \
  id_cruzamento:=1 tipo_sensor=Sensor_Temperatura estado_operacao=Ativo

# Bloqueio de autoexclusão (esperado 409)
http DELETE "http://127.0.0.1:5000/usuarios/$ADMIN_USER" "X-API-Key: $API_KEY" -a "$ADMIN_USER:$ADMIN_PASSWORD"
```

### Perfil `operador`

Tem acesso de leitura global em cruzamentos, sensores, leituras e relatórios, recebendo `403` em escritas e em `/usuarios`:

```bash
http GET "http://127.0.0.1:5000/sensores?estado_operacao=Falha" "X-API-Key: $API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
http GET "http://127.0.0.1:5000/leituras/alertas?valor_minimo=75" "X-API-Key: $API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
http GET http://127.0.0.1:5000/relatorios/media-veiculos "X-API-Key: $API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"

# Bloqueios esperados (403)
http POST http://127.0.0.1:5000/cruzamentos "X-API-Key: $API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD" \
  id_cruzamento:=902 via_principal="Av. A" via_transversal="Rua B" tempo_ciclo:=60
http GET http://127.0.0.1:5000/usuarios "X-API-Key: $API_KEY" -a "$OPERADOR_USER:$OPERADOR_PASSWORD"
```

### Perfil `provisionador`

Restrito ao cadastro aditivo inicial (`POST /cruzamentos`, `POST /sensores` e `POST /usuarios` com `perfil="controlador"`):

```bash
# Provisionar topologia e conta vinculada (201 em sequência)
http POST http://127.0.0.1:5000/cruzamentos "X-API-Key: $API_KEY" -a "$PROVISIONADOR_USER:$PROVISIONADOR_PASSWORD" \
  id_cruzamento:=902 via_principal="Av. Prov" via_transversal="Rua Prov" tempo_ciclo:=75

http POST http://127.0.0.1:5000/sensores "X-API-Key: $API_KEY" -a "$PROVISIONADOR_USER:$PROVISIONADOR_PASSWORD" \
  id_sensor:=902 id_cruzamento:=902 tipo_sensor=Camera_Veiculos estado_operacao=Ativo

http POST http://127.0.0.1:5000/usuarios "X-API-Key: $API_KEY" -a "$PROVISIONADOR_USER:$PROVISIONADOR_PASSWORD" \
  login=controlador_902 senha="$CONTROLADOR_PASSWORD" perfil=controlador id_cruzamento:=902

# Tentativas bloqueadas para provisionador (403)
http GET http://127.0.0.1:5000/cruzamentos "X-API-Key: $API_KEY" -a "$PROVISIONADOR_USER:$PROVISIONADOR_PASSWORD"
http POST http://127.0.0.1:5000/usuarios "X-API-Key: $API_KEY" -a "$PROVISIONADOR_USER:$PROVISIONADOR_PASSWORD" \
  login=tentativa_adm senha="$CONTROLADOR_PASSWORD" perfil=admin

# Limpeza dos recursos de teste como admin (204 em sequência; usuario controlador_902 cai em cascata com o cruzamento)
http DELETE http://127.0.0.1:5000/sensores/902 "X-API-Key: $API_KEY" -a "$ADMIN_USER:$ADMIN_PASSWORD"
http DELETE http://127.0.0.1:5000/cruzamentos/902 "X-API-Key: $API_KEY" -a "$ADMIN_USER:$ADMIN_PASSWORD"
```

### Perfil `controlador`

Restrito aos recursos do próprio cruzamento e ao envio de novas leituras sem `id_leitura`:

```bash
# Operações permitidas para controlador_1 (200 e 201)
http GET http://127.0.0.1:5000/cruzamentos/1 "X-API-Key: $API_KEY" -a "controlador_1:$CONTROLADOR_PASSWORD"
http GET "http://127.0.0.1:5000/leituras/recentes?id_cruzamento=1" "X-API-Key: $API_KEY" -a "controlador_1:$CONTROLADOR_PASSWORD"
http POST http://127.0.0.1:5000/leituras "X-API-Key: $API_KEY" -a "controlador_1:$CONTROLADOR_PASSWORD" \
  id_sensor:=1 tipo_medicao=Fluxo_Veiculos valor:=35.0 timestamp="2026-12-05 16:40:00"

# Isolamento horizontal e anti-enumeração (403 uniforme)
http GET http://127.0.0.1:5000/cruzamentos/2 "X-API-Key: $API_KEY" -a "controlador_1:$CONTROLADOR_PASSWORD"
http GET http://127.0.0.1:5000/sensores/999999 "X-API-Key: $API_KEY" -a "controlador_1:$CONTROLADOR_PASSWORD"
http POST http://127.0.0.1:5000/leituras "X-API-Key: $API_KEY" -a "controlador_1:$CONTROLADOR_PASSWORD" \
  id_leitura:=90001 id_sensor:=1 tipo_medicao=Fluxo_Veiculos valor:=35.0 timestamp="2026-12-05 16:41:00"
```

---

## Simular queda e recuperação da API (*store-and-forward*)

Este procedimento pressupõe modo contínuo (`CONTROLADOR_INTERVALO_SEGUNDOS=10` padrão).

1. Confirme que não há leituras pendentes no SQLite local:

```bash
docker compose exec -T controlador python -c "import sqlite3; c=sqlite3.connect('/data/controlador.db'); c.execute('PRAGMA query_only=ON'); print('pendentes=', c.execute('SELECT COUNT(*) FROM leituras_locais WHERE enviado=0').fetchone()[0])"
```

2. Interrompa apenas o serviço `api`:

```bash
docker compose stop api
```

3. Aguarde ~25 segundos e confira nos logs do controlador e no SQLite que novas leituras estão sendo retidas localmente:

```bash
docker compose logs --tail=15 controlador
docker compose exec -T controlador python -c "import sqlite3; c=sqlite3.connect('/data/controlador.db'); c.execute('PRAGMA query_only=ON'); print(c.execute('SELECT id_local, id_sensor, valor, timestamp, tentativas FROM leituras_locais WHERE enviado=0 ORDER BY id_local').fetchall())"
```

4. Religue a API e aguarde o estado `healthy`:

```bash
docker compose start api
http GET http://127.0.0.1:5000/health
```

5. Aguarde um novo ciclo contínuo (~10 segundos) e confirme que todas as leituras represadas foram entregues ao PostgreSQL e zeraram na fila local:

```bash
docker compose exec -T controlador python -c "import sqlite3; c=sqlite3.connect('/data/controlador.db'); c.execute('PRAGMA query_only=ON'); print('pendentes=', c.execute('SELECT COUNT(*) FROM leituras_locais WHERE enviado=0').fetchone()[0], 'enviadas=', c.execute('SELECT COUNT(*) FROM leituras_locais WHERE enviado=1').fetchone()[0])"
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT COUNT(*) AS leituras_postgres FROM leituras;"'
```

---

## Verificar manualmente as 3 triggers `23514` no PostgreSQL

Para testar as três regras diretamente no SGBD sem gravar registros inválidos ou residuais, execute o bloco transacional abaixo:

```bash
docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
DO $$
DECLARE
    v_state TEXT;
    v_msg TEXT;
BEGIN
    BEGIN
        INSERT INTO leituras (id_sensor, valor, timestamp) VALUES (1, -5.0, '2026-12-01 12:00:00');
    EXCEPTION WHEN check_violation THEN
        GET STACKED DIAGNOSTICS v_state = RETURNED_SQLSTATE, v_msg = MESSAGE_TEXT;
        RAISE NOTICE 'validar_valor_leitura -> SQLSTATE=% (%)', v_state, v_msg;
    END;

    BEGIN
        UPDATE sensores SET id_tipo_sensor = 3 WHERE id_sensor = 1;
    EXCEPTION WHEN check_violation THEN
        GET STACKED DIAGNOSTICS v_state = RETURNED_SQLSTATE, v_msg = MESSAGE_TEXT;
        RAISE NOTICE 'bloquear_mudanca_tipo_sensor_com_leituras -> SQLSTATE=% (%)', v_state, v_msg;
    END;

    BEGIN
        INSERT INTO usuarios (login, senha_hash, id_perfil, id_cruzamento) VALUES ('tmp_adm_trig', 'hash_teste', 1, 1);
    EXCEPTION WHEN check_violation THEN
        GET STACKED DIAGNOSTICS v_state = RETURNED_SQLSTATE, v_msg = MESSAGE_TEXT;
        RAISE NOTICE 'validar_usuario_perfil_cruzamento -> SQLSTATE=% (%)', v_state, v_msg;
    END;
END $$;
SQL
```
