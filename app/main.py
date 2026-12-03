import logging

from fastapi import FastAPI, Request, Depends
from fastapi.responses import JSONResponse
from app.dependencies import exigir_api_key
from app.exceptions import (
    ColigadaNaoPermitidaError,
    CotacaoNaoEncontradaError,
    EmailInvalidoError,
    EmailMuitoGrandeError,
    RmIndisponivelError,
    RmRecusouGravacaoError,
    ServicoExternoError,
    RodadaEmAndamentoError,
    CaixaNaoConfiguradaError,
    RodadaNaoEncontradaError,
    AvisoNaoEncontradoError,
)
from app.routers import cotacoes, emails, rodadas, avisos

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="API do Agente de Equalização", version="0.1.0")

@app.get("/")
def health_check():
    return {"status": "ok"}


_STATUS_POR_ERRO = {
    CotacaoNaoEncontradaError: 404,
    ColigadaNaoPermitidaError: 403,
    EmailInvalidoError: 422,
    RmRecusouGravacaoError: 422,
    RmIndisponivelError: 502,
    ServicoExternoError: 502,
    RodadaEmAndamentoError: 409,
    CaixaNaoConfiguradaError: 503,
    EmailMuitoGrandeError: 413,
    RodadaNaoEncontradaError: 404,
    AvisoNaoEncontradoError: 404,
}

def _handler(codigo: int):
    async def tratar(_: Request, exc: Exception):
        return JSONResponse(status_code=codigo, content={"detail": str(exc)})

    return tratar

for _error, _codigo in _STATUS_POR_ERRO.items():
    app.add_exception_handler(_error, _handler(_codigo))


app.include_router(cotacoes.router, prefix="/api/v1", dependencies=[Depends(exigir_api_key)])
app.include_router(emails.router, prefix="/api/v1", dependencies=[Depends(exigir_api_key)])
app.include_router(rodadas.router, prefix="/api/v1", dependencies=[Depends(exigir_api_key)])
app.include_router(avisos.router, prefix="/api/v1", dependencies=[Depends(exigir_api_key)])
