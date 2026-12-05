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
            if caminho.name == ".env" and any(p in subpastas_codigo for p in caminho.relative_to(REPO_ROOT).parts):
                raise AssertionError(f"Arquivo .env não deve existir dentro de código: {caminho}")
            assert not caminho.name.endswith(sufixos_proibidos), f"Artefato proibido encontrado: {caminho}"

    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for regra in (
        ".env",
        ".env.*",
        "!.env-example",
        "*.db",
        "*.sqlite",
        "*.sqlite3",
        "*.sqlite3-wal",
        "*.zip",
        "pgdata/",
        "controlador/dados/",
    ):
        assert regra in gitignore


def test_bijecao_env_example_e_docker_compose():
    vars_env = []
    for linha in (REPO_ROOT / ".env-example").read_text(encoding="utf-8").splitlines():
        limpa = linha.strip()
        if not limpa or limpa.startswith("#"):
            continue
        assert "=" in limpa
        chave, valor = limpa.split("=", 1)
        assert valor == "", f"Variável {chave} em .env-example deve ficar em branco"
        vars_env.append(chave)

    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    compose_sem_escape = compose.replace("$$", "")
    vars_compose = set(re.findall(r"\$\{([A-Z0-9_]+)(?::[?-][^}]*)?\}", compose_sem_escape))

    assert len(vars_env) == 21
    assert set(vars_env) == vars_compose


def test_isolamento_servicos_docker_compose_e_dockerignores():
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    bloco_db = compose.split("  db:\n", 1)[1].split("  api:\n", 1)[0]
    bloco_api = compose.split("  api:\n", 1)[1].split("  controlador:\n", 1)[0]
    bloco_ctrl = compose.split("  controlador:\n", 1)[1].split("\nnetworks:", 1)[0]

    assert "ports:" not in bloco_db
    assert "127.0.0.1:${API_PORT:-5000}:5000" in bloco_api
    for prefixo in ("POSTGRES_", "ADMIN_", "OPERADOR_"):
        assert prefixo not in bloco_ctrl

    for servico in ("api", "controlador"):
        dockerignore = (REPO_ROOT / servico / ".dockerignore").read_text(encoding="utf-8")
        for regra in (".env", "*.db*", "*.sqlite*"):
            assert regra in dockerignore


def test_finais_de_linha_lf_estrito():
    alvos = [
        REPO_ROOT / "run.sh",
        REPO_ROOT / "api" / "entrypoint.sh",
        REPO_ROOT / "README.md",
        *sorted((REPO_ROOT / "tests").glob("*.py")),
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

    readme_texto = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert not re.search(r"={4,}", readme_texto), "Bloco decorativo encontrado em README.md"
    assert not re.search(r"""(?:["'`]|:\s*)1234(?:\b|["'`])""", readme_texto), "Senha hardcoded encontrada em README.md"
