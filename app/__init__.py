"""Fábrica do aplicativo Flask."""
from datetime import timedelta

from flask import Flask, g, render_template, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

from . import seguranca, util
from .config import RAIZ, ler_config
from .db import conectar, preparar


def banco():
    if "con" not in g:
        from flask import current_app
        g.con = conectar(current_app.config["BANCO"])
    return g.con


def criar_app(extra: dict | None = None) -> Flask:
    app = Flask(__name__, static_folder=str(RAIZ / "public" / "static"), static_url_path="/static")
    app.config.update(ler_config())
    app.config.update(extra or {})
    preparar(app.config["BANCO"])
    app.config.update(
        SECRET_KEY=seguranca.chave_secreta(app.config["BANCO"]),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=app.config["HTTPS"],
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if app.config["ATRAS_DE_PROXY"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    app.jinja_env.filters.update(
        dinheiro=util.dinheiro, data_curta=util.data_curta, hora=util.hora,
        telefone=util.telefone_bonito,
    )
    app.jinja_env.globals["csrf"] = seguranca.token_csrf

    @app.before_request
    def antes():
        seguranca.carregar_usuario(banco())
        seguranca.conferir_csrf()

    @app.after_request
    def cabecalhos(resposta):
        resposta.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        resposta.headers["X-Content-Type-Options"] = "nosniff"
        resposta.headers["Referrer-Policy"] = "same-origin"
        if resposta.mimetype in ("text/html", "application/json"):
            resposta.headers["Cache-Control"] = "no-store"
        return resposta

    @app.teardown_appcontext
    def fechar(_erro):
        con = g.pop("con", None)
        if con is not None:
            con.close()

    @app.get("/sw.js")
    def service_worker():
        return send_from_directory(RAIZ / "public", "sw.js", max_age=0)

    def pagina_erro(erro):
        mensagens = {
            400: erro.description,
            401: "Entre para continuar.",
            403: "Você não tem permissão para ver esta página.",
            404: "Não encontramos o que você procurou.",
        }
        g.setdefault("tipo", None)
        g.setdefault("usuario", None)
        return render_template("erro.html", mensagem=mensagens.get(erro.code, "Algo deu errado.")), erro.code

    for codigo in (400, 401, 403, 404):
        app.register_error_handler(codigo, pagina_erro)

    from .rotas import barbeiro, cliente, conta, gerente, publico
    for modulo in (publico, cliente, barbeiro, gerente, conta):
        app.register_blueprint(modulo.bp)
    return app
