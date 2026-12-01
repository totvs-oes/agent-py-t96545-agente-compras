from fastapi import APIRouter, Path, Query

from app.schemas.cotacoes import QuadroCotacao, SituacaoCotacao
from app.services import cotacao_service

router = APIRouter(prefix="/cotacoes", tags=["Cotações"])

_CODCOTACAO = Path(pattern=r"^20\d{2}\.\d{6}$", description="Número da cotação")
_COLIGADA = Query(description="Coligada da cotação")

@router.get("/{codcotacao}/situacao", response_model=SituacaoCotacao, summary="Se a cotação já pode ser equalizada (prazo vencido ou mínimo de propostas)")
def situacao(codcotacao: str = _CODCOTACAO, coligada: int = _COLIGADA):
    return cotacao_service.obter_situacao(codcotacao, coligada)

@router.get("/{codcotacao}/quadro", response_model=QuadroCotacao, summary="Quadro comparativo, sugestão de vencedor e e-mail pronto para o comprador")
def quadro(codcotacao: str = _CODCOTACAO, coligada: int = _COLIGADA):
    return cotacao_service.obter_quadro(codcotacao, coligada)