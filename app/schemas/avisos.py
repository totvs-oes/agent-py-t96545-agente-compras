from datetime import datetime
from pydantic import BaseModel, Field


class AnexoEmailNode(BaseModel):
    """Anexo no formato do Email Node do LYNN"""
    filename: str
    content: str = Field(description="Conteúdo em base64")
    content_type: str

class AvisoPendente(BaseModel):
    id: str
    rodada: str
    criado_em: datetime
    para: str
    assunto: str
    corpo: str
    corpo_html: str = ""
    attachments: list[AnexoEmailNode]


class AvisosPendentes(BaseModel):
    avisos: list[AvisoPendente]= Field(description="Os mais antigos primeiro, até o limite pedido")
    total_pendentes: int
    sem_destinatario: int = Field(description="Avisos que não têm e-mail válido (comprador sem e-mail no RM)")


class AvisoConfirmado(BaseModel):
    id: str
    status: str = "enviado"