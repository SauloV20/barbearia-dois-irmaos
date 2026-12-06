import re
import threading
from datetime import timedelta
from urllib.parse import unquote

import pytest

from app import agenda, criar_app, whatsapp
from app.cadastros import criar_barbeiro
from app.db import conectar
from app.util import ErroDeRegra, agora, dt, normalizar_telefone

SENHA = "senha-de-teste-123"


@pytest.fixture
def app(banco_teste):
    app = criar_app({"BANCO": banco_teste, "TESTING": True, "WHATSAPP_TOKEN": "", "WHATSAPP_PHONE_ID": ""})
    con = conectar(app.config["BANCO"])
    criar_barbeiro(con, app.config, "Barbeiro A", "11911111111", SENHA, gerente=True)
    criar_barbeiro(con, app.config, "Barbeiro B", "11922222222", SENHA)
    con.execute("UPDATE barbeiros SET dias='1,2,3,4,5,6,7'")
    con.close()
    return app


@pytest.fixture
def con(app):
    c = conectar(app.config["BANCO"])
    yield c
    c.close()


def amanha(app, hhmm="10:00"):
    return f"{agora(app.config['FUSO']).date() + timedelta(days=1)} {hhmm}"


def post(c, url, dados=None, **kw):
    c.get("/entrar")
    with c.session_transaction() as s:
        if "csrf" not in s:
            s["csrf"] = "t"
        token = s["csrf"]
    return c.post(url, data={**(dados or {}), "csrf": token}, **kw)


def cliente(app, nome, telefone):
    c = app.test_client()
    r = post(c, "/cadastro", {"nome": nome, "telefone": telefone, "senha": "abc12345", "aceite": "1"})
    assert r.status_code == 302, r.data
    return c


def barbeiro(app, telefone):
    c = app.test_client()
    assert post(c, "/barbeiro/entrar", {"telefone": telefone, "senha": SENHA}).status_code == 302
    return c


def marcar(c, app, barbeiro_id=1, servico=1, hhmm="10:00"):
    data, hora = amanha(app, hhmm).split()
    return post(c, "/agendar", {"barbeiro": barbeiro_id, "servico": servico, "data": data, "hora": hora})


def livres(c, app, barbeiro_id=1, servico=1):
    data = amanha(app).split()[0]
    return c.get(f"/api/horarios?barbeiro={barbeiro_id}&servico={servico}&data={data}").get_json()["horarios"]


def test_cadastro_exige_aceite_da_privacidade(app, con):
    c = app.test_client()
    r = post(c, "/cadastro", {"nome": "Ana", "telefone": "11933333333", "senha": "abc12345"})
    assert r.status_code == 200 and "Política de Privacidade" in r.get_data(as_text=True)
    assert con.execute("SELECT COUNT(*) FROM clientes").fetchone()[0] == 0
    cliente(app, "Ana", "11933333333")
    assert con.execute("SELECT aceite_privacidade_em FROM clientes").fetchone()[0]
    assert app.test_client().get("/privacidade").status_code == 200


def test_um_cliente_nao_pega_o_horario_do_outro(app, con):
    ana, bia = cliente(app, "Ana", "11933333333"), cliente(app, "Bia", "11944444444")
    assert "/agendamento/" in marcar(ana, app).location
    assert "10:00" not in livres(bia, app)
    assert marcar(bia, app).location.endswith("/agendar")
    assert con.execute("SELECT COUNT(*) FROM agendamentos").fetchone()[0] == 1
    assert "10:00" in livres(bia, app, barbeiro_id=2)


def test_servicos_longos_nao_se_sobrepoem(app):
    ana, bia = cliente(app, "Ana", "11933333333"), cliente(app, "Bia", "11944444444")
    marcar(ana, app, servico=3, hhmm="10:00")  # 60 min
    h = livres(bia, app)
    assert "10:30" not in h and "11:00" in h
    h = livres(bia, app, servico=3)
    assert "09:30" not in h and "09:00" in h
    assert "11:30" not in h and "12:00" not in h  # pausa do almoço
    assert marcar(bia, app, hhmm="10:30").location.endswith("/agendar")


