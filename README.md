# Controle Semafórico Adaptativo — Flask, DAO, SQLite e Autenticação

**Integrantes:**
- Júlio Cesar Braga Parro — NUSP: 16879560
- Arthur Londero da Silva — NUSP: 16855595
- Igor Generoso Souza — NUSP: 17071888

Projeto baseado no modelo em Python e SQLite. Utiliza `Cruzamento`, `Sensor`, `Leitura` e `Usuario`, classes DAO com SQL explícito, `BancoSQLite` Singleton (sem ORM) e controle de acesso em duas camadas (`X-API-Key` + HTTP Basic com RBAC).

## Estrutura

```text
.
├── .env-example
├── .gitignore
├── autenticacao.py
├── COMANDOS_HTTPie.txt
├── core
│   ├── banco.py
│   └── definitions.py
├── criar_e_popular.sh
├── data
│   ├── criar_banco.py
│   └── popular_banco.py
├── main.py
├── model
│   ├── dao.py
│   └── modelos.py
├── README.md
├── requirements.txt
└── rotas.py
```

## Evoluções em relação ao notebook e à proposta inicial

- **Porta local (`5000`):** adotada em substituição à `8080` do protótipo inicial para seguir o padrão do Flask e evitar conflitos com serviços locais.
- **Localização estruturada:** a tabela `cruzamentos` foi decomposta em `via_principal` e `via_transversal` (com `localizacao` mantida como campo calculado nas respostas JSON e nas consultas `JOIN`). Assim, `POST /cruzamentos` e `PUT /cruzamentos/<id_cruzamento>` recebem `via_principal`, `via_transversal` e `tempo_ciclo`.
- **Padronização de `estado_operacao`:** nos filtros dos Exemplos 4 e 9 (`GET /sensores?estado_operacao=Falha` e `GET /relatorios/sensores-ativos?estado_operacao=Ativo`), o parâmetro foi uniformizado com o nome da coluna no banco e do campo JSON (substituindo `?estado=`).
- **Integridade no `DELETE /sensores/<id_sensor>` (Exemplo 12):** retorna `204 No Content` na exclusão bem-sucedida e `409 Conflict` caso o sensor possua leituras vinculadas (chaves estrangeiras ativas).
- **Autoincremento no `POST /leituras` (Exemplo 11):** `id_leitura` é opcional no JSON de entrada; quando omitido, é gerado automaticamente pelo SQLite.
- **Autenticação e controle de acesso (RBAC):** adicionada barreira global via cabeçalho `X-API-Key` (lida do `.env`) combinada com HTTP Basic (`Flask-HTTPAuth`) e tabela `usuarios` com senhas armazenadas via hash (`werkzeug.security`).

## Instalação e configuração

Na raiz do projeto, com Python 3.10 ou superior:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Crie o arquivo `.env` na raiz a partir do modelo `.env-example` e defina a chave da API (nunca versione o `.env`):

```env
API_KEY=sua-chave-aqui
```

> Sem a variável `API_KEY` definida no `.env` (ou no ambiente), a aplicação recusa iniciar com `RuntimeError`.

## Criar e popular o banco

Execute o script que reúne as duas etapas:

```bash
bash criar_e_popular.sh
```

No Windows PowerShell:

```powershell
$env:PYTHONPATH="."
python data/criar_banco.py
python data/popular_banco.py
```

Ele cria as tabelas (`cruzamentos`, `sensores`, `leituras` e `usuarios`, com chaves estrangeiras ativas e restrições `CHECK`/`GLOB`) e popula a base inicial com semente `42`: `10` cruzamentos, `24` sensores (IDs a partir de `101`), `140` leituras e `12` usuários de demonstração (`admin`, `operador` e `controlador_1` a `controlador_10`). O script limpa os registros anteriores antes de reinserir, podendo ser executado novamente sem duplicar dados.

> Execute os comandos a partir da raiz do projeto, garantindo que ela esteja no `PYTHONPATH`.

## Autenticação e autorização

Todas as requisições exigem o cabeçalho `X-API-Key` com o valor configurado em `API_KEY` (retornando `401 Unauthorized` se ausente ou inválido). Exceto `GET /`, todas as rotas também exigem autenticação HTTP Basic (`Authorization: Basic ...`):

| Perfil | Escopo | Permissões |
| --- | --- | --- |
| `admin` | Global (`id_cruzamento = NULL`) | CRUD completo em cruzamentos, sensores, leituras e todos os relatórios |
| `operador` | Global (`id_cruzamento = NULL`) | Somente leitura (`GET`) em todas as rotas de consulta e relatórios; recebe `403` em escrita |
| `controlador` | Restrito ao próprio `id_cruzamento` | Envia leituras (`POST /leituras`) e consulta dados/sensores/recentes apenas do próprio cruzamento; recebe `403` para outros cruzamentos ou rotas globais/administrativas |

