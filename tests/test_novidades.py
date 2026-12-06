"""Push, lembretes do cliente, recuperação de senha, exclusão de conta e migração."""
import base64
import json
import os
import re
import sqlite3
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import http_ece
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app import agenda, criar_app, push
from app.db import conectar, preparar
from app.util import agora, dt

from test_app import SENHA, amanha, app, barbeiro, cliente, con, marcar, post  # noqa: F401

b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731


class Celular:
    """Simula um navegador inscrito: tem as chaves e um servidor que recebe o push."""

    def __init__(self, status=201):
        self.chave = ec.generate_private_key(ec.SECP256R1())
        self.auth = os.urandom(16)
        self.recebidos, self.status = [], status
        celular = self

        class Receptor(BaseHTTPRequestHandler):
            def do_POST(self):
                corpo = self.rfile.read(int(self.headers["Content-Length"]))
                celular.recebidos.append((dict(self.headers), corpo))
                self.send_response(celular.status)
                self.end_headers()

            def log_message(self, *a):
                pass

        self.servidor = HTTPServer(("127.0.0.1", 0), Receptor)
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()

    def inscricao(self):
        pub = self.chave.public_key().public_bytes(serialization.Encoding.X962,
                                                   serialization.PublicFormat.UncompressedPoint)
        return {"endpoint": f"https://push.exemplo/{id(self)}", "keys": {"p256dh": b64(pub), "auth": b64(self.auth)}}

    def mensagens(self):
        return [json.loads(http_ece.decrypt(corpo, private_key=self.chave, auth_secret=self.auth,
                                            version="aes128gcm")) for _, corpo in self.recebidos]


@pytest.fixture
def celulares(monkeypatch):
    """Redireciona os endpoints https://push.exemplo/... para os servidores locais."""
    lista = []
    original = push.urllib.request.Request

    def pedido(url, *a, **k):
        for c in lista:
            if url.endswith(str(id(c))):
                url = f"http://127.0.0.1:{c.servidor.server_port}/"
        return original(url, *a, **k)

    monkeypatch.setattr(push.urllib.request, "Request", pedido)
    yield lista
    for c in lista:
        c.servidor.shutdown()


def inscrever(c, cel):
    c.get("/")  # a página gera o token CSRF da sessão
    with c.session_transaction() as s:
        token = s["csrf"]
    return c.post("/push/inscrever", json=cel.inscricao(), headers={"X-CSRF-Token": token})


def test_push_chega_criptografado_ao_barbeiro_e_ao_cliente(app, con, celulares):
    cel_barb, cel_cli = Celular(), Celular()
    celulares += [cel_barb, cel_cli]
    b, ana = barbeiro(app, "11911111111"), cliente(app, "Ana", "11933333333")
    chave = b.get("/push/chave").get_json()["chave"]
    assert len(base64.urlsafe_b64decode(chave + "==")) == 65
    assert inscrever(b, cel_barb).status_code == 200
    assert inscrever(ana, cel_cli).status_code == 200
    assert b.post("/push/inscrever", json=cel_barb.inscricao()).status_code == 400  # sem CSRF
    assert app.test_client().get("/entrar") and app.test_client().post(
        "/push/inscrever", json={}, headers={"X-CSRF-Token": "x"}).status_code == 400

    marcar(ana, app)  # novo horário -> barbeiro
    m = cel_barb.mensagens()
    assert m[-1]["titulo"] == "Novo horário" and "Ana" in m[-1]["texto"]
    cabecalho = cel_barb.recebidos[-1][0]
    assert cabecalho["Content-Encoding"] == "aes128gcm" and cabecalho["Authorization"].startswith("vapid t=")

    post(b, "/barbeiro/agendamento/1/cancelado")  # barbeiro cancela -> cliente
    assert cel_cli.mensagens()[-1]["titulo"] == "Seu horário foi cancelado"
    assert len(cel_cli.recebidos) == 1


def test_inscricao_vencida_e_apagada(app, con, celulares):
    cel = Celular(status=410)
    celulares.append(cel)
    b = barbeiro(app, "11911111111")
    inscrever(b, cel)
    assert push.notificar(con, "barbeiro", 1, "t", "x") == 0
    assert con.execute("SELECT COUNT(*) FROM push_inscricoes").fetchone()[0] == 0


