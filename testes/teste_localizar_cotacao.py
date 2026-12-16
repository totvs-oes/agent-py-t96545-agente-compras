"""
Teste do identificador.localizar_cotacao sem RM: um cliente falso com cotações em várias coligadas.

O número da cotação recomeça em cada coligada (2026.000401 existe em 7 coligadas da homologação),
então a cotação só fica definida pelo número + o fornecedor convidado. Cobre: uma só aberta,
encerradas descartadas, desempate pelo fornecedor, ambiguidade (não escolhe), fornecedor em
nenhuma, AGENTE_COLIGADAS e coligada informada.

    python testes/teste_localizar_cotacao.py
"""
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from identificador import localizar_cotacao  # noqa: E402

PALMA = {"codcfo": "0000153", "nome": "CERAMICA PALMA DE OURO LTDA", "cnpj": "11.111.111/0001-11",
         "email": None, "telefone": None}
JAFE = {"codcfo": "0010786", "nome": "JAFE MATERIAIS", "cnpj": "51.768.751/0001-93", "email": None, "telefone": None}


class RmFalso:
    """cotacoes: {(numero, coligada): (status, [fornecedores])}"""

    def __init__(self, cotacoes: dict, coligada: int | None = None):
        self.cotacoes, self.coligada, self.lidas = cotacoes, coligada, []

    def com_coligada(self, coligada):
        outro = RmFalso(self.cotacoes, coligada)
        outro.lidas = self.lidas
        return outro

    def cotacoes_por_codigo(self, numero):
        return [{"coligada": col, "status": st, "data": "", "descricao": ""}
                for (n, col), (st, _) in self.cotacoes.items() if n == numero]

    def ler_cotacao(self, numero):
        self.lidas.append((numero, self.coligada))
        doc = ET.Element("CmpCotacao")
        ET.SubElement(doc, "TCCOTACAO")
        return doc

    def fornecedores_cotacao(self, _doc):
        return self.cotacoes[(self.lidas[-1][0], self.coligada)][1]


def _proposta(f):
    return {"fornecedor": {"nome": f["nome"], "cnpj": f["cnpj"]}, "itens": []}


def _localizar(rm, f=PALMA, **kw):
    return localizar_cotacao(rm, assunto="RE: Pedido de Orçamento nº 2026.000401", proposta=_proposta(f), **kw)


def teste_uma_aberta_e_as_encerradas_sao_descartadas():
    rm = RmFalso({("2026.000401", 18): ("6", [PALMA]), ("2026.000401", 42): ("1", [PALMA])})
    r = _localizar(rm)
    assert (r["codcotacao"], r["coligada"], r["fornecedor"]["codcfo"]) == ("2026.000401", 42, "0000153")
    assert ("2026.000401", 18) not in rm.lidas, "cotação encerrada nem é lida"


def teste_desempate_pelo_fornecedor():
    rm = RmFalso({("2026.000401", 26): ("1", [JAFE]), ("2026.000401", 42): ("1", [PALMA])})
    r = _localizar(rm, JAFE)
    assert r["coligada"] == 26 and r["fornecedor"]["codcfo"] == "0010786"
    assert "desempate" in r["motivo"]


def teste_ambiguo_nao_escolhe():
    rm = RmFalso({("2026.000401", 26): ("1", [PALMA]), ("2026.000401", 42): ("1", [PALMA])})
    r = _localizar(rm)
    assert r["codcotacao"] is None and "mais de uma cotação aberta" in r["erro"]
    assert "coligada 26" in r["erro"] and "coligada 42" in r["erro"]


def teste_fornecedor_em_nenhuma():
    rm = RmFalso({("2026.000401", 26): ("1", [JAFE]), ("2026.000401", 42): ("1", [JAFE])})
    r = _localizar(rm, PALMA)
    assert r["codcotacao"] is None and "não está entre os convidados" in r["erro"]


def teste_uma_aberta_sem_fornecedor_segue_para_o_aviso():
    rm = RmFalso({("2026.000401", 42): ("1", [JAFE])})
    r = _localizar(rm, PALMA)
    assert r["coligada"] == 42 and r["fornecedor"]["codcfo"] is None, "o registrador avisa com o ranking"


def teste_agente_coligadas_restringe():
    rm = RmFalso({("2026.000401", 26): ("1", [PALMA]), ("2026.000401", 42): ("1", [PALMA])})
    os.environ["AGENTE_COLIGADAS"] = "42"
    try:
        r = _localizar(rm)
    finally:
        os.environ.pop("AGENTE_COLIGADAS")
    assert r["coligada"] == 42 and ("2026.000401", 26) not in rm.lidas


def teste_so_em_coligada_nao_permitida():
    rm = RmFalso({("2026.000401", 26): ("1", [PALMA])})
    os.environ["AGENTE_COLIGADAS"] = "42"
    try:
        r = _localizar(rm)
    finally:
        os.environ.pop("AGENTE_COLIGADAS")
    assert r["codcotacao"] is None and "fora de AGENTE_COLIGADAS" in r["erro"]


def teste_coligada_informada():
    rm = RmFalso({("2026.000401", 26): ("1", [PALMA]), ("2026.000401", 42): ("1", [PALMA])})
    r = _localizar(rm, coligada=26)
    assert r["coligada"] == 26


def _com_assunto(rm, texto, f=PALMA):
    return localizar_cotacao(rm, assunto=f"RE: Pedido de Orçamento nº 2026.000401 - {texto}", proposta=_proposta(f))


def teste_coligada_no_assunto_desempata():
    rm = RmFalso({("2026.000401", 26): ("1", [PALMA]), ("2026.000401", 42): ("1", [PALMA])})
    for texto in ("Coligada 42 - IZZI RESIDENCE", "COLIGADA: 42", "Coligada nº 42"):
        r = _com_assunto(rm, texto)
        assert r["coligada"] == 42 and "citada no assunto" in r["motivo"], texto
    assert ("2026.000401", 26) not in rm.lidas


def teste_coligada_do_assunto_sem_a_cotacao_nao_usa_outra():
    rm = RmFalso({("2026.000401", 42): ("1", [PALMA])})
    r = _com_assunto(rm, "Coligada 26")
    assert r["codcotacao"] is None and "citada no assunto é a 26" in r["erro"] and not rm.lidas


def teste_coligada_do_assunto_nao_fura_agente_coligadas():
    rm = RmFalso({("2026.000401", 26): ("1", [PALMA]), ("2026.000401", 42): ("1", [PALMA])})
    os.environ["AGENTE_COLIGADAS"] = "42"
    try:
        r = _com_assunto(rm, "Coligada 26")
        informada = _localizar(rm, coligada=26)
    finally:
        os.environ.pop("AGENTE_COLIGADAS")
    assert r["codcotacao"] is None and informada["codcotacao"] is None and not rm.lidas


def teste_sem_numero():
    r = localizar_cotacao(RmFalso({}), assunto="Orçamento blocos", proposta=_proposta(PALMA))
    assert r["codcotacao"] is None and "não encontrado" in r["erro"]


if __name__ == "__main__":
    os.environ.pop("AGENTE_COLIGADAS", None)
    testes = [v for k, v in dict(globals()).items() if k.startswith("teste_")]
    for t in testes:
        t()
        print(f"ok  {t.__name__}")
    print(f"{len(testes)} teste(s) passaram")
