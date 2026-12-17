"""
Aviso de fornecedor que não respondeu a cotação. Roda sem RM, sem LLM e sem servidor de e-mail.

    python testes/teste_sem_resposta.py
"""
import json
import logging
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agente2  # noqa: E402
import sem_resposta  # noqa: E402
from rm_client import RmClient  # noqa: E402

logging.disable(logging.CRITICAL)
HOJE = date.today()
# O envio mais recente que já pode ser cobrado hoje, qualquer que seja o dia da semana em que o teste rodar
ENVIO = next(d for d in (HOJE - timedelta(days=n) for n in range(30)) if sem_resposta.data_de_cobranca(d) <= HOJE)


class RmFalso:
    """Cotação com 4 convidados: A cotou, B declinou, C e D não têm nada no RM."""
    coligada = 42
    fornecedores_cotacao = RmClient.fornecedores_cotacao

    def __init__(self, envio=ENVIO, status="0"):
        self.envio, self.status = envio, status

    def cotacoes_desde(self, data):
        return [{"codcotacao": "2026.000402", "coligada": 42, "status": self.status, "data": self.envio.isoformat()}]

    def com_coligada(self, coligada):
        return self

    def ler_cotacao(self, cod):
        orc = "".join(f"<TCORCAMENTO><CODCFO>{c}</CODCFO><NOMEFANTASIA>Forn {c}</NOMEFANTASIA>"
                      f"<DECLINADO>{'1' if c == 'B' else '0'}</DECLINADO></TCORCAMENTO>" for c in "ABCD")
        return ET.fromstring(
            "<x><TCCOTACAO><CODCOMPRADOR>1</CODCOMPRADOR></TCCOTACAO>" + orc +
            "<TCITMORCAMENTO><CODCFO>A</CODCFO><STSITEM>0</STSITEM><VALCOTACAO>9.8</VALCOTACAO></TCITMORCAMENTO></x>")

    def comprador(self, cod):
        return {"nome": "MARIA SILVA", "email": "maria@exemplo.com"}


def _pendencias(rm, responderam=None, avisadas=None):
    with mock.patch.object(sem_resposta, "coligadas_permitidas", return_value=set()):
        return sem_resposta.pendencias(rm, responderam or {}, avisadas or {}, HOJE)


def teste_lista_so_quem_nao_cotou_nem_declinou():
    (p,) = _pendencias(RmFalso())
    assert [f["codcfo"] for f in p["faltam"]] == ["C", "D"] and p["convidados"] == 4


def teste_quem_mandou_email_nao_e_cobrado():
    (p,) = _pendencias(RmFalso(), responderam={"2026.000402;42": {"C"}})
    assert [f["codcfo"] for f in p["faltam"]] == ["D"]


def teste_antes_do_prazo_encerrada_ou_ja_avisada_nao_avisa():
    assert not _pendencias(RmFalso(envio=ENVIO + timedelta(days=1)))
    assert not _pendencias(RmFalso(status="6"))
    assert not _pendencias(RmFalso(), avisadas={"2026.000402;42": "x"})


def teste_dias_uteis_pulam_o_fim_de_semana():
    sexta = date(2026, 12, 11)
    assert sem_resposta.data_de_cobranca(sexta, 3, uteis=False) == date(2026, 12, 14)
    assert sem_resposta.data_de_cobranca(sexta, 3, uteis=True) == date(2026, 12, 16)


def _rodar(caixa, *, salvar=True, erro=None):
    avisos = []
    with mock.patch.object(agente2, "RmClient", return_value=RmFalso()), \
            mock.patch.object(sem_resposta, "coligadas_permitidas", return_value=set()), \
            mock.patch.object(agente2, "processar_email", side_effect=erro):
        res = agente2.rodar(caixa, salvar=salvar, notificar=True, enviar_aviso=avisos.append)
    return res, [a for a in avisos if "sem resposta" in a["Subject"]]


def teste_rodada_avisa_uma_vez():
    with tempfile.TemporaryDirectory() as d:
        res, avisos = _rodar(Path(d))
        assert len(avisos) == 1 and res["sem_resposta"][0]["fornecedores"] == ["C", "D"]
        texto = avisos[0].get_content()
        assert "Maria" in texto and "Forn C" in texto and "Forn A" not in texto
        assert not _rodar(Path(d))[1]


def teste_email_nao_processado_adia_o_aviso():
    with tempfile.TemporaryDirectory() as d:
        msg = EmailMessage()
        msg.set_content("R$ 1,00")
        (Path(d) / "imap_1.eml").write_bytes(bytes(msg))
        assert not _rodar(Path(d), erro=RuntimeError("licença"))[1]
        assert not json.loads((Path(d) / "estado.json").read_text(encoding="utf-8")).get("sem_resposta")


if __name__ == "__main__":
    testes = [f for n, f in list(globals().items()) if n.startswith("teste_")]
    for f in testes:
        f()
        print("ok   ", f.__name__)
    print(f"{len(testes)} teste(s) passaram")
