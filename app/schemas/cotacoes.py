from datetime import date
from pydantic import BaseModel, Field

class SituacaoCotacao(BaseModel):
    codcotacao: str
    coligada: int
    encerrada: bool =  Field(description="Encerrada no RM (STSCOTACAO 6): não precisa mais ser acompanhada")
    propostas: int = Field(description="Fornecedores com preço gravado")
    minimo_propostas: int = Field(description="Propostas que fecham a cotação antes do prazo (MIN_PROPOSTAS)")
    prazo_resposta: date | None = Field(description="Data limite de resposta dos fornecedores")
    prazo_vencido: bool
    fechada: bool = Field(description="Pronta para equalizar: prazo vencido ou mínimo de propostas atingido")
    assinatura: str = Field(description="Muda quando alguma proposta muda; guarde para não reenviar o mesmo quadro")


class AnexoEmail(BaseModel):
    nome: str
    tipo: str = Field(description="Tipo MIME, ex.: application/pdf")
    conteudo_base64: str

class AvisoEmail(BaseModel):
    """E-mail pronto para o LYNN enviar (ferramenta enviar_email). Em homologação, 'para' é NOTIFICAR_PARA."""
    para: str
    assunto: str
    corpo: str
    corpo_html: str = ""
    pode_enviar: bool = Field(description="False quando não há destinatário válido (comprador sem e-mail no RM e sem NOTIFICAR_PARA): o LYNN não deve enviar")
    anexos: list[AnexoEmail] = Field(default_factory=list, description="Ex.: a proposta original em PDF")


class ItemSugerido(BaseModel):
    codigo: str = Field(description="Código do produto no RM")
    descricao: str
    codcfo: str
    fornecedor: str
    total: float = Field(description="Material + frete rateado, em R$")
    frete_estimado: bool =  Field(description="Proposta FOB sem valor: frete estimado pela média das CIF")

class FornecedorUnico(BaseModel):
    """Melhor opção comprando tudo de um fornecedor só, quando a sugestão é por item"""
    codcfo: str
    fornecedor: str
    total: float
    diferenca: float = Field(description="Quanto custa a mais que a sugestão por item, em R$")


class Sugestao(BaseModel):
    tipo: str = Field(description=" 'global' (um fornecedor para tudo) ou 'por item'")
    total: float
    itens: list[ItemSugerido] | None
    fornecedor_unico: FornecedorUnico | None
    observacao: str | None = None


class QuadroCotacao(BaseModel):
    codcotacao: str
    coligada: int
    julgamento: str = Field(description="Tipo de julgamento da cotação no RM: G, P ou I")
    sugestao: Sugestao
    alertas: list[str]
    texto: str = Field(description="Quadro comparativo em texto, pronto para o e-mail")
    aviso: AvisoEmail
    detalhe: dict = Field(description="Quadro completo do equalizador: itens, propostas, última compra")


