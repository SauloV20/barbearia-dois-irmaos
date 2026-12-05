"""Modo de teste: banco separado (dados/demo.db), só neste computador."""
import os
import secrets
import runpy
import threading
import webbrowser
from pathlib import Path

from app.cadastros import criar_barbeiro
from app.config import RAIZ, ler_config
from app.db import conectar, preparar

os.environ.update(BANCO=str(RAIZ / "dados" / "demo.db"), HOST="127.0.0.1", PORT="8000",
                  WHATSAPP_TOKEN="", WHATSAPP_PHONE_ID="")
os.environ.setdefault("HTTPS", "0")
os.environ.setdefault("ATRAS_DE_PROXY", "0")
cfg = ler_config()
preparar(cfg["BANCO"])
con = conectar(cfg["BANCO"])
acessos = Path(cfg["BANCO"]).parent / "acessos-de-teste.txt"
if not con.execute("SELECT COUNT(*) FROM barbeiros").fetchone()[0]:
    linhas = ["Acessos de TESTE - entrar em http://localhost:8000/barbeiro/entrar", ""]
    for nome, fone, gerente in (("Eliel", "11900000001", True),):
        senha = secrets.token_urlsafe(9)
        criar_barbeiro(con, cfg, nome, fone, senha, gerente)
        linhas.append(f"{nome}: telefone {fone}  senha {senha}")
    acessos.write_text("\n".join(linhas) + "\n", encoding="utf-8-sig")
con.close()
print(acessos.read_text(encoding="utf-8-sig"))
if os.environ.get("ABRIR_NAVEGADOR", "1") == "1":
    threading.Timer(2, webbrowser.open, ["http://localhost:8000"]).start()
runpy.run_path(str(RAIZ / "iniciar.py"), run_name="__main__")
