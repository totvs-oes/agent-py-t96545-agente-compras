"""Descobre a cotação do RM e o fornecedor a que uma proposta se refere."""
import os
import re
import unicodedata
from difflib import SequenceMatcher

from rm_client import RmClient

_COTACAO_RE = re.compile(r"\b20\d{2}\.\d{6}\b")
# "Coligada 42", "Coligada: 42", "Coligada nº 42", como vai no assunto do pedido de orçamento
_COLIGADA_RE = re.compile(r"\bcoligada\s*(?:n[º°o]\.?\s*)?[:#-]?\s*(\d{1,3})\b", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_TELEFONE_RE = re.compile(r"\(?\d{2}\)?[\s.-]*9?[\s.]*\d{4}[\s.-]?\d{4}")

# Em homologação os e-mails dos fornecedores estão mascarados com o da IBEN, e domínios
# genéricos são de pessoas físicas: nenhum dos dois identifica a empresa
_DOMINIOS_SEM_VALOR = {"iben.eng.br", "construtoraiben.com.br", "gmail.com", "hotmail.com", "outlook.com",
                       "yahoo.com", "yahoo.com.br", "uol.com.br", "bol.com.br", "terra.com.br", "live.com"}
_PALAVRAS_GENERICAS = {"CERAMICA", "LTDA", "ME", "EPP", "EIRELI", "SA", "S/A", "COMERCIO", "INDUSTRIA", "DE",
                       "DO", "DA", "DOS", "DAS", "E", "MATERIAIS", "MATERIAL", "CONSTRUCAO", "DISTRIBUIDORA"}

SCORE_MINIMO = 0.8
MARGEM_MINIMA = 0.2


def _so_digitos(texto) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().upper()


def _tokens_distintivos(nome: str) -> set[str]:
    return {t for t in re.findall(r"[A-Z0-9]{3,}", _sem_acento(nome)) if t not in _PALAVRAS_GENERICAS}


def _dominio(email: str) -> str:
    return email.rsplit("@", 1)[-1].lower() if email and "@" in email else ""


def coligadas_permitidas() -> set[int]:
    """AGENTE_COLIGADAS=42 (homologação) limita onde o agente pode ler e gravar. Vazio = todas."""
    return {int(c) for c in os.environ.get("AGENTE_COLIGADAS", "").replace(";", ",").split(",") if c.strip()}


def coligada_do_assunto(assunto: str) -> int | None:
    """Coligada citada no assunto. None se não houver, ou se houver mais de uma diferente."""
    citadas = {int(c) for c in _COLIGADA_RE.findall(assunto or "")}
    return citadas.pop() if len(citadas) == 1 else None


def _numeros_citados(*, assunto: str, corpo: str, nome_arquivo: str, texto_pdf: str) -> list[tuple[str, str]]:
    numeros: list[tuple[str, str]] = []
    for fonte, texto in (("assunto", assunto), ("corpo", corpo), ("arquivo", nome_arquivo), ("pdf", texto_pdf)):
        for numero in _COTACAO_RE.findall(texto or ""):
            if numero not in [n for n, _ in numeros]:
                numeros.append((numero, fonte))
    return numeros


def localizar_cotacao(rm: RmClient, *, codcotacao: str | None = None, codfornecedor: str | None = None,
                      assunto: str = "", corpo: str = "", nome_arquivo: str = "", texto_pdf: str = "",
                      proposta: dict | None = None, remetente: str = "", coligada: int | None = None) -> dict:
    """Acha a cotação (número + coligada) e o fornecedor da proposta.

    O número da cotação recomeça em cada coligada, então ele sozinho não basta. Se a coligada vier
    informada ou citada no assunto, só ela é considerada. Sem isso, o número é procurado em todas as
    coligadas (ou só nas de AGENTE_COLIGADAS), as encerradas são descartadas e o desempate é pelo fornecedor, que precisa estar entre os convidados. Sobrando mais de uma, nada é escolhido.

    Retorno: {"codcotacao", "coligada", "doc", "rm" (cliente na coligada certa), "fornecedor" (resultado
    de identificar_fornecedor, ou None quando informado), "motivo", "candidatas"}. Sem cotação definida,
    "codcotacao" vem None e "erro" diz o que faltou.
    """
    numeros = ([(codcotacao, "informada")] if codcotacao else
               _numeros_citados(assunto=assunto, corpo=corpo, nome_arquivo=nome_arquivo, texto_pdf=texto_pdf))
    vazio = {"codcotacao": None, "coligada": None, "doc": None, "rm": rm, "fornecedor": None, "candidatas": []}
    if not numeros:
        return {**vazio, "erro": "a cotação (número da cotação não encontrado)"}

    permitidas = coligadas_permitidas()

    origem = "informada"
    if coligada is None:
        coligada, origem = coligada_do_assunto(assunto), "citada no assunto"

    abertas, descartes = [], []
    for numero, fonte in numeros:
        for c in rm.cotacoes_por_codigo(numero):
            if permitidas and c["coligada"] not in permitidas:
                descartes.append(f"{numero} na coligada {c['coligada']} (fora de AGENTE_COLIGADAS)")
            elif coligada is not None and c["coligada"] != coligada:
                descartes.append(f"{numero} na coligada {c['coligada']} (a coligada {origem} é a {coligada})")
            elif c["status"] == "6":
                descartes.append(f"{numero} na coligada {c['coligada']} (encerrada)")
            else:
                abertas.append({"codcotacao": numero, "fonte": fonte, **c})

    if not abertas:
        detalhe = "; ".join(descartes) if descartes else f"nenhum dos números existe no RM: {[n for n, _ in numeros]}"
        return {**vazio, "erro": f"a cotação ({detalhe})"}

    candidatas = []
    for c in abertas:
        rmc = rm.com_coligada(c["coligada"])
        doc = rmc.ler_cotacao(c["codcotacao"])
        fornecedores = rmc.fornecedores_cotacao(doc)

        if codfornecedor:
            forn = None
            casa = any(f["codcfo"] == codfornecedor for f in fornecedores)
        else:
            forn = identificar_fornecedor(fornecedores, proposta=proposta, texto_pdf=texto_pdf,
                                          remetente=remetente, corpo=corpo)
            casa = bool(forn["codcfo"])
        candidatas.append({**c, "doc": doc, "rm": rmc, "fornecedor": forn, "casa": casa})

    resumo = [f"{c['codcotacao']}/coligada {c['coligada']}" for c in candidatas]
    casam = [c for c in candidatas if c["casa"]]

    if len(casam) > 1:
        return {**vazio, "candidatas": resumo,
                "erro": "a cotação (o número e o fornecedor batem com mais de uma cotação aberta: "
                        f"{', '.join(r for r, c in zip(resumo, candidatas) if c['casa'])})"}

    # Uma só cotação aberta com esse número: segue com ela mesmo sem o fornecedor identificado,
    # para o aviso ao comprador trazer o ranking dos convidados
    escolhida = casam[0] if casam else (candidatas[0] if len(candidatas) == 1 else None)

    if escolhida is None:
        return {**vazio, "candidatas": resumo,
                "erro": f"a cotação (o fornecedor não está entre os convidados de nenhuma das {len(candidatas)} "
                        f"cotações abertas com esse número: {', '.join(resumo)})"}
    motivo = f"encontrada no {escolhida['fonte']}, coligada {escolhida['coligada']}"

    if coligada is not None:
        motivo += f" (coligada {origem})"
    if len(candidatas) > 1:
        motivo += f" (desempate pelo fornecedor entre {len(candidatas)} coligadas)"

    return {"codcotacao": escolhida["codcotacao"], "coligada": escolhida["coligada"], "doc": escolhida["doc"],
            "rm": escolhida["rm"], "fornecedor": escolhida["fornecedor"], "motivo": motivo, "candidatas": resumo}


def _pontuar(forn: dict, *, cnpjs: set[str], emails: set[str], telefones: set[str], nome_extraido: str,
             texto: str) -> tuple[float, str]:
    """Maior evidência de que a proposta é deste fornecedor (0 a 1) e a descrição dela."""
    evidencias = []

    cnpj = _so_digitos(forn.get("cnpj"))
    if len(cnpj) >= 11 and cnpj in cnpjs:
        evidencias.append((1.0, f"CNPJ {forn['cnpj']}"))

    email_cad = (forn.get("email") or "").lower()
    if email_cad and _dominio(email_cad) not in _DOMINIOS_SEM_VALOR:
        if email_cad in emails:
            evidencias.append((0.95, f"e-mail {email_cad}"))
        elif _dominio(email_cad) in {_dominio(e) for e in emails}:
            evidencias.append((0.9, f"domínio {_dominio(email_cad)}"))

    tel = _so_digitos(forn.get("telefone"))[-8:]
    if len(tel) == 8 and tel in telefones:
        evidencias.append((0.8, f"telefone {forn['telefone']}"))

    tokens = _tokens_distintivos(forn.get("nome") or "")
    if tokens:
        texto_norm = _sem_acento(texto)
        presentes = {t for t in tokens if t in texto_norm}
        if presentes == tokens:
            evidencias.append((0.85, f"nome ({', '.join(sorted(tokens))}) no documento"))
        elif nome_extraido:
            sim = SequenceMatcher(None, " ".join(sorted(tokens)),
                                  " ".join(sorted(_tokens_distintivos(nome_extraido)))).ratio()
            if sim >= 0.8:
                evidencias.append((0.8 * sim, f"nome parecido ({nome_extraido}, {sim:.0%})"))

    if not evidencias:
        return 0.0, ""
    melhor = max(evidencias)
    reforco = 0.05 * (len(evidencias) - 1)
    return min(1.0, melhor[0] + reforco), "; ".join(e for _, e in sorted(evidencias, reverse=True))


def identificar_fornecedor(fornecedores: list[dict], *, proposta: dict | None = None, texto_pdf: str = "",
                           remetente: str = "", corpo: str = "") -> dict:
    """
    Escolhe, entre os fornecedores convidados da cotação, o que emitiu a proposta.
    Retorno: {"codcfo", "nome", "score", "motivo", "ranking"} (codcfo None se não houver evidência clara).
    """
    dados = (proposta or {}).get("fornecedor") or {}
    texto = " ".join(filter(None, [texto_pdf, corpo, remetente, " ".join(str(v) for v in dados.values() if v)]))

    cnpjs = {_so_digitos(m) for m in re.findall(r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}", texto)}
    emails = {e.lower() for e in _EMAIL_RE.findall(texto)}
    telefones = {_so_digitos(t)[-8:] for t in _TELEFONE_RE.findall(texto)}

    ranking = []
    for forn in fornecedores:
        score, motivo = _pontuar(forn, cnpjs=cnpjs, emails=emails, telefones=telefones,
                                 nome_extraido=dados.get("nome") or "", texto=texto)
        ranking.append({"codcfo": forn["codcfo"], "nome": forn.get("nome"), "score": score, "motivo": motivo})
    ranking.sort(key=lambda r: r["score"], reverse=True)

    if not ranking or ranking[0]["score"] < SCORE_MINIMO:
        return {"codcfo": None, "nome": None, "score": ranking[0]["score"] if ranking else 0.0,
                "motivo": "nenhum fornecedor convidado com evidência suficiente", "ranking": ranking}
    if len(ranking) > 1 and ranking[0]["score"] - ranking[1]["score"] < MARGEM_MINIMA:
        return {"codcfo": None, "nome": None, "score": ranking[0]["score"],
                "motivo": f"empate entre {ranking[0]['codcfo']} e {ranking[1]['codcfo']}", "ranking": ranking}
    melhor = ranking[0]
    return {**melhor, "ranking": ranking}
