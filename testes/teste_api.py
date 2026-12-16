"""
Testes da API do agente (FastAPI) com o TestClient.

Por padrão rodam OFFLINE: sem RM, sem LLM, sem API de PDF e sem caixa de e-mail. Quem fala com esses
serviços é trocado por um falso (unittest.mock) e o IMAP é o servidor simulado de teste_caixa_imap.py.
Até a URL do RM é trocada por uma falsa, então um teste que esquecer de isolar o RM falha em vez de
tocar no sistema de verdade.

Com TESTE_INTEGRACAO=1 rodam também os testes contra o RM de homologação (cotação 2026.000402, coligada
42), que precisam do .env e da API de PDF no ar:

    python testes/teste_api.py
    $env:TESTE_INTEGRACAO=1; python testes/teste_api.py      (PowerShell)
"""
import base64
import imaplib
import json
import logging
import os
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(RAIZ / ".env")
INTEGRACAO = os.environ.get("TESTE_INTEGRACAO") == "1"

os.environ["API_KEY"] = "chave-de-teste"
os.environ["AGENTE_COLIGADAS"] = "42"
os.environ.pop("NOTIFICAR_PARA", None)
if not INTEGRACAO:
    os.environ.update(RM_URL="https://rm-falso.exemplo:1558", RM_USER="teste", RM_PASS="teste")

import requests  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import agente2  # noqa: E402
from app import config, travas  # noqa: E402
from app.main import app  # noqa: E402
from app.services import armazenamento, cotacao_service, rodadas_service  # noqa: E402
from caixa_imap import CaixaImap  # noqa: E402
from equalizador import _sugerir  # noqa: E402
from rm_client import RmRecusouGravacao  # noqa: E402
from testes.teste_caixa_imap import ImapFalso  # noqa: E402

logging.disable(logging.CRITICAL)  # os erros esperados (log.exception nos serviços) só sujariam a saída
os.environ.pop("NOTIFICAR_PARA", None)  # os imports acima recarregam o .env
# raise_server_exceptions=False: um erro não tratado vira resposta 500 e o teste mostra o corpo
c = TestClient(app, raise_server_exceptions=False)
H = {"X-API-Key": "chave-de-teste"}
URL_SITUACAO = "/api/v1/cotacoes/2026.000402/situacao?coligada=42"
URL_QUADRO = "/api/v1/cotacoes/2026.000402/quadro?coligada=42"
URL_EMAIL = "/api/v1/emails/processamento"
SEM_DESTINATARIO = "comprador-nao-cadastrado@invalido"


# ── apoio ───────────────────────────────────────────────────────────────────

def esperar(r, status: int):
    assert r.status_code == status, f"esperava HTTP {status}, veio {r.status_code}: {r.text[:300]}"
    try:
        return r.json()
    except ValueError:
        return r.text


def quadro_402() -> dict:
    """Quadro da cotação de teste 402 (nomes anonimizados), como o equalizador o devolve."""
    q = json.loads((RAIZ / "testes" / "fixtures" / "quadro_402.json").read_text(encoding="utf-8"))
    q["data_cotacao"] = datetime.fromisoformat(q["data_cotacao"])
    q["necessidade"] = datetime.fromisoformat(q["necessidade"])
    for it in q["itens"]:
        if it.get("ultima_compra"):
            it["ultima_compra"]["data"] = datetime.fromisoformat(it["ultima_compra"]["data"])
    return q


def eml(assunto: str, corpo: str, de: str = "Fornecedor <vendas@exemplo.com.br>") -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = de, "compras@iben.eng.br", assunto
    m.set_content(corpo)
    return bytes(m)


def aviso_com_pdf(para: str = SEM_DESTINATARIO) -> EmailMessage:
    """Aviso ao comprador como o agente monta: texto + a proposta em PDF anexada (multipart)."""
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "agente@exemplo.com.br", para, "[Agente de Compras] teste"
    m.set_content("Corpo do aviso")
    m.add_attachment(b"%PDF-1.4 conteudo de teste", maintype="application", subtype="pdf", filename="proposta.pdf")
    return m


