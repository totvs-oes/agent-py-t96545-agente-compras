import json
import os
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

_PDF_API_URL = os.environ.get("PDF_EXTRACTOR_URL", "http://localhost:8000")
_TOKEN = os.environ.get("TOKEN_API_LLM", "")

_PROMPT = (
    "Você é um assistente de compras. Extraia do orçamento do fornecedor os dados abaixo. "
    "Use null quando a informação não estiver presente. "
    "Para itens com múltiplas linhas de produto, liste todos. "
    "Números no documento estão em formato brasileiro: ponto separa milhar e vírgula separa decimal (ex.: '4.088,12' = 4088.12; '10,440' milheiros = 10.44). "
    "Preços sempre em reais, sem símbolo. preco_unitario é o preço do material na unidade de venda do fornecedor, "
    "copiado exatamente como aparece no documento: NUNCA converta unidade nem divida/multiplique o valor "
    "(se o documento diz R$ 2.694,81 por milheiro, preco_unitario = 2694.81 e unidade = milheiro). "
    "Se houver preço FOB e CIF, use o FOB (sem frete). valor_total é o total da linha como aparece no documento. "
    "Unidade: copie a unidade de venda como está no documento (ex.: UN, milheiro, MIL PÇS, CX, M3). "
    "contato é o vendedor/representante do FORNECEDOR que assina ou emite a proposta; "
    "nunca use o nome ou e-mail do cliente (comprador, obra, IBEN). "
    "Em fornecedor, preencha os dados da empresa que EMITE a proposta (razão social, CNPJ, e-mail, telefone), "
    "nunca os do cliente. "
    "condicao_pagamento_dias: lista com os dias de cada parcela a partir do faturamento "
    "(ex.: '28 dias' -> [28]; '30/60/90 DDL' -> [30, 60, 90]; 'à vista' -> [0]; 'entrada + 30' -> [0, 30]); "
    "null se não informado. Se houver prazos diferentes para material e frete, use o do material. "
    "frete_tipo: CIF se o fornecedor entrega/paga o frete (incluso ou cobrado à parte), FOB se o cliente retira ou "
    "paga o frete à transportadora, SEM_FRETE se não há frete; null se o documento não diz. "
    "Se a tabela de preços tem colunas separadas de valor FOB e valor CIF, o frete_tipo é o da coluna em que está o "
    "preço cotado (ex.: preço só na coluna 'VL FOB' -> FOB). Cláusulas gerais ou condicionais das condições de venda "
    "(ex.: 'Para fornecimento CIF, a descarga...', 'para preços CIF forneceremos cargas fechadas') não definem o tipo. "
    "Frete é só o transporte do material até a obra: responsabilidade por máquinas, equipamentos ou ferramentas "
    "(ex.: 'por conta da construtora') NÃO é frete. Em proposta só de serviço/mão de obra, sem transporte de "
    "material citado, frete_tipo = null. "
    "frete_evidencia: copie literalmente o trecho do documento em que você se baseou para frete_tipo/frete_valor_total "
    "(ex.: 'Frete: CIF', 'Valor do frete R$ 350,00', 'retirada na fábrica'); null se o documento não fala de frete "
    "— e nesse caso frete_tipo e frete_valor_total também são null. "
    "frete_valor_total: valor total em reais do frete cobrado à parte do preço do material (somando todas as "
    "linhas e cargas); null se o frete estiver embutido no preço ou não for informado. "
    "Se o frete vier por unidade em cada linha (ex.: coluna 'R$ Frete' por milheiro), preencha frete_unitario do item, "
    "na mesma unidade do preco_unitario; não confunda com frete por viagem/carga. "
    "Preencha prazo_entrega somente se o documento disser explicitamente o prazo de ENTREGA do material; "
    "não use prazo de pagamento (ex.: '30 DD', '15 DD' do frete), validade nem prazo de faturamento. "
    "Prazo de entrega e validade: se o documento informar em dias, preencha os campos *_dias; "
    "se informar uma data, preencha os campos *_data no formato AAAA-MM-DD e deixe *_dias null. "
    "Nunca calcule dias a partir de datas. "
    "observacoes: no máximo 5 frases curtas (até 150 caracteres cada), só com o que muda o custo ou a decisão de "
    "compra e não cabe nos outros campos, sempre com os valores: preço alternativo (ex.: 'Opção "
    "marca X: R$ 12,50/UN', 'Sem instalação: R$ 30,00/m'), outra opção de marca/modelo, desconto, pedido ou carga mínima, "
    "cobrança extra (paletes, frete de retorno), impostos não inclusos, itens excluídos ou por conta do cliente. "
    "Não copie cláusulas padrão (certificação, garantia, aspectos estéticos, forma de descarga) nem repita "
    "pagamento, prazo, validade ou frete já informados. Nas alternativas, o preço principal (a primeira/padrão "
    "oferta) fica em preco_unitario e a alternativa vai só em observacoes. Lista vazia se não houver."
)

