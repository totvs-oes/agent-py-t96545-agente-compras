"""Rodadas e fila de avisos em arquivos JSON dentro de ESTADO_DIR (sobrevivem a reinícios).

    rodadas/<id>.json            situação e resultado de cada rodada
    fila/pendentes/<id>.json     avisos a enviar
    fila/enviados/<id>.json      avisos confirmados pelo LYNN (ficam como registro)
    fila/sem_destinatario/       avisos sem e-mail válido: ninguém pode enviar, ficam para consulta
"""
import json
import os
import re
from pathlib import Path

from app import config

# Os ids viram nome de arquivo: só o formato que o próprio sistema gera é aceito
ID_RODADA = re.compile(r"^\d{8}T\d{6}-[0-9a-f]{6}$")
ID_AVISO = re.compile(r"^\d{8}T\d{6}-[0-9a-f]{6}-\d{3}$")


def _pasta(*partes: str) -> Path:
    pasta = config.ESTADO_DIR.joinpath(*partes)
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def _gravar(arquivo: Path, dados: dict) -> None:
    # Escreve num temporário e troca de uma vez: quem lê nunca vê um arquivo pela metade
    temporario = arquivo.with_suffix(".tmp")
    temporario.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    os.replace(temporario, arquivo)


def _ler(arquivo: Path) -> dict:
    return json.loads(arquivo.read_text(encoding="utf-8"))


# ── rodadas ─────────────────────────────────────────────────────────────────

def gravar_rodada(rodada: dict) -> None:
    _gravar(_pasta("rodadas") / f"{rodada['id']}.json", rodada)


def ler_rodada(id_rodada: str) -> dict | None:
    if not ID_RODADA.match(id_rodada):
        return None
    arquivo = _pasta("rodadas") / f"{id_rodada}.json"
    return _ler(arquivo) if arquivo.exists() else None


# ── fila de avisos ──────────────────────────────────────────────────────────

def enfileirar_aviso(aviso: dict, pode_enviar: bool) -> None:
    destino = "pendentes" if pode_enviar else "sem_destinatario"
    _gravar(_pasta("fila", destino) / f"{aviso['id']}.json", aviso)


def avisos_pendentes(limite: int) -> tuple[list[dict], int, int]:
    """(os mais antigos até o limite, total de pendentes, total sem destinatário)"""
    pendentes = sorted(_pasta("fila", "pendentes").glob("*.json"))  # o id começa pela data
    sem_destinatario = len(list(_pasta("fila", "sem_destinatario").glob("*.json")))
    return [_ler(a) for a in pendentes[:limite]], len(pendentes), sem_destinatario


def confirmar_aviso(id_aviso: str) -> bool:
    """Tira o aviso da fila. True também se já estava confirmado (o LYNN pode repetir a chamada)."""
    if not ID_AVISO.match(id_aviso):
        return False
    pendente = _pasta("fila", "pendentes") / f"{id_aviso}.json"
    enviado = _pasta("fila", "enviados") / f"{id_aviso}.json"
    if pendente.exists():
        os.replace(pendente, enviado)
        return True
    return enviado.exists()