"""Configuração lida de variáveis de ambiente (e do arquivo .env, se existir)."""
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def carregar_env(caminho: Path = RAIZ / ".env") -> None:
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding="utf-8-sig").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


def ler_config() -> dict:
    env = os.environ.get
    na_vercel = env("VERCEL") == "1"
    nuvem = "1" if na_vercel else "0"
    return {
        "NOME_BARBEARIA": env("NOME_BARBEARIA", "Barbearia Dois Irmãos"),
        "FUSO": env("FUSO", "America/Sao_Paulo"),
        # Na nuvem: DATABASE_URL (ou POSTGRES_URL) do Postgres. No PC: arquivo SQLite.
        "BANCO": env("DATABASE_URL") or env("POSTGRES_URL") or env("BANCO", str(RAIZ / "dados" / "barbearia.db")),
        "HTTPS": env("HTTPS", nuvem) == "1",
        "ATRAS_DE_PROXY": env("ATRAS_DE_PROXY", nuvem) == "1",
        "CODIGO_PRIMEIRO_ACESSO": env("CODIGO_PRIMEIRO_ACESSO", ""),
        "DIAS_A_FRENTE": int(env("DIAS_A_FRENTE", "21")),
        "MAX_HORARIOS_POR_CLIENTE": int(env("MAX_HORARIOS_POR_CLIENTE", "3")),
        "CANCELAMENTO_ATE_MIN": int(env("CANCELAMENTO_ATE_MIN", "60")),
        "WHATSAPP_TOKEN": env("WHATSAPP_TOKEN", ""),
        "WHATSAPP_PHONE_ID": env("WHATSAPP_PHONE_ID", ""),
        "WHATSAPP_API_VERSAO": env("WHATSAPP_API_VERSAO", "v26.0"),
        "WHATSAPP_IDIOMA": env("WHATSAPP_IDIOMA", "pt_BR"),
        "WHATSAPP_MODELO_NOVO": env("WHATSAPP_MODELO_NOVO", "novo_agendamento"),
        "WHATSAPP_MODELO_CANCELAMENTO": env("WHATSAPP_MODELO_CANCELAMENTO", "agendamento_cancelado"),
        "WHATSAPP_MODELO_LEMBRETE": env("WHATSAPP_MODELO_LEMBRETE", "lembrete_cliente"),
    }
