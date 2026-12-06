"""Tarefas periódicas: lembretes (barbeiro e cliente) e fila do WhatsApp.

No computador rodam numa thread a cada 30 s (app/lembretes.py).
Na Vercel rodam a cada 15 min pela função privada api/tarefas.py.
"""
from . import agenda, whatsapp
from .db import conectar


def rodar(cfg, folga: int = 0) -> dict:
    con = conectar(cfg["BANCO"])
    try:
        return {
            "barbeiros": agenda.gerar_lembretes(con, cfg, folga=folga),
            "clientes": agenda.gerar_lembretes_clientes(con, cfg),
            "whatsapp": whatsapp.processar_fila(con, cfg),
        }
    finally:
        con.close()
