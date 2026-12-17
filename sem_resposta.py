"""Avisa o comprador sobre fornecedor convidado que não respondeu a cotação dentro do prazo combinado.

As cotações vêm do RM, e não do estado do agente: uma cotação sem nenhuma resposta nunca chegaria ao estado.
"""
import logging
import os
from datetime import date, datetime, timedelta

from identificador import coligadas_permitidas

log = logging.getLogger("agente2")

DIAS = int(os.environ.get("SEM_RESPOSTA_DIAS") or 3)
UTEIS = (os.environ.get("SEM_RESPOSTA_UTEIS") or "1").strip().lower() in ("1", "true", "sim")
# Cotações mais antigas que isso ficam de fora: evita uma enxurrada de avisos sobre processos parados
JANELA_DIAS = int(os.environ.get("SEM_RESPOSTA_JANELA_DIAS") or 15)


def data_de_cobranca(envio: date, dias: int = DIAS, uteis: bool = UTEIS) -> date:
    """Primeiro dia em que a falta de resposta é avisada. Dias úteis pulam só sábado e domingo (sem feriados)."""
    if not uteis:
        return envio + timedelta(days=dias)
    dia = envio
    while dias > 0:
        dia += timedelta(days=1)
        if dia.weekday() < 5:
            dias -= 1
    return dia


def _nao_responderam(rm, doc, responderam: set[str]) -> list[dict]:
    cotaram = {r.findtext("CODCFO") for r in doc.findall("TCITMORCAMENTO")
               if r.findtext("STSITEM") == "0" and float(r.findtext("VALCOTACAO") or 0) > 0}
    declinaram = {o.findtext("CODCFO") for o in doc.findall("TCORCAMENTO") if o.findtext("DECLINADO") == "1"}
    fora = cotaram | declinaram | responderam
    return [f for f in rm.fornecedores_cotacao(doc) if f["codcfo"] not in fora]


def pendencias(rm_base, responderam: dict[str, set[str]], avisadas: dict, hoje: date | None = None) -> list[dict]:
    """Cotações abertas com fornecedor sem resposta e ainda não avisadas.

    responderam: {"cotação;coligada": códigos de quem já mandou e-mail}, mesmo sem nada gravado no RM.
    """
    hoje = hoje or date.today()
    achadas = []
    for c in rm_base.cotacoes_desde(hoje - timedelta(days=JANELA_DIAS)):
        chave = f"{c['codcotacao']};{c['coligada']}"
        permitidas = coligadas_permitidas()
        if permitidas and c["coligada"] not in permitidas:
            continue
        if c["status"] == "6" or chave in avisadas or not c["data"]:
            continue
        envio = datetime.fromisoformat(c["data"]).date()
        if hoje < data_de_cobranca(envio):
            continue
        rm = rm_base.com_coligada(c["coligada"])
        try:
            doc = rm.ler_cotacao(c["codcotacao"])
            faltam = _nao_responderam(rm, doc, responderam.get(chave, set()))
            if not faltam:
                continue
            cab = doc.find("TCCOTACAO")
            cod_comprador = cab.findtext("CODCOMPRADOR")
            achadas.append({
                "chave": chave, "codcotacao": c["codcotacao"], "coligada": c["coligada"], "envio": envio,
                "limite": (cab.findtext("DATLIMRESPTA") or "")[:10], "faltam": faltam,
                "convidados": len(rm.fornecedores_cotacao(doc)),
                "comprador": rm.comprador(cod_comprador) if cod_comprador else {},
            })
        except Exception:  # uma cotação com problema não derruba a rodada; tenta de novo na próxima
            log.exception("Falha ao verificar quem não respondeu a cotação %s", chave)
    return achadas
