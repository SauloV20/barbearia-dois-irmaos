"""Sessão, permissões, CSRF e limite de tentativas de login."""
import hmac
import secrets
import time
from functools import wraps
from pathlib import Path

from flask import abort, flash, g, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .util import ErroDeRegra

TABELAS = {"cliente": "clientes", "barbeiro": "barbeiros"}
_HASH_FALSO = generate_password_hash("senha-que-ninguem-usa")


def chave_secreta(banco: str) -> str:
    """SECRET_KEY do ambiente (obrigatória na nuvem) ou arquivo ao lado do banco local."""
    import os

    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    if banco.startswith(("postgres://", "postgresql://")):
        raise RuntimeError("Defina a variável de ambiente SECRET_KEY.")
    arquivo = Path(banco).parent / "chave-secreta"
    if not arquivo.exists():
        arquivo.write_text(secrets.token_hex(32))
        try:
            arquivo.chmod(0o600)
        except OSError:
            pass
    return arquivo.read_text().strip()


def criar_hash(senha: str, minimo: int) -> str:
    if len(senha) < minimo or len(senha) > 128:
        raise ErroDeRegra(f"A senha precisa ter pelo menos {minimo} caracteres.")
    return generate_password_hash(senha)


def senha_confere(usuario, senha: str) -> bool:
    # Calcula o hash mesmo sem usuário, para o tempo de resposta não revelar cadastros.
    ok = check_password_hash(usuario["senha_hash"] if usuario else _HASH_FALSO, senha[:128])
    return bool(usuario) and ok


# Limite de tentativas de login, guardado no banco (funciona com vários servidores).
MAX_FALHAS, JANELA = 5, 15 * 60


def login_bloqueado(con, chave: str) -> bool:
    corte = int(time.time()) - JANELA
    return con.execute(
        "SELECT COUNT(*) FROM login_falhas WHERE chave=? AND momento>?", (chave, corte)
    ).fetchone()[0] >= MAX_FALHAS


def login_falhou(con, chave: str) -> None:
    agora_s = int(time.time())
    con.execute("DELETE FROM login_falhas WHERE momento<?", (agora_s - JANELA,))
    con.execute("INSERT INTO login_falhas (chave, momento) VALUES (?,?)", (chave, agora_s))


def login_limpar(con, chave: str) -> None:
    con.execute("DELETE FROM login_falhas WHERE chave=?", (chave,))


def entrar(tipo: str, usuario) -> None:
    session.clear()
    session.permanent = True
    session.update(tipo=tipo, uid=usuario["id"], v=usuario["sessao_versao"])


def carregar_usuario(con) -> None:
    g.tipo, g.usuario = None, None
    tipo = session.get("tipo")
    if tipo not in TABELAS:
        return
    linha = con.execute(f"SELECT * FROM {TABELAS[tipo]} WHERE id=?", (session.get("uid"),)).fetchone()
    if linha and linha["sessao_versao"] == session.get("v"):
        g.tipo, g.usuario = tipo, linha
    else:
        session.clear()


def exige(tipo: str, gerente: bool = False):
    def decorador(funcao):
        @wraps(funcao)
        def interna(*args, **kwargs):
            if g.tipo is None:
                if request.path.startswith("/barbeiro/api/"):
                    abort(401)
                flash("Entre para continuar.", "info")
                rota = "publico.entrar" if tipo == "cliente" else "barbeiro.entrar"
                return redirect(url_for(rota))
            if g.tipo != tipo or (gerente and not g.usuario["gerente"]):
                abort(403)
            return funcao(*args, **kwargs)
        return interna
    return decorador


def token_csrf() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


def conferir_csrf() -> None:
    if request.method == "POST":
        enviado = request.form.get("csrf") or request.headers.get("X-CSRF-Token", "")
        esperado = session.get("csrf", "")
        if not esperado or not hmac.compare_digest(enviado.encode(), esperado.encode()):
            abort(400, "Formulário expirado. Volte, atualize a página e tente de novo.")
