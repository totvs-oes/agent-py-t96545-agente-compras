"""
Avaliação em lote: extração + tradução de produto nos processos reais de compra.

Cada pasta é um processo: o PDF da solicitação (SC / Pedido de cotação)
faz o papel dos itens da cotação no RM, e os demais PDFs são as propostas dos fornecedores.
Para cada proposta: extrai (API de PDF, com OCR), traduz contra os itens do pedido e conta:
  - itens extraídos, aprovados (casados automaticamente) e pendentes por motivo;
  - "contas batem": preço × quantidade confere com o total da linha (checagem da própria extração).

Aprovado não quer dizer certo: a conferência fina continua manual (veja o JSON salvo).
Não grava nada no RM. Precisa da API de PDF no ar.

    python testes/avaliar_lote.py
    python testes/avaliar_lote.py --comparar resultados_lote/avaliacao_2026-11-26.json
"""
import argparse
import json
import os
import re
import sys
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

RAIZ_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ_REPO))
from extrator import extrair_proposta  # noqa: E402
from tradutor import traduzir_itens  # noqa: E402

PEDIDO_RE = re.compile(r"^(sc\b|sc -|solic|pedido de cota|requisi)", re.I)
OC_RE = re.compile(r"^oc\b", re.I)


def _itens_do_pedido(pdf: Path) -> list[dict]:
    prop = extrair_proposta(pdf)
    return [{"idprd": str(i), "codigo": it.get("codigo_fornecedor") or f"ITEM{i}",
             "descricao": it.get("descricao_fornecedor") or "", "quantidade": it.get("quantidade"),
             "unidade": it.get("unidade"), "preco_ref": None}
            for i, it in enumerate(prop.get("itens", []), 1)]


def _contas_batem(it: dict) -> bool | None:
    p, q, t = it.get("preco_unitario"), it.get("quantidade"), it.get("valor_total")
    if not (p and q and t):
        return None
    return abs(p * q - t) <= max(0.02 * t, 0.05)


def avaliar_pasta(pasta: Path) -> dict:
    pdfs = sorted(pasta.glob("*.[pP][dD][fF]"))
    pedidos = [p for p in pdfs if PEDIDO_RE.match(p.name)]
    propostas = [p for p in pdfs if p not in pedidos and not OC_RE.match(p.name)]
    res = {"pasta": pasta.name, "pedido": None, "itens_pedido": [], "propostas": []}
    if not pedidos:
        res["erro"] = "sem PDF de pedido"
        return res
    res["pedido"] = pedidos[0].name
    try:
        itens_rm = _itens_do_pedido(pedidos[0])
        res["itens_pedido"] = itens_rm
    except Exception as e:
        res["erro"] = f"falha no pedido: {e}"
        return res
    if not itens_rm:
        res["erro"] = "nenhum item lido no pedido"
        return res
    for prop in propostas:
        r = {"arquivo": prop.name}
        try:
            p = extrair_proposta(prop)
            r["cabecalho"] = {k: p.get(k) for k in ("num_orcamento", "contato", "condicao_pagamento",
                                                    "prazo_entrega_dias", "prazo_entrega_data", "validade_dias",
                                                    "validade_data", "frete_tipo", "frete_valor_total",
                                                    "observacoes")}
            r["itens"] = []
            for t in traduzir_itens(p.get("itens", []), itens_rm):
                f = t["item_forn"]
                r["itens"].append({
                    "forn": f.get("descricao_fornecedor"), "qtd": f.get("quantidade"), "un": f.get("unidade"),
                    "preco": f.get("preco_unitario"), "total": f.get("valor_total"), "contas_batem": _contas_batem(f),
                    "rm": (t["item_rm"] or {}).get("descricao"), "rm_qtd": (t["item_rm"] or {}).get("quantidade"),
                    "rm_un": (t["item_rm"] or {}).get("unidade"), "fator": t["fator"], "conf": t["confianca"],
                    "metodo": t["metodo"], "aprovado": t["aprovado"], "motivo": t["motivo"],
                })
        except Exception as e:
            r["erro"] = f"{type(e).__name__}: {e}"
            r["trace"] = traceback.format_exc()[-800:]
        res["propostas"].append(r)
    return res


def _categoria(i: dict) -> str:
    m = (i.get("motivo") or "").lower()
    for chave, cat in (("erro llm", "erro do LLM"), ("mesmo item da cotação", "dois itens no mesmo"),
                       ("especificação divergente", "especificação divergente"),
                       ("unidades diferentes sem conversão", "unidade sem conversão"),
                       ("quantidade não bate", "quantidade"), ("total da linha", "preço"),
                       ("preço de referência", "preço"), ("sem preço", "preço")):
        if chave in m:
            return cat
    return "sem item correspondente" if i.get("metodo") == "sem_match" else "confiança baixa"


