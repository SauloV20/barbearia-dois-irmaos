"""Tarefa em segundo plano para quando o app roda num servidor ligado (ex.: o PC)."""
import logging
import threading

from . import tarefas

log = logging.getLogger("lembretes")


def iniciar(cfg, intervalo: int = 30) -> threading.Event:
    parar = threading.Event()

    def ciclo():
        while not parar.is_set():
            try:
                tarefas.rodar(cfg)
            except Exception:
                log.exception("Erro na tarefa de lembretes")
            parar.wait(intervalo)

    threading.Thread(target=ciclo, name="lembretes", daemon=True).start()
    return parar