def test_lembretes_do_cliente_vespera_e_perto(app, con, celulares, monkeypatch):
    cel = Celular()
    celulares.append(cel)
    ana = cliente(app, "Ana", "11933333333")
    inscrever(ana, cel)
    monkeypatch.setattr(agenda, "agora", lambda _f: dt(amanha(app, "00:00")) - timedelta(days=1))
    agenda.reservar(con, app.config, 1, 1, 1, amanha(app, "10:00"))
    inicio = dt(amanha(app, "10:00"))
    cfg = app.config

    monkeypatch.setattr(agenda, "agora", lambda _f: inicio - timedelta(hours=20))
    assert agenda.gerar_lembretes_clientes(con, cfg) == 1
    assert agenda.gerar_lembretes_clientes(con, cfg) == 0  # não repete
    assert cel.mensagens()[-1]["titulo"].startswith("Lembrete: amanhã às 10:00")

    monkeypatch.setattr(agenda, "agora", lambda _f: inicio - timedelta(minutes=70))
    assert agenda.gerar_lembretes_clientes(con, cfg) == 1
    assert cel.mensagens()[-1]["titulo"] == "Seu horário é hoje às 10:00"
    assert agenda.gerar_lembretes_clientes(con, cfg) == 0


def test_marcado_em_cima_da_hora_nao_recebe_vespera(app, con, celulares, monkeypatch):
    inicio = dt(amanha(app, "10:00"))
    monkeypatch.setattr(agenda, "agora", lambda _f: inicio - timedelta(hours=5))
    con.execute("INSERT INTO clientes (nome, telefone, senha_hash, criado_em) VALUES ('Bia','5511944444444','x','x')")
    agenda.reservar(con, app.config, 1, 1, 1, amanha(app, "10:00"))
    assert agenda.gerar_lembretes_clientes(con, app.config) == 0
    monkeypatch.setattr(agenda, "agora", lambda _f: inicio - timedelta(minutes=60))
    assert agenda.gerar_lembretes_clientes(con, app.config) == 1


def test_lembrete_do_barbeiro_com_folga_da_vercel(app, con, monkeypatch):
    con.execute("INSERT INTO clientes (nome, telefone, senha_hash, criado_em) VALUES ('Bia','5511944444444','x','x')")
    agenda.reservar(con, app.config, 1, 1, 1, amanha(app, "10:00"))
    monkeypatch.setattr(agenda, "agora", lambda _f: dt(amanha(app, "10:00")) - timedelta(minutes=28))
    assert agenda.gerar_lembretes(con, app.config) == 0          # 15 min de antecedência
    assert agenda.gerar_lembretes(con, app.config, folga=15) == 1  # tarefa da Vercel antecipa


