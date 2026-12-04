import sqlite3
from pathlib import Path

from core.definitions import ARQUIVO_BANCO


class BancoSQLite:
    _instancia = None

    def __new__(cls, arquivo=ARQUIVO_BANCO):
        if cls._instancia is None:
            banco = super().__new__(cls)
            banco.arquivo = Path(arquivo)
            banco.conexao = sqlite3.connect(
                banco.arquivo, check_same_thread=False, timeout=30
            )
            banco.conexao.row_factory = sqlite3.Row
            banco.conexao.execute("PRAGMA foreign_keys = ON")
            cls._instancia = banco
        return cls._instancia

    def fechar(self):
        self.conexao.close()
        type(self)._instancia = None


if __name__ == "__main__":
    banco = BancoSQLite()
    versao = banco.conexao.execute("SELECT sqlite_version() AS versao").fetchone()["versao"]
    print(f"Conexão ativa com SQLite {versao} em {banco.arquivo}")
