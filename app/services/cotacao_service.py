"""Leitura de cotações para a API: situação (fechou?) e quadro comparativo com a sugestão.

Usa os módulos do agente como estão. Só traduz os erros para os do domínio da API.
"""

import logging
import xml.etree.ElementTree as ET
import requests

from contextlib import contextmanager

from agente2 import situacao_cotacao
from equalizador import MIN_PROPOSTAS, equalizar, texto_quadro
from identificador import coligadas_permitidas
from notificador import aviso_quadro
from rm_client import RmClient
from app.services.avisos import aviso_da_mensagem

from app.exceptions import (
    ColigadaNaoPermitidaError,
    CotacaoNaoEncontradaError,
    RmIndisponivelError,
)
from app.schemas.cotacoes import (
    AvisoEmail,
    FornecedorUnico,
    ItemSugerido,
    QuadroCotacao,
    SituacaoCotacao,
    Sugestao,
)

log = logging.getLogger(__name__)

def _verificar_coligada(coligada: int) -> None:
    permitidas = coligadas_permitidas()

    if permitidas and coligada not in permitidas:
        raise ColigadaNaoPermitidaError(f"Coligada {coligada} não está em AGENTE_COLIGADAS ({sorted(permitidas)})")


def _sugestao(quadro: dict) -> Sugestao:
    s = quadro["sugestao"]
    itens_rm = {it["codigo"]: it for it in quadro["itens"]}

    if s["tipo"] == "global":
        escolhidas = {cod: next(p for p in it["propostas"] if p["codcfo"] == s["codcfo"])
                      for cod, it in itens_rm.items() if it["propostas"]}
    else:
        escolhidas = s["por_item"]

    itens = [
        ItemSugerido(codigo=cod, descricao=itens_rm[cod]["descricao"].strip(), codcfo=p["codcfo"],
                     fornecedor=p["nome"], total=round(p["total"], 2), frete_estimado=p["frete_estimado"])
        for cod, p in escolhidas.items()
    ]

    unico = None
    ranking = s.get("ranking_unico") or []

    if s["tipo"] != "global" and ranking:
        cfo, total = ranking[0]
        unico = FornecedorUnico(
            codcfo=cfo, 
            fornecedor=quadro["fornecedores"][cfo]["nome"], 
            total=round(total, 2),
            diferenca=round(total - s["total"], 2)
        )

    return Sugestao(
        tipo=s["tipo"],
        total=round(s["total"], 2),
        itens=itens,
        fornecedor_unico=unico,
        observacao=s.get("obs"),
    )


def _alertas(quadro: dict) -> list[str]:
    saida = []

    for it in quadro["itens"]:
        saida += [f"{it['codigo']}: {a}" for a in it["alertas"]]

        for p in it["propostas"]:
            saida += [f"{it['codigo']} / {p['nome'].strip()}: {a}" for a in p["alertas"]]

    return saida

@contextmanager
def _erros_do_rm(codcotacao: str, coligada: int):
    try:
        yield
    except LookupError as e:
        raise CotacaoNaoEncontradaError(str(e)) from e
    except (requests.RequestException, RuntimeError, ET.ParseError) as e:
        log.exception("Falha ao consultar o RM (cotação %s, coligada %s)", codcotacao, coligada)
        raise RmIndisponivelError(f"Falha ao consultar o RM: {e}") from e


def obter_situacao(codcotacao: str, coligada: int) -> SituacaoCotacao:
    _verificar_coligada(coligada)

    with _erros_do_rm(codcotacao, coligada):
        sit = situacao_cotacao(RmClient(coligada), codcotacao)

    return SituacaoCotacao(
        codcotacao=codcotacao,
        coligada=coligada,
        encerrada=sit["encerrada"],
        propostas=sit["propostas"],
        minimo_propostas=MIN_PROPOSTAS,
        prazo_resposta=sit["limite"].date() if sit["limite"] else None,
        prazo_vencido=sit["prazo_vencido"],
        fechada=sit["fechada"],
        assinatura=sit["assinatura"],
    )


def obter_quadro(codcotacao: str, coligada: int) -> QuadroCotacao:
    _verificar_coligada(coligada)

    with _erros_do_rm(codcotacao, coligada):
        quadro = equalizar(codcotacao, coligada)

    texto = texto_quadro(quadro)
    msg = aviso_quadro(quadro, texto)

    return QuadroCotacao(
        codcotacao=codcotacao,
        coligada=coligada,
        julgamento=quadro["julgamento"],
        sugestao=_sugestao(quadro),
        alertas=_alertas(quadro),
        texto=texto,
        aviso=aviso_da_mensagem(msg),
        detalhe=quadro,
    )