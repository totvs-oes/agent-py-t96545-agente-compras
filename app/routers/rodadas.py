from fastapi import APIRouter, Query

from app.schemas.rodadas import ResultadoRodada
from app.services import rodadas_service

router = APIRouter(prefix="/rodadas", tags=["Rodadas"])


@router.post("", response_model=ResultadoRodada, summary="Lê a caixa de e-mail, registra as propostas novas e equaliza as cotações fechadas")
def rodar(salvar: bool = Query(default=False), description="False = simulação; True = grava no RM, marca os e-mails no servidor e guarda o estado"):
    return rodadas_service.executar_rdada(salvar)