def resultado_bruto(arquivo="email.eml", situacao="com pendência", salvar=False) -> dict:
    """O dict que agente2.processar_email devolve."""
    return {
        "email": arquivo, "assunto": "RE: Pedido de Orçamento nº 2026.000402", "remetente": "vendas@exemplo.com.br",
        "situacao": situacao,
        "propostas": [{
            "arquivo": "proposta.pdf", "codcotacao": "2026.000402", "coligada": 42, "codfornecedor": "0000153",
            "fornecedor": "FORNECEDOR A LTDA", "aprovados": 2, "pendentes": 1, "erro": None, "gravado": salvar,
            "aviso": None, "alteracoes": 3,
            "anexo": {"gravado": True, "nseq": 1, "nome": "proposta.pdf"} if salvar else None,
        }],
    }


def enviar_eml(conteudo: bytes, salvar=None, cab=H):
    dados = {} if salvar is None else {"salvar": str(salvar).lower()}
    return c.post(URL_EMAIL, headers=cab, data=dados, files={"arquivo": ("email.eml", conteudo, "message/rfc822")})


# ── chave de API e validação de entrada ─────────────────────────────────────

def teste_saude_nao_exige_chave():
    assert esperar(c.get("/"), 200) == {"status": "ok"}


def teste_sem_chave_ou_chave_errada_401():
    esperar(c.get(URL_SITUACAO), 401)
    esperar(c.get(URL_SITUACAO, headers={"X-API-Key": "outra"}), 401)
    esperar(c.post("/api/v1/rodadas"), 401)
    esperar(enviar_eml(eml("a", "b"), cab={}), 401)


def teste_servidor_sem_chave_configurada_503():
    with mock.patch.object(config, "API_KEY", ""):
        esperar(c.get(URL_SITUACAO, headers=H), 503)


def teste_entrada_invalida_422():
    esperar(c.get("/api/v1/cotacoes/402/situacao?coligada=42", headers=H), 422)  # formato do número
    esperar(c.get("/api/v1/cotacoes/2026.000402/situacao", headers=H), 422)  # falta a coligada


def teste_coligada_fora_de_AGENTE_COLIGADAS_403():
    with mock.patch.object(cotacao_service, "situacao_cotacao", side_effect=AssertionError("não devia ir ao RM")):
        esperar(c.get("/api/v1/cotacoes/2026.000402/situacao?coligada=26", headers=H), 403)


# ── cotações ────────────────────────────────────────────────────────────────

def teste_situacao_traduz_o_resultado():
    sit = {"encerrada": False, "propostas": 3, "limite": datetime(2026, 12, 11), "prazo_vencido": False,
           "fechada": True, "assinatura": "abc123"}
    with mock.patch.object(cotacao_service, "RmClient"), \
            mock.patch.object(cotacao_service, "situacao_cotacao", return_value=sit):
        j = esperar(c.get(URL_SITUACAO, headers=H), 200)
    assert j["codcotacao"] == "2026.000402" and j["coligada"] == 42
    assert j["prazo_resposta"] == "2026-12-11" and j["fechada"] is True and j["assinatura"] == "abc123"
    assert j["minimo_propostas"] >= 1


def teste_situacao_sem_prazo_de_resposta():
    sit = {"encerrada": False, "propostas": 0, "limite": None, "prazo_vencido": False, "fechada": False,
           "assinatura": "x"}
    with mock.patch.object(cotacao_service, "RmClient"), \
            mock.patch.object(cotacao_service, "situacao_cotacao", return_value=sit):
        assert esperar(c.get(URL_SITUACAO, headers=H), 200)["prazo_resposta"] is None


def teste_situacao_erros_do_rm():
    casos = [(LookupError("Cotação 2026.000402 não encontrada na coligada 42"), 404),
             (requests.ConnectionError("fora do ar"), 502),
             (RuntimeError("falha SOAP"), 502)]
    for erro, status in casos:
        with mock.patch.object(cotacao_service, "RmClient"), \
                mock.patch.object(cotacao_service, "situacao_cotacao", side_effect=erro):
            esperar(c.get(URL_SITUACAO, headers=H), status)


def teste_quadro_sugestao_por_item():
    with mock.patch.object(cotacao_service, "equalizar", return_value=quadro_402()):
        j = esperar(c.get(URL_QUADRO, headers=H), 200)
    s = j["sugestao"]
    assert j["julgamento"] == "P" and s["tipo"] == "por item" and s["total"] == 32303.77
    assert {i["codigo"]: i["codcfo"] for i in s["itens"]} == {"01.018.001.0438": "0014170",
                                                              "01.018.001.0439": "0000153"}
    assert s["fornecedor_unico"]["codcfo"] == "0014170" and s["fornecedor_unico"]["diferenca"] == 210.84
    assert j["alertas"] and "SUGESTÃO DO AGENTE" in j["texto"] and "itens" in j["detalhe"]


