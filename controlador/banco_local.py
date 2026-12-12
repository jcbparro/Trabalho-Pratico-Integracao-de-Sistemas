# Persistência local SQLite (store-and-forward) do controlador de borda
from datetime import datetime
from pathlib import Path
import sqlite3


def formatar_timestamp(instante=None):
    dt = instante or datetime.now()
    return f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d} {dt.hour:02d}:{dt.minute:02d}:{dt.second:02d}"


def resolver_caminho_schema(caminho_schema=None):
    if caminho_schema is not None:
        caminho = Path(caminho_schema)
        if not caminho.is_file():
            raise FileNotFoundError(f"Schema SQLite não encontrado: {caminho}")
        return caminho

    base = Path(__file__).resolve()
    candidatos = (
        base.parent / "sql" / "schema_sqlite.sql",
        base.parents[1] / "sql" / "schema_sqlite.sql",
    )
    for candidato in candidatos:
        if candidato.is_file():
            return candidato
    raise FileNotFoundError("Arquivo sql/schema_sqlite.sql não encontrado.")


class BancoLocal:
    def __init__(self, caminho_sqlite, caminho_schema=None):
        self.caminho = str(caminho_sqlite)
        self.caminho_schema = resolver_caminho_schema(caminho_schema)
        self._eh_uri = self.caminho.startswith("file:")
        if self.caminho != ":memory:" and not self._eh_uri:
            Path(self.caminho).parent.mkdir(parents=True, exist_ok=True)

        self.conexao = sqlite3.connect(self.caminho, timeout=30, uri=self._eh_uri)
        self.conexao.row_factory = sqlite3.Row
        try:
            self._inicializar_schema()
        except Exception:
            self.fechar()
            raise

    def _inicializar_schema(self):
        schema_sql = self.caminho_schema.read_text(encoding="utf-8")
        self.conexao.execute("PRAGMA foreign_keys = ON")
        self.conexao.executescript(schema_sql)
        self.conexao.execute("PRAGMA foreign_keys = ON")
        if self.caminho != ":memory:" and not self._eh_uri:
            self.conexao.execute("PRAGMA journal_mode = WAL")

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc, _tb):
        self.fechar()

    def fechar(self):
        if self.conexao is not None:
            self.conexao.close()
            self.conexao = None

    def possui_topologia(self):
        linha = self.conexao.execute("SELECT 1 FROM cruzamentos_locais LIMIT 1").fetchone()
        return linha is not None

    def salvar_topologia_inicial(self, cruzamentos, sensores, leituras):
        sql_cruz = """
        INSERT OR IGNORE INTO cruzamentos_locais
            (id_cruzamento, via_principal, via_transversal, tempo_ciclo, login_controlador)
        VALUES (?, ?, ?, ?, ?)
        """
        sql_sens = """
        INSERT OR IGNORE INTO sensores_locais
            (id_sensor, id_cruzamento, id_tipo_sensor, id_estado_operacao)
        VALUES (
            ?,
            ?,
            (SELECT id_tipo_sensor FROM tipos_sensores_locais WHERE nome = ?),
            (SELECT id_estado_operacao FROM estados_operacao_locais WHERE nome = ?)
        )
        """
        sql_leit = """
        INSERT INTO leituras_locais
            (id_sensor, valor, timestamp)
        VALUES (?, ?, ?)
        """
        with self.conexao:
            self.conexao.executemany(
                sql_cruz,
                [
                    (c["id_cruzamento"], c["via_principal"], c["via_transversal"], c["tempo_ciclo"], c["login_controlador"])
                    for c in cruzamentos
                ],
            )
            self.conexao.executemany(
                sql_sens,
                [
                    (s["id_sensor"], s["id_cruzamento"], s["tipo_sensor"], s["estado_operacao"])
                    for s in sensores
                ],
            )
            self.conexao.executemany(
                sql_leit,
                [
                    (l["id_sensor"], l["valor"], l["timestamp"])
                    for l in leituras
                ],
            )

    def inserir_leitura(self, id_sensor, valor, timestamp):
        sql = """
        INSERT INTO leituras_locais
            (id_sensor, valor, timestamp)
        VALUES (?, ?, ?)
        """
        with self.conexao:
            cursor = self.conexao.execute(sql, (id_sensor, valor, timestamp))
        return cursor.lastrowid

    def listar_cruzamentos_pendentes(self):
        sql = """
        SELECT id_cruzamento, via_principal, via_transversal, tempo_ciclo, login_controlador
        FROM cruzamentos_locais
        WHERE sincronizado = 0
        ORDER BY id_cruzamento ASC
        """
        return [dict(linha) for linha in self.conexao.execute(sql).fetchall()]

    def marcar_cruzamento_sincronizado(self, id_cruzamento):
        sql = "UPDATE cruzamentos_locais SET sincronizado = 1 WHERE id_cruzamento = ?"
        with self.conexao:
            return self.conexao.execute(sql, (id_cruzamento,)).rowcount

    def listar_sensores_pendentes(self):
        sql = """
        SELECT s.id_sensor,
               s.id_cruzamento,
               ts.nome AS tipo_sensor,
               eo.nome AS estado_operacao
        FROM sensores_locais AS s
        JOIN cruzamentos_locais AS c
            ON s.id_cruzamento = c.id_cruzamento
        JOIN tipos_sensores_locais AS ts
            ON s.id_tipo_sensor = ts.id_tipo_sensor
        JOIN estados_operacao_locais AS eo
            ON s.id_estado_operacao = eo.id_estado_operacao
        WHERE c.sincronizado = 1
          AND s.sincronizado = 0
        ORDER BY s.id_sensor ASC
        """
        return [dict(linha) for linha in self.conexao.execute(sql).fetchall()]

    def marcar_sensor_sincronizado(self, id_sensor):
        sql = "UPDATE sensores_locais SET sincronizado = 1 WHERE id_sensor = ?"
        with self.conexao:
            return self.conexao.execute(sql, (id_sensor,)).rowcount

    def listar_sensores_para_geracao(self):
        sql_ativos = """
        SELECT s.id_sensor,
               s.id_cruzamento,
               ts.nome AS tipo_sensor,
               eo.nome AS estado_operacao
        FROM sensores_locais AS s
        JOIN tipos_sensores_locais AS ts
            ON s.id_tipo_sensor = ts.id_tipo_sensor
        JOIN estados_operacao_locais AS eo
            ON s.id_estado_operacao = eo.id_estado_operacao
        WHERE eo.operante = 1
        ORDER BY s.id_sensor ASC
        """
        linhas = self.conexao.execute(sql_ativos).fetchall()
        if linhas:
            return [dict(linha) for linha in linhas]
        sql_todos = """
        SELECT s.id_sensor,
               s.id_cruzamento,
               ts.nome AS tipo_sensor,
               eo.nome AS estado_operacao
        FROM sensores_locais AS s
        JOIN tipos_sensores_locais AS ts
            ON s.id_tipo_sensor = ts.id_tipo_sensor
        JOIN estados_operacao_locais AS eo
            ON s.id_estado_operacao = eo.id_estado_operacao
        ORDER BY s.id_sensor ASC
        """
        return [dict(linha) for linha in self.conexao.execute(sql_todos).fetchall()]

    def listar_leituras_pendentes(self, limite=None):
        sql = """
        SELECT l.id_local,
               l.id_sensor,
               tm.nome AS tipo_medicao,
               l.valor,
               l.timestamp,
               s.id_cruzamento,
               c.login_controlador
        FROM leituras_locais AS l
        JOIN sensores_locais AS s
            ON l.id_sensor = s.id_sensor
        JOIN tipos_sensores_locais AS ts
            ON s.id_tipo_sensor = ts.id_tipo_sensor
        JOIN tipos_medicao_locais AS tm
            ON ts.id_tipo_medicao = tm.id_tipo_medicao
        JOIN cruzamentos_locais AS c
            ON s.id_cruzamento = c.id_cruzamento
        WHERE l.enviado = 0
          AND s.sincronizado = 1
          AND c.sincronizado = 1
          AND (
              l.ultimo_status_http IS NULL
              OR NOT (l.ultimo_status_http BETWEEN 400 AND 499 AND l.ultimo_status_http NOT IN (401, 403, 408, 429))
              OR l.tentativas < 3
          )
        ORDER BY l.id_local ASC
        """
        if limite is not None:
            sql += " LIMIT ?"
            linhas = self.conexao.execute(sql, (limite,)).fetchall()
        else:
            linhas = self.conexao.execute(sql).fetchall()
        return [dict(linha) for linha in linhas]

    def marcar_leitura_enviada(self, id_local, id_leitura_api, status_http=201, enviado_em=None):
        if type(id_leitura_api) is not int or id_leitura_api <= 0:
            raise ValueError("id_leitura_api deve ser inteiro positivo")
        status_valido = status_http if (type(status_http) is int and 100 <= status_http <= 599) else None
        instante = enviado_em or formatar_timestamp()
        sql = """
        UPDATE leituras_locais
        SET enviado = 1,
            id_leitura_api = ?,
            enviado_em = ?,
            tentativas = tentativas + 1,
            ultimo_status_http = ?,
            ultimo_erro = NULL
        WHERE id_local = ?
          AND enviado = 0
        """
        with self.conexao:
            return self.conexao.execute(sql, (id_leitura_api, instante, status_valido, id_local)).rowcount

    def registrar_falha_leitura(self, id_local, status_http=None, erro=None):
        status_valido = status_http if (type(status_http) is int and 100 <= status_http <= 599) else None
        erro_texto = str(erro).strip()[:300] if erro else None
        sql = """
        UPDATE leituras_locais
        SET tentativas = tentativas + 1,
            ultimo_status_http = ?,
            ultimo_erro = ?
        WHERE id_local = ?
          AND enviado = 0
        """
        with self.conexao:
            return self.conexao.execute(sql, (status_valido, erro_texto, id_local)).rowcount

    def resumo(self):
        cruz_total = self.conexao.execute("SELECT COUNT(*) FROM cruzamentos_locais").fetchone()[0]
        cruz_sinc = self.conexao.execute("SELECT COUNT(*) FROM cruzamentos_locais WHERE sincronizado = 1").fetchone()[0]
        sens_total = self.conexao.execute("SELECT COUNT(*) FROM sensores_locais").fetchone()[0]
        sens_sinc = self.conexao.execute("SELECT COUNT(*) FROM sensores_locais WHERE sincronizado = 1").fetchone()[0]
        leit_env = self.conexao.execute("SELECT COUNT(*) FROM leituras_locais WHERE enviado = 1").fetchone()[0]
        leit_pend = self.conexao.execute("SELECT COUNT(*) FROM leituras_locais WHERE enviado = 0").fetchone()[0]
        return {
            "cruzamentos_total": cruz_total,
            "cruzamentos_sincronizados": cruz_sinc,
            "sensores_total": sens_total,
            "sensores_sincronizados": sens_sinc,
            "leituras_enviadas": leit_env,
            "leituras_pendentes": leit_pend,
        }
