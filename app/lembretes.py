"""Tarefa em segundo plano: lembretes e fila do WhatsApp."""
import logging
import threading

from . import agenda, whatsapp
from .db import conectar

log = logging.getLogger("lembretes")


def rodar_uma_vez(cfg) -> None:
    con = conectar(cfg["BANCO"])
    try:
        agenda.gerar_lembretes(con, cfg)
        whatsapp.processar_fila(con, cfg)
    finally:
        con.close()


def iniciar(cfg, intervalo: int = 30) -> threading.Event:
    parar = threading.Event()

    def ciclo():
        while not parar.is_set():
            try:
                rodar_uma_vez(cfg)
            except Exception:
                log.exception("Erro na tarefa de lembretes")
            parar.wait(intervalo)

    threading.Thread(target=ciclo, name="lembretes", daemon=True).start()
    return parar
