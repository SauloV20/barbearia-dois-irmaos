"""Liga o sistema: python iniciar.py"""
import logging
import os
import sys

from app import criar_app, lembretes
from app.config import carregar_env
from app.db import conectar

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    carregar_env()
    app = criar_app()
    con = conectar(app.config["BANCO"])
    sem_equipe = con.execute("SELECT COUNT(*) FROM barbeiros").fetchone()[0] == 0
    con.close()
    if sem_equipe:
        if sys.stdin.isatty():
            from gerenciar import criar_gerente
            print("\nPrimeiro acesso: vamos cadastrar o barbeiro gerente.\n")
            criar_gerente(app.config)
        else:
            print("Nenhum barbeiro cadastrado. Rode: python gerenciar.py criar-gerente")
    from waitress import serve
    host = os.environ.get("HOST", "127.0.0.1")
    porta = int(os.environ.get("PORT", "8000"))
    lembretes.iniciar(app.config)
    print(f"\nSistema no ar em http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{porta}")
    print("Barbeiros entram em /barbeiro/entrar. Ctrl+C para desligar.\n")
    serve(app, host=host, port=porta, threads=8)
