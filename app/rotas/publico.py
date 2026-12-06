"""Página inicial, cadastro e login do cliente."""
from pathlib import Path

from markupsafe import Markup
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for

from .. import banco, seguranca
from ..util import ErroDeRegra, agora, normalizar_telefone, txt

bp = Blueprint("publico", __name__)


@bp.get("/")
def inicio():
    con = banco()
    return render_template(
        "inicio.html",
        servicos=con.execute("SELECT * FROM servicos WHERE ativo=1 ORDER BY id").fetchall(),
        barbeiros=con.execute("SELECT id, nome FROM barbeiros WHERE ativo=1 ORDER BY id").fetchall(),
    )


@bp.route("/cadastro", methods=["GET", "POST"])
def cadastro():
    if request.method == "POST":
        try:
            nome = " ".join(request.form.get("nome", "").split())
            if not 2 <= len(nome) <= 60:
                raise ErroDeRegra("Informe seu nome.")
            telefone = normalizar_telefone(request.form.get("telefone", ""))
            senha = seguranca.criar_hash(request.form.get("senha", ""), 6)
            if request.form.get("aceite") != "1":
                raise ErroDeRegra("Para criar a conta, aceite a Política de Privacidade.")
            con = banco()
            criado = con.execute(
                "INSERT INTO clientes (nome, telefone, senha_hash, criado_em, aceite_privacidade_em) "
                "VALUES (?,?,?,?,?) ON CONFLICT (telefone) DO NOTHING RETURNING id",
                (nome, telefone, senha, *[txt(agora(current_app.config["FUSO"]))] * 2),
            ).fetchone()
            if criado is None:
                raise ErroDeRegra("Esse telefone já tem cadastro. Use a tela Entrar.")
            novo = con.execute("SELECT * FROM clientes WHERE id=?", (criado[0],)).fetchone()
            seguranca.entrar("cliente", novo)
            flash("Cadastro feito. Agora é só escolher o horário.", "ok")
            return redirect(url_for("cliente.agendar"))
        except ErroDeRegra as erro:
            flash(str(erro), "erro")
    return render_template("cadastro.html")


def tentar_login(tipo: str):
    """Login compartilhado por clientes e barbeiros. Devolve True se entrou."""
    con = banco()
    try:
        telefone = normalizar_telefone(request.form.get("telefone", ""))
    except ErroDeRegra as erro:
        flash(str(erro), "erro")
        return False
    chave = f"{tipo}|{telefone}|{request.remote_addr}"
    if seguranca.login_bloqueado(con, chave):
        flash("Muitas tentativas. Aguarde 15 minutos.", "erro")
        return False
    usuario = con.execute(
        f"SELECT * FROM {seguranca.TABELAS[tipo]} WHERE telefone=?", (telefone,)
    ).fetchone()
    if not seguranca.senha_confere(usuario, request.form.get("senha", "")):
        seguranca.login_falhou(con, chave)
        flash("Telefone ou senha incorretos.", "erro")
        return False
    seguranca.login_limpar(con, chave)
    seguranca.entrar(tipo, usuario)
    return True


@bp.route("/entrar", methods=["GET", "POST"])
def entrar():
    if request.method == "POST" and tentar_login("cliente"):
        return redirect(url_for("cliente.agendar"))
    return render_template("entrar.html", barbeiro=False)


@bp.post("/sair")
def sair():
    session.clear()
    return redirect(url_for("publico.inicio"))


@bp.get("/placa")
def placa():
    """Plaquinha para imprimir com QR Code do endereço atual do site."""
    import qrcode
    import qrcode.image.svg

    url = request.url_root
    local = request.host.split(":")[0] in ("localhost", "127.0.0.1")
    arquivo = Path(current_app.config["BANCO"]).parent / "link-online.txt"
    if local and arquivo.exists():
        url, local = arquivo.read_text(encoding="utf-8").strip() + "/", False
    svg = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, border=2).to_string(encoding="unicode")
    return render_template("placa.html", svg=Markup(svg), url=url, local=local)


@bp.route("/primeiro-acesso", methods=["GET", "POST"])
def primeiro_acesso():
    """Cadastra o primeiro gerente pela web (útil na nuvem, onde não há terminal).

    Só existe enquanto não houver nenhum barbeiro e exige o código definido na
    variável CODIGO_PRIMEIRO_ACESSO.
    """
    import hmac

    from ..cadastros import criar_barbeiro
    from ..db import transacao

    codigo = current_app.config["CODIGO_PRIMEIRO_ACESSO"]
    con = banco()
    if not codigo or con.execute("SELECT COUNT(*) FROM barbeiros").fetchone()[0]:
        abort(404)
    if request.method == "POST":
        try:
            if not hmac.compare_digest(request.form.get("codigo", "").encode(), codigo.encode()):
                raise ErroDeRegra("Código de primeiro acesso incorreto.")
            with transacao(con):
                if con.execute("SELECT COUNT(*) FROM barbeiros").fetchone()[0]:
                    abort(404)
                f = request.form
                criar_barbeiro(con, current_app.config, f.get("nome", ""), f.get("telefone", ""),
                               f.get("senha", ""), gerente=True)
            flash("Gerente cadastrado. Entre com seu WhatsApp e senha.", "ok")
            return redirect(url_for("barbeiro.entrar"))
        except ErroDeRegra as erro:
            flash(str(erro), "erro")
    return render_template("primeiro_acesso.html")