def test_funcao_agendada_da_vercel(banco_teste, monkeypatch):
    monkeypatch.setenv("BANCO", banco_teste)
    for var in ("DATABASE_URL", "POSTGRES_URL"):
        monkeypatch.delenv(var, raising=False)
    if banco_teste.startswith("postgres"):
        monkeypatch.setenv("DATABASE_URL", banco_teste)
    import importlib.util
    spec = importlib.util.spec_from_file_location("tarefas_vercel", "api/tarefas.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    respostas = []
    corpo = modulo.app({"HTTP_CE_TYPE": "com.vercel.schedule.v1beta", "HTTP_CE_ID": "x"},
                       lambda status, h: respostas.append(status))
    assert respostas == ["200 OK"] and json.loads(b"".join(corpo)) == {"barbeiros": 0, "clientes": 0, "whatsapp": 0}
    assert modulo.app({}, lambda status, h: respostas.append(status)) and respostas[-1].startswith("400")


def test_esqueci_senha_com_link_de_uso_unico(app, con):
    cliente(app, "Ana", "11933333333")
    visitante = app.test_client()
    r = post(visitante, "/esqueci-senha", {"telefone": "(11) 93333-3333"})
    assert "Pedido recebido" in r.get_data(as_text=True)
    r2 = post(app.test_client(), "/esqueci-senha", {"telefone": "11900009999"})  # sem cadastro: mesma resposta
    assert "Pedido recebido" in r2.get_data(as_text=True)
    assert con.execute("SELECT COUNT(*) FROM pedidos_senha").fetchone()[0] == 1

    gerente = barbeiro(app, "11911111111")
    assert "Pedidos de senha nova (1)" in gerente.get("/gerente/").get_data(as_text=True)
    html = post(gerente, "/gerente/clientes/1/link-senha").get_data(as_text=True)
    link = re.search(r'value="(http[^"]+/nova-senha/[^"]+)"', html).group(1)
    assert "wa.me/5511933333333" in html
    assert "Pedidos de senha nova" not in gerente.get("/gerente/").get_data(as_text=True)
    caminho = link.split("localhost", 1)[1]

    c = app.test_client()
    assert "Crie sua senha nova" in c.get(caminho).get_data(as_text=True)
    assert post(c, caminho, {"senha": "senha-nova-1"}).status_code == 302
    assert "expirou ou já foi usado" in c.get(caminho).get_data(as_text=True)  # uso único
    assert post(app.test_client(), "/entrar", {"telefone": "11933333333", "senha": "senha-nova-1"}).status_code == 302
    assert app.test_client().get("/nova-senha/inventado").status_code == 200
    assert "expirou" in app.test_client().get("/nova-senha/inventado").get_data(as_text=True)
    # cliente não gera link
    assert post(cliente(app, "Bia", "11944444444"), "/gerente/clientes/1/link-senha").status_code == 403


def test_link_vencido_nao_funciona(app, con):
    cliente(app, "Ana", "11933333333")
    html = post(barbeiro(app, "11911111111"), "/gerente/clientes/1/link-senha").get_data(as_text=True)
    caminho = re.search(r'value="http://localhost(/nova-senha/[^"]+)"', html).group(1)
    con.execute("UPDATE senha_tokens SET expira_em='2000-01-01 00:00'")
    assert "expirou" in app.test_client().get(caminho).get_data(as_text=True)


def test_excluir_conta_apaga_dados_e_libera_horarios(app, con):
    ana = cliente(app, "Ana Secreta", "11933333333")
    post(ana, "/agendar", {"barbeiro": 1, "servico": 1, "data": amanha(app).split()[0], "hora": "10:00",
                           "observacao": "obs pessoal"})
    assert post(ana, "/minha-conta/excluir", {"senha": "errada"}).status_code == 302
    assert con.execute("SELECT nome FROM clientes").fetchone()[0] == "Ana Secreta"
    post(ana, "/minha-conta/excluir", {"senha": "abc12345"})
    linha = con.execute("SELECT * FROM clientes").fetchone()
    assert linha["nome"] == "Cliente removido" and "933333333" not in linha["telefone"]
    ag = con.execute("SELECT * FROM agendamentos").fetchone()
    assert ag["status"] == "cancelado" and ag["observacao"] == ""
    assert con.execute("SELECT COUNT(*) FROM ocupacoes").fetchone()[0] == 0
    assert ana.get("/meus-horarios").status_code == 302  # sessão encerrada
    gerente = barbeiro(app, "11911111111")
    assert "Ana Secreta" not in gerente.get("/gerente/").get_data(as_text=True)
    assert gerente.get("/barbeiro/painel?data=" + amanha(app).split()[0]).status_code == 200
    cliente(app, "Ana", "11933333333")  # o número pode ser cadastrado de novo


def test_banco_antigo_recebe_colunas_novas(tmp_path):
    caminho = str(tmp_path / "velho.db")
    velho = sqlite3.connect(caminho)
    velho.executescript("""
        CREATE TABLE clientes (id INTEGER PRIMARY KEY, nome TEXT NOT NULL, telefone TEXT NOT NULL UNIQUE,
            senha_hash TEXT NOT NULL, sessao_versao INTEGER NOT NULL DEFAULT 1, criado_em TEXT NOT NULL);
        CREATE TABLE agendamentos (id INTEGER PRIMARY KEY, cliente_id INTEGER, barbeiro_id INTEGER,
            servico_id INTEGER, servico_nome TEXT, preco_centavos INTEGER, inicio TEXT, fim TEXT,
            status TEXT, cancelado_por TEXT, observacao TEXT, lembrete_enviado INTEGER, criado_em TEXT);
        INSERT INTO clientes VALUES (1, 'Antigo', '5511900000000', 'x', 1, 'x');
    """)
    velho.close()
    preparar(caminho)
    preparar(caminho)  # rodar de novo não quebra
    con = conectar(caminho)
    colunas = {c["name"] for c in con.execute("PRAGMA table_info(agendamentos)")}
    assert {"lembrete_dia_enviado", "lembrete_hora_enviado"} <= colunas
    assert con.execute("SELECT nome FROM clientes").fetchone()[0] == "Antigo"
