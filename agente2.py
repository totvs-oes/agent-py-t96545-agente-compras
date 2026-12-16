"""
Agente 2 de ponta a ponta: lê os e-mails de proposta, registra no RM e equaliza as cotações que fecharam.

A caixa de entrada, por enquanto, é uma pasta de arquivos .eml (o formato que o IMAP também entrega).
Sem --salvar é tudo simulação: nada é gravado no RM e nenhum e-mail é movido.
"""
import argparse
import hashlib
import json
import logging
import re
import os
import shutil
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

import requests
from dotenv import load_dotenv
from openai import OpenAIError

from extrator import extrair_proposta_texto
from caixa_imap import CaixaImap, uid_do_arquivo
from equalizador import MIN_PROPOSTAS, equalizar, texto_quadro
from notificador import _REMETENTE, _destinatario, aviso_quadro, aviso_sem_resposta, enviar
from registrador import registrar
from revisao_fornecedor import tratar_incompletas
from rm_client import RmClient, RmRecusouGravacao
from sem_resposta import pendencias

load_dotenv()
log = logging.getLogger("agente2")

TENTATIVAS_ANTES_DE_AVISAR = int(os.environ.get("TENTATIVAS_ANTES_DE_AVISAR") or 3)
MAX_HORAS_TENTATIVA = float(os.environ.get("MAX_HORAS_TENTATIVA") or 24)


def _ler_email(caminho: Path) -> EmailMessage:
    return BytesParser(policy=policy.default).parsebytes(caminho.read_bytes())


def _corpo(msg: EmailMessage) -> str:
    parte = msg.get_body(preferencelist=("plain", "html"))
    if parte is None:
        return ""
    texto = parte.get_content()
    return re.sub(r"<[^>]+>", " ", texto) if parte.get_content_subtype() == "html" else texto


def _pdfs(msg: EmailMessage, destino: Path) -> list[Path]:
    arquivos = []
    for anexo in msg.iter_attachments():
        nome = anexo.get_filename() or ""
        if nome.lower().endswith(".pdf") or anexo.get_content_type() == "application/pdf":
            arq = destino / (Path(nome).name or f"anexo{len(arquivos) + 1}.pdf")
            arq.write_bytes(anexo.get_payload(decode=True))
            arquivos.append(arq)
    return arquivos


# Início do e-mail citado numa resposta ("De: ... Enviado:", "Em ... escreveu:", "-----Original Message-----").
# A citação traz o pedido de orçamento original, com os itens e quantidades sem preço: não pode ir para a extração.
_CITACAO_RE = re.compile(
    r"^\s*(?:-{2,}\s*(?:original message|mensagem original)\s*-{2,}"
    r"|(?:de|from):\s.*\n(?:.*\n){0,4}?\s*(?:enviad[oa]|sent|data|date|para|to):"
    r"|(?:em|on)\s.{5,120}\s(?:escreveu|wrote):)",
    re.IGNORECASE | re.MULTILINE)
_PRECO_RE = re.compile(r"R\$\s*\d|\d+,\d{2}\b")


def _sem_citacao(corpo: str) -> str:
    """Só o que o fornecedor escreveu: corta o e-mail citado e as linhas com '>'."""
    m = _CITACAO_RE.search(corpo)
    texto = corpo[:m.start()] if m else corpo
    return "\n".join(l for l in texto.splitlines() if not l.lstrip().startswith(">")).strip()


def _proposta_no_corpo(msg: EmailMessage, corpo: str, destino: Path) -> tuple[Path, dict] | None:
    """Proposta escrita no corpo do e-mail. Devolve (arquivo .txt, proposta extraída) ou None.

    O .txt (cabeçalho + texto do fornecedor) faz o papel do PDF: entra na identificação e é o que
    fica anexado na cotação do RM.
    """
    texto = _sem_citacao(corpo)
    if not _PRECO_RE.search(texto):
        return None  # sem nada parecido com preço: não vale a chamada ao LLM
    proposta = extrair_proposta_texto(texto)
    if not any(i.get("preco_unitario") for i in proposta.get("itens") or []):
        return None
    try:
        quando = parsedate_to_datetime(str(msg.get("Date"))).strftime("%Y-%m-%d %H%M")
    except (TypeError, ValueError):
        quando = hashlib.sha1(texto.encode()).hexdigest()[:8]
    arq = destino / f"Proposta no corpo do e-mail - {quando}.txt"
    arq.write_text(f"De: {msg.get('From', '')}\nData: {msg.get('Date', '')}\nAssunto: {msg.get('Subject', '')}\n\n"
                   f"{texto}\n", encoding="utf-8")
    return arq, proposta


