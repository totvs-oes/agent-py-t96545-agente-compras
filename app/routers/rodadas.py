from fastapi import APIRouter, Query, status

from app.schemas.rodadas import Rodada, RodadaIniciada
from app.services import rodadas_service

router = APIRouter(prefix="/rodadas", tags=["Rodadas"])


@router.post("", response_model=RodadaIniciada, status_code=status.HTTP_202_ACCEPTED,
             summary="Inicia uma rodada em segundo plano: lê a caixa, registra as propostas e equaliza as cotações fechadas")
def rodar(salvar: bool = Query(default=False, description="False = simulação; True = grava no RM, marca os e-mails no servidor, guarda o estado e enfileira os avisos")):
    return rodadas_service.iniciar_rodada(salvar)


@router.get("/{id_rodada}", response_model=Rodada, summary="Situação e resultado de uma rodada")
def consultar(id_rodada: str):
    return rodadas_service.consultar_rodada(id_rodada)