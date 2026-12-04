from psycopg2.extras import RealDictCursor

from core.banco import obter_conexao
from model.modelos import Cruzamento, Leitura, Sensor, Usuario

ALIASES_VALOR_PERMITIDOS = {
    "temperatura_c": "temperatura_c",
    "qtd_pedestres": "qtd_pedestres",
}


class _BaseDAO:
    @property
    def conexao(self):
        return obter_conexao()

    def _cursor(self):
        return self.conexao.cursor(cursor_factory=RealDictCursor)

    def _buscar_um(self, sql, params=None):
        with self._cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchone()

    def _buscar_todos(self, sql, params=None):
        with self._cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()

    def _executar(self, sql, params=None):
        with self._cursor() as cursor:
            cursor.execute(sql, params)
            afetadas = cursor.rowcount
        self.conexao.commit()
        return afetadas


class CruzamentoDAO(_BaseDAO):
    @staticmethod
    def _da_linha(linha):
        return Cruzamento(linha["id_cruzamento"], linha["via_principal"], linha["via_transversal"], linha["tempo_ciclo"])

    def inserir(self, cruzamento):
        sql = """
        INSERT INTO cruzamentos
            (id_cruzamento, via_principal, via_transversal, tempo_ciclo)
        VALUES (%s, %s, %s, %s)
        """
        valores = (cruzamento.id_cruzamento, cruzamento.via_principal, cruzamento.via_transversal, cruzamento.tempo_ciclo)
        self._executar(sql, valores)

    def listar(self, localizacao=None):
        termo = localizacao.strip() if isinstance(localizacao, str) else ""
        if termo:
            sql = """
            SELECT *
            FROM cruzamentos
            WHERE (via_principal || ' x ' || via_transversal) ILIKE %s
            ORDER BY id_cruzamento
            """
            linhas = self._buscar_todos(sql, (f"%{termo}%",))
        else:
            sql = """
            SELECT *
            FROM cruzamentos
            ORDER BY id_cruzamento
            """
            linhas = self._buscar_todos(sql)
        return [self._da_linha(linha) for linha in linhas]

    def buscar(self, id_cruzamento):
        sql = """
        SELECT *
        FROM cruzamentos
        WHERE id_cruzamento = %s
        """
        linha = self._buscar_um(sql, (id_cruzamento,))
        if linha is None:
            return None
        return self._da_linha(linha)

    def atualizar(self, cruzamento):
        sql = """
        UPDATE cruzamentos
        SET via_principal = %s,
            via_transversal = %s,
            tempo_ciclo = %s
        WHERE id_cruzamento = %s
        """
        valores = (cruzamento.via_principal, cruzamento.via_transversal, cruzamento.tempo_ciclo, cruzamento.id_cruzamento)
        return self._executar(sql, valores)

    def excluir(self, id_cruzamento):
        sql = """
        DELETE FROM cruzamentos
        WHERE id_cruzamento = %s
        """
        return self._executar(sql, (id_cruzamento,))


