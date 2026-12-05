"""WhatsApp em dois modos.

1. Link wa.me (gratuito): abre a conversa com a mensagem pronta; a pessoa aperta enviar.
2. Cloud API da Meta (opcional): envio automático por modelo aprovado, via fila no banco.
"""
import json
import logging
import urllib.error
import urllib.request
from datetime import timedelta
from urllib.parse import quote

from .db import transacao
from .util import agora, data_curta, dinheiro, hora, txt

log = logging.getLogger("whatsapp")
MAX_TENTATIVAS = 5


def link(telefone: str, mensagem: str) -> str:
    return f"https://wa.me/{telefone}?text={quote(mensagem)}"


def msg_pedido(loja: str, ag) -> str:
    linhas = [
        f"Olá, {ag['barbeiro_nome']}! Marquei um horário na {loja}:",
        f"• Cliente: {ag['cliente_nome']}",
        f"• Serviço: {ag['servico_nome']} ({dinheiro(ag['preco_centavos'])})",
        f"• Quando: {data_curta(ag['inicio'])} às {hora(ag['inicio'])}",
    ]
    if ag["observacao"]:
        linhas.append(f"• Obs.: {ag['observacao']}")
    linhas.append(f"Código #{ag['id']}")
    return "\n".join(linhas)


def msg_cancelamento(ag) -> str:
    return (
        f"Olá, {ag['barbeiro_nome']}. Cancelei meu horário #{ag['id']}: "
        f"{ag['servico_nome']}, {data_curta(ag['inicio'])} às {hora(ag['inicio'])}. "
        f"({ag['cliente_nome']})"
    )


def msg_lembrete_cliente(loja: str, ag) -> str:
    return (
        f"Olá, {ag['cliente_nome']}! Lembrete do seu horário na {loja}: "
        f"{data_curta(ag['inicio'])} às {hora(ag['inicio'])}, com {ag['barbeiro_nome']}."
    )


def msg_cancelado_pelo_barbeiro(loja: str, ag) -> str:
    return (
        f"Olá, {ag['cliente_nome']}. Precisei cancelar seu horário de "
        f"{data_curta(ag['inicio'])} às {hora(ag['inicio'])} na {loja}. Podemos remarcar?"
    )


def api_ativa(cfg) -> bool:
    return bool(cfg["WHATSAPP_TOKEN"] and cfg["WHATSAPP_PHONE_ID"])


def enfileirar(con, cfg, chave: str, modelo: str, ag) -> None:
    """Guarda o envio para o barbeiro. Chamar dentro da mesma transação do agendamento."""
    if not api_ativa(cfg):
        return
    parametros = [
        ag["cliente_nome"], ag["servico_nome"], data_curta(ag["inicio"]), hora(ag["inicio"]),
    ]
    momento = txt(agora(cfg["FUSO"]))
    con.execute(
        "INSERT INTO fila_whatsapp "
        "(chave, destino, modelo, parametros, proxima_tentativa, criado_em) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT (chave) DO NOTHING",
        (chave, ag["barbeiro_telefone"], modelo, json.dumps(parametros), momento, momento),
    )


def montar_corpo(cfg, destino: str, modelo: str, parametros: list[str]) -> dict:
    # A Meta recusa quebras de linha e tabs dentro de parâmetros.
    limpos = [" ".join(str(p).split())[:200] or "-" for p in parametros]
    return {
        "messaging_product": "whatsapp",
        "to": destino,
        "type": "template",
        "template": {
            "name": modelo,
            "language": {"code": cfg["WHATSAPP_IDIOMA"]},
            "components": [
                {"type": "body", "parameters": [{"type": "text", "text": p} for p in limpos]}
            ],
        },
    }


def enviar_api(cfg, destino: str, modelo: str, parametros: list[str]) -> None:
    url = (
        f"https://graph.facebook.com/{cfg['WHATSAPP_API_VERSAO']}/"
        f"{cfg['WHATSAPP_PHONE_ID']}/messages"
    )
    pedido = urllib.request.Request(
        url,
        data=json.dumps(montar_corpo(cfg, destino, modelo, parametros)).encode(),
        headers={
            "Authorization": f"Bearer {cfg['WHATSAPP_TOKEN']}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(pedido, timeout=15) as resposta:
            resposta.read()
    except urllib.error.HTTPError as erro:
        raise RuntimeError(f"HTTP {erro.code}: {erro.read()[:300].decode(errors='replace')}") from None


def processar_fila(con, cfg, enviar=enviar_api) -> int:
    """Envia o que estiver pendente. Uma falha não derruba o restante."""
    if not api_ativa(cfg):
        return 0
    momento = agora(cfg["FUSO"])
    pendentes = con.execute(
        "SELECT * FROM fila_whatsapp WHERE status='pendente' AND proxima_tentativa<=? "
        "ORDER BY id LIMIT 20",
        (txt(momento),),
    ).fetchall()
    enviados = 0
    for item in pendentes:
        # Reserva o item por 5 minutos para outro processo não enviar em dobro.
        if not con.execute(
            "UPDATE fila_whatsapp SET proxima_tentativa=? WHERE id=? AND status='pendente' "
            "AND proxima_tentativa=?",
            (txt(momento + timedelta(minutes=5)), item["id"], item["proxima_tentativa"]),
        ).rowcount:
            continue
        try:
            enviar(cfg, item["destino"], item["modelo"], json.loads(item["parametros"]))
        except Exception as erro:  # rede, token vencido, modelo não aprovado...
            tentativas = item["tentativas"] + 1
            status = "falhou" if tentativas >= MAX_TENTATIVAS else "pendente"
            proxima = txt(momento + timedelta(minutes=2 ** tentativas))
            log.warning("Falha no envio %s (tentativa %s): %s", item["id"], tentativas, erro)
            with transacao(con):
                con.execute(
                    "UPDATE fila_whatsapp SET status=?, tentativas=?, proxima_tentativa=?, erro=? "
                    "WHERE id=?",
                    (status, tentativas, proxima, str(erro)[:300], item["id"]),
                )
        else:
            enviados += 1
            with transacao(con):
                con.execute("UPDATE fila_whatsapp SET status='enviado' WHERE id=?", (item["id"],))
    return enviados
