"""Quadro comparativo em HTML para o corpo do e-mail ao comprador.

Só tabelas e estilo na própria tag: o Outlook ignora folha de estilo, flex e grid. Todo texto que vem do RM
ou da proposta do fornecedor passa por escape.
"""
from html import escape

from equalizador import PRAZO_PAGTO_PADRAO, TAXA_MENSAL, _br

_FONTE = "font-family:Segoe UI,Arial,sans-serif;color:#1f2933;"
_TH = "padding:6px 8px;border:1px solid #d5dbe1;background:#eef1f4;font-size:12px;text-align:{};white-space:nowrap;"
_TD = "padding:6px 8px;border:1px solid #d5dbe1;font-size:13px;text-align:{};vertical-align:top;{}"
_MELHOR = "background:#e8f5e9;"
_ATENCAO = "margin:6px 0 0;padding:6px 10px;background:#fff4e5;border-left:4px solid #e08a00;font-size:13px;"
_NOTA = "margin:6px 0 0;font-size:12px;color:#5f6b76;"

_COLUNAS = [("Fornecedor", "left"), ("Preço unit.", "right"), ("Frete", "right"), ("Total equalizado", "right"),
            ("Unit. equalizado", "right"), ("Prazo", "center"), ("Pagamento", "left"), ("Tipo frete", "center")]


def _e(valor) -> str:
    return escape(str(valor))


def _celula(conteudo: str, alinhamento: str, extra: str = "") -> str:
    # Números não quebram de linha: "R$" separado do valor atrapalha a leitura
    if alinhamento != "left":
        extra += "white-space:nowrap;"
    return f'<td style="{_TD.format(alinhamento, extra)}">{conteudo}</td>'


def _linha_proposta(posicao: int, p: dict) -> str:
    fundo = _MELHOR if posicao == 1 else ""
    nome = f"{posicao}º {_e(p['nome'])}"
    if posicao == 1:
        nome = f"<strong>{nome}</strong>"
    for alerta in p["alertas"]:
        nome += f'<br><span style="font-size:11px;color:#9a5b00;">&#9888; {_e(alerta)}</span>'
    valores = [
        f"R$ {_br(p['preco'], 4)}",
        f"R$ {_br(p['frete'])}{'*' if p['frete_estimado'] else ''}",
        f"<strong>R$ {_br(p['total'])}</strong>",
        f"R$ {_br(p['unitario_equalizado'], 4)}",
        f"{p['prazo']} d" if p["prazo"] >= 0 else "?",
        _e(p["cpg"] or "?"),
        _e(p["frete_tipo"] or "?"),
    ]
    celulas = [_celula(nome, "left", fundo)]
    celulas += [_celula(v, alinhamento, fundo) for v, (_, alinhamento) in zip(valores, _COLUNAS[1:])]
    return f"<tr>{''.join(celulas)}</tr>"


def _item(q: dict, it: dict) -> str:
    partes = [f'<h3 style="margin:22px 0 2px;font-size:15px;">{_e(it["codigo"])} – {_e(it["descricao"])}</h3>',
              f'<p style="{_NOTA}margin:0 0 6px;">{_br(it["quantidade"])} {_e(it["unidade"])} · '
              f'preço de referência R$ {_br(it["preco_ref"], 4)}/{_e(it["unidade"])}</p>']
    if it["propostas"]:
        cabecalho = "".join(f'<th style="{_TH.format(a)}">{nome}</th>' for nome, a in _COLUNAS)
        linhas = "".join(_linha_proposta(i, p) for i, p in enumerate(it["propostas"], 1))
        partes.append(f'<table cellpadding="0" cellspacing="0" style="border-collapse:collapse;width:100%;">'
                      f"<tr>{cabecalho}</tr>{linhas}</table>")
    u = it.get("ultima_compra")
    if u:
        meses = (q["data_cotacao"] - u["data"]).days // 30
        idade = f", há {meses} meses" if meses >= 12 else ""
        var = ""
        if u["variacao"] is not None:
            var = " — melhor proposta " + f"{u['variacao']:+.1%}".replace(".", ",")
        partes.append(f'<p style="{_NOTA}">Última compra: R$ {_br(u["preco"], 4)}/{_e(u["unidade"])} em '
                      f'{u["data"]:%d/%m/%Y}{idade} ({_e(u["fornecedor"])}, coligada {_e(u["coligada"])}){var}</p>')
    elif "ultima_compra" in it:
        partes.append(f'<p style="{_NOTA}">Última compra: nenhum pedido aprovado deste produto</p>')
    partes += [f'<p style="{_ATENCAO}">Atenção: {_e(a)}</p>' for a in it["alertas"]]
    return "".join(partes)


