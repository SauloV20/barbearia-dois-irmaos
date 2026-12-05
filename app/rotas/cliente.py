"""Área do cliente."""
from datetime import date, timedelta

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for

from .. import agenda, banco, whatsapp
from ..seguranca import exige
from ..util import DIAS_SEMANA, ErroDeRegra, agora, dt, txt

bp = Blueprint("cliente", __name__)


@bp.get("/agendar")
@exige("cliente")
def agendar():
    con, cfg = banco(), current_app.config
    hoje = agora(cfg["FUSO"]).date()
    dias = []
    for i in range(cfg["DIAS_A_FRENTE"] + 1):
        d = hoje + timedelta(days=i)
        dias.append({"iso": d.isoformat(), "semana": DIAS_SEMANA[d.weekday()], "dia": f"{d:%d/%m}"})
    return render_template(
        "agendar.html",
        dias=dias,
        servicos=con.execute("SELECT * FROM servicos WHERE ativo=1 ORDER BY id").fetchall(),
        barbeiros=con.execute("SELECT id, nome FROM barbeiros WHERE ativo=1 ORDER BY id").fetchall(),
    )


@bp.get("/api/horarios")
@exige("cliente")
def api_horarios():
    con = banco()
    barbeiro = con.execute("SELECT * FROM barbeiros WHERE id=?", (request.args.get("barbeiro", type=int),)).fetchone()
    servico = con.execute("SELECT * FROM servicos WHERE id=?", (request.args.get("servico", type=int),)).fetchone()
    try:
        dia = date.fromisoformat(request.args.get("data", ""))
    except ValueError:
        abort(400, "Data inválida.")
    if not barbeiro or not servico:
        abort(404)
    # Só horários livres: nunca expomos quem ocupou os demais.
    return jsonify(horarios=agenda.horarios_livres(con, current_app.config, barbeiro, servico, dia))


@bp.post("/agendar")
@exige("cliente")
def confirmar():
    try:
        novo = agenda.reservar(
            banco(), current_app.config, g.usuario["id"],
            request.form.get("barbeiro", type=int), request.form.get("servico", type=int),
            f"{request.form.get('data', '')} {request.form.get('hora', '')}",
            request.form.get("observacao", ""),
        )
    except ErroDeRegra as erro:
        flash(str(erro), "erro")
        return redirect(url_for("cliente.agendar"))
    whatsapp.processar_fila(banco(), current_app.config)
    return redirect(url_for("cliente.confirmado", agendamento_id=novo))


@bp.get("/agendamento/<int:agendamento_id>")
@exige("cliente")
def confirmado(agendamento_id):
    ag = agenda.buscar(banco(), agendamento_id, cliente_id=g.usuario["id"]) or abort(404)
    cfg = current_app.config
    cancelado = ag["status"] == "cancelado"
    mensagem = whatsapp.msg_cancelamento(ag) if cancelado else whatsapp.msg_pedido(cfg["NOME_BARBEARIA"], ag)
    return render_template(
        "confirmado.html", ag=ag, cancelado=cancelado,
        link_whatsapp=whatsapp.link(ag["barbeiro_telefone"], mensagem),
        automatico=whatsapp.api_ativa(cfg),
    )


@bp.get("/meus-horarios")
@exige("cliente")
def meus_horarios():
    con, cfg = banco(), current_app.config
    momento = agora(cfg["FUSO"])
    todos = con.execute(
        f"{agenda.SELECAO} WHERE a.cliente_id=? ORDER BY a.inicio DESC LIMIT 50", (g.usuario["id"],)
    ).fetchall()
    proximos = [a for a in reversed(todos) if a["status"] == "confirmado" and a["fim"] > txt(momento)]
    ids = {a["id"] for a in proximos}
    limite = txt(momento + timedelta(minutes=cfg["CANCELAMENTO_ATE_MIN"]))
    return render_template(
        "meus_horarios.html", proximos=proximos,
        anteriores=[a for a in todos if a["id"] not in ids], limite=limite,
        links={a["id"]: whatsapp.link(a["barbeiro_telefone"], whatsapp.msg_pedido(cfg["NOME_BARBEARIA"], a))
               for a in proximos},
    )


@bp.post("/agendamento/<int:agendamento_id>/cancelar")
@exige("cliente")
def cancelar(agendamento_id):
    agenda.buscar(banco(), agendamento_id, cliente_id=g.usuario["id"]) or abort(404)
    try:
        agenda.cancelar_pelo_cliente(banco(), current_app.config, g.usuario["id"], agendamento_id)
    except ErroDeRegra as erro:
        flash(str(erro), "erro")
        return redirect(url_for("cliente.meus_horarios"))
    flash("Horário cancelado. Avise o barbeiro pelo botão abaixo.", "ok")
    return redirect(url_for("cliente.confirmado", agendamento_id=agendamento_id))
