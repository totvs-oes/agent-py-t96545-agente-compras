import logging
import tempfile
import requests
import agente2
import xml.etree.ElementTree as ET

from contextlib import nullcontext
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path

from rm_client import RmRecusouGravacao
from app import config
from app.exceptions import (
    EmailInvalidoError,
    EmailMuitoGrandeError,
    RmRecusouGravacaoError,
    ServicoExternoError,
)
from app.schemas.emails import ResultadoEmail, ResultadoProposta
from app.services.avisos import aviso_da_mensagem
from app.travas import travar_gravacao

log = logging.getLogger(__name__)


def _validar_eml(conteudo: bytes) -> None:
    if not conteudo:
        raise EmailInvalidoError("O arquivo enviado está vazio")

    if len(conteudo) > config.MAX_EMAIL_MB * 1024 * 1024:
        raise EmailMuitoGrandeError(f"O e-mail excede o limite de {config.MAX_EMAIL_MB} MB")

    msg = BytesParser(policy=policy.default).parsebytes(conteudo)

    if not (msg["From"] or msg["Subject"]):
        raise EmailInvalidoError("O arquivo não parece um e-mail (.eml): não tem From nem Subject")

def resultado_da_proposta(p: dict) -> ResultadoProposta:
    anexo = p.get("anexo")
    if anexo:
        anexo = f"falhou: {anexo['erro']}" if anexo.get("erro") else ("anexado" if anexo.get("gravado") else "já anexado")
    return ResultadoProposta(
        arquivo=p["arquivo"], codcotacao=p["codcotacao"], coligada=p["coligada"], codfornecedor=p["codfornecedor"],
        fornecedor=p["fornecedor"], itens_aprovados=p["aprovados"], itens_pendentes=p["pendentes"],
        alteracoes=p["alteracoes"], gravado=p["gravado"], anexo=anexo, erro=p["erro"],
    )


def processar_email(conteudo: bytes, nome_arquivo: str, salvar: bool) -> ResultadoEmail:
    _validar_eml(conteudo)

    avisos: list[EmailMessage] = []

    def coletar(msg: EmailMessage) -> str:
        avisos.append(msg)
        return "coletado"

    with tempfile.TemporaryDirectory() as tmp:
        caminho = Path(tmp) / "email.eml"
        caminho.write_bytes(conteudo)

        try:
            with travar_gravacao() if salvar else nullcontext():
                bruto = agente2.processar_email(
                    caminho, 
                    salvar=salvar, 
                    notificar=True,
                    enviar_aviso=coletar
                )
        except RmRecusouGravacao as e:
            raise RmRecusouGravacaoError(str(e)) from e
        except Exception as e:
            log.exception("Falha ao processar o e-mail %s", nome_arquivo)
            if isinstance(e, (requests.RequestException, RuntimeError, ET.ParseError, ValueError)) \
                    or type(e).__module__.startswith("openai"):
                raise ServicoExternoError(f"Falha em um serviço externo (RM, API de PDF ou LLM): {e}") from e
            raise

    return ResultadoEmail(
        email=nome_arquivo,
        assunto=bruto["assunto"],
        remetente=bruto["remetente"],
        situacao=bruto["situacao"],
        salvou=salvar,
        propostas=[resultado_da_proposta(p) for p in bruto["propostas"]],
        avisos=[aviso_da_mensagem(a) for a in avisos],
    )