**Credenciais de demonstração (criadas por `data/popular_banco.py`, apenas para fins demonstrativos):**
- **Administrador:** login `admin`, senha `1234`
- **Operador:** login `operador`, senha `1234`
- **Controladores:** login e senha iguais a `controlador_<id_cruzamento>` (ex.: `controlador_1` / `controlador_1`)

## Executar a API

```bash
python main.py
```

Por padrão, a aplicação fica disponível em [http://127.0.0.1:5000](http://127.0.0.1:5000).
As configurações `NOME_BANCO`, `ARQUIVO_BANCO` e `DEBUG` estão em `core/definitions.py`.

## Rotas

Todas as rotas abaixo exigem o cabeçalho `X-API-Key`.

### Geral

| Método | URL | Perfis permitidos | Operação |
| --- | --- | --- | --- |
| GET | `/` | Qualquer cliente com API Key | Informações da API |

### Cruzamentos

| Método | URL | Perfis permitidos | Operação |
| --- | --- | --- | --- |
| GET | `/cruzamentos` | `admin`, `operador` | Listar cruzamentos (aceita `?localizacao=`) |
| GET | `/cruzamentos/<id_cruzamento>` | `admin`, `operador`, `controlador` *(próprio)* | Consultar cruzamento |
| POST | `/cruzamentos` | `admin` | Cadastrar cruzamento |
| PUT | `/cruzamentos/<id_cruzamento>` | `admin` | Atualizar cruzamento e tempo de ciclo *(Exemplo 13)* |
| DELETE | `/cruzamentos/<id_cruzamento>` | `admin` | Excluir cruzamento |

### Sensores

| Método | URL | Perfis permitidos | Operação |
| --- | --- | --- | --- |
| GET | `/sensores` | `admin`, `operador`, `controlador` *(próprio; `?estado_operacao=` bloqueado)* | Listar sensores (`?id_cruzamento=` *[Ex. 1]* ou `?estado_operacao=` *[Ex. 4]*) |
| GET | `/sensores/<id_sensor>` | `admin`, `operador`, `controlador` *(próprio)* | Consultar sensor |
| POST | `/sensores` | `admin` | Cadastrar sensor |
| PUT | `/sensores/<id_sensor>` | `admin` | Atualizar sensor |
| DELETE | `/sensores/<id_sensor>` | `admin` | Excluir sensor *(Exemplo 12)* |

### Leituras e Consultas JOIN

| Método | URL | Perfis permitidos | Operação |
| --- | --- | --- | --- |
| GET | `/leituras` | `admin`, `operador` | Listar leituras (aceita `?tipo_medicao=`) |
| GET | `/leituras/<id_leitura>` | `admin`, `operador`, `controlador` *(próprio)* | Consultar leitura |
| POST | `/leituras` | `admin`, `controlador` *(próprio)* | Cadastrar leitura *(Exemplo 11)* |
| PUT | `/leituras/<id_leitura>` | `admin` | Atualizar leitura |
| DELETE | `/leituras/<id_leitura>` | `admin` | Excluir leitura |
| GET | `/leituras/top-temperaturas` | `admin`, `operador` | 5 maiores temperaturas registradas *(Exemplo 2)* |
| GET | `/leituras/alertas` | `admin`, `operador` | Alertas críticos de temperatura (`?valor_minimo=`) *(Exemplo 5)* |
| GET | `/leituras/alto-fluxo` | `admin`, `operador` | Registros de alto fluxo de pedestres (`?valor_minimo=`) *(Exemplo 6)* |
| GET | `/leituras/recentes` | `admin`, `operador`, `controlador` *(próprio)* | Últimas 5 leituras de um cruzamento (`?id_cruzamento=`) *(Exemplo 10)* |

### Relatórios

| Método | URL | Perfis permitidos | Operação |
| --- | --- | --- | --- |
| GET | `/relatorios/media-veiculos` | `admin`, `operador` | Média do fluxo de veículos por cruzamento *(Exemplo 3)* |
| GET | `/relatorios/resumo-medicoes` | `admin`, `operador` | Média e total de leituras por tipo de medição *(Exemplo 7)* |
| GET | `/relatorios/pedestres-ciclo-longo` | `admin`, `operador` | Média de pedestres em ciclos longos (`?tempo_ciclo=`) *(Exemplo 8)* |
| GET | `/relatorios/sensores-ativos` | `admin`, `operador` | Quantidade de sensores ativos por cruzamento (`?estado_operacao=`) *(Exemplo 9)* |

## Exemplos de requisições

Consulte o arquivo `COMANDOS_HTTPie.txt` para os exemplos de chamadas cobrindo CRUD, consultas `JOIN`, relatórios, erros de validação (`400`/`404`/`409`) e controle de acesso (`401`/`403`). HTTPie é opcional para o servidor.