from flask_httpauth import HTTPBasicAuth
from werkzeug.security import check_password_hash, generate_password_hash

from core.definitions import METODO_HASH_SENHA, PERFIS_SEM_CRUZAMENTO, TAMANHO_MAX_SENHA
from model.dao import UsuarioDAO

auth = HTTPBasicAuth()
# Executa a mesma verificação de hash mesmo quando o login não existe.
HASH_FICTICIO = generate_password_hash("senha-ficticia-nao-utilizada", method=METODO_HASH_SENHA)


@auth.verify_password
def verificar_senha(login, senha):
    if not login or not senha or "\x00" in login or "\x00" in senha or len(senha) > TAMANHO_MAX_SENHA:
        return None
    usuario = UsuarioDAO().buscar(login)
    senha_hash = usuario.senha_hash if usuario else HASH_FICTICIO
    if not check_password_hash(senha_hash, senha) or usuario is None:
        return None
    if (
        usuario.perfil in PERFIS_SEM_CRUZAMENTO
        and usuario.id_cruzamento is None
    ) or (
        usuario.perfil == "controlador"
        and usuario.id_cruzamento is not None
    ):
        return usuario
    return None


@auth.get_user_roles
def obter_perfil(usuario):
    return usuario.perfil


def pode_acessar(id_cruzamento):
    usuario = auth.current_user()
    if usuario is None:
        return False
    return (
        usuario.perfil in ("admin", "operador")
        or (
            usuario.perfil == "controlador"
            and id_cruzamento is not None
            and usuario.id_cruzamento == id_cruzamento
        )
    )


@auth.error_handler
def erro_autenticacao(status):
    mensagem = "Autenticação necessária" if status == 401 else "Acesso proibido"
    return {"erro": mensagem}, status
