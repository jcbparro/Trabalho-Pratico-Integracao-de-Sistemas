import os
from pathlib import Path
from secrets import compare_digest

from dotenv import load_dotenv
from flask import Flask, request

from core.definitions import DEBUG
from rotas import api

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)


def criar_app():
    app = Flask(__name__)

    api_key = os.environ.get("API_KEY", "").strip()

    if not api_key:
        raise RuntimeError("Defina API_KEY no arquivo .env.")

    @app.before_request
    def verificar_api_key():
        chave = request.headers.get("X-API-Key", "")

        if not compare_digest(chave.encode("utf-8"), api_key.encode("utf-8")):
            return (
                {"erro": "API Key ausente ou inválida"},
                401,
                {"WWW-Authenticate": 'ApiKey realm="semaforos"'},
            )

    app.register_blueprint(api)

    return app


app = criar_app()

if __name__ == "__main__":
    app.run(debug=DEBUG, threaded=False, use_reloader=False)
