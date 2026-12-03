from pydantic import BaseModel, Field

from app.schemas.cotacoes import AvisoEmail

class ResultadoProposta(BaseModel):
    """Uma proposta lida do e-mail: cada PDF anexo, ou o texto do corpo quando não há PDF."""
    arquivo: str = Field(description="Nome do PDF, ou 'Proposta no corpo do e-mail ...' quando veio no texto")
    codcotacao: str | None = Field(description="None se a cotação não foi identificada")
    coligada: int | None
    codfornecedor: str | None
    fornecedor: str | None
    itens_aprovados: int = Field(description="Itens traduzidos com segurança (gravados, ou prontos para gravar)")
    itens_pendentes: int = Field(description="Itens que o comprador precisa resolver; não são gravados")
    alteracoes: int = Field(description="Campos do RM que mudam (ou mudariam, na simulação)")
    gravado: bool = Field(description="True só quando salvar=true e o RM aceitou a gravação")
    anexo: str | None = Field(description="'anexado', 'já anexado' ou 'falhou: ...'; None se não houve anexo")
    erro: str | None = Field(description="Por que a proposta não foi identificada ou registrada")


class ResumoEmail(BaseModel):
    """O que aconteceu com um e-mail, sem os avisos (que a rodada junta numa lista só)"""
    email: str = Field(description="Nome do arquivo enviado (na rodada, imap_<uid>.eml)")
    assunto: str
    remetente: str
    situacao: str = Field(description=" 'registrado', 'com pendência', 'sem proposta' ou 'erro' ")
    propostas: list[ResultadoProposta]

class ResultadoEmail(ResumoEmail):
    salvou: bool = Field(description="Valor de salvar: False = simulação, nada foi gravado no RM")
    avisos: list[AvisoEmail] = Field(description="E-mails ao comprador para o LYNN enviar (vazio se nada a avisar)")