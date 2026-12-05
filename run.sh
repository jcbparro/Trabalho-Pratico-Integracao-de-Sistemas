#!/usr/bin/env sh
set -eu

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
cd "$SCRIPT_DIR"

if [ ! -f ".env" ]; then
    echo "Erro: arquivo .env não encontrado na raiz do projeto." >&2
    echo "Crie-o a partir do modelo: cp .env-example .env" >&2
    exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
    echo "Erro: plugin 'docker compose' não encontrado." >&2
    exit 1
fi

exec docker compose up --build "$@"
