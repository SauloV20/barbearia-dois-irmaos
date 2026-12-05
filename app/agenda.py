"""Regras da agenda. Toda escrita de horário passa por aqui."""
from datetime import date, datetime, time, timedelta

from . import whatsapp
from .db import HorarioOcupado, transacao
from .util import ErroDeRegra, agora, blocos, data_curta, dt, hora, txt

SELECAO = """
SELECT a.*, c.nome AS cliente_nome, c.telefone AS cliente_telefone,
       b.nome AS barbeiro_nome, b.telefone AS barbeiro_telefone
  FROM agendamentos a
  JOIN clientes c ON c.id = a.cliente_id
  JOIN barbeiros b ON b.id = a.barbeiro_id
"""


def buscar(con, agendamento_id: int, *, cliente_id=None, barbeiro_id=None):
    """Busca um agendamento SEMPRE restrito ao dono (cliente ou barbeiro)."""
    if (cliente_id is None) == (barbeiro_id is None):
        raise ValueError("informe exatamente um dono")
    coluna, dono = ("a.cliente_id", cliente_id) if cliente_id is not None else ("a.barbeiro_id", barbeiro_id)
    return con.execute(f"{SELECAO} WHERE a.id=? AND {coluna}=?", (agendamento_id, dono)).fetchone()


