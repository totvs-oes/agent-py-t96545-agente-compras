import imaplib
import logging
import xml.etree.ElementTree as ET
from contextlib import nullcontext
from email.message import EmailMessage

import requests

import agente2
from caixa_imap import CaixaImap

from app import config
from app.exceptions import CaixaNaoConfiguradaError, ServicoExternoError
from app.schemas.emails import ResumoEmail
from app.schemas.rodadas import QuadroEnviado, ResultadoRodada
from app.services.avisos import aviso_da_mensagem
from app.services.emails_service import resultado_da_proposta
from app.travas import travar_gravacao, trava_rodada


log = logging.getLogger(__name__)

def _caixa_imap() -> CaixaImap:
    try:
        return CaixaImap(config.CAIXA_DIR)
    except(RuntimeError, ValueError) as e:
        raise CaixaNaoConfiguradaError(str(e)) from e


def executar_rodada(salvar: bool) -> ResultadoRodada:
    avisos: list[EmailMessage] = []

    def coletar(msg: EmailMessage) -> str:
        avisos.append(msg)
        return "coletado"

    with trava_rodada(): # lança RodadaEmAndamentoError (409) se já houver uma rodando
        try:
            with _caixa_imap() as imap:
                with travar_gravacao() if salvar else nullcontext():
                    bruto = agente2.rodar(
                        config.CAIXA_DIR, 
                        salvar=salvar,
                        notificar=True,
                        imap=imap,
                        enviar_aviso=coletar,
                    )
        except CaixaNaoConfiguradaError:
            raise
        except (imaplib.IMAP4.error, OSError, requests.RequestException, RuntimeError, ET.ParseError, ValueError, LookupError) as e:
            log.exception("Falha na rodada")
            raise ServicoExternoError(f"Falha na rodada (caixa de e-mail, RM, API de PDF ou LLM): {e}") from e


    return ResultadoRodada(
        salvou=salvar,
        emails=[
            ResumoEmail(
            email=e["email"], 
            assunto=e.get("assunto", ""), 
            remetente=e.get("remetente", ""),
            situacao=e["situacao"], 
            propostas=[resultado_da_proposta(p) for p in e["propostas"]]) 
            for e in bruto["emails"]
        ],
        quadros=[QuadroEnviado(
            codcotacao=q["codcotacao"], 
            coligada=q["coligada"],
            motivo=q["motivo"],
            texto=q["texto"]) for q in bruto["quadros"]
            ],
        avisos=[aviso_da_mensagem(a) for a in avisos],
    )