class SensorDAO(_BaseDAO):
    @staticmethod
    def _da_linha(linha, cruzamentos_cache=None):
        id_cruzamento = linha["id_cruzamento"]
        if cruzamentos_cache is not None:
            if id_cruzamento not in cruzamentos_cache:
                cruzamentos_cache[id_cruzamento] = CruzamentoDAO().buscar(id_cruzamento)
            cruzamento = cruzamentos_cache[id_cruzamento]
        else:
            cruzamento = CruzamentoDAO().buscar(id_cruzamento)

        return Sensor(linha["id_sensor"], linha["tipo_sensor"], linha["estado_operacao"], cruzamento)

    def inserir(self, sensor):
        sql = """
        INSERT INTO sensores
            (id_sensor, id_cruzamento, tipo_sensor, estado_operacao)
        VALUES (%s, %s, %s, %s)
        """
        id_cruz = sensor.cruzamento.id_cruzamento if sensor.cruzamento else None
        valores = (sensor.id_sensor, id_cruz, sensor.tipo_sensor, sensor.estado_operacao)
        self._executar(sql, valores)

    def buscar(self, id_sensor, cruzamentos_cache=None):
        sql = """
        SELECT *
        FROM sensores
        WHERE id_sensor = %s
        """
        linha = self._buscar_um(sql, (id_sensor,))
        if linha is None:
            return None
        return self._da_linha(linha, cruzamentos_cache=cruzamentos_cache)

    def listar(self):
        sql = """
        SELECT *
        FROM sensores
        ORDER BY id_sensor
        """
        linhas = self._buscar_todos(sql)
        cruzamentos_cache = {}
        return [self._da_linha(linha, cruzamentos_cache=cruzamentos_cache) for linha in linhas]

    def possui_leituras(self, id_sensor):
        sql = """
        SELECT 1
        FROM leituras
        WHERE id_sensor = %s
        LIMIT 1
        """
        return self._buscar_um(sql, (id_sensor,)) is not None

    def listar_detalhes_cruzamento(self, id_cruzamento):  # Exemplo 1
        sql = """
        SELECT c.id_cruzamento,
               (c.via_principal || ' x ' || c.via_transversal) AS localizacao,
               c.tempo_ciclo,
               s.id_sensor,
               s.tipo_sensor,
               s.estado_operacao
        FROM sensores AS s
        JOIN cruzamentos AS c
            ON s.id_cruzamento = c.id_cruzamento
        WHERE c.id_cruzamento = %s
        ORDER BY s.id_sensor ASC
        """
        return [dict(linha) for linha in self._buscar_todos(sql, (id_cruzamento,))]

    def listar_por_estado(self, estado):  # Exemplo 4
        sql = """
        SELECT c.id_cruzamento,
               (c.via_principal || ' x ' || c.via_transversal) AS localizacao,
               s.id_sensor,
               s.tipo_sensor,
               s.estado_operacao
        FROM sensores AS s
        JOIN cruzamentos AS c
            ON s.id_cruzamento = c.id_cruzamento
        WHERE s.estado_operacao = %s
        ORDER BY c.id_cruzamento ASC, s.id_sensor ASC
        """
        return [dict(linha) for linha in self._buscar_todos(sql, (estado,))]

    def contar_ativos_por_cruzamento(self, estado="Ativo"):  # Exemplo 9
        sql = """
        SELECT c.id_cruzamento,
               (c.via_principal || ' x ' || c.via_transversal) AS localizacao,
               COUNT(*) AS sensores_ativos
        FROM cruzamentos AS c
        JOIN sensores AS s
            ON c.id_cruzamento = s.id_cruzamento
        WHERE s.estado_operacao = %s
        GROUP BY c.id_cruzamento, c.via_principal, c.via_transversal
        ORDER BY sensores_ativos DESC, c.id_cruzamento ASC
        """
        return [dict(linha) for linha in self._buscar_todos(sql, (estado,))]

    def listar_por_cruzamento(self, id_cruzamento):
        sql = """
        SELECT *
        FROM sensores
        WHERE id_cruzamento = %s
        ORDER BY id_sensor
        """
        linhas = self._buscar_todos(sql, (id_cruzamento,))
        if not linhas:
            return []
        cruzamentos_cache = {id_cruzamento: CruzamentoDAO().buscar(id_cruzamento)}
        return [self._da_linha(linha, cruzamentos_cache=cruzamentos_cache) for linha in linhas]

    def atualizar(self, sensor):
        sql = """
        UPDATE sensores
        SET id_cruzamento = %s,
            tipo_sensor = %s,
            estado_operacao = %s
        WHERE id_sensor = %s
        """
        id_cruz = sensor.cruzamento.id_cruzamento if sensor.cruzamento else None
        valores = (id_cruz, sensor.tipo_sensor, sensor.estado_operacao, sensor.id_sensor)
        return self._executar(sql, valores)

    def excluir(self, id_sensor):
        sql = """
        DELETE FROM sensores
        WHERE id_sensor = %s
        """
        return self._executar(sql, (id_sensor,))


