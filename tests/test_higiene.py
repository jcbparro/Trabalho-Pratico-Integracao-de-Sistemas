import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
IGNORAR_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache"}


def _arquivos_python():
    for pasta in ("api", "controlador", "tests"):
        for caminho in sorted((REPO_ROOT / pasta).rglob("*.py")):
            if not any(parte in IGNORAR_DIRS for parte in caminho.parts):
                yield caminho


def test_sem_artefatos_proibidos_e_regras_gitignore():
    sufixos_proibidos = (".db", ".db-wal", ".db-shm", ".db-journal", ".sqlite", ".sqlite3", ".zip")
    subpastas_codigo = {"api", "controlador", "sql", "tests"}
    for caminho in REPO_ROOT.rglob("*"):
        if any(parte in IGNORAR_DIRS for parte in caminho.parts):
            continue
        if caminho.is_file():
            em_codigo = any(p in subpastas_codigo for p in caminho.relative_to(REPO_ROOT).parts)
            eh_env_oculto = caminho.name == ".env" or caminho.name.startswith((".env.", ".env_"))
            if em_codigo and eh_env_oculto and not caminho.name.endswith("-example"):
                raise AssertionError(f"Arquivo .env não deve existir dentro de código: {caminho}")
            if caminho.name == ".coverage" or caminho.name.startswith(".coverage."):
                raise AssertionError(f"Artefato de cobertura proibido encontrado: {caminho}")
            eh_env_db_raiz = caminho.parent == REPO_ROOT and caminho.name == ".env.db"
            if not eh_env_db_raiz:
                assert not caminho.name.endswith(sufixos_proibidos), f"Artefato proibido encontrado: {caminho}"

    gitignore_linhas = set((REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines())
    for regra in (
        ".env",
        ".env.*",
        ".env_*",
        "!.env.*-example",
        "!.env_*-example",
        "*.db",
        "*.sqlite",
        "*.sqlite3",
        "*.sqlite3-wal",
        "*.zip",
        "pgdata/",
        "controlador/dados/",
        ".coverage",
        ".coverage.*",
    ):
        assert regra in gitignore_linhas
    assert "!.env-example" not in gitignore_linhas


def _ler_chaves_env_example(caminho):
    chaves = []
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        limpa = linha.strip()
        if not limpa or limpa.startswith("#"):
            continue
        assert "=" in limpa, f"Linha inválida em {caminho.name}: {linha}"
        chave, valor = limpa.split("=", 1)
        assert valor == "", f"Variável {chave} em {caminho.name} deve ficar em branco"
        chaves.append(chave)
    assert len(chaves) == len(set(chaves)), f"Chave duplicada em {caminho.name}"
    return chaves


def test_env_examples_separados_e_docker_compose():
    assert not (REPO_ROOT / ".env-example").exists(), "Remova o .env-example legado"

    esperado = {
        ".env.db-example": [
            "POSTGRES_DB",
            "POSTGRES_USER",
            "POSTGRES_PASSWORD",
        ],
        ".env.api-example": [
            "POSTGRES_HOST",
            "POSTGRES_PORT",
            "POSTGRES_DB",
            "POSTGRES_USER",
            "POSTGRES_PASSWORD",
            "API_KEY",
            "API_PORT",
            "FLASK_DEBUG",
            "ADMIN_USER",
            "ADMIN_PASSWORD",
            "OPERADOR_USER",
            "OPERADOR_PASSWORD",
            "PROVISIONADOR_USER",
            "PROVISIONADOR_PASSWORD",
        ],
        ".env.controlador-example": [
            "API_URL",
            "API_KEY",
            "SQLITE_PATH",
            "PROVISIONADOR_USER",
            "PROVISIONADOR_PASSWORD",
            "CONTROLADOR_PASSWORD",
            "CONTROLADOR_N_CRUZAMENTOS",
            "CONTROLADOR_LEITURAS_INICIAIS",
            "CONTROLADOR_INTERVALO_SEGUNDOS",
            "CONTROLADOR_SEED",
        ],
    }

    for nome_arquivo, chaves_esperadas in esperado.items():
        chaves = _ler_chaves_env_example(REPO_ROOT / nome_arquivo)
        assert chaves == chaves_esperadas

    for chave in esperado[".env.controlador-example"]:
        assert not chave.startswith(("POSTGRES_", "ADMIN_", "OPERADOR_"))

    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    bloco_db = compose.split("  db:\n", 1)[1].split("  api:\n", 1)[0]
    bloco_api = compose.split("  api:\n", 1)[1].split("  controlador:\n", 1)[0]
    bloco_ctrl = compose.split("  controlador:\n", 1)[1].split("\nnetworks:", 1)[0]

    for bloco, env_esperado, outros_envs in (
        (bloco_db, ".env.db", (".env.api", ".env.controlador")),
        (bloco_api, ".env.api", (".env.db", ".env.controlador")),
        (bloco_ctrl, ".env.controlador", (".env.db", ".env.api")),
    ):
        assert "env_file:" in bloco
        assert "environment:" not in bloco
        assert f"- {env_esperado}" in bloco
        for outro in outros_envs:
            assert outro not in bloco

    compose_sem_escape = compose.replace("$$", "")
    vars_compose = set(re.findall(r"\$\{([A-Z0-9_]+)(?::[?-][^}]*)?\}", compose_sem_escape))
    assert vars_compose == {"API_PORT"}


def test_isolamento_servicos_docker_compose_e_dockerignores():
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    bloco_db = compose.split("  db:\n", 1)[1].split("  api:\n", 1)[0]
    bloco_api = compose.split("  api:\n", 1)[1].split("  controlador:\n", 1)[0]
    bloco_ctrl = compose.split("  controlador:\n", 1)[1].split("\nnetworks:", 1)[0]

    assert "ports:" not in bloco_db
    assert "127.0.0.1:${API_PORT:-5000}:5000" in bloco_api
    assert "stop_grace_period: 35s" in bloco_api
    for prefixo in ("POSTGRES_", "ADMIN_", "OPERADOR_"):
        assert prefixo not in bloco_ctrl

    for servico in ("api", "controlador"):
        dockerignore_linhas = set((REPO_ROOT / servico / ".dockerignore").read_text(encoding="utf-8").splitlines())
        for regra in (".env", ".env.*", ".env_*", "*.db*", "*.sqlite*"):
            assert regra in dockerignore_linhas


def _arquivos_docs():
    docs_dir = REPO_ROOT / "docs"
    arquivos = sorted(docs_dir.rglob("*.md")) if docs_dir.is_dir() else []
    assert arquivos, "Documentação em docs/ não encontrada"
    return arquivos


def test_finais_de_linha_lf_estrito():
    alvos = [
        REPO_ROOT / ".gitattributes",
        REPO_ROOT / "run.sh",
        REPO_ROOT / "api" / "entrypoint.sh",
        REPO_ROOT / "api" / "Dockerfile",
        REPO_ROOT / "api" / "requirements.txt",
        REPO_ROOT / "controlador" / "Dockerfile",
        REPO_ROOT / "controlador" / "requirements.txt",
        REPO_ROOT / "docker-compose.yml",
        REPO_ROOT / "README.md",
        *_arquivos_docs(),
        *sorted(REPO_ROOT.glob(".env.*-example")),
        *sorted((REPO_ROOT / "sql").glob("*.sql")),
        *sorted(_arquivos_python()),
    ]
    for caminho in alvos:
        conteudo = caminho.read_bytes()
        assert b"\r\n" not in conteudo, f"Quebra de linha CRLF encontrada em {caminho}"


def test_estilo_e_ausencia_credenciais_hardcoded():
    padrao_decorativo = re.compile(r"(={4,}|-{4,})")
    padrao_senha_demo = re.compile(r"""["']1234["']""")
    for caminho in _arquivos_python():
        texto = caminho.read_text(encoding="utf-8")
        if caminho.name != "test_higiene.py":
            assert not padrao_decorativo.search(texto), f"Bloco decorativo encontrado em {caminho}"
            assert not padrao_senha_demo.search(texto), f"Senha hardcoded encontrada em {caminho}"

    padrao_md_1234 = re.compile(r"""(?:["'`]|:\s*)1234(?:\b|["'`])""")
    for caminho_md in (REPO_ROOT / "README.md", *_arquivos_docs()):
        texto_md = caminho_md.read_text(encoding="utf-8")
        assert not re.search(r"={4,}", texto_md), f"Bloco decorativo encontrado em {caminho_md}"
        assert not padrao_md_1234.search(texto_md), f"Senha hardcoded encontrada em {caminho_md}"


def test_regras_run_sh_e_referencia_ambiente():
    run_sh = (REPO_ROOT / "run.sh").read_text(encoding="utf-8")
    assert "*'$'*)" in run_sh
    assert "controlador_*)" in run_sh
    ref_env = (REPO_ROOT / "docs" / "referencia" / "configuracao-e-ambiente.md").read_text(encoding="utf-8")
    assert "aspas simples" in ref_env
    assert "stop_grace_period: 35s" in ref_env
