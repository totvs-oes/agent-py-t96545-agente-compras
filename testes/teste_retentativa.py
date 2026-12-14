"""
E-mail que falha na rodada: o que é passageiro (RM fora, licença, rede) fica para a próxima; o que não é vai
para com_erro. Roda sem RM, sem LLM e sem servidor de e-mail.

    python testes/teste_retentativa.py
"""
import json
import logging
import sys
import tempfile
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agente2  # noqa: E402
from rm_client import RmRecusouGravacao  # noqa: E402

logging.disable(logging.CRITICAL)
LICENCA = RuntimeError("Não foi possível consumir a licença no Slot 527: Excedeu numero de licenças")


def _caixa(pasta: str) -> Path:
    caixa = Path(pasta)
    msg = EmailMessage()
    msg["From"], msg["Subject"] = "vendas@fornecedor.com", "Proposta 2026.000402"
    msg.set_content("R$ 1,00")
    (caixa / "imap_7.eml").write_bytes(bytes(msg))
    return caixa


class ImapFalso:
    def __init__(self):
        self.concluidos = []

    def baixar_novos(self, destino):
        return []

    def concluir(self, uid, ok):
        self.concluidos.append((uid, ok))


def _rodar(caixa: Path, erro: Exception | None, *, salvar=True, imap=None) -> tuple[str, list]:
    """Uma rodada em que o processamento do e-mail levanta 'erro' (ou dá certo, se None)."""
    avisos = []
    ok = {"email": "imap_7.eml", "situacao": "registrado", "propostas": []}
    with mock.patch.object(agente2, "processar_email", side_effect=erro, return_value=ok), \
            mock.patch.object(agente2, "RmClient"):
        res = agente2.rodar(caixa, salvar=salvar, notificar=True, imap=imap,
                            enviar_aviso=lambda m: avisos.append(m))
    return res["emails"][0]["situacao"], avisos


def _estado(caixa: Path) -> dict:
    return json.loads((caixa / "estado.json").read_text(encoding="utf-8"))


def teste_falha_passageira_mantem_o_email_e_avisa_uma_vez():
    with tempfile.TemporaryDirectory() as d:
        caixa, imap = _caixa(d), ImapFalso()
        enviados = []
        for _ in range(5):
            situacao, avisos = _rodar(caixa, LICENCA, imap=imap)
            enviados.append(len(avisos))
            assert "próxima rodada" in situacao
        assert (caixa / "imap_7.eml").exists() and not imap.concluidos
        assert enviados == [0, 0, 1, 0, 0], enviados
        assert _estado(caixa)["falhas"]["imap_7.eml"]["tentativas"] == 5


def teste_volta_do_rm_processa_e_zera_a_contagem():
    with tempfile.TemporaryDirectory() as d:
        caixa, imap = _caixa(d), ImapFalso()
        _rodar(caixa, requests.ConnectionError("RM fora do ar"), imap=imap)
        _rodar(caixa, None, imap=imap)
        assert (caixa / "processados" / "imap_7.eml").exists()
        assert imap.concluidos == [("7", True)] and _estado(caixa)["falhas"] == {}


def teste_falha_definitiva_vai_para_com_erro_e_avisa():
    for erro in (ValueError("dado inesperado"), RmRecusouGravacao("regra do RM")):
        with tempfile.TemporaryDirectory() as d:
            caixa, imap = _caixa(d), ImapFalso()
            _, avisos = _rodar(caixa, erro, imap=imap)
            assert (caixa / "com_erro" / "imap_7.eml").exists() and imap.concluidos == [("7", False)]
            assert len(avisos) == 1 and "não processado" in avisos[0]["Subject"]


def teste_passageira_desiste_depois_do_prazo():
    with tempfile.TemporaryDirectory() as d:
        caixa = _caixa(d)
        _rodar(caixa, LICENCA)
        estado = _estado(caixa)
        antes = datetime.now() - timedelta(hours=agente2.MAX_HORAS_TENTATIVA + 1)
        estado["falhas"]["imap_7.eml"]["desde"] = antes.isoformat(timespec="seconds")
        (caixa / "estado.json").write_text(json.dumps(estado), encoding="utf-8")
        _, avisos = _rodar(caixa, LICENCA)
        assert (caixa / "com_erro" / "imap_7.eml").exists() and len(avisos) == 1


def teste_aviso_que_falha_e_tentado_de_novo():
    with tempfile.TemporaryDirectory() as d:
        caixa = _caixa(d)
        falha = {"tentativas": 2}
        assert not agente2._tratar_falha(falha, LICENCA, "x", "y", notificar=True,
                                         enviar_aviso=mock.Mock(side_effect=OSError("SMTP fora")))
        assert not falha.get("avisado")
        _rodar(caixa, LICENCA)


def teste_simulacao_nao_conta_nem_avisa():
    with tempfile.TemporaryDirectory() as d:
        caixa = _caixa(d)
        for _ in range(4):
            _, avisos = _rodar(caixa, ValueError("x"), salvar=False)
            assert not avisos
        assert (caixa / "imap_7.eml").exists() and not (caixa / "estado.json").exists()


if __name__ == "__main__":
    testes = [f for n, f in list(globals().items()) if n.startswith("teste_")]
    for f in testes:
        f()
        print("ok   ", f.__name__)
    print(f"{len(testes)} teste(s) passaram")
