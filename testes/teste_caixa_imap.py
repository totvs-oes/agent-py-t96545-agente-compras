"""
Teste do caixa_imap.py sem servidor: um cliente IMAP falso que responde como o imaplib.

Cobre: login por senha e por OAuth2, download sem marcar como lido (BODY.PEEK), não repetir
e-mail já processado, as três IMAP_ACAO (nada, lido, mover; com e sem suporte a MOVE),
UIDVALIDITY trocado e a ligação com o agente2.rodar em simulação (servidor não é tocado).

    python testes/teste_caixa_imap.py
"""
import sys
import tempfile
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from caixa_imap import CaixaImap, uid_do_arquivo  # noqa: E402


def _eml(assunto: str) -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "Fornecedor <vendas@exemplo.com.br>", "compras@iben.eng.br", assunto
    m.set_content("Bom dia, recebemos o pedido.")
    return bytes(m)


class ImapFalso:
    def __init__(self, mensagens: dict[str, bytes], *, uidvalidity="111", move=True):
        self.caixas = {"INBOX": dict(mensagens)}
        self.flags = {uid: set() for uid in mensagens}
        self.uidvalidity, self.capabilities = uidvalidity, ("IMAP4REV1", "MOVE") if move else ("IMAP4REV1",)
        self.atual, self.log, self.autenticado = None, [], None

    def login(self, user, senha):
        self.autenticado = ("senha", user)
        return "OK", [b"logado"]

    def authenticate(self, mecanismo, cb):
        self.autenticado = (mecanismo, cb(b""))
        return "OK", [b"logado"]

    def select(self, pasta):
        self.atual = pasta.strip('"')
        return "OK", [str(len(self.caixas[self.atual])).encode()]

    def response(self, codigo):
        return codigo, [self.uidvalidity.encode()]

    def create(self, pasta):
        self.caixas.setdefault(pasta.strip('"'), {})
        return "OK", [b""]

    def expunge(self):
        for uid in [u for u in self.caixas[self.atual] if "\\Deleted" in self.flags.get(u, set())]:
            del self.caixas[self.atual][uid]
        return "OK", [b""]

    def uid(self, comando, *args):
        self.log.append((comando, args))
        caixa = self.caixas[self.atual]
        if comando == "SEARCH":
            return "OK", [" ".join(caixa).encode()]
        uid = args[0]
        if comando == "FETCH":
            if "PEEK" not in args[1]:
                self.flags[uid].add("\\Seen")
            return "OK", [(f"{uid} (UID {uid} BODY[] {{n}}".encode(), caixa[uid]), b")"]
        if comando == "STORE":
            self.flags[uid].update(args[2].strip("()").split())
            return "OK", [b""]
        if comando in ("MOVE", "COPY"):
            self.caixas.setdefault(args[1].strip('"'), {})[uid] = caixa[uid]
            if comando == "MOVE":
                del caixa[uid]
            return "OK", [b""]
        raise AssertionError(comando)

    def logout(self):
        return "BYE", [b""]


def _caixa(tmp: Path, falso: ImapFalso, **kw) -> CaixaImap:
    return CaixaImap(tmp, host="imap.exemplo", user="compras@iben.eng.br", senha="x", cliente=falso, **kw)


def teste_baixa_sem_marcar_lido_e_nao_repete():
    falso = ImapFalso({"10": _eml("RE: Pedido 2026.000402"), "11": _eml("Outro")})
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        with _caixa(tmp, falso) as cx:
            arqs = cx.baixar_novos(tmp)
            assert sorted(a.name for a in arqs) == ["imap_10.eml", "imap_11.eml"]
            assert all("\\Seen" not in f for f in falso.flags.values()), "BODY.PEEK não pode marcar lido"
            assert all("PEEK" in a[1] for c, a in falso.log if c == "FETCH")
            assert uid_do_arquivo(arqs[0]) in ("10", "11")
            cx.concluir("10", ok=True)
            for a in arqs:
                a.unlink()
        with _caixa(tmp, falso) as cx:  # nova rodada: o 10 já foi concluído
            assert [a.name for a in cx.baixar_novos(tmp)] == ["imap_11.eml"]
        assert falso.caixas["INBOX"].keys() == {"10", "11"}, "IMAP_ACAO=nada não mexe na caixa"
        assert all(not f for f in falso.flags.values())


def teste_acao_lido():
    falso = ImapFalso({"7": _eml("x")})
    with tempfile.TemporaryDirectory() as d, _caixa(Path(d), falso, acao="lido") as cx:
        cx.baixar_novos(Path(d))
        cx.concluir("7", ok=True)
    assert "\\Seen" in falso.flags["7"]


def teste_acao_mover_com_e_sem_move():
    for suporta_move in (True, False):
        falso = ImapFalso({"1": _eml("ok"), "2": _eml("erro")}, move=suporta_move)
        with tempfile.TemporaryDirectory() as d, _caixa(Path(d), falso, acao="mover") as cx:
            cx.baixar_novos(Path(d))
            cx.concluir("1", ok=True)
            cx.concluir("2", ok=False)
        assert falso.caixas["INBOX"] == {}, f"INBOX deveria ficar vazia (MOVE={suporta_move})"
        assert set(falso.caixas["Agente/Processados"]) == {"1"}
        assert set(falso.caixas["Agente/Com erro"]) == {"2"}


def teste_uidvalidity_trocado_reinicia_historico():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        with _caixa(tmp, ImapFalso({"5": _eml("x")}, uidvalidity="1")) as cx:
            cx.baixar_novos(tmp)
            cx.concluir("5", ok=True)
            (tmp / "imap_5.eml").unlink()
        with _caixa(tmp, ImapFalso({"5": _eml("outro e-mail com o mesmo UID")}, uidvalidity="2")) as cx:
            assert [a.name for a in cx.baixar_novos(tmp)] == ["imap_5.eml"]


def teste_oauth2():
    falso = ImapFalso({})
    with tempfile.TemporaryDirectory() as d:
        with CaixaImap(Path(d), host="outlook.office365.com", user="compras@iben.eng.br", token="TOKEN",
                       cliente=falso):
            pass
    mecanismo, auth = falso.autenticado
    assert mecanismo == "XOAUTH2" and auth == b"user=compras@iben.eng.br\x01auth=Bearer TOKEN\x01\x01"


def teste_rodar_em_simulacao_nao_toca_o_servidor():
    import agente2
    falso = ImapFalso({"20": _eml("Dúvida sobre entrega")}, )
    with tempfile.TemporaryDirectory() as d, _caixa(Path(d), falso, acao="mover") as cx:
        agente2.RmClient = lambda *_a, **_k: None  # sem cotações no estado: o RM não é consultado
        agente2.pendencias = lambda *_a: []  # fornecedores sem resposta: testado em teste_sem_resposta.py
        res = agente2.rodar(Path(d), salvar=False, notificar=False, imap=cx)
        assert [e["email"] for e in res["emails"]] == ["imap_20.eml"]
        assert res["emails"][0]["situacao"] == "sem proposta"
        assert falso.caixas["INBOX"].keys() == {"20"} and not falso.flags["20"], "simulação não mexe no servidor"
        assert (Path(d) / "imap_20.eml").exists(), "simulação não move o arquivo local"


if __name__ == "__main__":
    testes = [v for k, v in dict(globals()).items() if k.startswith("teste_")]
    for t in testes:
        t()
        print(f"ok  {t.__name__}")
    print(f"{len(testes)} teste(s) passaram")
