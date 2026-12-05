"""Painel privado do barbeiro.

Nenhuma rota recebe o id do barbeiro: tudo vem da sessão. Assim não existe
endereço que um barbeiro possa alterar para ver o painel de outro.
"""
from datetime import date, timedelta

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for

from .. import agenda, banco, seguranca, whatsapp
from ..db import transacao
from ..seguranca import exige
from ..util import DIAS_SEMANA, ErroDeRegra, agora, data_curta, txt
from .publico import tentar_login

bp = Blueprint("barbeiro", __name__, url_prefix="/barbeiro")


@bp.route("/entrar", methods=["GET", "POST"])
def entrar():
    if request.method == "POST" and tentar_login("barbeiro"):
        return redirect(url_for("barbeiro.painel"))
    return render_template("entrar.html", barbeiro=True)


def dia_pedido() -> date:
    try:
        return date.fromisoformat(request.args.get("data", ""))
    except ValueError:
        return agora(current_app.config["FUSO"]).date()


def dados_agenda(dia: date) -> dict:
    con, cfg, eu = banco(), current_app.config, g.usuario["id"]
    momento = agora(cfg["FUSO"])
    inicio, fim = f"{dia} 00:00", f"{dia + timedelta(days=1)} 00:00"
    itens = []
    for a in con.execute(
        f"{agenda.SELECAO} WHERE a.barbeiro_id=? AND a.inicio>=? AND a.inicio<? ORDER BY a.inicio",
        (eu, inicio, fim),
    ):
        montar = whatsapp.msg_cancelado_pelo_barbeiro if a["status"] == "cancelado" else whatsapp.msg_lembrete_cliente
        itens.append({
            **dict(a),
            "tipo": "cliente",
            "comecou": a["inicio"] <= txt(momento),
            "link": whatsapp.link(a["cliente_telefone"], montar(cfg["NOME_BARBEARIA"], a)),
        })
    for b in con.execute(
        "SELECT * FROM bloqueios WHERE barbeiro_id=? AND inicio>=? AND inicio<?", (eu, inicio, fim)
    ):
        itens.append({**dict(b), "tipo": "bloqueio"})
    itens.sort(key=lambda i: i["inicio"])
    return {
        "dia": dia, "dia_texto": data_curta(f"{dia} 00:00"), "itens": itens,
        "anterior": dia - timedelta(days=1), "seguinte": dia + timedelta(days=1),
        "hoje": momento.date(),
    }


def resumo() -> dict:
    con, eu = banco(), g.usuario["id"]
    momento = agora(current_app.config["FUSO"])
    hoje = momento.date()
    mes = f"{hoje:%Y-%m}-01 00:00"

    def um(sql, *args):
        return con.execute(sql, args).fetchone()[0]

    base = "FROM agendamentos WHERE barbeiro_id=?"
    semana = []
    for i in range(7):
        d = hoje + timedelta(days=i)
        n = um(f"SELECT COUNT(*) {base} AND status IN ('confirmado','concluido') AND inicio>=? AND inicio<?",
               eu, f"{d} 00:00", f"{d + timedelta(days=1)} 00:00")
        semana.append({"data": d.isoformat(), "rotulo": DIAS_SEMANA[d.weekday()], "total": n})
    return {
        "hoje": semana[0]["total"],
        "a_atender": um(f"SELECT COUNT(*) {base} AND status='confirmado' AND inicio>?", eu, txt(momento)),
        "pendentes": um(f"SELECT COUNT(*) {base} AND status='confirmado' AND fim<=?", eu, txt(momento)),
        "faturado": um(f"SELECT COALESCE(SUM(preco_centavos),0) {base} AND status='concluido' AND inicio>=?", eu, mes),
        "faltas": um(f"SELECT COUNT(*) {base} AND status='faltou' AND inicio>=?", eu, mes),
        "semana": semana,
        "maior": max(1, *(s["total"] for s in semana)),
        "proximo": con.execute(
            f"{agenda.SELECAO} WHERE a.barbeiro_id=? AND a.status='confirmado' AND a.fim>? ORDER BY a.inicio LIMIT 1",
            (eu, txt(momento)),
        ).fetchone(),
        "atrasados": con.execute(
            f"{agenda.SELECAO} WHERE a.barbeiro_id=? AND a.status='confirmado' AND a.fim<=? ORDER BY a.inicio LIMIT 10",
            (eu, txt(momento)),
        ).fetchall(),
    }


def checar_lembretes():
    """Sem servidor fixo (Vercel), os lembretes são gerados quando o painel consulta."""
    con, cfg = banco(), current_app.config
    agenda.gerar_lembretes(con, cfg, g.usuario["id"])
    whatsapp.processar_fila(con, cfg)


@bp.get("/painel")
@exige("barbeiro")
def painel():
    checar_lembretes()
    avisos = banco().execute(
        "SELECT * FROM avisos WHERE barbeiro_id=? ORDER BY id DESC LIMIT 8", (g.usuario["id"],)
    ).fetchall()
    return render_template(
        "painel.html", avisos=avisos, ultimo=avisos[0]["id"] if avisos else 0,
        resumo=resumo(), **dados_agenda(dia_pedido()),
    )


@bp.get("/painel/conteudo")
@exige("barbeiro")
def conteudo():
    """Trecho atualizado do painel, usado quando chega um aviso novo."""
    return render_template("_painel_conteudo.html", resumo=resumo(), **dados_agenda(dia_pedido()))