def _aviso_sem_pdf(assunto: str, remetente: str) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = f"[Agente de Compras] E-mail sem proposta: {assunto or '(sem assunto)'}"
    msg["From"] = _REMETENTE
    msg["To"] = _destinatario({})
    msg.set_content(
        "Olá,\n\nChegou na caixa de compras um e-mail sem proposta em PDF anexada, e o agente também não "
        "encontrou itens com preço no texto do e-mail, então nada foi lançado no RM.\n\n"
        f"Assunto: {assunto or '(sem assunto)'}\nDe: {remetente or '(desconhecido)'}\n\n"
        "O que fazer: abra o e-mail na caixa compras@ e lance os valores na cotação.\n\n"
        "— Agente de Compras IBEN (mensagem automática)")
    return msg


def processar_email(caminho: Path, *, salvar: bool, notificar: bool, enviar_aviso=enviar) -> dict:
    """Processa um e-mail. enviar_aviso recebe cada aviso ao comprador (EmailMessage): por padrão envia
    por SMTP ou salva em arquivo; a API passa um coletor, porque quem envia é o LYNN."""
    msg = _ler_email(caminho)
    assunto = str(msg.get("Subject", ""))
    remetente = parseaddr(str(msg.get("From", "")))[1]
    corpo = _corpo(msg)
    saida = {"email": caminho.name, "assunto": assunto, "remetente": remetente, "propostas": [],
             # resposta automática (férias, devolução) não recebe pedido de revisão
             "automatico": str(msg.get("Auto-Submitted", "no")).lower() != "no", "texto": _sem_citacao(corpo)}

    with tempfile.TemporaryDirectory() as tmp:
        pdfs = _pdfs(msg, Path(tmp))
        arquivos = [(pdf, None) for pdf in pdfs]
        if not pdfs:
            no_corpo = _proposta_no_corpo(msg, corpo, Path(tmp))
            if not no_corpo:
                saida["situacao"] = "sem proposta"
                if notificar:
                    saida["aviso"] = enviar_aviso(_aviso_sem_pdf(assunto, remetente))
                return saida
            log.info("Proposta lida no corpo do e-mail %s", caminho.name)
            arquivos = [no_corpo]
        for pdf, proposta in arquivos:
            r = registrar(pdf, salvar=salvar, notificar=notificar, assunto=assunto, corpo=corpo, remetente=remetente,
                          proposta=proposta, enviar_aviso=enviar_aviso)
            saida["propostas"].append({
                "arquivo": pdf.name, "codcotacao": r.get("codcotacao"), "coligada": r.get("coligada"),
                "codfornecedor": r.get("codfornecedor"),
                "fornecedor": r.get("fornecedor_nome"), "aprovados": len(r.get("aprovados") or []),
                "pendentes": len(r.get("pendentes") or []), "erro": r.get("erro"), "gravado": bool(r.get("chave_rm")),
                "aviso": r.get("aviso"), "anexo": r.get("anexo"), "alteracoes": len(r.get("mudancas") or []),
                "proposta": r.get("proposta"), "comprador": r.get("comprador"),
            })
    saida["situacao"] = ("com pendência" if any(p["erro"] or p["pendentes"] for p in saida["propostas"])
                         else "registrado")
    return saida


def situacao_cotacao(rm: RmClient, codcotacao: str) -> dict:
    """Se a cotação já fechou para equalizar (prazo vencido ou MIN_PROPOSTAS) e a assinatura das propostas."""
    doc = rm.ler_cotacao(codcotacao)
    cab = doc.find("TCCOTACAO")
    if cab is None:
        raise LookupError(f"Cotação {codcotacao} não encontrada na coligada {rm.coligada}")
    limite = datetime.fromisoformat(cab.findtext("DATLIMRESPTA")) if cab.findtext("DATLIMRESPTA") else None
    cotados = {r.findtext("CODCFO") for r in doc.findall("TCITMORCAMENTO")
               if r.findtext("STSITEM") == "0" and float(r.findtext("VALCOTACAO") or 0) > 0}
    assinatura = hashlib.sha1(json.dumps(sorted(
        (r.findtext("CODCFO"), r.findtext("IDPRD"), r.findtext("VALCOTACAO"), r.findtext("STSITEM"))
        for r in doc.findall("TCITMORCAMENTO"))
        + sorted((o.findtext("CODCFO"), o.findtext("VALORFRETE"), o.findtext("CODCPG"), o.findtext("FRETECIFOUFOB"))
                 for o in doc.findall("TCORCAMENTO"))).encode()).hexdigest()
    prazo_vencido = bool(limite and datetime.now() > limite)
    return {"encerrada": cab.findtext("STSCOTACAO") == "6",
            "propostas": len(cotados), "limite": limite, "prazo_vencido": prazo_vencido,
            "fechada": prazo_vencido or len(cotados) >= MIN_PROPOSTAS, "assinatura": assinatura}


