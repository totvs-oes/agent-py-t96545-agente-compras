"""Proposta incompleta: pede a revisão ao fornecedor e avisa o comprador (decisão do cliente em 16/12/2026).

O e-mail ao fornecedor sai da empresa, então tem travas: só com RESPONDER_FORNECEDOR=1; em homologação só
vai para RESPONDER_FORNECEDOR_PARA; e é enviado uma única vez por cotação e fornecedor.
"""
import logging
import os
import re
from email.message import EmailMessage

from notificador import _REMETENTE, _destinatario

log = logging.getLogger("agente2")

# Se o texto do e-mail fala do assunto, não se cobra o campo: a extração lê só o PDF
_CITADO_NO_EMAIL = {
    "prazo de entrega": r"entreg",
    "validade da proposta": r"v[aá]lid",
    "condição de pagamento": r"pagamento|faturamento|boleto|\bddl\b|[àa] vista",
    "frete (CIF ou FOB)": r"frete|\bcif\b|\bfob\b|retira",
}
_SERVICO_RE = re.compile(r"servi[çc]o|m[ãa]o de obra|loca[çc][ãa]o|aluguel|instala[çc][ãa]o|execu[çc][ãa]o", re.I)
_SEM_RESPOSTA_RE = re.compile(r"no-?reply|nao-?responda|mailer-daemon|postmaster", re.I)


def _campos_faltando(proposta: dict) -> list[str]:
    itens = proposta.get("itens") or []
    tem = {
        "prazo de entrega": proposta.get("prazo_entrega_dias") is not None or proposta.get("prazo_entrega_data"),
        "validade da proposta": proposta.get("validade_dias") is not None or proposta.get("validade_data"),
        "condição de pagamento": proposta.get("condicao_pagamento") or proposta.get("condicao_pagamento_dias"),
        "frete (CIF ou FOB)": (proposta.get("frete_tipo") or proposta.get("frete_valor_total")
                               or any(i.get("frete_unitario") for i in itens)
                               # serviço e locação nem sempre têm transporte
                               or all(_SERVICO_RE.search(i.get("descricao_fornecedor") or "") for i in itens)),
    }
    return [campo for campo, valor in tem.items() if not valor]


def faltas(propostas: list[dict], texto_email: str) -> list[str]:
    """O que falta nas propostas de um fornecedor (um e-mail pode ter mais de um PDF).

    Sem nenhum item lido não se cobra nada: o mais provável é o agente não ter lido o arquivo.
    """
    propostas = [p for p in propostas if p and p.get("itens")]
    if not propostas:
        return []
    ausentes = [_campos_faltando(p) for p in propostas]
    faltando = [c for c in _CITADO_NO_EMAIL if all(c in a for a in ausentes)
                and not re.search(_CITADO_NO_EMAIL[c], texto_email or "", re.I)]
    faltando += [f"preço de: {i.get('descricao_fornecedor')}" for p in propostas for i in p["itens"]
                 if not i.get("preco_unitario") and not i.get("valor_total")]
    return faltando


def destino_fornecedor(remetente: str) -> str | None:
    """Para onde vai o pedido de revisão, ou None quando ele não pode ser enviado."""
    if (os.environ.get("RESPONDER_FORNECEDOR") or "").strip().lower() not in ("1", "true", "sim"):
        return None
    proprios = {e.lower() for e in (_REMETENTE, os.environ.get("IMAP_USER"), os.environ.get("SMTP_USER")) if e}
    if not remetente or remetente.lower() in proprios or _SEM_RESPOSTA_RE.search(remetente):
        return None
    teste = os.environ.get("RESPONDER_FORNECEDOR_PARA")
    if teste:
        return teste
    # Em homologação nunca vai para o fornecedor de verdade
    return None if "173927" in os.environ.get("RM_URL", "") else remetente


