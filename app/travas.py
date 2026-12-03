"""Uma gravação no RM por vez.

O SaveRecord reenvia a cotação inteira: duas gravações simultâneas na mesma cotação fariam a
segunda apagar o que a primeira gravou. Como o registrador só descobre a cotação depois de ler
a proposta, a trava é única para todas as gravações. Com cerca de 700 solicitações por mês, a
fila não pesa.

Vale para UM processo: rode o uvicorn com 1 worker (o padrão).
"""
import threading
from contextlib import contextmanager
from app.exceptions import RodadaEmAndamentoError

_gravacao = threading.Lock()
_rodada = threading.Lock()


def reservar_rodada() -> None:
    """Uma rodada por vez. Não espera: se já há uma em andamento, quem chega depois recebe erro,
    o que protege contra dois CRONs sobrepostos baixando e processando a mesma caixa."""
    if not _rodada.acquire(blocking=False):
        raise RodadaEmAndamentoError("Já existe uma rodada em andamento. Tente de novo quando ela terminar")
    

def liberar_rodada() -> None:
    _rodada.release()


@contextmanager
def trava_rodada():
    reservar_rodada()
    try:
        yield
    finally:
        liberar_rodada()


@contextmanager
def travar_gravacao():
    with _gravacao:
        yield