def _passageira(erro: Exception) -> bool:
    """Falha de ambiente (RM, API de PDF, LLM, rede, licença), que pode sumir sozinha. As demais (e-mail ou
    dado que o agente não entende, gravação recusada por regra do RM) dariam o mesmo erro de novo."""
    if isinstance(erro, RmRecusouGravacao):
        return False
    # ET.ParseError: com o RM fora do ar, o servidor devolve uma página de erro no lugar do XML
    return isinstance(erro, (RuntimeError, OSError, requests.RequestException, OpenAIError, ET.ParseError))


def _aviso_falha(assunto: str, remetente: str, erro: Exception, *, desistiu: bool) -> EmailMessage:
    msg = EmailMessage()
    titulo = "E-mail não processado" if desistiu else "Falha ao processar e-mail, ainda tentando"
    msg["Subject"] = f"[Agente de Compras] {titulo}: {assunto or '(sem assunto)'}"
    msg["From"] = _REMETENTE
    msg["To"] = _destinatario({})
    situacao = ("O agente de compras não conseguiu processar um e-mail e não vai tentar de novo." if desistiu else
                "O agente de compras ainda não conseguiu processar um e-mail. Ele continua tentando a cada rodada.")
    acao = ("abra o e-mail na caixa compras@ e lance os valores na cotação." if desistiu else
            "nada por enquanto. Se a cotação for urgente, abra o e-mail na caixa compras@ e lance à mão.")
    msg.set_content(
        f"Olá,\n\n{situacao}\n\nAssunto: {assunto or '(sem assunto)'}\nDe: {remetente or '(desconhecido)'}\n"
        f"Erro: {' '.join(str(erro).split())[:300]}\n\nO que fazer: {acao}\n\n"
        "— Agente de Compras IBEN (mensagem automática)")
    return msg


def _tratar_falha(falha: dict, erro: Exception, assunto: str, remetente: str, *, notificar: bool,
                  enviar_aviso) -> bool:
    """Atualiza a contagem de falhas do e-mail. Devolve True quando é hora de desistir dele."""
    falha.setdefault("desde", datetime.now().isoformat(timespec="seconds"))
    falha["tentativas"] = falha.get("tentativas", 0) + 1
    idade = datetime.now() - datetime.fromisoformat(falha["desde"])
    desistir = not _passageira(erro) or idade >= timedelta(hours=MAX_HORAS_TENTATIVA)
    avisar = desistir or (falha["tentativas"] >= TENTATIVAS_ANTES_DE_AVISAR and not falha.get("avisado"))
    if avisar and notificar:
        try:
            enviar_aviso(_aviso_falha(assunto, remetente, erro, desistiu=desistir))
            falha["avisado"] = True
        except Exception:  # o servidor de envio também pode estar fora: tenta avisar na próxima
            log.exception("Não foi possível avisar sobre a falha no e-mail %r", assunto)
    return desistir


