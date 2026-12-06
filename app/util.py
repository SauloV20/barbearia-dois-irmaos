"""Datas, dinheiro e telefone."""
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

FMT = "%Y-%m-%d %H:%M"
DIAS_SEMANA = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


class ErroDeRegra(Exception):
    """Erro de negócio com mensagem que pode ser mostrada ao usuário."""


def agora(fuso: str) -> datetime:
    """Hora local da barbearia, sem informação de fuso (é assim que gravamos)."""
    return datetime.now(ZoneInfo(fuso)).replace(tzinfo=None, second=0, microsecond=0)


def txt(dt: datetime) -> str:
    return dt.strftime(FMT)


def dt(texto: str) -> datetime:
    return datetime.strptime(texto, FMT)


def data_curta(valor) -> str:
    d = dt(valor) if isinstance(valor, str) else valor
    return f"{DIAS_SEMANA[d.weekday()]}, {d:%d/%m}"


def hora(valor: str) -> str:
    return valor[-5:]


def dinheiro(centavos: int) -> str:
    inteiro, resto = divmod(int(centavos), 100)
    return f"R$ {inteiro:,}".replace(",", ".") + f",{resto:02d}"


def ler_preco(texto: str) -> int:
    limpo = texto.strip().replace("R$", "").replace(" ", "")
    if "," in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    if not re.fullmatch(r"\d{1,5}(\.\d{1,2})?", limpo):
        raise ErroDeRegra("Preço inválido. Exemplo: 40,00")
    return round(float(limpo) * 100)


def normalizar_telefone(texto: str) -> str:
    """Devolve o número no formato do WhatsApp (55 + DDD + número)."""
    d = re.sub(r"\D", "", texto or "").lstrip("0")
    if len(d) in (10, 11):
        d = "55" + d
    if len(d) not in (12, 13) or not d.startswith("55") or d[2] == "0" or d[3] == "0":
        raise ErroDeRegra("Telefone inválido. Informe DDD + número, ex.: (11) 91234-5678.")
    return d


def telefone_bonito(d: str) -> str:
    if not d.isdigit() or len(d) < 12:
        return "—"
    n = d[4:]
    return f"({d[2:4]}) {n[:-4]}-{n[-4:]}"


def blocos(inicio: datetime, fim: datetime, passo: int = 30) -> list[str]:
    saida, atual = [], inicio
    while atual < fim:
        saida.append(txt(atual))
        atual += timedelta(minutes=passo)
    return saida
