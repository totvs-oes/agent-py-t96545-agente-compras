"""
Leitor da caixa de propostas por IMAP (caixa compras@).

Baixa os e-mails novos como .eml para a pasta local que o agente2.py já processa e, depois do
processamento gravado (--salvar), marca cada um no servidor conforme IMAP_ACAO.

A caixa compras@ é compartilhada com os compradores, então o padrão é NÃO mexer nela:
  - baixa com BODY.PEEK[] (não marca como lido);
  - guarda localmente (imap_estado.json) os UIDs já processados, para não repetir;
  - IMAP_ACAO=nada (padrão) | lido (marca \\Seen) | mover (move para IMAP_PASTA_OK / IMAP_PASTA_ERRO).

Configuração no .env:
  IMAP_HOST, IMAP_PORT (993), IMAP_USER
  IMAP_PASS                senha (servidor próprio / senha de app)
  IMAP_OAUTH_TOKEN         access token OAuth2 (Microsoft 365 e Google não aceitam mais senha no IMAP);
                           se preenchido, usa XOAUTH2 no lugar da senha
  IMAP_PASTA (INBOX), IMAP_DESDE_DIAS (15: só olha e-mails dos últimos N dias)
  IMAP_ACAO (nada), IMAP_PASTA_OK (Agente/Processados), IMAP_PASTA_ERRO (Agente/Com erro)
"""
import imaplib
import json
import logging
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
log = logging.getLogger("caixa_imap")

PREFIXO = "imap_"  # nome dos .eml baixados: imap_<uid>.eml
_ACOES = {"nada", "lido", "mover"}
_MESES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def uid_do_arquivo(caminho: Path) -> str | None:
    m = re.fullmatch(rf"{PREFIXO}(\d+)\.eml", caminho.name)
    return m.group(1) if m else None