def teste_quadro_sugestao_global():
    q = quadro_402()
    q["julgamento"] = "G"
    q["sugestao"] = _sugerir("G", q["itens"], q["fornecedores"])
    with mock.patch.object(cotacao_service, "equalizar", return_value=q):
        s = esperar(c.get(URL_QUADRO, headers=H), 200)["sugestao"]
    assert s["tipo"] == "global" and s["total"] == 32514.61 and s["fornecedor_unico"] is None
    assert {i["codcfo"] for i in s["itens"]} == {"0014170"}, "na global, todos os itens são do fornecedor escolhido"


def teste_quadro_aviso_sem_e_com_destinatario():
    with mock.patch.object(cotacao_service, "equalizar", return_value=quadro_402()):
        aviso = esperar(c.get(URL_QUADRO, headers=H), 200)["aviso"]
        assert isinstance(aviso["para"], str) and aviso["para"] == SEM_DESTINATARIO
        assert aviso["pode_enviar"] is False and aviso["assunto"].startswith("[Agente de Compras]")
        assert aviso["corpo"].strip() and aviso["anexos"] == []
        with mock.patch.dict(os.environ, {"NOTIFICAR_PARA": "teste@exemplo.com"}):
            aviso = esperar(c.get(URL_QUADRO, headers=H), 200)["aviso"]
    assert aviso["para"] == "teste@exemplo.com" and aviso["pode_enviar"] is True


def teste_quadro_cotacao_inexistente_404():
    with mock.patch.object(cotacao_service, "equalizar", side_effect=LookupError("não existe")):
        esperar(c.get(URL_QUADRO, headers=H), 404)


# ── e-mail (POST /emails/processamento) ─────────────────────────────────────

def teste_email_invalido_vazio_e_grande():
    assert "vazio" in esperar(enviar_eml(b""), 422)["detail"]
    assert "From nem Subject" in esperar(enviar_eml(b"texto solto, sem cabecalhos\n"), 422)["detail"]
    with mock.patch.object(config, "MAX_EMAIL_MB", 0):
        esperar(enviar_eml(eml("a", "b")), 413)


def teste_email_simulacao_e_o_padrao_e_traz_os_avisos():
    vistas = []

    def falso(caminho, *, salvar, notificar, enviar_aviso):
        vistas.append({"salvar": salvar, "trava": travas._gravacao.locked(), "existe": caminho.exists()})
        enviar_aviso(aviso_com_pdf())
        return resultado_bruto(caminho.name, salvar=salvar)

    with mock.patch.object(agente2, "processar_email", falso):
        j = esperar(enviar_eml(eml("RE: Pedido de Orçamento nº 2026.000402", "segue")), 200)  # sem 'salvar'
    assert vistas == [{"salvar": False, "trava": False, "existe": True}], "padrão = simulação, sem fila de gravação"
    assert j["salvou"] is False and j["situacao"] == "com pendência" and j["email"] == "email.eml"
    p = j["propostas"][0]
    assert (p["itens_aprovados"], p["itens_pendentes"], p["alteracoes"], p["gravado"], p["anexo"]) == (2, 1, 3, False, None)
    a = j["avisos"][0]
    assert a["para"] == SEM_DESTINATARIO and a["pode_enviar"] is False and a["corpo"].strip() == "Corpo do aviso"
    assert a["anexos"][0]["nome"] == "proposta.pdf" and a["anexos"][0]["tipo"] == "application/pdf"
    assert base64.b64decode(a["anexos"][0]["conteudo_base64"]) == b"%PDF-1.4 conteudo de teste"


def teste_email_salvar_segura_a_trava_de_gravacao():
    vistas = []

    def falso(caminho, *, salvar, notificar, enviar_aviso):
        vistas.append({"salvar": salvar, "trava": travas._gravacao.locked()})
        return resultado_bruto(salvar=salvar, situacao="registrado")

    with mock.patch.object(agente2, "processar_email", falso):
        j = esperar(enviar_eml(eml("RE: 2026.000402", "x"), salvar=True), 200)
    assert vistas == [{"salvar": True, "trava": True}], "gravar exige a trava (uma gravação no RM por vez)"
    assert not travas._gravacao.locked(), "a trava tem que ser solta no fim"
    assert j["salvou"] is True and j["propostas"][0]["gravado"] is True and j["propostas"][0]["anexo"] == "anexado"
    assert j["avisos"] == []


