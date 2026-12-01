import secrets

from fastapi import Header, HTTPException, status
import app.config as config


def exigir_api_key(x_api_key: str | None = Header(default=None)):
    if not config.API_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API_KEY não configurada"
        )

    if not x_api_key or not secrets.compare_digest(x_api_key, config.API_KEY):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Chave de API inválida ou ausente",
            headers={"WWW-Authenticate": "ApiKey"},
        )