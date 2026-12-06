"""Notificações push (Web Push) para barbeiros e clientes.

As chaves VAPID são criadas sozinhas na primeira vez e guardadas no banco,
então não há nada para configurar. Falhas de envio nunca derrubam a página:
são registradas no log e, se o celular cancelou a inscrição, ela é apagada.
"""
import base64
import json
import logging
import os
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from .util import agora, txt

log = logging.getLogger("push")


def _b64(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode()


def _b64d(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def _vapid(con):
    """Devolve o par de chaves VAPID, criando na primeira vez."""
    from py_vapid import Vapid02

    linha = con.execute("SELECT valor FROM config WHERE chave='vapid_privada'").fetchone()
    if linha is None:
        nova = Vapid02()
        nova.generate_keys()
        con.execute(
            "INSERT INTO config (chave, valor) VALUES ('vapid_privada', ?) ON CONFLICT (chave) DO NOTHING",
            (nova.private_pem().decode(),),
        )
        linha = con.execute("SELECT valor FROM config WHERE chave='vapid_privada'").fetchone()
    return Vapid02.from_pem(linha[0].encode())


def chave_publica(con) -> str:
    from cryptography.hazmat.primitives import serialization

    pub = _vapid(con).public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return _b64(pub)


def inscrever(con, cfg, tipo: str, usuario_id: int, dados: dict) -> None:
    try:
        endpoint = str(dados["endpoint"])
        p256dh, auth = str(dados["keys"]["p256dh"]), str(dados["keys"]["auth"])
    except (KeyError, TypeError):
        raise ValueError("inscrição inválida") from None
    if not endpoint.startswith("https://") or len(endpoint) > 1000 or len(_b64d(p256dh)) != 65 \
            or len(_b64d(auth)) != 16:
        raise ValueError("inscrição inválida")
    con.execute("DELETE FROM push_inscricoes WHERE endpoint=?", (endpoint,))
    con.execute(
        "INSERT INTO push_inscricoes (tipo, usuario_id, endpoint, p256dh, auth, criado_em) VALUES (?,?,?,?,?,?)",
        (tipo, usuario_id, endpoint, p256dh, auth, txt(agora(cfg["FUSO"]))),
    )


def remover_do_usuario(con, tipo: str, usuario_id: int) -> None:
    con.execute("DELETE FROM push_inscricoes WHERE tipo=? AND usuario_id=?", (tipo, usuario_id))


def _assunto_vapid() -> str:
    site = os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")
    return f"https://{site}" if site else "mailto:contato@barbearia.local"


def enviar_um(vapid, inscricao, mensagem: dict, timeout: float = 6) -> int:
    """Criptografa (aes128gcm) e envia. Devolve o status HTTP do serviço de push."""
    import http_ece
    from cryptography.hazmat.primitives.asymmetric import ec

    corpo = http_ece.encrypt(
        json.dumps(mensagem).encode(),
        salt=os.urandom(16),
        private_key=ec.generate_private_key(ec.SECP256R1()),
        dh=_b64d(inscricao["p256dh"]),
        auth_secret=_b64d(inscricao["auth"]),
        version="aes128gcm",
    )
    partes = urlsplit(inscricao["endpoint"])
    cabecalhos = vapid.sign({
        "aud": f"{partes.scheme}://{partes.netloc}",
        "exp": int(time.time()) + 12 * 3600,
        "sub": _assunto_vapid(),
    })
    cabecalhos.update({
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
        "TTL": "3600", "Urgency": "high",
    })
    pedido = urllib.request.Request(inscricao["endpoint"], data=corpo, headers=cabecalhos, method="POST")
    try:
        with urllib.request.urlopen(pedido, timeout=timeout) as resposta:
            return resposta.status
    except urllib.error.HTTPError as erro:
        return erro.code


def notificar(con, tipo: str, usuario_id: int, titulo: str, texto: str, url: str = "/") -> int:
    """Envia para todos os aparelhos do usuário. Nunca levanta erro."""
    try:
        inscricoes = con.execute(
            "SELECT * FROM push_inscricoes WHERE tipo=? AND usuario_id=?", (tipo, usuario_id)
        ).fetchall()
        if not inscricoes:
            return 0
        vapid = _vapid(con)
    except Exception:
        log.exception("Push: falha ao preparar o envio")
        return 0
    enviados = 0
    for inscricao in inscricoes:
        try:
            status = enviar_um(vapid, inscricao, {"titulo": titulo, "texto": texto, "url": url})
        except Exception as erro:  # rede fora do ar, etc.
            log.warning("Push: falha ao enviar para %s: %s", inscricao["id"], erro)
            continue
        if status in (404, 410):  # o aparelho cancelou ou a inscrição venceu
            con.execute("DELETE FROM push_inscricoes WHERE id=?", (inscricao["id"],))
        elif status < 300:
            enviados += 1
        else:
            log.warning("Push: serviço respondeu %s para %s", status, inscricao["id"])
    return enviados