def teste_email_trava_e_solta_mesmo_com_erro():
    with mock.patch.object(agente2, "processar_email", side_effect=RmRecusouGravacao("recusou")):
        esperar(enviar_eml(eml("a", "b"), salvar=True), 422)
    assert not travas._gravacao.locked()


def teste_email_erros_do_rm_e_dos_servicos():
    casos = [(RmRecusouGravacao("RM recusou a gravação: valor inválido"), 422),
             (requests.ConnectionError("conexão recusada"), 502),
             (RuntimeError("Erro na API de extração[500]"), 502),
             (KeyError("bug"), 500)]
    for erro, status in casos:
        with mock.patch.object(agente2, "processar_email", side_effect=erro):
            esperar(enviar_eml(eml("a", "b")), status)


# ── rodadas em segundo plano e fila de avisos ───────────────────────────────

def _imap_falso(mensagens: dict[str, bytes], pasta_estado: Path, **kw) -> tuple[ImapFalso, CaixaImap]:
    falso = ImapFalso(mensagens)
    return falso, CaixaImap(pasta_estado, host="imap.exemplo", user="compras@x", senha="s", cliente=falso, **kw)


@contextmanager
def ambiente_de_rodada(mensagens=None, **kw_imap):
    """ESTADO_DIR temporário e IMAP simulado."""
    with tempfile.TemporaryDirectory() as tmp, \
            mock.patch.object(config, "ESTADO_DIR", Path(tmp)), \
            mock.patch.object(config, "CAIXA_DIR", Path(tmp) / "caixa"), \
            mock.patch.object(agente2, "pendencias", return_value=[]):
        falso, caixa = _imap_falso(mensagens or {}, config.CAIXA_DIR, **kw_imap)
        with mock.patch.object(rodadas_service, "_caixa_imap", lambda: caixa):
            try:
                yield falso
            finally:
                esperar_fim()  # nenhuma thread pode sobrar escrevendo na pasta temporária


def esperar_fim(segundos: float = 30) -> None:
    limite = time.time() + segundos
    while travas._rodada.locked():
        assert time.time() < limite, "a rodada não terminou"
        time.sleep(0.02)


def rodar_ate_o_fim(salvar: bool = False) -> dict:
    inicio = esperar(c.post(f"/api/v1/rodadas?salvar={str(salvar).lower()}", headers=H), 202)
    assert inicio["status"] == "em andamento" and inicio["salvar"] is salvar
    esperar_fim()
    return esperar(c.get(f"/api/v1/rodadas/{inicio['id']}", headers=H), 200)


def pendentes(limite: int = 10) -> dict:
    return esperar(c.get(f"/api/v1/avisos/pendentes?limite={limite}", headers=H), 200)


def rodar_falso(para=SEM_DESTINATARIO, avisos=1, erro=None):
    """Substitui agente2.rodar: gera avisos e devolve um resultado (ou levanta o erro depois dos avisos)."""
    def falsa(caixa, *, salvar, notificar, imap, enviar_aviso):
        for _ in range(avisos):
            enviar_aviso(aviso_com_pdf(para))
        if erro:
            raise erro
        return {"emails": [resultado_bruto("imap_1.eml", salvar=salvar),
                           {"email": "imap_2.eml", "situacao": "erro: falhou", "propostas": []}],
                "quadros": [{"codcotacao": "2026.000402", "coligada": 42, "motivo": "3 proposta(s)",
                             "texto": "quadro", "aviso": "coletado"}]}
    return falsa


def teste_avisos_exigem_chave_401():
    esperar(c.get("/api/v1/avisos/pendentes"), 401)
    esperar(c.post("/api/v1/avisos/x/enviado"), 401)


def teste_rodada_sem_imap_configurado_503():
    vazias = {v: "" for v in ("IMAP_HOST", "IMAP_USER", "IMAP_PASS", "IMAP_OAUTH_TOKEN")}
    with mock.patch.dict(os.environ, vazias):
        assert "IMAP_HOST" in esperar(c.post("/api/v1/rodadas", headers=H), 503)["detail"]
    assert not travas._rodada.locked(), "configuração errada não pode deixar a rodada reservada"


def teste_rodada_com_outra_em_andamento_409():
    with travas.trava_rodada():
        esperar(c.post("/api/v1/rodadas", headers=H), 409)
    assert not travas._rodada.locked()


