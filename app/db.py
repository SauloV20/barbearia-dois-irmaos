"""Banco de dados: SQLite no computador, Postgres na nuvem (Vercel).

O resto do app escreve SQL com "?" e usa esta camada, que cuida das diferenças.
Regra de ouro: a tabela `ocupacoes` tem chaves únicas que impedem, dentro do
próprio banco, dois clientes no mesmo horário do mesmo barbeiro.
"""
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS clientes (
    id {PK},
    nome TEXT NOT NULL,
    telefone TEXT NOT NULL UNIQUE,
    senha_hash TEXT NOT NULL,
    sessao_versao INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS barbeiros (
    id {PK},
    nome TEXT NOT NULL,
    telefone TEXT NOT NULL UNIQUE,
    senha_hash TEXT NOT NULL,
    gerente INTEGER NOT NULL DEFAULT 0,
    ativo INTEGER NOT NULL DEFAULT 1,
    sessao_versao INTEGER NOT NULL DEFAULT 1,
    abre TEXT NOT NULL DEFAULT '09:00',
    fecha TEXT NOT NULL DEFAULT '19:00',
    pausa_inicio TEXT NOT NULL DEFAULT '12:00',
    pausa_fim TEXT NOT NULL DEFAULT '13:00',
    dias TEXT NOT NULL DEFAULT '2,3,4,5,6',
    lembrete_min INTEGER NOT NULL DEFAULT 15,
    criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS servicos (
    id {PK},
    nome TEXT NOT NULL UNIQUE,
    duracao_min INTEGER NOT NULL CHECK (duracao_min > 0 AND duracao_min % 30 = 0),
    preco_centavos INTEGER NOT NULL CHECK (preco_centavos >= 0),
    ativo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS agendamentos (
    id {PK},
    cliente_id INTEGER NOT NULL REFERENCES clientes(id),
    barbeiro_id INTEGER NOT NULL REFERENCES barbeiros(id),
    servico_id INTEGER NOT NULL REFERENCES servicos(id),
    servico_nome TEXT NOT NULL,
    preco_centavos INTEGER NOT NULL,
    inicio TEXT NOT NULL,
    fim TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmado'
        CHECK (status IN ('confirmado','concluido','faltou','cancelado')),
    cancelado_por TEXT,
    observacao TEXT NOT NULL DEFAULT '',
    lembrete_enviado INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_ag_barbeiro ON agendamentos(barbeiro_id, inicio);
CREATE INDEX IF NOT EXISTS ix_ag_cliente ON agendamentos(cliente_id, inicio);
CREATE INDEX IF NOT EXISTS ix_ag_status ON agendamentos(status, inicio);
CREATE TABLE IF NOT EXISTS bloqueios (
    id {PK},
    barbeiro_id INTEGER NOT NULL REFERENCES barbeiros(id),
    inicio TEXT NOT NULL,
    fim TEXT NOT NULL,
    motivo TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_bloqueios ON bloqueios(barbeiro_id, inicio);
CREATE TABLE IF NOT EXISTS ocupacoes (
    barbeiro_id INTEGER NOT NULL REFERENCES barbeiros(id),
    bloco TEXT NOT NULL,
    cliente_id INTEGER REFERENCES clientes(id),
    agendamento_id INTEGER REFERENCES agendamentos(id) ON DELETE CASCADE,
    bloqueio_id INTEGER REFERENCES bloqueios(id) ON DELETE CASCADE,
    CONSTRAINT ocupacoes_barbeiro_bloco PRIMARY KEY (barbeiro_id, bloco),
    CONSTRAINT ocupacoes_cliente_bloco UNIQUE (cliente_id, bloco)
);
CREATE INDEX IF NOT EXISTS ix_ocup_agendamento ON ocupacoes(agendamento_id);
CREATE INDEX IF NOT EXISTS ix_ocup_bloqueio ON ocupacoes(bloqueio_id);
CREATE TABLE IF NOT EXISTS avisos (
    id {PK},
    barbeiro_id INTEGER NOT NULL REFERENCES barbeiros(id),
    tipo TEXT NOT NULL,
    texto TEXT NOT NULL,
    criado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_avisos ON avisos(barbeiro_id, id);
CREATE TABLE IF NOT EXISTS fila_whatsapp (
    id {PK},
    chave TEXT NOT NULL UNIQUE,
    destino TEXT NOT NULL,
    modelo TEXT NOT NULL,
    parametros TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pendente' CHECK (status IN ('pendente','enviado','falhou')),
    tentativas INTEGER NOT NULL DEFAULT 0,
    proxima_tentativa TEXT NOT NULL,
    erro TEXT NOT NULL DEFAULT '',
    criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_falhas (
    chave TEXT NOT NULL,
    momento BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_login_falhas ON login_falhas(chave, momento);
CREATE TABLE IF NOT EXISTS config (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS push_inscricoes (
    id {PK},
    tipo TEXT NOT NULL CHECK (tipo IN ('cliente','barbeiro')),
    usuario_id INTEGER NOT NULL,
    endpoint TEXT NOT NULL UNIQUE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    criado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_push_usuario ON push_inscricoes(tipo, usuario_id);
CREATE TABLE IF NOT EXISTS senha_tokens (
    id {PK},
    cliente_id INTEGER NOT NULL REFERENCES clientes(id),
    token_hash TEXT NOT NULL UNIQUE,
    expira_em TEXT NOT NULL,
    usado INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pedidos_senha (
    id {PK},
    cliente_id INTEGER NOT NULL REFERENCES clientes(id),
    criado_em TEXT NOT NULL,
    atendido INTEGER NOT NULL DEFAULT 0
);
"""

# Colunas criadas depois da primeira versão (bancos antigos recebem com ALTER TABLE).
COLUNAS_NOVAS = [
    ("agendamentos", "lembrete_dia_enviado", "INTEGER NOT NULL DEFAULT 0"),
    ("agendamentos", "lembrete_hora_enviado", "INTEGER NOT NULL DEFAULT 0"),
    ("clientes", "aceite_privacidade_em", "TEXT"),
]

SERVICOS_EXEMPLO = [
    ("Corte", 30, 4000),
    ("Barba", 30, 3000),
    ("Corte + Barba", 60, 6500),
    ("Sobrancelha", 30, 1500),
]


class HorarioOcupado(Exception):
    """Violação de uma das chaves únicas de `ocupacoes`.

    `quem` é "barbeiro" (o barbeiro já tem algo nesse horário) ou
    "cliente" (o cliente já tem outro horário no mesmo período).
    """

    def __init__(self, quem: str):
        super().__init__(quem)
        self.quem = quem


class Linha(dict):
    """Linha que aceita linha["coluna"] e também linha[0]."""

    __slots__ = ("_valores",)

    def __init__(self, nomes, valores):
        super().__init__(zip(nomes, valores))
        self._valores = tuple(valores)

    def __getitem__(self, chave):
        if isinstance(chave, int):
            return self._valores[chave]
        return super().__getitem__(chave)


def e_postgres(alvo: str) -> bool:
    return alvo.startswith(("postgres://", "postgresql://"))


class Conexao:
    def __init__(self, alvo: str):
        self.postgres = e_postgres(alvo)
        if self.postgres:
            import psycopg

            self._erro_unico = psycopg.errors.UniqueViolation
            self._erro_integridade = psycopg.IntegrityError

            def fabrica(cursor):
                nomes = [c.name for c in cursor.description or []]
                return lambda valores: Linha(nomes, valores)

            self._con = psycopg.connect(alvo, autocommit=True, row_factory=fabrica,
                                        connect_timeout=10, prepare_threshold=None)
        else:
            self._erro_unico = self._erro_integridade = sqlite3.IntegrityError
            self._con = sqlite3.connect(alvo, timeout=10, isolation_level=None, check_same_thread=False)
            self._con.row_factory = lambda cur, valores: Linha([d[0] for d in cur.description], valores)
            self._con.execute("PRAGMA foreign_keys = ON")
            self._con.execute("PRAGMA busy_timeout = 10000")

    def _sql(self, sql: str) -> str:
        if self.postgres:
            return sql.replace("?", "%s")
        return sql.replace(" FOR UPDATE", "")

    def _traduzir(self, erro):
        texto = str(erro)
        if self.postgres:
            restricao = getattr(getattr(erro, "diag", None), "constraint_name", "") or ""
        else:
            restricao = texto
        if "ocupacoes_cliente_bloco" in restricao or "ocupacoes.cliente_id" in restricao:
            return HorarioOcupado("cliente")
        if "ocupacoes_barbeiro_bloco" in restricao or "ocupacoes.barbeiro_id" in restricao:
            return HorarioOcupado("barbeiro")
        return None

    def execute(self, sql: str, parametros=()):
        try:
            parametros = tuple(parametros)
            if self.postgres:
                # Com parâmetros, "%" literal precisa virar "%%" (ex.: LIKE 'removido-%').
                # Sem parâmetros, o psycopg não interpreta "%" (ex.: "duracao_min % 30").
                if parametros:
                    return self._con.execute(self._sql(sql.replace("%", "%%")), parametros)
                return self._con.execute(self._sql(sql), None)
            return self._con.execute(self._sql(sql), parametros)
        except self._erro_integridade as erro:
            traduzido = self._traduzir(erro)
            if traduzido:
                raise traduzido from None
            raise

    def executemany(self, sql: str, lista):
        for parametros in lista:
            self.execute(sql, parametros)

    def script(self, sql: str) -> None:
        if self.postgres:
            self._con.execute(sql)
        else:
            self._con.executescript(sql)

    def close(self):
        self._con.close()


def conectar(alvo: str) -> Conexao:
    return Conexao(alvo)


def preparar(alvo: str) -> None:
    if not e_postgres(alvo):
        Path(alvo).parent.mkdir(parents=True, exist_ok=True)
    con = conectar(alvo)
    try:
        if con.postgres:
            pk = "INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY"
        else:
            con.execute("PRAGMA journal_mode = WAL")
            pk = "INTEGER PRIMARY KEY"
        if not con.postgres:  # executescript do SQLite já faz o próprio commit
            con.script(ESQUEMA.replace("{PK}", pk))
        with transacao(con):
            if con.postgres:
                # Várias instâncias podem iniciar juntas na Vercel: uma de cada vez.
                # (trava de transação: funciona também atrás do pooler do Neon)
                con.execute("SELECT pg_advisory_xact_lock(717171)")
                con.script(ESQUEMA.replace("{PK}", pk))
            _migrar_colunas(con)
            if con.execute("SELECT COUNT(*) FROM servicos").fetchone()[0] == 0:
                con.executemany(
                    "INSERT INTO servicos (nome, duracao_min, preco_centavos) VALUES (?,?,?)",
                    SERVICOS_EXEMPLO,
                )
    finally:
        con.close()


def _migrar_colunas(con: Conexao) -> None:
    for tabela, coluna, tipo in COLUNAS_NOVAS:
        if con.postgres:
            existe = con.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_name=? AND column_name=?",
                (tabela, coluna),
            ).fetchone()
        else:
            existe = any(c["name"] == coluna for c in con.execute(f"PRAGMA table_info({tabela})"))
        if not existe:
            con.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}")


@contextmanager
def transacao(con: Conexao):
    """Transação. No SQLite trava a escrita na hora (BEGIN IMMEDIATE)."""
    con.execute("BEGIN" if con.postgres else "BEGIN IMMEDIATE")
    try:
        yield con
    except BaseException:
        con.execute("ROLLBACK")
        raise
    else:
        con.execute("COMMIT")
