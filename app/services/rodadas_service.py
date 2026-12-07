"""Uma rodada do agente, em segundo plano: lê a caixa, registra as propostas e equaliza o que fechou.

O nó de API do LYNN desiste em 30 s e uma rodada leva minutos. Por isso a rota só inicia a rodada e
devolve o id; o trabalho roda numa thread. Cada aviso ao comprador vai para uma fila em disco assim que
é gerado, antes de o e-mail ser marcado como processado: se a rodada cair no meio, o aviso não se perde.
O LYNN busca os pendentes, envia e confirma.
"""

import imaplib
import logging
import secrets
import threading
import base64
import xml.etree.ElementTree as ET
from contextlib import nullcontext
from datetime import datetime
from email.message import EmailMessage

import requests

import agente2
from caixa_imap import CaixaImap

from app import config
from app.exceptions import CaixaNaoConfiguradaError, RodadaNaoEncontradaError
from app.schemas.emails import ResumoEmail
from app.schemas.rodadas import QuadroEnviado, ResultadoRodada, Rodada, RodadaIniciada
from app.services import armazenamento
from app.services.avisos import aviso_da_mensagem
from app.services.emails_service import resultado_da_proposta
from app.travas import liberar_rodada, reservar_rodada, travar_gravacao

log = logging.getLogger(__name__)

EM_ANDAMENTO, CONCLUIDA, FALHOU = "em andamento", "concluida", "falhou"
_atual: str | None = None  # id da rodada que este processo está executando


def _caixa_imap() -> CaixaImap:
    try:
        return CaixaImap(config.CAIXA_DIR)
    except (RuntimeError, ValueError) as e:  # IMAP_* faltando, ou IMAP_ACAO inválida
        raise CaixaNaoConfiguradaError(str(e)) from e


def _enfileirar(id_aviso: str, id_rodada: str, aviso) -> None:
    if not aviso.pode_enviar:
        log.warning("Aviso sem destinatário válido (%s): fica na fila sem_destinatario", aviso.assunto)
    # Já no formato que o Email Node do LYNN espera
    anexos = [{"filename": a.nome, "content": a.conteudo_base64, "content_type": a.tipo} for a in aviso.anexos]
    if not anexos:  # o Email Node tem um anexo fixo no Flow: todo aviso precisa levar um
        anexos = [{"filename": "aviso.txt",
                   "content": base64.b64encode(aviso.corpo.encode("utf-8")).decode("ascii"),
                   "content_type": "text/plain"}]
    armazenamento.enfileirar_aviso({
        "id": id_aviso, 
        "rodada": id_rodada, 
        "criado_em": datetime.now().isoformat(timespec="seconds"),
        "para": aviso.para, 
        "assunto": aviso.assunto, 
        "corpo": aviso.corpo,
        "corpo_html": aviso.corpo_html,
        "attachments": anexos,
    }, aviso.pode_enviar)


def iniciar_rodada(salvar: bool) -> RodadaIniciada:
    global _atual
    reservar_rodada()  # lança RodadaEmAndamentoError (409) se já houver uma rodando
    try:
        caixa = _caixa_imap()  # configuração errada falha na hora (503), antes de aceitar a rodada
        id_rodada = f"{datetime.now():%Y%m%dT%H%M%S}-{secrets.token_hex(3)}"
        rodada = {"id": id_rodada, "status": EM_ANDAMENTO, "salvar": salvar,
                  "iniciada_em": datetime.now().isoformat(timespec="seconds"),
                  "terminada_em": None, "erro": None, "resultado": None}
        armazenamento.gravar_rodada(rodada)
        _atual = id_rodada
        threading.Thread(target=_executar, args=(rodada, caixa), name=f"rodada-{id_rodada}").start()
    except BaseException:
        _atual = None
        liberar_rodada()  # a thread não começou: quem solta a reserva somos nós
        raise
    return RodadaIniciada(id=id_rodada, status=EM_ANDAMENTO, salvar=salvar)


def _executar(rodada: dict, caixa: CaixaImap) -> None:
    global _atual
    salvar = rodada["salvar"]
    avisos = []

    def coletar(msg: EmailMessage) -> str:
        aviso = aviso_da_mensagem(msg)
        avisos.append(aviso)
        if salvar:  # simulação não manda nada ao comprador
            _enfileirar(f"{rodada['id']}-{len(avisos):03d}", rodada["id"], aviso)
        return "coletado"

    try:
        with caixa as imap:
            with travar_gravacao() if salvar else nullcontext():
                bruto = agente2.rodar(config.CAIXA_DIR, salvar=salvar, notificar=True, imap=imap,
                                      enviar_aviso=coletar)
        rodada.update(status=CONCLUIDA, resultado=_resultado(salvar, bruto, avisos).model_dump(mode="json"))
    except (imaplib.IMAP4.error, OSError, requests.RequestException, RuntimeError, ET.ParseError,
            ValueError, LookupError) as e:
        log.exception("Falha na rodada %s", rodada["id"])
        rodada.update(status=FALHOU, erro=f"Falha na rodada (caixa de e-mail, RM, API de PDF ou LLM): {e}")
    except Exception as e:
        log.exception("Erro inesperado na rodada %s", rodada["id"])
        rodada.update(status=FALHOU, erro=f"Erro inesperado: {type(e).__name__}: {e}")
    finally:
        rodada["terminada_em"] = datetime.now().isoformat(timespec="seconds")
        try:
            armazenamento.gravar_rodada(rodada)
        finally:
            _atual = None
            liberar_rodada()


def _enfileirar(id_aviso: str, id_rodada: str, aviso) -> None:
    if not aviso.pode_enviar:
        log.warning("Aviso sem destinatário válido (%s): fica na fila sem_destinatario", aviso.assunto)
    armazenamento.enfileirar_aviso({
        "id": id_aviso, "rodada": id_rodada, "criado_em": datetime.now().isoformat(timespec="seconds"),
        "para": aviso.para, "assunto": aviso.assunto, "corpo": aviso.corpo,
        "attachments": [{"filename": a.nome, "content": a.conteudo_base64, "content_type": a.tipo}
                        for a in aviso.anexos],
    }, aviso.pode_enviar)


def _resultado(salvar: bool, bruto: dict, avisos: list) -> ResultadoRodada:
    return ResultadoRodada(
        salvou=salvar,
        emails=[
            ResumoEmail(email=e["email"], assunto=e.get("assunto", ""), remetente=e.get("remetente", ""),
                        situacao=e["situacao"], propostas=[resultado_da_proposta(p) for p in e["propostas"]])
            for e in bruto["emails"]
        ],
        quadros=[QuadroEnviado(codcotacao=q["codcotacao"], coligada=q["coligada"], motivo=q["motivo"],
                               texto=q["texto"]) for q in bruto["quadros"]],
        avisos=avisos,
    )


def consultar_rodada(id_rodada: str) -> Rodada:
    rodada = armazenamento.ler_rodada(id_rodada)
    if rodada is None:
        raise RodadaNaoEncontradaError(f"Rodada {id_rodada} não encontrada")
    if rodada["status"] == EM_ANDAMENTO and id_rodada != _atual:
        rodada = armazenamento.ler_rodada(id_rodada)
        if rodada["status"] == EM_ANDAMENTO:
            rodada.update(status=FALHOU, erro="Rodada interrompida (a API reiniciou durante a execução)")
            armazenamento.gravar_rodada(rodada)
    return Rodada(**rodada)