def _tabela_simples(titulos: list[tuple[str, str]], linhas: list[list[str]]) -> str:
    cabecalho = "".join(f'<th style="{_TH.format(a)}">{t}</th>' for t, a in titulos)
    corpo = "".join("<tr>" + "".join(_celula(v, a) for v, (_, a) in zip(linha, titulos)) + "</tr>"
                    for linha in linhas)
    return f'<table cellpadding="0" cellspacing="0" style="border-collapse:collapse;"><tr>{cabecalho}</tr>{corpo}</table>'


def _sugestao(q: dict) -> str:
    s = q["sugestao"]
    partes = ['<h3 style="margin:18px 0 6px;font-size:15px;">Sugestão do agente (você decide)</h3>']
    if s["tipo"] == "global":
        partes.append(f'<p style="margin:0 0 8px;font-size:14px;">Fornecedor único: <strong>{_e(s["codcfo"])} '
                      f'{_e(s["nome"])}</strong> – total equalizado <strong>R$ {_br(s["total"])}</strong></p>')
        demais = [[f"{_e(cfo)} {_e(q['fornecedores'][cfo]['nome'])}", f"R$ {_br(total)}",
                   "+" + f"{total / s['total'] - 1:.1%}".replace(".", ",")] for cfo, total in s["ranking"][1:]]
        if demais:
            partes.append(_tabela_simples([("Depois", "left"), ("Total", "right"), ("Diferença", "right")], demais))
        if s["total_por_item"] < s["total"]:
            partes.append(f'<p style="{_NOTA}">Comprando o melhor de cada item sairia R$ '
                          f'{_br(s["total_por_item"])} (economia de R$ {_br(s["total"] - s["total_por_item"])}), '
                          "com mais de um fornecedor.</p>")
    elif s["por_item"]:
        linhas = [[_e(cod), f"{_e(p['codcfo'])} {_e(p['nome'])}", f"R$ {_br(p['total'])}"]
                  for cod, p in s["por_item"].items()]
        linhas.append(["<strong>Total</strong>", "", f"<strong>R$ {_br(s['total'])}</strong>"])
        partes.append(_tabela_simples([("Item", "left"), ("Fornecedor", "left"), ("Total", "right")], linhas))
        if s.get("obs"):
            partes.append(f'<p style="{_NOTA}">{_e(s["obs"])}</p>')
        if s.get("ranking_unico"):
            cfo, total = s["ranking_unico"][0]
            diferenca = total - s["total"]
            extra = f" (R$ {_br(diferenca)} a mais)" if diferenca > 0.005 else ""
            partes.append(f'<p style="{_NOTA}">Comprando tudo de um fornecedor só, o melhor seria {_e(cfo)} '
                          f'{_e(q["fornecedores"][cfo]["nome"])}: R$ {_br(total)}{extra}</p>')
    else:
        partes.append('<p style="margin:0;font-size:14px;">Sem sugestão: nenhum item tem proposta válida.</p>')
    return "".join(partes)


def html_quadro(q: dict, saudacao: str = "Olá,") -> str:
    """Documento HTML completo do quadro: sugestão primeiro, depois o detalhe de cada item."""
    julgamento = "global" if q["julgamento"] == "G" else "por item"
    notas = ["Total equalizado = preço × quantidade pedida + frete rateado."]
    if any(p["frete_estimado"] for it in q["itens"] for p in it["propostas"]):
        notas.append("* Frete estimado (proposta FOB): confirme o custo do transporte antes de decidir.")
    if TAXA_MENSAL:
        notas.append(f"Valores ajustados para pagamento em {PRAZO_PAGTO_PADRAO} dias à taxa de {TAXA_MENSAL:.2%} a.m.")
    else:
        notas.append("Sem ajuste financeiro pelo prazo de pagamento (taxa não definida).")
    return "".join([
        '<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"></head>',
        f'<body style="{_FONTE}margin:0;padding:16px;"><div style="max-width:900px;">',
        f'<p style="font-size:14px;">{_e(saudacao)}</p>',
        f'<p style="font-size:14px;">As propostas da cotação <strong>{_e(q["codcotacao"])}</strong> registradas até '
        f"agora foram equalizadas (julgamento {julgamento}). Nada foi alterado no RM: a escolha do vencedor é "
        "sua.</p>",
        _sugestao(q),
        "".join(_item(q, it) for it in q["itens"]),
        "".join(f'<p style="{_NOTA}">{_e(n)}</p>' for n in notas),
        f'<p style="{_NOTA}margin-top:16px;">— Agente de Compras IBEN (mensagem automática)</p>',
        "</div></body></html>",
    ])