def teste_rodada_responde_na_hora_e_roda_em_segundo_plano():
    liberar, vistas = threading.Event(), []

    def lenta(caixa, *, salvar, notificar, imap, enviar_aviso):
        vistas.append({"gravacao": travas._gravacao.locked()})
        assert liberar.wait(20), "o teste não liberou a rodada"
        return {"emails": [], "quadros": []}

    with ambiente_de_rodada(), mock.patch.object(agente2, "rodar", lenta):
        inicio = esperar(c.post("/api/v1/rodadas?salvar=true", headers=H), 202)  # volta com a rodada ainda rodando
        url = f"/api/v1/rodadas/{inicio['id']}"
        andando = esperar(c.get(url, headers=H), 200)
        assert andando["status"] == "em andamento" and andando["resultado"] is None
        esperar(c.post("/api/v1/rodadas", headers=H), 409)
        liberar.set()
        esperar_fim()
        fim = esperar(c.get(url, headers=H), 200)
    assert fim["status"] == "concluida" and fim["terminada_em"] and fim["resultado"]["salvou"] is True
    assert vistas == [{"gravacao": True}], "gravando, a rodada segura a fila de gravações"
    assert not travas._gravacao.locked()


def teste_rodada_resultado_e_simulacao_nao_enfileira():
    with ambiente_de_rodada(), mock.patch.object(agente2, "rodar", rodar_falso()):
        r = rodar_ate_o_fim(salvar=False)
        fila = pendentes()
    res = r["resultado"]
    assert r["status"] == "concluida" and res["salvou"] is False
    assert [e["email"] for e in res["emails"]] == ["imap_1.eml", "imap_2.eml"]
    assert res["quadros"][0]["codcotacao"] == "2026.000402" and res["avisos"][0]["anexos"]
    assert fila == {"avisos": [], "total_pendentes": 0, "sem_destinatario": 0}, "simulação não manda nada"


def teste_avisos_fila_confirmacao_e_formato_do_email_node():
    with ambiente_de_rodada(), mock.patch.object(agente2, "rodar", rodar_falso(para="c@exemplo.com", avisos=3)):
        rodada = rodar_ate_o_fim(salvar=True)
        fila = pendentes(limite=2)
        assert fila["total_pendentes"] == 3 and len(fila["avisos"]) == 2
        a = fila["avisos"][0]
        assert a["id"] == f"{rodada['id']}-001" and a["para"] == "c@exemplo.com" and a["corpo"].strip()
        anexo = a["attachments"][0]
        assert set(anexo) == {"filename", "content", "content_type"} and anexo["content_type"] == "application/pdf"
        assert base64.b64decode(anexo["content"]).startswith(b"%PDF")
        url = f"/api/v1/avisos/{a['id']}/enviado"
        assert esperar(c.post(url, headers=H), 200)["status"] == "enviado"
        esperar(c.post(url, headers=H), 200)  # repetir não é erro
        depois = pendentes()
        assert depois["total_pendentes"] == 2 and a["id"] not in [x["id"] for x in depois["avisos"]]
        esperar(c.post("/api/v1/avisos/20260101T000000-abcdef-001/enviado", headers=H), 404)
        esperar(c.post("/api/v1/avisos/..%5C..%5Csegredo/enviado", headers=H), 404)


def teste_aviso_sem_destinatario_nao_entra_nos_pendentes():
    with ambiente_de_rodada(), mock.patch.object(agente2, "rodar", rodar_falso()):
        rodar_ate_o_fim(salvar=True)
        assert pendentes() == {"avisos": [], "total_pendentes": 0, "sem_destinatario": 1}


def teste_aviso_nao_se_perde_se_a_rodada_cair():
    falha = rodar_falso(para="c@exemplo.com", erro=requests.ConnectionError("RM caiu"))
    with ambiente_de_rodada(), mock.patch.object(agente2, "rodar", falha):
        r = rodar_ate_o_fim(salvar=True)
        assert r["status"] == "falhou" and "RM caiu" in r["erro"] and r["resultado"] is None
        assert pendentes()["total_pendentes"] == 1


def teste_rodada_que_falha_fica_registrada_e_solta_as_travas():
    for erro in (OSError("rede"), imaplib.IMAP4.error("login falhou"), KeyError("bug")):
        with ambiente_de_rodada(), mock.patch.object(agente2, "rodar", side_effect=erro):
            r = rodar_ate_o_fim(salvar=True)
        assert r["status"] == "falhou" and r["erro"]
        assert not travas._rodada.locked() and not travas._gravacao.locked()


