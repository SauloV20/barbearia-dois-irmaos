"""Função da Vercel (modo "api/"): recebe todas as rotas e entrega ao app Flask."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import criar_app  # noqa: E402

app = criar_app()
