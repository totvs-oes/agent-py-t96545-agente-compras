from fastapi import APIRouter, Query

from app.exceptions import AvisoNaoEncontradoError
from app.schemas.avisos import AvisoConfirmado, AvisosPendentes
from app.services import armazenamento

router = APIRouter(prefix="/avisos", tags=["Avisos"])


@router.get("/pendentes", response_model=AvisosPendentes, summary="Avisos ao comprador que ainda não foram enviados")
def pendentes(limite: int = Query(default=10, ge=1, le=50, description="Quantos trazer por chamada")):
    avisos, total, sem_destinatario = armazenamento.avisos_pendentes(limite)
    return AvisosPendentes(avisos=avisos, total_pendentes=total, sem_destinatario=sem_destinatario)


@router.post("/{id_aviso}/enviado", response_model=AvisoConfirmado, summary="Confirma que o e-mail saiu e tira o aviso da fila")
def enviado(id_aviso: str):
    if not armazenamento.confirmar_aviso(id_aviso):
        raise AvisoNaoEncontradoError(f"Aviso {id_aviso} não encontrado")

    return AvisoConfirmado(id=id_aviso)