_SCHEMA = json.dumps({
    "type": "object",
    "properties": {
        "num_orcamento": {"type": ["string", "null"]},
        "fornecedor": {
            "type": "object",
            "properties": {
                "nome": {"type": ["string", "null"]},
                "cnpj": {"type": ["string", "null"]},
                "email": {"type": ["string", "null"]},
                "telefone": {"type": ["string", "null"]},
            },
        },
        "contato": {"type": ["string", "null"]},
        "condicao_pagamento": {"type": ["string", "null"]},
        "prazo_entrega_dias": {"type": ["integer", "null"]},
        "prazo_entrega_data": {"type": ["string", "null"], "format": "date"},
        "validade_dias": {"type": ["integer", "null"]},
        "validade_data": {"type": ["string", "null"], "format": "date"},
        "frete": {"type": ["string", "null"]},
        "frete_tipo": {"type": ["string", "null"], "enum": ["CIF", "FOB", "SEM_FRETE", None]},
        "frete_valor_total": {"type": ["number", "null"]},
        "frete_evidencia": {"type": ["string", "null"]},
        "observacoes": {"type": "array", "items": {"type": "string"}},
        "condicao_pagamento_dias": {"type": ["array", "null"], "items": {"type": "integer"}},
        "itens": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "descricao_fornecedor": {"type": "string"},
                    "codigo_fornecedor":    {"type": ["string", "null"]},
                    "quantidade":          {"type": ["number", "null"]},
                    "unidade":             {"type": ["string", "null"]},
                    "preco_unitario":      {"type": ["number", "null"]},
                    "valor_total":         {"type": ["number", "null"]},
                    "frete_unitario":      {"type": ["number", "null"]},
                },
                "required": ["descricao_fornecedor", "preco_unitario"],
            },
        },
    },
    "required": ["itens"],
})


def extrair_proposta_texto(texto: str, token: str | None = None) -> dict:
    """Mesma extração do PDF, para proposta escrita no corpo do e-mail (ou outro texto).

    Chama o LLM direto pelo proxy, com as mesmas mensagens que a API de PDF monta, para os
    dois caminhos darem o mesmo tipo de resultado.
    """
    from openai import OpenAI

    base_url = os.environ.get("LLM_BASE_API_URL")
    if not base_url:
        raise RuntimeError("LLM_BASE_API_URL não configurado no .env")
    client = OpenAI(base_url=base_url, api_key=token or _TOKEN or "no-key")
    resp = client.chat.completions.create(
        model=os.environ.get("LLM_MODEL", "gpt-4o"),
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": (
                "Você é um assistente que extrai informações de documentos. "
                "Responda SEMPRE com JSON válido seguindo EXATAMENTE este JSON Schema e nada mais — "
                f"sem markdown, sem ```json, apenas o objeto JSON puro.\n\nJSON Schema:\n{_SCHEMA}")},
            {"role": "user", "content": f"TEXTO DO DOCUMENTO:\n\n{texto}\n\n---\n\n{_PROMPT}"},
        ],
    )
    resultado = json.loads(resp.choices[0].message.content or "{}")
    resultado.setdefault("itens", [])
    return resultado


def ler_texto(caminho: str | Path) -> str:
    """Texto bruto da proposta: PDF pela API de transcrição, .txt direto do arquivo."""
    caminho = Path(caminho)
    if caminho.suffix.lower() == ".txt":
        return caminho.read_text(encoding="utf-8")
    return transcrever_pdf(caminho)


def extrair(caminho: str | Path, token: str | None = None) -> dict:
    """Proposta de um arquivo: PDF pela API de extração, .txt (corpo do e-mail) direto pelo LLM."""
    caminho = Path(caminho)
    if caminho.suffix.lower() == ".txt":
        return extrair_proposta_texto(caminho.read_text(encoding="utf-8"), token=token)
    return extrair_proposta(caminho, token=token)


def transcrever_pdf(caminho_pdf: str | Path) -> str:
    """Texto bruto do PDF (sem LLM). Usado para achar números com regex: cotação, CNPJ, telefone."""
    caminho = Path(caminho_pdf)
    with caminho.open("rb") as f:
        resp = requests.post(
            f"{_PDF_API_URL}/api/v1/transcricoes/",
            files={"arquivo": (caminho.name, f, "application/pdf")},
            timeout=60,
        )
    if not resp.ok:
        raise RuntimeError(f"Erro na API de transcrição[{resp.status_code}]: {resp.text[:300]}")
    return resp.json().get("texto", "")


def extrair_proposta(caminho_pdf: str | Path, token: str | None = None) -> dict:
    """ 
        Envia o PDF para a API de extração e retorna o dict da proposta.
        Levanta RuntimeError em caso de falha HTTP.
    """
    caminho = Path(caminho_pdf)
    tok = token or _TOKEN

    with caminho.open("rb") as f:
        resp = requests.post(
            f"{_PDF_API_URL}/api/v1/extracoes/",
            headers={"Authorization": f"Bearer {tok}"} if tok else {},
            files={"arquivo": (caminho.name, f, "application/pdf")},
            data={"prompt": _PROMPT, "schema": _SCHEMA, "temperature": 0.0},
            timeout=60,
        )

    if not resp.ok:
        raise RuntimeError(
            f"Erro na API de extração[{resp.status_code}]: {resp.text[:300]}"
        )

    body = resp.json()
    return body["resultado"]