def rodar(caixa: Path, *, salvar: bool, notificar: bool, imap: CaixaImap | None = None,
          enviar_aviso=enviar) -> dict:
    """Processa os .eml da pasta. Com imap, antes baixa os e-mails novos do servidor para a pasta e,
    com salvar, marca no servidor cada e-mail concluído (sem salvar, o servidor não é tocado)."""
    caixa.mkdir(parents=True, exist_ok=True)
    if imap:
        imap.baixar_novos(caixa)
    arq_estado = caixa / "estado.json"
    estado = json.loads(arq_estado.read_text(encoding="utf-8")) if arq_estado.exists() else {}
    estado.setdefault("cotacoes", {})
    estado.setdefault("falhas", {})

    emails = sorted(caixa.glob("*.eml"))
    log.info("Caixa %s: %d e-mail(s) | %s", caixa, len(emails), "GRAVANDO no RM" if salvar else "simulação")
    resultados = []
    respondidas: dict[str, set[str]] = {}
    for caminho in emails:
        try:
            res = processar_email(caminho, salvar=salvar, notificar=notificar, enviar_aviso=enviar_aviso)
            destino = "processados"
            estado["falhas"].pop(caminho.name, None)
        except Exception as e:
            log.exception("Falha ao processar %s", caminho.name)
            msg = _ler_email(caminho)
            assunto = str(msg.get("Subject", ""))
            remetente = parseaddr(str(msg.get("From", "")))[1]
            res = {"email": caminho.name, "assunto": assunto, "remetente": remetente, "propostas": []}
            destino, nota = None, ""
            if salvar:  # simulação não conta tentativas nem avisa: o e-mail fica onde está
                falha = estado["falhas"].setdefault(caminho.name, {})
                if _tratar_falha(falha, e, assunto, remetente, notificar=notificar, enviar_aviso=enviar_aviso):
                    destino = "com_erro"
                    del estado["falhas"][caminho.name]
                else:
                    nota = " (fica para a próxima rodada)"
            res["situacao"] = f"erro{nota}: {e}"
        if notificar and destino == "processados":
            tratar_incompletas(res, res.get("texto", ""), estado["cotacoes"], salvar=salvar,
                               enviar_aviso=enviar_aviso)
        resultados.append(res)
        if salvar and destino:
            (caixa / destino).mkdir(exist_ok=True)
            shutil.move(str(caminho), caixa / destino / caminho.name)
            if imap and uid_do_arquivo(caminho):
                try:
                    imap.concluir(uid_do_arquivo(caminho), ok=destino == "processados")
                except Exception as e:  # o RM já foi gravado; só o servidor de e-mail ficou sem a marca
                    log.error("Falha ao marcar o e-mail %s no IMAP: %s", caminho.name, e)
        for p in res["propostas"]:
            if p["codcotacao"]:
                # O número da cotação se repete entre coligadas: a chave do estado leva as duas coisas
                chave = f"{p['codcotacao']};{p['coligada']}"
                info = estado["cotacoes"].setdefault(chave, {})
                if p["codfornecedor"]:  # respondeu, mesmo que nada tenha sido gravado no RM
                    info["responderam"] = sorted({*info.get("responderam", []), p["codfornecedor"]})
                    respondidas[chave] = set(info["responderam"])

    def gravar_estado() -> None:
        if salvar:
            arq_estado.write_text(json.dumps(estado, ensure_ascii=False, indent=2), encoding="utf-8")

    # Os e-mails já foram movidos: as cotações deles são guardadas antes de equalizar, para não se perderem
    gravar_estado()

    rm_base = RmClient()
    quadros = []
    for chave, info in estado["cotacoes"].items():
        if info.get("encerrada"):
            continue
        cod, _, col = chave.partition(";")
        coligada = int(col or 42)
        rm = rm_base.com_coligada(coligada)
        try:
            sit = situacao_cotacao(rm, cod)
        except Exception as e:
            log.warning("Não foi possível ler a cotação %s: %s", cod, e)
            continue
        if sit["encerrada"]:
            log.info("Cotação %s já encerrada no RM; deixa de ser acompanhada", cod)
            info["encerrada"] = True
            continue
        motivo = ("prazo de resposta vencido" if sit["prazo_vencido"]
                  else f"{sit['propostas']} proposta(s)" if sit["fechada"] else None)
        if not motivo:
            log.info("Cotação %s aguardando: %d de %d proposta(s), prazo até %s", cod, sit["propostas"],
                     MIN_PROPOSTAS, f"{sit['limite']:%d/%m/%Y}" if sit["limite"] else "?")
            continue
        if info.get("assinatura_quadro") == sit["assinatura"]:
            log.info("Cotação %s: quadro já enviado e nada mudou", cod)
            continue
        try:
            quadro = equalizar(cod, coligada)
            texto = texto_quadro(quadro)
            envio = enviar_aviso(aviso_quadro(quadro, texto)) if notificar else None
        except Exception:  # uma cotação com problema não derruba a rodada; tenta de novo na próxima
            log.exception("Falha ao equalizar a cotação %s", chave)
            continue
        quadros.append({"codcotacao": cod, "coligada": coligada, "motivo": motivo, "texto": texto, "aviso": envio})
        if salvar:
            info["assinatura_quadro"] = sit["assinatura"]
            info["quadro_enviado_em"] = datetime.now().isoformat(timespec="seconds")

    sem_resposta = []
    # E-mail que falhou pode ser justamente a resposta: sem lê-lo, o aviso acusaria quem já respondeu
    if estado["falhas"] or any(r["situacao"].startswith("erro") for r in resultados):
        log.warning("Há e-mail não processado: a verificação de fornecedores sem resposta fica para depois")
    else:
        avisadas = estado.setdefault("sem_resposta", {})
        conhecidas = {c: set(i.get("responderam", [])) for c, i in estado["cotacoes"].items()} | respondidas
        try:
            for pend in pendencias(rm_base, conhecidas, avisadas):
                envio = enviar_aviso(aviso_sem_resposta(pend)) if notificar else None
                sem_resposta.append({"codcotacao": pend["codcotacao"], "coligada": pend["coligada"],
                                     "fornecedores": [f["codcfo"] for f in pend["faltam"]], "aviso": envio})
                if salvar and notificar:
                    avisadas[pend["chave"]] = datetime.now().isoformat(timespec="seconds")
                    gravar_estado()
        except Exception:
            log.exception("Falha ao verificar fornecedores sem resposta; tenta de novo na próxima rodada")

    gravar_estado()
    return {"emails": resultados, "quadros": quadros, "sem_resposta": sem_resposta}


