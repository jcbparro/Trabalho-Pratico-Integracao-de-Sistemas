# Bootstrap idempotente dos usuários iniciais a partir do ambiente
import os
from pathlib import Path

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

from core.banco import sessao_banco
from core.definitions import METODO_HASH_SENHA, TAMANHO_MAX_SENHA
from model.dao import UsuarioDAO
from model.modelos import Usuario

CONTAS_INICIAIS = (
    ("admin", "ADMIN_USER", "ADMIN_PASSWORD"),
    ("operador", "OPERADOR_USER", "OPERADOR_PASSWORD"),
    ("provisionador", "PROVISIONADOR_USER", "PROVISIONADOR_PASSWORD"),
)


def _ler_credencial(var_usuario, var_senha):
    bruto_usuario = os.environ.get(var_usuario, "")
    login = bruto_usuario.strip()
    senha = os.environ.get(var_senha, "")
    if not login or not senha.strip():
        raise RuntimeError(f"Defina {var_usuario} e {var_senha} no arquivo .env.api.")
    if any(ch in bruto_usuario for ch in ("\x00", "\r", "\n")):
        raise RuntimeError(f"{var_usuario} contém caractere inválido.")
    if login.startswith("controlador_"):
        raise RuntimeError(f"{var_usuario} não pode iniciar com 'controlador_'.")
    if any(ch in senha for ch in ("\x00", "\r", "\n")):
        raise RuntimeError(f"{var_senha} contém caractere inválido.")
    if len(senha) > TAMANHO_MAX_SENHA:
        raise RuntimeError(f"{var_senha} excede o limite de {TAMANHO_MAX_SENHA} caracteres.")
    return login, senha


def garantir_usuarios_iniciais():
    credenciais = []
    for perfil, var_usuario, var_senha in CONTAS_INICIAIS:
        login, senha = _ler_credencial(var_usuario, var_senha)
        credenciais.append((login, senha, perfil))

    if len({login for login, _, _ in credenciais}) != len(credenciais):
        raise RuntimeError("Os logins de admin, operador e provisionador devem ser distintos.")

    usuarios = []
    for login, senha, perfil in credenciais:
        usuarios.append(Usuario(login, generate_password_hash(senha, method=METODO_HASH_SENHA), perfil))

    criados = []
    with sessao_banco():
        dao = UsuarioDAO()
        for usuario in usuarios:
            if dao.inserir_se_nao_existir(usuario):
                criados.append(usuario.login)
    return criados


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[2] / ".env.api", override=False)
    novos = garantir_usuarios_iniciais()
    print(f"Bootstrap concluído. Novos usuários criados: {len(novos)}")