def test_vinte_clientes_ao_mesmo_tempo_so_um_consegue(app, con):
    for i in range(20):
        con.execute("INSERT INTO clientes (nome, telefone, senha_hash, criado_em) VALUES (?,?,?,?)",
                    (f"C{i}", f"55119500000{i:02d}", "x", "2026-01-01 00:00"))
    largada, resultados = threading.Barrier(20), []

    def tentar(cliente_id):
        c = conectar(app.config["BANCO"])
        largada.wait()
        try:
            agenda.reservar(c, app.config, cliente_id, 1, 1, amanha(app))
            resultados.append("ok")
        except ErroDeRegra:
            resultados.append("recusado")
        finally:
            c.close()

    threads = [threading.Thread(target=tentar, args=(i + 1,)) for i in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(resultados) == ["ok"] + ["recusado"] * 19


def test_banco_recusa_duplicidade_mesmo_sem_a_regra(app, con):
    from app.db import HorarioOcupado
    con.execute("INSERT INTO ocupacoes (barbeiro_id, bloco) VALUES (1, '2030-01-01 10:00')")
    with pytest.raises(HorarioOcupado):
        con.execute("INSERT INTO ocupacoes (barbeiro_id, bloco) VALUES (1, '2030-01-01 10:00')")


def test_mesmo_cliente_nao_marca_dois_barbeiros_no_mesmo_horario(app, con):
    ana = cliente(app, "Ana", "11933333333")
    marcar(ana, app, 1)
    r = marcar(ana, app, 2)
    assert r.location.endswith("/agendar")
    assert "outro horário marcado" in ana.get("/agendar").get_data(as_text=True)
    assert con.execute("SELECT COUNT(*) FROM agendamentos").fetchone()[0] == 1


def test_limite_de_horarios_por_cliente(app, con):
    ana = cliente(app, "Ana", "11933333333")
    for h in ("09:00", "10:00", "11:00", "14:00"):
        marcar(ana, app, hhmm=h)
    assert con.execute("SELECT COUNT(*) FROM agendamentos").fetchone()[0] == 3


def test_horario_passado_ou_inventado_e_recusado(app, con):
    ana = cliente(app, "Ana", "11933333333")
    for data, hora in (("2020-01-01", "10:00"), (amanha(app).split()[0], "10:07"),
                       (amanha(app).split()[0], "03:00"), ("x", "y")):
        r = post(ana, "/agendar", {"barbeiro": 1, "servico": 1, "data": data, "hora": hora})
        assert r.location.endswith("/agendar")
    assert con.execute("SELECT COUNT(*) FROM agendamentos").fetchone()[0] == 0


def test_cancelar_libera_o_horario(app):
    ana, bia = cliente(app, "Ana", "11933333333"), cliente(app, "Bia", "11944444444")
    marcar(ana, app)
    assert post(ana, "/agendamento/1/cancelar").status_code == 302
    assert "10:00" in livres(bia, app)
    assert "/agendamento/" in marcar(bia, app).location


def test_painel_de_um_barbeiro_e_invisivel_para_os_outros(app, con):
    ana, bia = cliente(app, "Ana Secreta", "11933333333"), cliente(app, "Bia Reservada", "11944444444")
    marcar(ana, app, 1, hhmm="10:00")
    marcar(bia, app, 2, hhmm="14:00")
    a, b = barbeiro(app, "11911111111"), barbeiro(app, "11922222222")
    dia = amanha(app).split()[0]
    for url in (f"/barbeiro/painel?data={dia}", f"/barbeiro/painel/conteudo?data={dia}", "/barbeiro/api/avisos"):
        va, vb = a.get(url).get_data(as_text=True), b.get(url).get_data(as_text=True)
        assert "Ana Secreta" in va and "Bia Reservada" not in va  # A é gerente e mesmo assim não vê B
        assert "Bia Reservada" in vb and "Ana Secreta" not in vb
    # B tenta mexer no agendamento de A trocando o número no endereço
    assert post(b, "/barbeiro/agendamento/1/cancelar").status_code == 404
    assert con.execute("SELECT status FROM agendamentos WHERE id=1").fetchone()[0] == "confirmado"
    # B tenta apagar bloqueio de A
    data = amanha(app).split()[0]
    post(a, "/barbeiro/ajustes/bloquear", {"data": data, "de": "16:00", "ate": "17:00"})
    assert post(b, "/barbeiro/ajustes/bloqueio/1/remover").status_code == 404
    assert b.get("/gerente/").status_code == 403


def test_cliente_e_visitante_nao_acessam_areas_privadas(app):
    ana, bia = cliente(app, "Ana", "11933333333"), cliente(app, "Bia", "11944444444")
    marcar(ana, app)
    for url in ("/barbeiro/painel", "/barbeiro/api/avisos", "/gerente/"):
        assert ana.get(url).status_code == 403
    assert bia.get("/agendamento/1").status_code == 404
    assert post(bia, "/agendamento/1/cancelar").status_code == 404
    anonimo = app.test_client()
    assert anonimo.get("/barbeiro/painel").status_code == 302
    assert anonimo.get("/barbeiro/api/avisos").status_code == 401


def test_pedido_vai_para_o_whatsapp_do_barbeiro_escolhido(app):
    ana = cliente(app, "Ana", "11933333333")
    for barbeiro_id, numero, hora in ((1, "5511911111111", "10:00"), (2, "5511922222222", "14:00")):
        destino = marcar(ana, app, barbeiro_id, hhmm=hora).location
        html = ana.get(destino).get_data(as_text=True)
        link = re.search(r'href="(https://wa\.me/[^"]+)"', html).group(1)
        assert link.startswith(f"https://wa.me/{numero}?text=")
        assert "Ana" in unquote(link) and hora in unquote(link)


def test_lembrete_e_envio_automatico(app, con, monkeypatch):
    cfg = {**app.config, "WHATSAPP_TOKEN": "token-falso", "WHATSAPP_PHONE_ID": "123"}
    con.execute("INSERT INTO clientes (nome, telefone, senha_hash, criado_em) VALUES ('Ana','5511933333333','x','x')")
    agenda.reservar(con, cfg, 1, 2, 1, amanha(app))
    enviados = []
    assert whatsapp.processar_fila(con, cfg, enviar=lambda *a: enviados.append(a)) == 1
    assert enviados[0][1:3] == ("5511922222222", "novo_agendamento")
    perto = dt(amanha(app)) - timedelta(minutes=10)
    monkeypatch.setattr(agenda, "agora", lambda _f: perto)
    monkeypatch.setattr(whatsapp, "agora", lambda _f: perto)
    assert agenda.gerar_lembretes(con, cfg) == 1
    assert agenda.gerar_lembretes(con, cfg) == 0  # não repete

    def quebrado(*_):
        raise RuntimeError("sem rede")

    assert whatsapp.processar_fila(con, cfg, enviar=quebrado) == 0
    item = con.execute("SELECT * FROM fila_whatsapp WHERE chave='lembrete-1'").fetchone()
    assert (item["status"], item["tentativas"]) == ("pendente", 1)
    corpo = whatsapp.montar_corpo(cfg, "5511922222222", "lembrete_cliente", ["Ana\nMaria", "Corte", "x", "10:00"])
    assert corpo["template"]["components"][0]["parameters"][0]["text"] == "Ana Maria"


def test_csrf_obrigatorio(app):
    c = app.test_client()
    assert c.post("/cadastro", data={"nome": "x"}).status_code == 400


def test_senha_errada_bloqueia_apos_cinco_tentativas(app):
    c = app.test_client()
    for _ in range(5):
        post(c, "/barbeiro/entrar", {"telefone": "11911111111", "senha": "errada"})
    r = post(c, "/barbeiro/entrar", {"telefone": "11911111111", "senha": SENHA})
    assert r.status_code == 200 and "Muitas tentativas" in r.get_data(as_text=True)


def test_redefinir_senha_derruba_sessao_antiga(app):
    a, b = barbeiro(app, "11911111111"), barbeiro(app, "11922222222")
    post(a, "/gerente/barbeiros/2", {"acao": "senha", "senha": "outra-senha-de-teste"})
    assert b.get("/barbeiro/painel").status_code == 302


def test_todas_as_telas_abrem_e_gerente_funciona(app, con):
    ana = cliente(app, "<script>alert(1)</script>", "11933333333")
    marcar(ana, app)
    for url in ("/", "/agendar", "/meus-horarios", "/agendamento/1"):
        assert ana.get(url).status_code == 200, url
    a = barbeiro(app, "11911111111")
    dia = amanha(app).split()[0]
    for url in (f"/barbeiro/painel?data={dia}", "/barbeiro/ajustes", "/gerente/", "/", "/sw.js"):
        assert a.get(url).status_code == 200, url
    assert "<script>alert" not in a.get(f"/barbeiro/painel?data={dia}").get_data(as_text=True)
    post(a, "/gerente/barbeiros", {"nome": "Novo", "telefone": "11955555555", "senha": "senha-inicial-1"})
    post(a, "/gerente/servicos", {"nome": "Pigmentação", "duracao": "60", "preco": "1.250,50"})
    post(a, "/gerente/servicos/1", {"nome": "Corte", "duracao": "30", "preco": "45,00", "ativo": "1"})
    post(a, "/barbeiro/ajustes/expediente", {"abre": "08:00", "fecha": "18:00", "pausa_inicio": "12:00",
                                            "pausa_fim": "13:00", "dias": ["1", "2"], "lembrete_min": "30"})
    post(a, "/barbeiro/ajustes/senha", {"atual": SENHA, "nova": "nova-senha-de-teste"})
    assert a.get("/barbeiro/painel").status_code == 200
    assert con.execute("SELECT COUNT(*) FROM barbeiros").fetchone()[0] == 3
    assert con.execute("SELECT preco_centavos FROM servicos WHERE nome='Pigmentação'").fetchone()[0] == 125050
    assert con.execute("SELECT preco_centavos FROM servicos WHERE id=1").fetchone()[0] == 4500
    assert con.execute("SELECT preco_centavos FROM agendamentos WHERE id=1").fetchone()[0] == 4000
    linha = con.execute("SELECT dias, abre FROM barbeiros WHERE id=1").fetchone()
    assert (linha["dias"], linha["abre"]) == ("1,2", "08:00")


def test_primeiro_acesso(banco_teste, monkeypatch):
    monkeypatch.setenv("CODIGO_PRIMEIRO_ACESSO", "codigo-secreto-1")
    app = criar_app({"BANCO": banco_teste, "TESTING": True})
    c = app.test_client()
    assert c.get("/primeiro-acesso").status_code == 200
    dados = {"nome": "Eliel", "telefone": "11911111111", "senha": SENHA}
    r = post(c, "/primeiro-acesso", {**dados, "codigo": "errado"})
    assert "incorreto" in r.get_data(as_text=True)
    assert post(c, "/primeiro-acesso", {**dados, "codigo": "codigo-secreto-1"}).status_code == 302
    assert c.get("/primeiro-acesso").status_code == 404  # some depois do primeiro cadastro
    assert barbeiro(app, "11911111111").get("/gerente/").status_code == 200
    monkeypatch.delenv("CODIGO_PRIMEIRO_ACESSO")
    assert criar_app({"BANCO": banco_teste}).test_client().get("/primeiro-acesso").status_code == 404


def test_telefone():
    assert normalizar_telefone("(11) 91234-5678") == "5511912345678"
    assert normalizar_telefone("+55 11 91234-5678") == "5511912345678"
    for ruim in ("123", "", "00000000000"):
        with pytest.raises(ErroDeRegra):
            normalizar_telefone(ruim)