class LeituraDAO(_BaseDAO):
    @staticmethod
    def _da_linha(linha, sensores_cache=None, cruzamentos_cache=None):
        id_sensor = linha["id_sensor"]
        if sensores_cache is not None:
            if id_sensor not in sensores_cache:
                sensores_cache[id_sensor] = SensorDAO().buscar(id_sensor, cruzamentos_cache=cruzamentos_cache)
            sensor = sensores_cache[id_sensor]
        else:
            sensor = SensorDAO().buscar(id_sensor)

        return Leitura(linha["id_leitura"], sensor, linha["tipo_medicao"], linha["valor"], linha["timestamp"])

    def inserir(self, leitura):
        if leitura.id_leitura is None:
            sql = """
            INSERT INTO leituras
                (id_sensor, tipo_medicao, valor, timestamp)
            VALUES (%s, %s, %s, %s)
            RETURNING id_leitura
            """
            valores = (leitura.sensor.id_sensor, leitura.tipo_medicao, leitura.valor, leitura.timestamp)
            with self._cursor() as cursor:
                cursor.execute(sql, valores)
                leitura._id_leitura = cursor.fetchone()["id_leitura"]
            self.conexao.commit()
            return

        sql = """
        INSERT INTO leituras
            (id_leitura, id_sensor, tipo_medicao, valor, timestamp)
        VALUES (%s, %s, %s, %s, %s)
        """
        sql_seq = """
        SELECT setval(
            pg_get_serial_sequence('leituras', 'id_leitura'),
            GREATEST((SELECT COALESCE(MAX(id_leitura), 1) FROM leituras), 1),
            true
        )
        """
        valores = (leitura.id_leitura, leitura.sensor.id_sensor, leitura.tipo_medicao, leitura.valor, leitura.timestamp)
        with self._cursor() as cursor:
            cursor.execute(sql, valores)
            cursor.execute(sql_seq)
        self.conexao.commit()

    def listar(self):
        sql = """
        SELECT *
        FROM leituras
        ORDER BY id_leitura
        """
        linhas = self._buscar_todos(sql)
        cruzamentos_cache = {}
        sensores_cache = {}
        return [self._da_linha(linha, sensores_cache=sensores_cache, cruzamentos_cache=cruzamentos_cache) for linha in linhas]

    def top_temperaturas(self, tipo_medicao="Temperatura"):  # Exemplo 2
        sql = """
        SELECT l.id_leitura,
               (c.via_principal || ' x ' || c.via_transversal) AS cruzamento,
               s.id_sensor,
               s.tipo_sensor,
               l.valor AS temperatura_c,
               l.timestamp
        FROM leituras AS l
        JOIN sensores AS s
            ON l.id_sensor = s.id_sensor
        JOIN cruzamentos AS c
            ON s.id_cruzamento = c.id_cruzamento
        WHERE l.tipo_medicao = %s
        ORDER BY l.valor DESC, l.id_leitura DESC
        LIMIT 5
        """
        return [dict(linha) for linha in self._buscar_todos(sql, (tipo_medicao,))]

    def media_veiculos(self, tipo_medicao="Fluxo_Veiculos"):  # Exemplo 3
        sql = """
        SELECT c.id_cruzamento,
               (c.via_principal || ' x ' || c.via_transversal) AS localizacao,
               c.tempo_ciclo,
               COUNT(*) AS qtd_leituras,
               ROUND(AVG(l.valor)::numeric, 2)::double precision AS media_veiculos
        FROM cruzamentos AS c
        JOIN sensores AS s
            ON s.id_cruzamento = c.id_cruzamento
        JOIN leituras AS l
            ON l.id_sensor = s.id_sensor
        WHERE l.tipo_medicao = %s
        GROUP BY c.id_cruzamento, c.via_principal, c.via_transversal, c.tempo_ciclo
        ORDER BY media_veiculos DESC, c.id_cruzamento ASC
        """
        return [dict(linha) for linha in self._buscar_todos(sql, (tipo_medicao,))]

    def alertas_criticos(self, tipo_medicao, valor_minimo, alias_valor="temperatura_c"):  # Exemplos 5 e 6
        if alias_valor not in ALIASES_VALOR_PERMITIDOS:
            raise ValueError("Alias de valor inválido")
        coluna_alias = ALIASES_VALOR_PERMITIDOS[alias_valor]
        sql = f"""
        SELECT (c.via_principal || ' x ' || c.via_transversal) AS cruzamento,
               s.id_sensor,
               l.valor AS {coluna_alias},
               l.timestamp
        FROM leituras AS l
        JOIN sensores AS s
            ON l.id_sensor = s.id_sensor
        JOIN cruzamentos AS c
            ON s.id_cruzamento = c.id_cruzamento
        WHERE l.tipo_medicao = %s
          AND l.valor >= %s
        ORDER BY l.valor DESC, l.id_leitura DESC
        """
        return [dict(linha) for linha in self._buscar_todos(sql, (tipo_medicao, valor_minimo))]

    def resumo_medicoes(self):  # Exemplo 7
        sql = """
        SELECT l.tipo_medicao,
               COUNT(*) AS quantidade_leituras,
               ROUND(AVG(l.valor)::numeric, 2)::double precision AS media_valor
        FROM sensores AS s
        JOIN leituras AS l
            ON s.id_sensor = l.id_sensor
        GROUP BY l.tipo_medicao
        ORDER BY quantidade_leituras DESC, l.tipo_medicao ASC
        """
        return [dict(linha) for linha in self._buscar_todos(sql)]

    def pedestres_ciclo_longo(self, tipo_medicao="Fluxo_Pedestres", tempo_ciclo=90):  # Exemplo 8
        sql = """
        SELECT c.id_cruzamento,
               (c.via_principal || ' x ' || c.via_transversal) AS localizacao,
               c.tempo_ciclo,
               ROUND(AVG(l.valor)::numeric, 2)::double precision AS media_pedestres
        FROM cruzamentos AS c
        JOIN sensores AS s
            ON c.id_cruzamento = s.id_cruzamento
        JOIN leituras AS l
            ON s.id_sensor = l.id_sensor
        WHERE l.tipo_medicao = %s
          AND c.tempo_ciclo >= %s
        GROUP BY c.id_cruzamento, c.via_principal, c.via_transversal, c.tempo_ciclo
        ORDER BY media_pedestres DESC, c.id_cruzamento ASC
        """
        return [dict(linha) for linha in self._buscar_todos(sql, (tipo_medicao, tempo_ciclo))]

    def recentes_por_cruzamento(self, id_cruzamento):  # Exemplo 10
        sql = """
        SELECT s.id_sensor,
               s.tipo_sensor,
               l.tipo_medicao,
               l.valor,
               l.timestamp
        FROM leituras AS l
        JOIN sensores AS s
            ON l.id_sensor = s.id_sensor
        WHERE s.id_cruzamento = %s
        ORDER BY l.timestamp DESC, l.id_leitura DESC
        LIMIT 5
        """
        return [dict(linha) for linha in self._buscar_todos(sql, (id_cruzamento,))]

    def buscar(self, id_leitura):
        sql = """
        SELECT *
        FROM leituras
        WHERE id_leitura = %s
        """
        linha = self._buscar_um(sql, (id_leitura,))
        if linha is None:
            return None
        return self._da_linha(linha)

    def listar_por_tipo_medicao(self, tipo_medicao):
        sql = """
        SELECT *
        FROM leituras
        WHERE tipo_medicao = %s
        ORDER BY timestamp, id_leitura
        """
        linhas = self._buscar_todos(sql, (tipo_medicao,))
        cruzamentos_cache = {}
        sensores_cache = {}
        return [self._da_linha(linha, sensores_cache=sensores_cache, cruzamentos_cache=cruzamentos_cache) for linha in linhas]

    def atualizar(self, leitura):
        sql = """
        UPDATE leituras
        SET id_sensor = %s,
            tipo_medicao = %s,
            valor = %s,
            timestamp = %s
        WHERE id_leitura = %s
        """
        valores = (leitura.sensor.id_sensor, leitura.tipo_medicao, leitura.valor, leitura.timestamp, leitura.id_leitura)
        return self._executar(sql, valores)

    def excluir(self, id_leitura):
        sql = """
        DELETE FROM leituras
        WHERE id_leitura = %s
        """
        return self._executar(sql, (id_leitura,))