@bp.get("/api/avisos")
@exige("barbeiro")
def api_avisos():
    checar_lembretes()
    depois = request.args.get("depois", 0, type=int)
    linhas = banco().execute(
        "SELECT id, tipo, texto FROM avisos WHERE barbeiro_id=? AND id>? ORDER BY id LIMIT 20",
        (g.usuario["id"], depois),
    ).fetchall()
    return jsonify(avisos=[dict(l) for l in linhas])


@bp.post("/agendamento/<int:agendamento_id>/<acao>")
@exige("barbeiro")
def acao(agendamento_id, acao):
    try:
        if not agenda.mudar_status(banco(), current_app.config, g.usuario["id"], agendamento_id, acao):
            abort(404)
    except ErroDeRegra as erro:
        flash(str(erro), "erro")
    else:
        textos = {"concluido": "Atendimento concluído.", "faltou": "Falta registrada.",
                  "cancelado": "Cancelado. Use o botão do WhatsApp para avisar o cliente."}
        flash(textos[acao], "ok")
    return redirect(url_for("barbeiro.painel", data=request.form.get("data") or None))


@bp.get("/ajustes")
@exige("barbeiro")
def ajustes():
    momento = agora(current_app.config["FUSO"])
    return render_template(
        "ajustes.html",
        eu=g.usuario,
        dias_marcados=g.usuario["dias"].split(","),
        dias=list(enumerate(DIAS_SEMANA, start=1)),
        horas=[f"{h:02d}:{m:02d}" for h in range(6, 24) for m in (0, 30)],
        hoje=momento.date(),
        bloqueios=banco().execute(
            "SELECT * FROM bloqueios WHERE barbeiro_id=? AND fim>? ORDER BY inicio",
            (g.usuario["id"], txt(momento)),
        ).fetchall(),
    )


def _hora_valida(valor: str) -> str:
    partes = valor.split(":")
    if len(partes) != 2 or not all(p.isdigit() and len(p) == 2 for p in partes) \
            or int(partes[0]) > 23 or partes[1] not in ("00", "30"):
        raise ErroDeRegra("Use horários de 30 em 30 minutos.")
    return valor


@bp.post("/ajustes/expediente")
@exige("barbeiro")
def expediente():
    try:
        abre, fecha, pi, pf = (_hora_valida(request.form.get(c, ""))
                               for c in ("abre", "fecha", "pausa_inicio", "pausa_fim"))
        if abre >= fecha or pi > pf:
            raise ErroDeRegra("Confira a ordem dos horários.")
        dias = sorted({d for d in request.form.getlist("dias") if d in "1234567" and len(d) == 1})
        lembrete = request.form.get("lembrete_min", type=int)
        if lembrete not in (5, 10, 15, 30, 60):
            raise ErroDeRegra("Antecedência de lembrete inválida.")
        banco().execute(
            "UPDATE barbeiros SET abre=?, fecha=?, pausa_inicio=?, pausa_fim=?, dias=?, lembrete_min=? WHERE id=?",
            (abre, fecha, pi, pf, ",".join(dias), lembrete, g.usuario["id"]),
        )
        flash("Expediente salvo. Horários já marcados continuam valendo.", "ok")
    except ErroDeRegra as erro:
        flash(str(erro), "erro")
    return redirect(url_for("barbeiro.ajustes"))


@bp.post("/ajustes/bloquear")
@exige("barbeiro")
def bloquear():
    try:
        try:
            dia = date.fromisoformat(request.form.get("data", ""))
        except ValueError:
            raise ErroDeRegra("Data inválida.") from None
        agenda.bloquear(
            banco(), current_app.config, g.usuario["id"], dia,
            _hora_valida(request.form.get("de", "")), _hora_valida(request.form.get("ate", "")),
            request.form.get("motivo", ""),
        )
        flash("Período bloqueado.", "ok")
    except ErroDeRegra as erro:
        flash(str(erro), "erro")
    return redirect(url_for("barbeiro.ajustes"))


@bp.post("/ajustes/bloqueio/<int:bloqueio_id>/remover")
@exige("barbeiro")
def remover_bloqueio(bloqueio_id):
    feito = banco().execute(
        "DELETE FROM bloqueios WHERE id=? AND barbeiro_id=?", (bloqueio_id, g.usuario["id"])
    )
    if feito.rowcount == 0:
        abort(404)
    flash("Bloqueio removido.", "ok")
    return redirect(url_for("barbeiro.ajustes"))


@bp.post("/ajustes/senha")
@exige("barbeiro")
def senha():
    try:
        if not seguranca.senha_confere(g.usuario, request.form.get("atual", "")):
            raise ErroDeRegra("A senha atual não confere.")
        nova = seguranca.criar_hash(request.form.get("nova", ""), 8)
        con = banco()
        with transacao(con):
            con.execute(
                "UPDATE barbeiros SET senha_hash=?, sessao_versao=sessao_versao+1 WHERE id=?",
                (nova, g.usuario["id"]),
            )
        seguranca.entrar("barbeiro", con.execute("SELECT * FROM barbeiros WHERE id=?", (g.usuario["id"],)).fetchone())
        flash("Senha alterada.", "ok")
    except ErroDeRegra as erro:
        flash(str(erro), "erro")
    return redirect(url_for("barbeiro.ajustes"))