def resumo(resultados: list[dict]) -> dict:
    t = Counter()
    pend = Counter()
    for r in resultados:
        if r.get("erro"):
            t["pastas_com_erro"] += 1
            continue
        t["pastas"] += 1
        for p in r["propostas"]:
            t["propostas"] += 1
            if p.get("erro"):
                t["propostas_com_erro"] += 1
                continue
            if not p["itens"]:
                t["propostas_sem_itens"] += 1
            for i in p["itens"]:
                t["itens"] += 1
                t["aprovados"] += bool(i["aprovado"])
                if i.get("contas_batem") is not None:
                    t["com_total"] += 1
                    t["contas_batem"] += bool(i["contas_batem"])
                if not i["aprovado"]:
                    pend[_categoria(i)] += 1
    return {**t, "pendencias": dict(pend.most_common())}


def _pct(a: int, b: int) -> str:
    return f"{100 * a / b:.0f}%" if b else "-"


def imprimir(resultados: list[dict], anterior: dict | None) -> None:
    for r in resultados:
        print(f"\n### {r['pasta']} | pedido {r['pedido']} | {len(r['itens_pedido'])} item(ns)")
        if r.get("erro"):
            print(f"   ERRO: {r['erro']}")
            continue
        for p in r["propostas"]:
            if p.get("erro"):
                print(f"   -- {p['arquivo']}: ERRO {p['erro']}")
                continue
            ap = sum(i["aprovado"] for i in p["itens"])
            print(f"   -- {p['arquivo']}: {ap}/{len(p['itens'])} aprovados")
    s = resumo(resultados)
    linhas = [
        ("Pastas avaliadas", s.get("pastas", 0), None),
        ("Pastas com erro no pedido", s.get("pastas_com_erro", 0), None),
        ("Propostas", s.get("propostas", 0), None),
        ("Propostas com erro / sem itens", f"{s.get('propostas_com_erro', 0)} / {s.get('propostas_sem_itens', 0)}", None),
        ("Itens extraídos", s.get("itens", 0), None),
        ("Aprovados (casados sozinhos)", f"{s.get('aprovados', 0)} ({_pct(s.get('aprovados', 0), s.get('itens', 0))})", None),
        ("Contas batem (preço × qtd = total)", f"{s.get('contas_batem', 0)} de {s.get('com_total', 0)} "
                                               f"({_pct(s.get('contas_batem', 0), s.get('com_total', 0))})", None),
    ]
    print("\n" + "=" * 70 + "\nRESUMO DO LOTE")
    for nome, valor, _ in linhas:
        print(f"  {nome:38} {valor}")
    print("  Pendências por motivo:", s["pendencias"])
    if anterior:
        print("\nRodada anterior:")
        print(f"  {'Itens extraídos':38} {anterior.get('itens', 0)}")
        print(f"  {'Aprovados':38} {anterior.get('aprovados', 0)} ({_pct(anterior.get('aprovados', 0), anterior.get('itens', 0))})")
        print(f"  {'Pastas com erro no pedido':38} {anterior.get('pastas_com_erro', 0)}")
        print(f"  {'Propostas com erro':38} {anterior.get('propostas_com_erro', 0)}")
        print("  Pendências por motivo:", anterior["pendencias"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Avaliação em lote da extração e tradução de produto")
    ap.add_argument("--raiz", default=os.environ.get("PASTA_PROCESSOS", r"C:\iben\agente2\PROCESSOS"))
    ap.add_argument("--saida", default=str(RAIZ_REPO / "resultados_lote" / f"avaliacao_{datetime.now():%Y-%m-%d_%H%M}.json"))
    ap.add_argument("--comparar", help="JSON de uma rodada anterior")
    ap.add_argument("--paralelo", type=int, default=4)
    a = ap.parse_args()

    pastas = sorted(p for p in Path(a.raiz).iterdir() if p.is_dir())
    with ThreadPoolExecutor(max_workers=a.paralelo) as ex:
        resultados = list(ex.map(avaliar_pasta, pastas))
    saida = Path(a.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(json.dumps(resultados, ensure_ascii=False, indent=1), encoding="utf-8")
    anterior = resumo(json.loads(Path(a.comparar).read_text(encoding="utf-8"))) if a.comparar else None
    imprimir(resultados, anterior)
    print(f"\nDetalhe salvo em {saida}")
