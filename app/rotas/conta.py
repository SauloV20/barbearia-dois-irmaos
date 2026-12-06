"""Conta do usuário: notificações push, recuperação de senha e LGPD."""
import hashlib
import secrets
from datetime import timedelta

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)

from .. import agenda, banco, push, seguranca
from ..db import transacao
from ..seguranca import exige
from ..util import ErroDeRegra, agora, dt, normalizar_telefone, txt

bp = Blueprint("conta", __name__)

VALIDADE_LINK = timedelta(hours=24)


# ---------------------------------------------------------------- push
@bp.get("/push/chave")
def push_chave():
    return jsonify(chave=push.chave_publica(banco()))


@bp.post("/push/inscrever")
def push_inscrever():
    if g.tipo is None:
        abort(401)
    try:
        push.inscrever(banco(), current_app.config, g.tipo, g.usuario["id"], request.get_json(silent=True) or {})
    except ValueError:
        abort(400, "Inscrição inválida.")
    return jsonify(ok=True)


@bp.post("/push/testar")
def push_testar():
    if g.tipo is None:
        abort(401)
    enviados = push.notificar(banco(), g.tipo, g.usuario["id"], "Notificações ligadas",
                              "Pronto! Os avisos vão chegar neste aparelho.", request.referrer or "/")
    return jsonify(enviados=enviados)


# ---------------------------------------------------------------- senha
def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def gerar_link(con, cfg, cliente_id: int) -> str:
    """Cria um link de uso único para o cliente definir uma senha nova."""
    token = secrets.token_urlsafe(32)
    momento = agora(cfg["FUSO"])
    with transacao(con):
        con.execute("UPDATE senha_tokens SET usado=1 WHERE cliente_id=? AND usado=0", (cliente_id,))
        con.execute(
            "INSERT INTO senha_tokens (cliente_id, token_hash, expira_em, criado_em) VALUES (?,?,?,?)",
            (cliente_id, _hash(token), txt(momento + VALIDADE_LINK), txt(momento)),
        )
        con.execute("UPDATE pedidos_senha SET atendido=1 WHERE cliente_id=?", (cliente_id,))
    return url_for("conta.nova_senha", token=token, _external=True)


@bp.route("/esqueci-senha", methods=["GET", "POST"])
def esqueci_senha():
    con, cfg = banco(), current_app.config
    gerente = con.execute(
        "SELECT telefone FROM barbeiros WHERE gerente=1 AND ativo=1 ORDER BY id LIMIT 1"
    ).fetchone()
    enviado = False
    if request.method == "POST":
        chave = f"senha|{request.remote_addr}"
        if seguranca.login_bloqueado(con, chave):
            flash("Muitos pedidos seguidos. Aguarde 15 minutos.", "erro")
        else:
            try:
                telefone = normalizar_telefone(request.form.get("telefone", ""))
            except ErroDeRegra as erro:
                flash(str(erro), "erro")
            else:
                seguranca.login_falhou(con, chave)  # conta como tentativa, para limitar abusos
                cliente = con.execute("SELECT id FROM clientes WHERE telefone=?", (telefone,)).fetchone()
                if cliente and not con.execute(
                    "SELECT 1 FROM pedidos_senha WHERE cliente_id=? AND atendido=0", (cliente["id"],)
                ).fetchone():
                    con.execute("INSERT INTO pedidos_senha (cliente_id, criado_em) VALUES (?,?)",
                                (cliente["id"], txt(agora(cfg["FUSO"]))))
                enviado = True  # mesma resposta com ou sem cadastro
    return render_template("esqueci_senha.html", enviado=enviado,
                           telefone_loja=gerente["telefone"] if gerente else None)


def _token_valido(con, cfg, token: str):
    linha = con.execute(
        "SELECT * FROM senha_tokens WHERE token_hash=? AND usado=0", (_hash(token),)
    ).fetchone()
    if not linha or dt(linha["expira_em"]) < agora(cfg["FUSO"]):
        return None
    return linha


@bp.route("/nova-senha/<token>", methods=["GET", "POST"])
def nova_senha(token):
    con, cfg = banco(), current_app.config
    linha = _token_valido(con, cfg, token)
    if not linha:
        return render_template("nova_senha.html", invalido=True)
    if request.method == "POST":
        try:
            nova = seguranca.criar_hash(request.form.get("senha", ""), 6)
            with transacao(con):
                if not con.execute("UPDATE senha_tokens SET usado=1 WHERE id=? AND usado=0",
                                   (linha["id"],)).rowcount:
                    raise ErroDeRegra("Este link já foi usado.")
                con.execute("UPDATE clientes SET senha_hash=?, sessao_versao=sessao_versao+1 WHERE id=?",
                            (nova, linha["cliente_id"]))
            session.clear()
            flash("Senha nova salva. Entre com seu WhatsApp e a nova senha.", "ok")
            return redirect(url_for("publico.entrar"))
        except ErroDeRegra as erro:
            flash(str(erro), "erro")
    return render_template("nova_senha.html", invalido=False)


# ---------------------------------------------------------------- LGPD
@bp.get("/privacidade")
def privacidade():
    return render_template("privacidade.html")


@bp.post("/minha-conta/excluir")
@exige("cliente")
def excluir_conta():
    con, cfg, eu = banco(), current_app.config, g.usuario
    if not seguranca.senha_confere(eu, request.form.get("senha", "")):
        flash("Senha incorreta. A conta não foi excluída.", "erro")
        return redirect(url_for("cliente.meus_horarios"))
    momento = txt(agora(cfg["FUSO"]))
    futuros = con.execute(
        "SELECT id FROM agendamentos WHERE cliente_id=? AND status='confirmado' AND inicio>?",
        (eu["id"], momento),
    ).fetchall()
    for ag in futuros:  # libera os horários e avisa o barbeiro
        try:
            agenda.cancelar_pelo_cliente(con, {**cfg, "CANCELAMENTO_ATE_MIN": -10**6}, eu["id"], ag["id"])
        except ErroDeRegra:
            pass
    with transacao(con):
        # Os atendimentos passados ficam (são o histórico financeiro da barbearia),
        # mas sem nada que identifique a pessoa.
        con.execute(
            "UPDATE clientes SET nome='Cliente removido', telefone=?, senha_hash=?, "
            "sessao_versao=sessao_versao+1, aceite_privacidade_em=NULL WHERE id=?",
            (f"removido-{eu['id']}", "!" + secrets.token_hex(16), eu["id"]),
        )
        con.execute("UPDATE agendamentos SET observacao='' WHERE cliente_id=?", (eu["id"],))
        push.remover_do_usuario(con, "cliente", eu["id"])
        con.execute("DELETE FROM senha_tokens WHERE cliente_id=?", (eu["id"],))
        con.execute("DELETE FROM pedidos_senha WHERE cliente_id=?", (eu["id"],))
    session.clear()
    flash("Sua conta e seus dados pessoais foram excluídos.", "ok")
    return redirect(url_for("publico.inicio"))
