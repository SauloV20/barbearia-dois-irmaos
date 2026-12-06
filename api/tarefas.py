"""Função PRIVADA da Vercel, chamada só pelo agendador (Vercel Schedules) a cada 15 min.

Não tem endereço público: veja "schedules" e "functions" no vercel.json.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import tarefas  # noqa: E402
from app.config import ler_config  # noqa: E402
from app.db import preparar  # noqa: E402

CFG = ler_config()
preparar(CFG["BANCO"])


def app(environ, start_response):
    if environ.get("HTTP_CE_TYPE") != "com.vercel.schedule.v1beta":
        start_response("400 Bad Request", [("Content-Type", "text/plain")])
        return [b"not a schedule run"]
    resumo = tarefas.rodar(CFG, folga=15)
    print("tarefas:", resumo, "execucao:", environ.get("HTTP_CE_ID"))
    start_response("200 OK", [("Content-Type", "application/json")])
    return [json.dumps(resumo).encode()]
