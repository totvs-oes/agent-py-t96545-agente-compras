"""
Alerta de prazo de pagamento abaixo do mínimo no quadro comparativo. Roda sem RM.

    python testes/teste_prazo_pagamento.py
"""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from equalizador import _alerta_pagamento, montar_quadro, texto_quadro  # noqa: E402
from quadro_html import html_quadro  # noqa: E402


def teste_so_alerta_abaixo_do_minimo():
    for nome in ("A VISTA", "7 DIAS", "14 DDL", "ENTRADA/30 DIAS", "10/40 DIAS"):
        assert _alerta_pagamento(nome), nome
    for nome in ("15 DIAS", "28 DIAS", "30/60 DIAS", "MEDIÇÃO MENSAL", "", None):
        assert not _alerta_pagamento(nome), nome


def teste_alerta_aparece_no_quadro():
    orc = "".join(f"<TCORCAMENTO><CODCFO>{c}</CODCFO><NOMECPG>{cpg}</NOMECPG></TCORCAMENTO>"
                  f"<TCITMORCAMENTO><CODCFO>{c}</CODCFO><IDMOV>1</IDMOV><NSEQITMMOV>1</NSEQITMMOV>"
                  f"<STSITEM>0</STSITEM><VALCOTACAO>10</VALCOTACAO></TCITMORCAMENTO>"
                  for c, cpg in (("A", "7 DIAS"), ("B", "28 DIAS")))
    q = montar_quadro(ET.fromstring(
        "<x><TCCOTACAO><CODCOTACAO>1</CODCOTACAO><DATCOTACAO>2026-12-01</DATCOTACAO></TCCOTACAO>"
        "<TCCOTACAOITMMOV><IDMOV>1</IDMOV><NSEQITMMOV>1</NSEQITMMOV><CODIGOPRD>X</CODIGOPRD>"
        "<QUANTIDADE>2</QUANTIDADE><CODUND>UN</CODUND></TCCOTACAOITMMOV>" + orc + "</x>"))
    alertas = {p["codcfo"]: p["alertas"] for p in q["itens"][0]["propostas"]}
    assert any("abaixo do mínimo" in a for a in alertas["A"])
    assert not any("abaixo do mínimo" in a for a in alertas["B"])
    assert texto_quadro(q).count("abaixo do mínimo") == 1 and html_quadro(q).count("abaixo do mínimo") == 1


if __name__ == "__main__":
    testes = [f for n, f in list(globals().items()) if n.startswith("teste_")]
    for f in testes:
        f()
        print("ok   ", f.__name__)
    print(f"{len(testes)} teste(s) passaram")
