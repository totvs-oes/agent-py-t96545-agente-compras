class ErroAgente(Exception):
    """Erro base do domínio do agente"""

class CotacaoNaoEncontradaError(ErroAgente):
    """O código não corresponde a nenhuma cotação na coligada"""

class ColigadaNaoPermitidaError(ErroAgente):
    """A coligada está fora de AGENTE_COLIGADAS"""

class EmailInvalidoError(ErroAgente):
    """O arquivo enviado não é um e-mail (.eml) legível"""

class RmRecusouGravacaoError(ErroAgente):
    """O RM recebeu a gravação e recusou por regra de negócio (nada foi gravado)"""

class RmIndisponivelError(ErroAgente):
    """Falha de comunicação com o RM (fora do ar, timeout, resposta inválida)"""

class EmailMuitoGrandeError(ErroAgente):
    """O e-mail excede MAX_EMAIL_MB"""

class ServicoExternoError(ErroAgente):
    """Falha em outro serviço usado no processamento: API de PDF, LLM ou o próprio RM"""

class RodadaEmAndamentoError(ErroAgente):
    """Já existe uma rodada em andamento (a caixa e o estado só aceitam uma por vez)"""

class CaixaNaoConfiguradaError(ErroAgente):
    """Faltam as variáveis IMAP_* para ler a caixa de e-mail"""

class RodadaNaoEncontradaError(ErroAgente):
    """Não existe rodada com esse id"""

class AvisoNaoEncontradoError(ErroAgente):
    """Não existe aviso com esse id"""