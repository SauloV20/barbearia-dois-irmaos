"""Comandos de manutenção.

    python gerenciar.py criar-gerente   cadastra um barbeiro com acesso de gerente
    python gerenciar.py backup          copia o banco para dados/backups/
    python gerenciar.py demo            cria dados de demonstração em dados/demo.db
"""
import getpass
import secrets
import sqlite3
import sys
from pathlib import Path

from app.cadastros import criar_barbeiro
from app.config import RAIZ, carregar_env, ler_config
from app.db import conectar, preparar
from app.util import ErroDeRegra, agora


def criar_gerente(cfg):
    preparar(cfg["BANCO"])
    con = conectar(cfg["BANCO"])
    try:
        while True:
            try:
                nome = input("Nome: ")
                telefone = input("WhatsApp com DDD: ")
                senha = getpass.getpass("Senha (mínimo 8, não aparece enquanto digita): ")
                if senha != getpass.getpass("Repita a senha: "):
                    raise ErroDeRegra("As senhas não conferem.")
                criar_barbeiro(con, cfg, nome, telefone, senha, gerente=True)
                print("Gerente cadastrado.")
                return
            except ErroDeRegra as erro:
                print(f"> {erro}\n")
    finally:
        con.close()


def backup(cfg):
    if cfg["BANCO"].startswith(("postgres://", "postgresql://")):
        sys.exit("No Postgres da nuvem o backup é feito pelo painel do provedor (Neon/Supabase).")
    destino = Path(cfg["BANCO"]).parent / "backups" / f"barbearia-{agora(cfg['FUSO']):%Y%m%d-%H%M}.db"
    destino.parent.mkdir(parents=True, exist_ok=True)
    origem, copia = sqlite3.connect(cfg["BANCO"]), sqlite3.connect(destino)
    with copia:
        origem.backup(copia)
    origem.close()
    copia.close()
    print(f"Backup salvo em {destino}")


def demo(cfg):
    cfg = {**cfg, "BANCO": str(RAIZ / "dados" / "demo.db")}
    preparar(cfg["BANCO"])
    con = conectar(cfg["BANCO"])
    if con.execute("SELECT COUNT(*) FROM barbeiros").fetchone()[0]:
        sys.exit("A demonstração já existe. Apague dados/demo.db para recriar.")
    for nome, telefone, gerente in (("Irmão Um", "11900000001", True), ("Irmão Dois", "11900000002", False)):
        senha = secrets.token_urlsafe(9)
        criar_barbeiro(con, cfg, nome, telefone, senha, gerente)
        print(f"{nome}: telefone {telefone}  senha {senha}")
    con.close()
    print('\nPara usar: defina BANCO=dados/demo.db no arquivo .env e rode "python iniciar.py".')


if __name__ == "__main__":
    carregar_env()
    comandos = {"criar-gerente": criar_gerente, "backup": backup, "demo": demo}
    if len(sys.argv) != 2 or sys.argv[1] not in comandos:
        sys.exit(__doc__)
    comandos[sys.argv[1]](ler_config())
