from pydantic import BaseModel, Field

from app.schemas.cotacoes import AvisoEmail
from app.schemas.emails import ResumoEmail


class QuadroEnviado(BaseModel):
    """Cotação que fechou nesta rodada e teve o quadro comparativo gerado"""
    codcotacao: str
    coligada: int
    motivo: str = Field(description="Por que fechou: 'prazo de resposta vencido' ou 'N proposta(s)' ")
    texto: str = Field(description="Quadro comparativo em texto (o aviso correspondente está em 'avisos')")


class ResultadoRodada(BaseModel):
    salvou: bool = Field(description="False = simulação: nada foi gravado no RM, nada foi marcado no servidor de e-mail e o estado não mudou")
    emails: list[ResumoEmail] = Field(description="Cada e-mail novo de caixa e o que foi feito com ele")
    quadros: list[QuadroEnviado] = Field(description="Cotações que fecharam e ainda não tinham quadro enviado")
    avisos: list[AvisoEmail] = Field(description="Todos os e-mails ao comprador desta rodada (pendências e quadros), para o LYNN enviar")