def pedido_revisao(para: str, assunto: str, cotacao: str, faltando: list[str]) -> EmailMessage:
    caixa = os.environ.get("IMAP_USER")
    msg = EmailMessage()
    original = re.sub(r"^(\s*re:)+\s*", "", assunto or f"Cotação {cotacao}", flags=re.I)
    msg["Subject"] = f"Re: {original}"
    msg["From"] = _REMETENTE
    msg["To"] = para
    if caixa:
        msg["Reply-To"] = caixa
    msg["Auto-Submitted"] = "auto-replied"
    lista = "\n".join(f"  - {f}" for f in faltando)
    msg.set_content(
        f"Olá,\n\nRecebemos a sua proposta para a cotação {cotacao}, mas não identificamos as informações abaixo:\n\n"
        f"{lista}\n\nPor favor, revise e envie a proposta completa{f' para {caixa}' if caixa else ''}, mantendo o "
        "número da cotação no assunto. Se alguma dessas informações já estava na proposta, basta nos indicar onde.\n\n"
        "Obrigado,\nCompras – IBEN Engenharia\n(mensagem automática)")
    return msg


def aviso_incompleta(prop: dict, assunto: str, faltando: list[str], pedida: bool) -> EmailMessage:
    """Avisa o comprador, dizendo se o fornecedor já foi procurado ou se cabe a ele pedir."""
    comprador = prop.get("comprador") or {}
    saudacao = f"Olá, {comprador['nome'].split()[0].title()}," if comprador.get("nome") else "Olá,"
    lista = "\n".join(f"  - {f}" for f in faltando)
    acao = ("O agente pediu a revisão ao fornecedor. Nada a fazer por enquanto: a nova proposta será processada "
            "quando chegar." if pedida else
            "O agente NÃO escreveu ao fornecedor. Se precisar dessas informações, peça a ele.")
    msg = EmailMessage()
    msg["Subject"] = f"[Agente de Compras] Cotação {prop['codcotacao']} – {prop['fornecedor']}: proposta incompleta"
    msg["From"] = _REMETENTE
    msg["To"] = _destinatario(comprador)
    msg.set_content(f"{saudacao}\n\nA proposta de {prop['fornecedor']} ({prop['codfornecedor']}) para a cotação "
                    f"{prop['codcotacao']} chegou sem:\n\n{lista}\n\n{acao}\n\nE-mail: {assunto or '(sem assunto)'}\n\n"
                    "— Agente de Compras IBEN (mensagem automática)")
    return msg


def tratar_incompletas(resultado: dict, texto_email: str, estado_cotacoes: dict, *, salvar: bool,
                       enviar_aviso) -> None:
    """Para cada fornecedor do e-mail com proposta incompleta: pede a revisão (se puder) e avisa o comprador."""
    por_fornecedor: dict[tuple, list[dict]] = {}
    for p in resultado["propostas"]:
        if p.get("codcotacao") and p.get("codfornecedor") and not p.get("erro"):
            por_fornecedor.setdefault((p["codcotacao"], p["coligada"], p["codfornecedor"]), []).append(p)

    for (cotacao, coligada, codfornecedor), props in por_fornecedor.items():
        faltando = faltas([p.get("proposta") for p in props], texto_email)
        if not faltando:
            continue
        info = estado_cotacoes.setdefault(f"{cotacao};{coligada}", {})
        ja_pedida = codfornecedor in info.get("revisao_pedida", [])
        para = destino_fornecedor(resultado.get("remetente", ""))
        pedida = False
        try:
            # Só com salvar: em simulação o e-mail continua na caixa e seria respondido a cada rodada
            if salvar and para and not ja_pedida and not resultado.get("automatico"):
                enviar_aviso(pedido_revisao(para, resultado.get("assunto", ""), cotacao, faltando))
                info["revisao_pedida"] = [*info.get("revisao_pedida", []), codfornecedor]
                pedida = True
        except Exception:
            log.exception("Não foi possível pedir a revisão ao fornecedor %s", codfornecedor)
        try:
            enviar_aviso(aviso_incompleta(props[0], resultado.get("assunto", ""), faltando, pedida))
        except Exception:
            log.exception("Não foi possível avisar o comprador sobre a proposta incompleta de %s", codfornecedor)
        resultado.setdefault("incompletas", []).append(
            {"codfornecedor": codfornecedor, "faltando": faltando, "revisao_pedida": pedida})