def horario(dia: date, hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime.combine(dia, time(h, m))


def horarios_livres(con, cfg, barbeiro, servico, dia: date) -> list[str]:
    momento = agora(cfg["FUSO"])
    if not barbeiro["ativo"] or not servico["ativo"]:
        return []
    if dia < momento.date() or dia > momento.date() + timedelta(days=cfg["DIAS_A_FRENTE"]):
        return []
    if str(dia.isoweekday()) not in barbeiro["dias"].split(","):
        return []
    abre, fecha = horario(dia, barbeiro["abre"]), horario(dia, barbeiro["fecha"])
    pausa_i, pausa_f = horario(dia, barbeiro["pausa_inicio"]), horario(dia, barbeiro["pausa_fim"])
    ocupados = {
        linha[0]
        for linha in con.execute(
            "SELECT bloco FROM ocupacoes WHERE barbeiro_id=? AND bloco>=? AND bloco<?",
            (barbeiro["id"], txt(abre), txt(fecha)),
        )
    }
    duracao = timedelta(minutes=servico["duracao_min"])
    livres, inicio = [], abre
    while inicio + duracao <= fecha:
        fim = inicio + duracao
        na_pausa = inicio < pausa_f and fim > pausa_i
        if inicio > momento and not na_pausa and ocupados.isdisjoint(blocos(inicio, fim)):
            livres.append(inicio.strftime("%H:%M"))
        inicio += timedelta(minutes=30)
    return livres


def _avisar(con, cfg, barbeiro_id: int, tipo: str, texto: str) -> None:
    con.execute(
        "INSERT INTO avisos (barbeiro_id, tipo, texto, criado_em) VALUES (?,?,?,?)",
        (barbeiro_id, tipo, texto, txt(agora(cfg["FUSO"]))),
    )


def reservar(con, cfg, cliente_id: int, barbeiro_id: int, servico_id: int,
             inicio_txt: str, observacao: str = "") -> int:
    try:
        inicio = dt(inicio_txt)
    except ValueError:
        raise ErroDeRegra("Escolha um horário válido.") from None
    observacao = " ".join(observacao.split())[:200]
    try:
        with transacao(con):
            # Trava o cadastro do cliente: dois pedidos simultâneos dele esperam a vez.
            if not con.execute("SELECT id FROM clientes WHERE id=? FOR UPDATE", (cliente_id,)).fetchone():
                raise ErroDeRegra("Cliente não encontrado.")
            barbeiro = con.execute("SELECT * FROM barbeiros WHERE id=?", (barbeiro_id,)).fetchone()
            servico = con.execute("SELECT * FROM servicos WHERE id=?", (servico_id,)).fetchone()
            if not barbeiro or not servico:
                raise ErroDeRegra("Barbeiro ou serviço não encontrado.")
            momento = agora(cfg["FUSO"])
            futuros = con.execute(
                "SELECT COUNT(*) FROM agendamentos WHERE cliente_id=? AND status='confirmado' AND inicio>?",
                (cliente_id, txt(momento)),
            ).fetchone()[0]
            if futuros >= cfg["MAX_HORARIOS_POR_CLIENTE"]:
                raise ErroDeRegra(
                    f"Você já tem {futuros} horários marcados. Cancele um para marcar outro."
                )
            if inicio.strftime("%H:%M") not in horarios_livres(con, cfg, barbeiro, servico, inicio.date()):
                raise ErroDeRegra("Esse horário não está mais disponível. Escolha outro.")
            fim = inicio + timedelta(minutes=servico["duracao_min"])
            novo = con.execute(
                "INSERT INTO agendamentos (cliente_id, barbeiro_id, servico_id, servico_nome, "
                "preco_centavos, inicio, fim, observacao, criado_em) VALUES (?,?,?,?,?,?,?,?,?) RETURNING id",
                (cliente_id, barbeiro_id, servico_id, servico["nome"], servico["preco_centavos"],
                 txt(inicio), txt(fim), observacao, txt(momento)),
            ).fetchone()[0]
            con.executemany(
                "INSERT INTO ocupacoes (barbeiro_id, bloco, cliente_id, agendamento_id) VALUES (?,?,?,?)",
                [(barbeiro_id, b, cliente_id, novo) for b in blocos(inicio, fim)],
            )
            ag = buscar(con, novo, cliente_id=cliente_id)
            _avisar(con, cfg, barbeiro_id, "novo",
                    f"Novo horário: {ag['cliente_nome']}, {ag['servico_nome']}, "
                    f"{data_curta(ag['inicio'])} às {hora(ag['inicio'])}")
            whatsapp.enfileirar(con, cfg, f"novo-{novo}", cfg["WHATSAPP_MODELO_NOVO"], ag)
            return novo
    except HorarioOcupado as erro:
        if erro.quem == "cliente":
            raise ErroDeRegra("Você já tem outro horário marcado nesse mesmo período.") from None
        raise ErroDeRegra("Alguém acabou de reservar esse horário. Escolha outro.") from None


def cancelar_pelo_cliente(con, cfg, cliente_id: int, agendamento_id: int) -> None:
    with transacao(con):
        ag = buscar(con, agendamento_id, cliente_id=cliente_id)
        if not ag or ag["status"] != "confirmado":
            raise ErroDeRegra("Esse horário não pode ser cancelado.")
        limite = dt(ag["inicio"]) - timedelta(minutes=cfg["CANCELAMENTO_ATE_MIN"])
        if agora(cfg["FUSO"]) > limite:
            raise ErroDeRegra("O prazo para cancelar pelo app passou. Fale com o barbeiro no WhatsApp.")
        _cancelar(con, ag["id"], "cliente")
        _avisar(con, cfg, ag["barbeiro_id"], "cancelado",
                f"Cancelado: {ag['cliente_nome']}, {data_curta(ag['inicio'])} às {hora(ag['inicio'])}")
        whatsapp.enfileirar(con, cfg, f"cancel-{ag['id']}", cfg["WHATSAPP_MODELO_CANCELAMENTO"], ag)


def _cancelar(con, agendamento_id: int, quem: str) -> None:
    con.execute(
        "UPDATE agendamentos SET status='cancelado', cancelado_por=? WHERE id=?",
        (quem, agendamento_id),
    )
    con.execute("DELETE FROM ocupacoes WHERE agendamento_id=?", (agendamento_id,))


def mudar_status(con, cfg, barbeiro_id: int, agendamento_id: int, novo: str) -> bool:
    """Ação do barbeiro. Devolve False se o agendamento não for dele."""
    with transacao(con):
        ag = buscar(con, agendamento_id, barbeiro_id=barbeiro_id)
        if not ag:
            return False
        if ag["status"] != "confirmado":
            raise ErroDeRegra("Esse atendimento já foi encerrado.")
        if novo == "cancelado":
            _cancelar(con, ag["id"], "barbeiro")
        elif novo in ("concluido", "faltou"):
            if dt(ag["inicio"]) > agora(cfg["FUSO"]):
                raise ErroDeRegra("Só dá para encerrar depois do horário começar.")
            con.execute("UPDATE agendamentos SET status=? WHERE id=?", (novo, ag["id"]))
        else:
            raise ErroDeRegra("Ação inválida.")
        return True


def bloquear(con, cfg, barbeiro_id: int, dia: date, de: str, ate: str, motivo: str) -> None:
    inicio, fim = horario(dia, de), horario(dia, ate)
    if fim <= inicio or inicio.minute % 30 or fim.minute % 30:
        raise ErroDeRegra("Intervalo inválido. Use horários de 30 em 30 minutos.")
    if fim <= agora(cfg["FUSO"]):
        raise ErroDeRegra("Esse período já passou.")
    try:
        with transacao(con):
            novo = con.execute(
                "INSERT INTO bloqueios (barbeiro_id, inicio, fim, motivo) VALUES (?,?,?,?) RETURNING id",
                (barbeiro_id, txt(inicio), txt(fim), " ".join(motivo.split())[:80]),
            ).fetchone()[0]
            con.executemany(
                "INSERT INTO ocupacoes (barbeiro_id, bloco, bloqueio_id) VALUES (?,?,?)",
                [(barbeiro_id, b, novo) for b in blocos(inicio, fim)],
            )
    except HorarioOcupado:
        raise ErroDeRegra("Já existe cliente ou bloqueio nesse período.") from None


def gerar_lembretes(con, cfg, barbeiro_id=None) -> int:
    """Cria o aviso (e o WhatsApp, se ativo) para clientes que estão para chegar.

    Pode ser chamada por vários processos ao mesmo tempo: cada lembrete é
    "reivindicado" com um UPDATE condicional e só quem conseguir cria o aviso.
    """
    momento = agora(cfg["FUSO"])
    filtro, args = ("AND a.barbeiro_id=?", (barbeiro_id,)) if barbeiro_id else ("", ())
    candidatos = con.execute(
        f"{SELECAO} WHERE a.status='confirmado' AND a.lembrete_enviado=0 "
        f"AND a.inicio>? AND a.inicio<=? {filtro}",
        (txt(momento), txt(momento + timedelta(minutes=120)), *args),
    ).fetchall()
    total = 0
    for ag in candidatos:
        antecedencia = con.execute(
            "SELECT lembrete_min FROM barbeiros WHERE id=?", (ag["barbeiro_id"],)
        ).fetchone()[0]
        falta = int((dt(ag["inicio"]) - momento).total_seconds() // 60)
        if falta > antecedencia:
            continue
        with transacao(con):
            pegou = con.execute(
                "UPDATE agendamentos SET lembrete_enviado=1 WHERE id=? AND lembrete_enviado=0", (ag["id"],)
            ).rowcount
            if not pegou:
                continue
            _avisar(con, cfg, ag["barbeiro_id"], "lembrete",
                    f"Em {falta} min: {ag['cliente_nome']}, {ag['servico_nome']} às {hora(ag['inicio'])}")
            whatsapp.enfileirar(con, cfg, f"lembrete-{ag['id']}", cfg["WHATSAPP_MODELO_LEMBRETE"], ag)
            total += 1
    return total