class UsuarioDAO(_BaseDAO):
    @staticmethod
    def _da_linha(linha):
        return Usuario(linha["login"], linha["senha_hash"], linha["perfil"], linha["id_cruzamento"])

    def inserir(self, usuario):
        sql = """
        INSERT INTO usuarios
            (login, senha_hash, perfil, id_cruzamento)
        VALUES (%s, %s, %s, %s)
        """
        valores = (usuario.login, usuario.senha_hash, usuario.perfil, usuario.id_cruzamento)
        self._executar(sql, valores)

    def inserir_se_nao_existir(self, usuario):
        sql = """
        INSERT INTO usuarios
            (login, senha_hash, perfil, id_cruzamento)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (login) DO NOTHING
        """
        valores = (usuario.login, usuario.senha_hash, usuario.perfil, usuario.id_cruzamento)
        return self._executar(sql, valores) > 0

    def buscar(self, login):
        sql = """
        SELECT login, senha_hash, perfil, id_cruzamento
        FROM usuarios
        WHERE login = %s
        """
        linha = self._buscar_um(sql, (login,))
        if linha is None:
            return None
        return self._da_linha(linha)

    def listar(self):
        sql = """
        SELECT login, senha_hash, perfil, id_cruzamento
        FROM usuarios
        ORDER BY login
        """
        return [self._da_linha(linha) for linha in self._buscar_todos(sql)]

    def excluir(self, login):
        sql = """
        DELETE FROM usuarios
        WHERE login = %s
        """
        return self._executar(sql, (login,))
