"""
Proposta incompleta: quando o fornecedor é procurado e quando só o comprador é avisado. Nada é enviado.

    python testes/teste_revisao_fornecedor.py
"""
import logging
import os
import sys
import tempfile
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agente2  # noqa: E402
from revisao_fornecedor import destino_fornecedor, faltas  # noqa: E402

logging.disable(logging.CRITICAL)
COMPLETA = {"prazo_entrega_dias": 7, "validade_dias": 15, "condicao_pagamento": "28 DIAS", "frete_tipo": "CIF",
            "itens": [{"descricao_fornecedor": "BLOCO", "preco_unitario": 1.0}]}
PRODUCAO = {"RESPONDER_FORNECEDOR": "1", "RM_URL": "https://rm.exemplo:8051", "RESPONDER_FORNECEDOR_PARA": "",
            "IMAP_USER": "compras@exemplo.com", "SMTP_USER": "", "NOTIFICAR_PARA": "comprador@exemplo.com"}
HOMOLOGACAO = {**PRODUCAO, "RM_URL": "https://rm173927.exemplo:1558"}


def teste_o_que_conta_como_faltando():
    assert faltas([COMPLETA], "") == []
    sem = {**COMPLETA, "validade_dias": None, "frete_tipo": None}
    assert faltas([sem], "") == ["validade da proposta", "frete (CIF ou FOB)"]
    assert faltas([sem], "Frete CIF, proposta válida por 10 dias") == [], "o que está no e-mail não é cobrado"
    assert faltas([sem, COMPLETA], "") == [], "outro anexo trouxe a informação"
    assert faltas([{**sem, "itens": []}], "") == [], "nada lido: não se cobra o fornecedor"
    servico = {**sem, "validade_dias": 5, "itens": [{"descricao_fornecedor": "Mão de obra", "preco_unitario": 9}]}
    assert faltas([servico], "") == []
    sem_preco = {**COMPLETA, "itens": [{"descricao_fornecedor": "TIJOLO", "preco_unitario": None}]}
    assert faltas([sem_preco], "") == ["preço de: TIJOLO"]


def teste_travas_do_destino():
    with mock.patch.dict(os.environ, PRODUCAO):
        assert destino_fornecedor("vendas@forn.com") == "vendas@forn.com"
        for proprio in ("", "no-reply@forn.com", "compras@exemplo.com"):
            assert destino_fornecedor(proprio) is None, proprio
        os.environ["RESPONDER_FORNECEDOR"] = ""
        assert destino_fornecedor("vendas@forn.com") is None, "desligado por padrão"
    with mock.patch.dict(os.environ, HOMOLOGACAO):
        assert destino_fornecedor("vendas@forn.com") is None
        os.environ["RESPONDER_FORNECEDOR_PARA"] = "teste@exemplo.com"
        assert destino_fornecedor("vendas@forn.com") == "teste@exemplo.com"


def _rodar(caixa, ambiente, *, salvar=True, automatico=False):
    msg = EmailMessage()
    msg["From"], msg["Subject"] = "vendas@forn.com", "RE: Pedido de Orçamento nº 2026.000402"
    if automatico:
        msg["Auto-Submitted"] = "auto-replied"
    msg.set_content("Segue a proposta.")
    msg.add_attachment(b"%PDF", maintype="application", subtype="pdf", filename="p.pdf")
    (caixa / "imap_1.eml").write_bytes(bytes(msg))
    registro = {"codcotacao": "2026.000402", "coligada": 42, "codfornecedor": "F1", "fornecedor_nome": "Forn",
                "aprovados": [1], "proposta": {**COMPLETA, "validade_dias": None}}
    avisos = []
    with mock.patch.dict(os.environ, ambiente), mock.patch.object(agente2, "registrar", return_value=registro), \
            mock.patch.object(agente2, "RmClient"), mock.patch.object(agente2, "pendencias", return_value=[]), \
            mock.patch.object(agente2, "situacao_cotacao", side_effect=RuntimeError("sem RM")):
        agente2.rodar(caixa, salvar=salvar, notificar=True, enviar_aviso=avisos.append)
    return [str(a["To"]) for a in avisos], avisos


def teste_pede_revisao_uma_vez_e_avisa_o_comprador():
    with tempfile.TemporaryDirectory() as d:
        para, avisos = _rodar(Path(d), PRODUCAO)
        assert para == ["vendas@forn.com", "comprador@exemplo.com"]
        assert avisos[0]["Subject"] == "Re: Pedido de Orçamento nº 2026.000402"
        assert "validade" in avisos[0].get_content() and "pediu a revisão" in avisos[1].get_content()
        assert _rodar(Path(d), PRODUCAO)[0] == ["comprador@exemplo.com"], "não insiste com o fornecedor"


def teste_simulacao_resposta_automatica_e_homologacao_nao_escrevem_ao_fornecedor():
    for ambiente, kw in ((PRODUCAO, {"salvar": False}), (PRODUCAO, {"automatico": True}), (HOMOLOGACAO, {})):
        with tempfile.TemporaryDirectory() as d:
            para, avisos = _rodar(Path(d), ambiente, **kw)
            assert para == ["comprador@exemplo.com"] and "NÃO escreveu" in avisos[0].get_content()


if __name__ == "__main__":
    testes = [f for n, f in list(globals().items()) if n.startswith("teste_")]
    for f in testes:
        f()
        print("ok   ", f.__name__)
    print(f"{len(testes)} teste(s) passaram")
