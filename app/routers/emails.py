from fastapi import APIRouter, File, Form, UploadFile

from app import config
from app.schemas.emails import ResultadoEmail
from app.services import emails_service

router = APIRouter(prefix="/emails", tags=["E-mails"])


@router.post("/processamento", response_model=ResultadoEmail, summary="Registra a(s) proposta(s) de um e-mail (.eml) na cotação do RM")
def processar(
    arquivo: UploadFile = File(description="O e-mail em formato .eml, com os PDFs anexados"),
    salvar: bool = Form(default=False, description="False = simulação (nada é gravado no RM); True = grava")
):
    conteudo = arquivo.file.read(config.MAX_EMAIL_MB * 1024 * 1024 + 1)
    return emails_service.processar_email(conteudo, arquivo.filename or "email.eml", salvar)