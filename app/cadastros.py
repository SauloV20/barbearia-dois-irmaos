"""Cadastro de barbeiros (usado pelo gerente e pela linha de comando)."""
from . import seguranca
from .util import ErroDeRegra, agora, normalizar_telefone, txt


def criar_barbeiro(con, cfg, nome: str, telefone: str, senha: str, gerente: bool = False) -> int:
    nome = " ".join(nome.split())
    if not 2 <= len(nome) <= 60:
        raise ErroDeRegra("Informe o nome do barbeiro.")
    novo = con.execute(
        "INSERT INTO barbeiros (nome, telefone, senha_hash, gerente, criado_em) VALUES (?,?,?,?,?) "
        "ON CONFLICT (telefone) DO NOTHING RETURNING id",
        (nome, normalizar_telefone(telefone), seguranca.criar_hash(senha, 8), int(gerente),
         txt(agora(cfg["FUSO"]))),
    ).fetchone()
    if novo is None:
        raise ErroDeRegra("Já existe um barbeiro com esse WhatsApp.")
    return novo[0]
