"""
Monta uma caixa de e-mails de teste (.eml) para rodar o agente2.py de ponta a ponta na cotação 2026.000402.

Usa os PDFs reais do processo 349.008.1.00047 (blocos cerâmicos) e mais e-mails escritos aqui.
Os casos são: 3 propostas em PDF, uma proposta no corpo do e-mail, e e-mails sem proposta, sem
número de cotação ou que só respondem que não têm o produto.

    python testes/montar_caixa_402.py            # cria caixa_teste/ na raiz do repositório
    python agente2.py --caixa caixa_teste        # simulação: nada é gravado no RM
    python agente2.py --caixa caixa_teste --salvar   # grava na 402 e move os e-mails para processados/

Atenção: o e-mail 06 (proposta no corpo) troca os preços do 0018740 na 402 se rodar com --salvar.
"""
import os
import shutil
import sys
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

BASE = Path(os.environ.get("PASTA_PROCESSOS", r"C:\iben\agente2\PROCESSOS"))
RAIZ = Path(__file__).resolve().parent.parent
ASSUNTO = "RE: Pedido de Orçamento nº 2026.000402"
KAIO = "Kaio Pablo <kaio.martins@ext.totvs.com.br>"  # e-mail do fornecedor de teste 0018740
PALMA = "Ricardo <vendas@ceramicapalmadeouro.com.br>"
ERMIDA = "Rinaldo Gonçalves <rinaldo@ceramicaerminda.com.br>"

CITACAO = """
________________________________
De: Compras IBEN <compras@iben.eng.br>
Enviado: quarta-feira, 26 de novembro de 2026 10:00
Assunto: Pedido de Orçamento nº 2026.000402

Prezado fornecedor, solicitamos orçamento para os itens abaixo:
01.018.001.0438 BLOCO CERÂMICO DE VEDAÇÃO - 09 X 19 X 39 CM   10.439,99 UN
01.018.001.0439 BLOCO CERÂMICO DE VEDAÇÃO - 09 X 19 X 19 CM   720,00 UN
"""

# (arquivo, remetente, assunto, corpo, PDF anexo ou None)
EMAILS = [
    ("01_palma_pdf.eml", PALMA, ASSUNTO, "Bom dia, segue nosso orçamento.", "Orçamento Palma de Ouro - 00047.pdf"),
    ("02_ermida_pdf.eml", ERMIDA, ASSUNTO, "Prezados, segue proposta.", "Orçamento Ermida - 00047.pdf"),
    ("03_barrobelo_pdf_via_0018740.eml", KAIO, ASSUNTO, "Segue orçamento.", "Orçamento Barro Belo - 00047.pdf"),
    ("04_sem_numero_da_cotacao.eml", PALMA, "Orçamento blocos", "Segue orçamento.",
     "Orçamento Palma de Ouro - 00047.pdf"),
    ("05_duvida_sem_proposta.eml", PALMA, "Dúvida sobre a cotação 2026.000402",
     "Qual o endereço de entrega?" + CITACAO, None),
    ("06_proposta_no_corpo.eml", KAIO, ASSUNTO,
     "Bom dia,\n\nSegue nossa proposta:\n\n"
     "Bloco cerâmico de vedação 9x19x39 - 10.440 un - R$ 2,59/un\n"
     "Bloco cerâmico de vedação 9x19x19 - 720 un - R$ 1,49/un\n\n"
     "Frete CIF: R$ 1.850,00 (entrega na obra em Paulínia)\nPagamento: 28 dias\n"
     "Prazo de entrega: 7 dias\nValidade da proposta: 15 dias\n\nAtt,\nKaio Pablo\n" + CITACAO, None),
    ("07_nao_temos_o_produto.eml", KAIO, "Re: Pedido de Orçamento nº 2026.000402",
     "Olá, no momento não temos esse produto.\n\n"
     "Em qua., 26 de nov. de 2026 às 10:00, Compras IBEN <compras@iben.eng.br> escreveu:\n"
     "> Prezado fornecedor, solicitamos orçamento para os itens abaixo:\n", None),
]


def main(destino: Path) -> None:
    pasta_pdfs = next(BASE.glob("349.008.1.00047*"), None)
    if not pasta_pdfs:
        sys.exit(f"Pasta do processo 349.008.1.00047 não encontrada em {BASE} (ajuste PASTA_PROCESSOS)")
    shutil.rmtree(destino, ignore_errors=True)
    destino.mkdir(parents=True)
    agora = datetime.now(timezone(timedelta(hours=-3)))
    for i, (nome, de, assunto, corpo, pdf) in enumerate(EMAILS):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = de, "compras@iben.eng.br", assunto
        m["Date"] = format_datetime(agora + timedelta(minutes=i))
        m.set_content(corpo)
        if pdf:
            m.add_attachment((pasta_pdfs / pdf).read_bytes(), maintype="application", subtype="pdf", filename=pdf)
        (destino / nome).write_bytes(bytes(m))
    print(f"{len(EMAILS)} e-mail(s) em {destino}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "caixa_teste")