def _texto_anexo(anexo: dict | None) -> str:
    if not anexo:
        return ""
    if anexo.get("erro"):
        return " — ANEXO FALHOU"
    return " — PDF anexado" if anexo.get("gravado") else " — PDF já anexado"


def _resumo(execucao: dict) -> str:
    linhas = ["", "=" * 80, "RESUMO DA EXECUÇÃO", "=" * 80]
    for e in execucao["emails"]:
        linhas.append(f"{e['email']}: {e['situacao']}  ({e.get('assunto', '')[:60]})")
        for i in e.get("incompletas", []):
            linhas.append(f"    proposta incompleta ({i['codfornecedor']}): falta {'; '.join(i['faltando'])}"
                          f"{' — revisão pedida ao fornecedor' if i['revisao_pedida'] else ''}")
        for p in e["propostas"]:
            if p["erro"]:
                linhas.append(f"    {p['arquivo']}: NÃO REGISTRADO — {p['erro']}")
            else:
                linhas.append(f"    {p['arquivo']}: cotação {p['codcotacao']} (coligada {p['coligada']}) / {p['codfornecedor']} {p['fornecedor']} — "
                              f"{p['aprovados']} item(ns) ok, {p['pendentes']} pendente(s)"
                              f"{' — gravado' if p['gravado'] else ''}{_texto_anexo(p.get('anexo'))}")
    for q in execucao["quadros"]:
        linhas += ["", f"Cotação {q['codcotacao']} (coligada {q['coligada']}) fechada ({q['motivo']}):", q["texto"]]
    if not execucao["quadros"]:
        linhas += ["", "Nenhuma cotação fechou nesta execução."]
    for s in execucao.get("sem_resposta", []):
        linhas.append(f"Cotação {s['codcotacao']} (coligada {s['coligada']}): sem resposta de "
                      f"{', '.join(s['fornecedores'])}")
    return "\n".join(linhas)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Agente 2: registra propostas da caixa e equaliza cotações fechadas")
    p.add_argument("--caixa", default="caixa", help="pasta com os e-mails (.eml) de proposta")
    p.add_argument("--salvar", action="store_true", help="grava no RM e move os e-mails processados")
    p.add_argument("--notificar", action="store_true", help="envia avisos e quadros ao comprador")
    p.add_argument("--imap", action="store_true", help="baixa os e-mails novos da caixa IMAP (.env) para a pasta antes")
    a = p.parse_args()
    if a.imap:
        with CaixaImap(Path(a.caixa)) as caixa_imap:
            execucao = rodar(Path(a.caixa), salvar=a.salvar, notificar=a.notificar, imap=caixa_imap)
    else:
        execucao = rodar(Path(a.caixa), salvar=a.salvar, notificar=a.notificar)
    print(_resumo(execucao))
