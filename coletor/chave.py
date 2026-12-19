"""
Chave do AISStream digitada na página do painel.

Só vai para o disco se a pessoa marcar "lembrar neste computador". O arquivo
fica na pasta pessoal, fora do projeto, legível apenas pelo próprio usuário.
Não é criptografado.
"""

import os
import re
from pathlib import Path

ARQUIVO = Path.home() / ".barcas_rio_chave"


def validar(texto):
    """Devolve (chave limpa, None) ou (None, motivo). O motivo nunca cita a chave."""
    if not isinstance(texto, str):
        return None, "Chave inválida."
    chave = texto.strip()
    if not chave:
        return None, "Digite a chave."
    metade = len(chave) // 2
    if len(chave) % 2 == 0 and metade >= 16 and chave[:metade] == chave[metade:]:
        return None, "A chave parece ter sido colada duas vezes. Apague e cole uma vez só."
    if not re.fullmatch(r"[A-Za-z0-9._-]{16,512}", chave):
        return None, "Formato inesperado: confira se copiou só a chave, sem espaços."
    return chave, None


def ler():
    try:
        return validar(ARQUIVO.read_text(encoding="utf-8"))[0]
    except (OSError, UnicodeDecodeError):
        return None


def salvar(chave):
    descritor = os.open(str(ARQUIVO), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descritor, "w", encoding="utf-8") as f:
        os.chmod(str(ARQUIVO), 0o600)  # se o arquivo já existia com outra permissão
        f.write(chave)


def esquecer():
    try:
        ARQUIVO.unlink()
    except FileNotFoundError:
        pass


def existe():
    return ARQUIVO.exists()
