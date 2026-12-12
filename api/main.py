import os
from pathlib import Path
from secrets import compare_digest

from dotenv import load_dotenv
from flask import Flask, request

from core.banco import fechar_conexao_requisicao, verificar_conexao
from core.bootstrap import garantir_usuarios_iniciais
from core.definitions import obter_debug
from rotas import api

load_dotenv(Path(__file__).resolve().parents[1] / ".env.api", override=False)


def criar_app():
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024

    api_key = os.environ.get("API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Defina API_KEY no arquivo .env.api.")

    @app.before_request
    def verificar_api_key():
        if request.endpoint == "health":
            return None
        chave = request.headers.get("X-API-Key", "")
        if not compare_digest(chave.encode("utf-8"), api_key.encode("utf-8")):
            return (
                {"erro": "API Key ausente ou inválida"},
                401,
                {"WWW-Authenticate": 'ApiKey realm="semaforos"'},
            )

    @app.get("/health")
    def health():
        if verificar_conexao():
            return {"status": "ok", "banco": "conectado"}, 200
        return {"status": "indisponivel", "banco": "erro"}, 503

    app.teardown_appcontext(fechar_conexao_requisicao)
    app.register_blueprint(api)

    return app


if __name__ == "__main__":
    app = criar_app()
    garantir_usuarios_iniciais()
    porta_texto = os.environ.get("API_PORT", "5000").strip() or "5000"
    try:
        porta = int(porta_texto)
    except ValueError as erro:
        raise RuntimeError("API_PORT deve ser um número inteiro válido.") from erro
    if not (1 <= porta <= 65535):
        raise RuntimeError("API_PORT deve estar entre 1 e 65535.")
    app.run(host="127.0.0.1", port=porta, debug=obter_debug(), use_reloader=False)