class CaixaImap:
    def __init__(self, estado_dir: Path, *, host: str | None = None, port: int | None = None,
                 user: str | None = None, senha: str | None = None, token: str | None = None,
                 pasta: str | None = None, acao: str | None = None, desde_dias: int | None = None,
                 cliente=None):
        self.host = host or (os.environ.get("IMAP_HOST") or "")
        self.port = port or int(os.environ.get("IMAP_PORT") or 993)
        self.user = user or (os.environ.get("IMAP_USER") or "")
        self.senha = senha or (os.environ.get("IMAP_PASS") or "")
        self.token = token or (os.environ.get("IMAP_OAUTH_TOKEN") or "")
        self.pasta = pasta or (os.environ.get("IMAP_PASTA") or "INBOX")
        self.acao = (acao or (os.environ.get("IMAP_ACAO") or "nada")).lower()
        self.desde_dias = desde_dias if desde_dias is not None else int(os.environ.get("IMAP_DESDE_DIAS") or 15)
        self.pasta_ok = (os.environ.get("IMAP_PASTA_OK") or "Agente/Processados")
        self.pasta_erro = (os.environ.get("IMAP_PASTA_ERRO") or "Agente/Com erro")
        if self.acao not in _ACOES:
            raise ValueError(f"IMAP_ACAO inválida: {self.acao!r} (use {', '.join(sorted(_ACOES))})")
        if not cliente and not (self.host and self.user and (self.senha or self.token)):
            raise RuntimeError("Configure IMAP_HOST, IMAP_USER e IMAP_PASS (ou IMAP_OAUTH_TOKEN) no .env")
        self._cliente = cliente  # injetável nos testes
        self._arq_estado = Path(estado_dir) / "imap_estado.json"
        self._estado = {"uidvalidity": None, "processados": []}
        if self._arq_estado.exists():
            self._estado.update(json.loads(self._arq_estado.read_text(encoding="utf-8")))

    # ── conexão ─────────────────────────────────────────────────────────────
    def __enter__(self):
        if self._cliente is None:
            self._cliente = imaplib.IMAP4_SSL(self.host, self.port)
        if self.token:
            auth = f"user={self.user}\x01auth=Bearer {self.token}\x01\x01".encode()
            self._ok(self._cliente.authenticate("XOAUTH2", lambda _: auth), "autenticação OAuth2")
        else:
            self._ok(self._cliente.login(self.user, self.senha), "login")
        typ, dados = self._cliente.select(self._pasta_imap(self.pasta))
        self._ok((typ, dados), f"abrir a pasta {self.pasta}")
        uidvalidity = self._uidvalidity()
        if self._estado["uidvalidity"] not in (None, uidvalidity):
            # O servidor renumerou os UIDs da pasta: os já processados não valem mais
            log.warning("UIDVALIDITY da pasta mudou (%s -> %s); histórico de UIDs reiniciado",
                        self._estado["uidvalidity"], uidvalidity)
            self._estado["processados"] = []
        self._estado["uidvalidity"] = uidvalidity
        return self

    def __exit__(self, *exc):
        try:
            self._cliente.logout()
        except Exception:  # conexão já caiu: nada a fazer
            pass

    # ── leitura ─────────────────────────────────────────────────────────────
    def baixar_novos(self, destino: Path) -> list[Path]:
        """Baixa como imap_<uid>.eml os e-mails ainda não processados. Não marca como lido."""
        destino.mkdir(parents=True, exist_ok=True)
        dia = datetime.now() - timedelta(days=self.desde_dias)
        desde = f"{dia.day:02d}-{_MESES[dia.month - 1]}-{dia.year}"  # IMAP exige mês em inglês
        typ, dados = self._cliente.uid("SEARCH", None, f"SINCE {desde}")
        self._ok((typ, dados), "buscar e-mails")
        uids = (dados[0] or b"").decode().split()
        ja = set(self._estado["processados"])
        novos = [u for u in uids if u not in ja]
        log.info("IMAP %s/%s: %d e-mail(s) desde %s, %d novo(s)", self.host, self.pasta, len(uids), desde, len(novos))
        arquivos = []
        for uid in novos:
            arq = destino / f"{PREFIXO}{uid}.eml"
            if arq.exists():
                arquivos.append(arq)  # baixado numa rodada anterior (simulação) e ainda não concluído
                continue
            typ, dados = self._cliente.uid("FETCH", uid, "(BODY.PEEK[])")
            self._ok((typ, dados), f"baixar o e-mail {uid}")
            conteudo = next((d[1] for d in dados if isinstance(d, tuple)), None)
            if not conteudo:
                log.warning("E-mail UID %s veio vazio; ignorado", uid)
                continue
            arq.write_bytes(conteudo)
            arquivos.append(arq)
        return arquivos

    # ── depois de processar ────────────────────────────────────────────────
    def concluir(self, uid: str, ok: bool) -> None:
        """Registra o UID como processado e aplica IMAP_ACAO no servidor."""
        if self.acao == "lido":
            self._ok(self._cliente.uid("STORE", uid, "+FLAGS", "(\\Seen)"), f"marcar {uid} como lido")
        elif self.acao == "mover":
            self._mover(uid, self.pasta_ok if ok else self.pasta_erro)
        self._estado["processados"].append(uid)
        self._salvar_estado()

    def _mover(self, uid: str, pasta: str) -> None:
        alvo = self._pasta_imap(pasta)
        self._cliente.create(alvo)  # se já existir, o servidor só responde NO
        if "MOVE" in self._capacidades():
            self._ok(self._cliente.uid("MOVE", uid, alvo), f"mover {uid} para {pasta}")
        else:
            self._ok(self._cliente.uid("COPY", uid, alvo), f"copiar {uid} para {pasta}")
            self._ok(self._cliente.uid("STORE", uid, "+FLAGS", "(\\Deleted)"), f"apagar {uid} da origem")
            self._cliente.expunge()

    # ── utilitários ────────────────────────────────────────────────────────
    def _salvar_estado(self) -> None:
        self._arq_estado.parent.mkdir(parents=True, exist_ok=True)
        self._arq_estado.write_text(json.dumps(self._estado, indent=1), encoding="utf-8")

    def _uidvalidity(self) -> str | None:
        _, dados = self._cliente.response("UIDVALIDITY")
        return (dados[0].decode() if isinstance(dados[0], bytes) else dados[0]) if dados and dados[0] else None

    def _capacidades(self) -> set[str]:
        return {c.decode() if isinstance(c, bytes) else c for c in (self._cliente.capabilities or ())}

    @staticmethod
    def _pasta_imap(nome: str) -> str:
        return f'"{nome}"' if " " in nome and not nome.startswith('"') else nome

    @staticmethod
    def _ok(resposta, acao: str):
        typ, dados = resposta
        if typ != "OK":
            raise RuntimeError(f"IMAP: falha ao {acao}: {dados}")
        return dados
