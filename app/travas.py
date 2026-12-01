"""Uma gravação no RM por vez.

O SaveRecord reenvia a cotação inteira: duas gravações simultâneas na mesma cotação fariam a
segunda apagar o que a primeira gravou. Como o registrador só descobre a cotação depois de ler
a proposta, a trava é única para todas as gravações. Com cerca de 700 solicitações por mês, a
fila não pesa.

Vale para UM processo: rode o uvicorn com 1 worker (o padrão).
"""
import threading
from contextlib import contextmanager

_gravacao = threading.Lock()

@contextmanager
def travar_gravacao():
    with _gravacao:
        yield