def teste_rodada_interrompida_por_reinicio_e_inexistente():
    with ambiente_de_rodada():
        armazenamento.gravar_rodada({"id": "20260101T000000-abcdef", "status": "em andamento", "salvar": True,
                                     "iniciada_em": "2026-01-01T00:00:00", "terminada_em": None, "erro": None,
                                     "resultado": None})
        r = esperar(c.get("/api/v1/rodadas/20260101T000000-abcdef", headers=H), 200)
        assert r["status"] == "falhou" and "interrompida" in r["erro"]
        esperar(c.get("/api/v1/rodadas/20260101T000000-000000", headers=H), 404)
        esperar(c.get("/api/v1/rodadas/qualquer-coisa", headers=H), 404)


def teste_rodada_de_ponta_a_ponta_com_imap_simulado():
    """O agente de verdade (agente2.rodar), com um IMAP simulado e e-mails que não precisam de RM nem de LLM."""
    mensagens = {"1": eml("Dúvida sobre a cotação", "Qual o endereço de entrega?"),
                 "2": eml("Re: Pedido de Orçamento", "Olá, no momento não temos esse produto.")}
    with ambiente_de_rodada(mensagens, acao="mover") as falso, \
            mock.patch.dict(os.environ, {"NOTIFICAR_PARA": "teste@exemplo.com"}):
        sim = rodar_ate_o_fim()["resultado"]
        assert [e["situacao"] for e in sim["emails"]] == ["sem proposta", "sem proposta"]
        assert set(falso.caixas["INBOX"]) == {"1", "2"} and pendentes()["total_pendentes"] == 0
        assert not (config.CAIXA_DIR / "estado.json").exists(), "simulação não mexe no servidor nem no estado"

        grav = rodar_ate_o_fim(salvar=True)["resultado"]
        assert len(grav["emails"]) == 2
        assert falso.caixas["INBOX"] == {} and set(falso.caixas["Agente/Processados"]) == {"1", "2"}
        fila = pendentes()
        assert fila["total_pendentes"] == 2 and {a["para"] for a in fila["avisos"]} == {"teste@exemplo.com"}
        for a in fila["avisos"]:
            esperar(c.post(f"/api/v1/avisos/{a['id']}/enviado", headers=H), 200)

        depois = rodar_ate_o_fim(salvar=True)["resultado"]
        assert depois["emails"] == [] and pendentes()["total_pendentes"] == 0, "nada novo: nada se repete"


# ── integração: RM de homologação, cotação 2026.000402 (TESTE_INTEGRACAO=1) ─

def teste_integracao_situacao_402():
    j = esperar(c.get(URL_SITUACAO, headers=H), 200)
    assert j["coligada"] == 42 and j["propostas"] >= 1 and j["encerrada"] is False
    esperar(c.get("/api/v1/cotacoes/2026.999999/situacao?coligada=42", headers=H), 404)


def teste_integracao_quadro_402():
    j = esperar(c.get(URL_QUADRO, headers=H), 200)
    assert len(j["sugestao"]["itens"]) == 2 and j["aviso"]["assunto"].startswith("[Agente de Compras]")


def teste_integracao_email_da_palma_em_simulacao():
    arq = RAIZ / "caixa_teste" / "01_palma_pdf.eml"
    assert arq.exists(), "rode antes: python testes/montar_caixa_402.py"
    j = esperar(enviar_eml(arq.read_bytes()), 200)  # simulação: não grava nada
    p = j["propostas"][0]
    assert j["salvou"] is False and p["codcotacao"] == "2026.000402" and p["coligada"] == 42
    assert p["codfornecedor"] == "0000153" and p["itens_aprovados"] == 2 and p["gravado"] is False


if __name__ == "__main__":
    testes = [(k, v) for k, v in dict(globals()).items()
              if k.startswith("teste_") and (INTEGRACAO or not k.startswith("teste_integracao_"))]
    falhas = []
    for nome, funcao in testes:
        try:
            funcao()
            print(f"ok    {nome}")
        except Exception as e:  # noqa: BLE001 - qualquer falha é falha do teste
            falhas.append(nome)
            print(f"FALHA {nome}\n      {type(e).__name__}: {str(e)[:400]}")
    print(f"\n{len(testes) - len(falhas)} de {len(testes)} teste(s) passaram"
          + ("" if INTEGRACAO else " (integração desligada: TESTE_INTEGRACAO=1 liga)"))
    sys.exit(1 if falhas else 0)