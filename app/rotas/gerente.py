"""Área do gerente: equipe, serviços e clientes. Não dá acesso a painéis alheios."""
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for

from .. import banco, seguranca
from ..cadastros import criar_barbeiro
from ..seguranca import exige
from ..util import ErroDeRegra, ler_preco, normalizar_telefone

bp = Blueprint("gerente", __name__, url_prefix="/gerente")


def voltar():
    return redirect(url_for("gerente.inicio"))


@bp.get("/")
@exige("barbeiro", gerente=True)
def inicio():
    con = banco()
    busca = request.args.get("q", "").strip()[:40]
    return render_template(
        "gerente.html",
        barbeiros=con.execute("SELECT id, nome, telefone, ativo, gerente FROM barbeiros ORDER BY id").fetchall(),
        servicos=con.execute("SELECT * FROM servicos ORDER BY id").fetchall(),
        clientes=con.execute(
            "SELECT id, nome, telefone FROM clientes WHERE (LOWER(nome) LIKE LOWER(?) OR telefone LIKE ?) "
            "AND telefone NOT LIKE 'removido-%' ORDER BY id DESC LIMIT 30",
            (f"%{busca}%", f"%{busca}%"),
        ).fetchall(),
        total_clientes=con.execute("SELECT COUNT(*) FROM clientes WHERE telefone NOT LIKE 'removido-%'").fetchone()[0],
        pedidos=con.execute(
            "SELECT p.id, p.criado_em, c.id AS cliente_id, c.nome, c.telefone FROM pedidos_senha p "
            "JOIN clientes c ON c.id = p.cliente_id WHERE p.atendido=0 ORDER BY p.id"
        ).fetchall(),
        busca=busca,
    )


@bp.post("/barbeiros")
@exige("barbeiro", gerente=True)
def novo_barbeiro():
    try:
        f = request.form
        criar_barbeiro(banco(), current_app.config, f.get("nome", ""), f.get("telefone", ""), f.get("senha", ""))
        flash("Barbeiro cadastrado. Peça para ele trocar a senha no primeiro acesso.", "ok")
    except ErroDeRegra as erro:
        flash(str(erro), "erro")
    return voltar()


@bp.post("/barbeiros/<int:barbeiro_id>")
@exige("barbeiro", gerente=True)
def editar_barbeiro(barbeiro_id):
    con = banco()
    if not con.execute("SELECT 1 FROM barbeiros WHERE id=?", (barbeiro_id,)).fetchone():
        abort(404)
    acao = request.form.get("acao")
    try:
        if acao == "agenda":
            con.execute("UPDATE barbeiros SET ativo = 1 - ativo WHERE id=?", (barbeiro_id,))
        elif acao == "telefone":
            numero = normalizar_telefone(request.form.get("telefone", ""))
            if con.execute("SELECT 1 FROM barbeiros WHERE telefone=? AND id<>?", (numero, barbeiro_id)).fetchone():
                raise ErroDeRegra("Outro barbeiro já usa esse número.")
            con.execute("UPDATE barbeiros SET telefone=? WHERE id=?", (numero, barbeiro_id))
        elif acao == "senha":
            _redefinir("barbeiros", barbeiro_id, 8)
        else:
            abort(400, "Ação inválida.")
        flash("Alteração salva.", "ok")
    except ErroDeRegra as erro:
        flash(str(erro), "erro")
    return voltar()


def _redefinir(tabela: str, ident: int, minimo: int):
    novo = seguranca.criar_hash(request.form.get("senha", ""), minimo)
    feito = banco().execute(
        f"UPDATE {tabela} SET senha_hash=?, sessao_versao=sessao_versao+1 WHERE id=?", (novo, ident)
    )
    if feito.rowcount == 0:
        abort(404)


@bp.post("/clientes/<int:cliente_id>/link-senha")
@exige("barbeiro", gerente=True)
def link_senha(cliente_id):
    """Gera um link de uso único; o próprio cliente escolhe a senha nova."""
    from .. import whatsapp
    from .conta import VALIDADE_LINK, gerar_link

    con = banco()
    cliente = con.execute(
        "SELECT id, nome, telefone FROM clientes WHERE id=? AND telefone NOT LIKE 'removido-%'", (cliente_id,)
    ).fetchone() or abort(404)
    link = gerar_link(con, current_app.config, cliente_id)
    horas = int(VALIDADE_LINK.total_seconds() // 3600)
    mensagem = (f"Olá, {cliente['nome']}! Para criar uma senha nova no app da "
                f"{current_app.config['NOME_BARBEARIA']}, abra este link (vale por {horas} h e só uma vez):\n{link}")
    return render_template("link_senha.html", cliente=cliente, link=link, horas=horas,
                           link_whatsapp=whatsapp.link(cliente["telefone"], mensagem))


@bp.post("/pedidos-senha/<int:pedido_id>/descartar")
@exige("barbeiro", gerente=True)
def descartar_pedido(pedido_id):
    banco().execute("UPDATE pedidos_senha SET atendido=1 WHERE id=?", (pedido_id,))
    return voltar()


@bp.post("/servicos")
@bp.post("/servicos/<int:servico_id>")
@exige("barbeiro", gerente=True)
def salvar_servico(servico_id=None):
    con, f = banco(), request.form
    try:
        nome = " ".join(f.get("nome", "").split())
        duracao = f.get("duracao", type=int)
        if not 2 <= len(nome) <= 40:
            raise ErroDeRegra("Informe o nome do serviço.")
        if duracao not in (30, 60, 90, 120):
            raise ErroDeRegra("Duração inválida.")
        preco = ler_preco(f.get("preco", ""))
        if con.execute("SELECT 1 FROM servicos WHERE nome=? AND id<>?", (nome, servico_id or 0)).fetchone():
            raise ErroDeRegra("Já existe um serviço com esse nome.")
        if servico_id is None:
            con.execute("INSERT INTO servicos (nome, duracao_min, preco_centavos) VALUES (?,?,?)", (nome, duracao, preco))
        else:
            feito = con.execute(
                "UPDATE servicos SET nome=?, duracao_min=?, preco_centavos=?, ativo=? WHERE id=?",
                (nome, duracao, preco, int(f.get("ativo") == "1"), servico_id),
            )
            if feito.rowcount == 0:
                abort(404)
        flash("Serviço salvo.", "ok")
    except ErroDeRegra as erro:
        flash(str(erro), "erro")
    return voltar()
