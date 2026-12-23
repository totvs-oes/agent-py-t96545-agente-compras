---
name: "iben-agente-compras"
description: "Contexto do projeto TOTVS IBEN (agentes de IA de compras no RM via LYNN). Use ao trabalhar, tirar dúvidas ou escrever specs/código do projeto IBEN."
---

# Projeto IBEN – Implantação de Agentes de IA | Agente de Compras

Base consolidada a partir das atas de discovery (11/08, 14/08, 19/08, 21/08 e 03/09/2026), das especificações funcionais (v1.0 de 24/09 e v1.1 de 16/10), das especificações técnicas dos Agentes 1 e 2, do plano de pendências e da planilha de carteiras. Situação registrada em 23/11/2026, quando o Jamil entrou no projeto, e atualizada em 03/12/2026.

## Status atual (03/12/2026)
- **Agente 1:** pronto, construído pelo Kaio. Rodou em homologação em 17/11 (exemplo: solicitação 8550 / Mov. 000001411 → cotação 2026.000401)
- **Agente 2: foco atual. É a entrega do Jamil.** Protótipo em Python rodando de ponta a ponta em homologação, com API FastAPI e Docker (ver "Protótipo do Agente 2" e "API do Agente 2 e Docker" abaixo). Falta: acesso à caixa compras@ (IMAP pronto, nunca testado em caixa real), publicar a API e o leitor de PDF, criar o Flow no LYNN (acesso já liberado) e a regra de urgência
- **Agente 3:** na fila, sem previsão

## Identificação
- Cliente: IBEN ENGENHARIA S.A. (código T96545). Segmento: construção e projetos
- Projeto: D00084368001. Proposta: AARHBP. Unidade TOTVS: IDeIA – O&S
- ERP: TOTVS RM hospedado no TCloud. Módulos: Obras e Projetos (TCOP), Compras, TOTVS Aprovações
- Plataforma dos agentes: LYNN (Agent Builder), com segredos no cofre nativo do LYNN (`context.secrets.URL` = {urlServidor})
- Volume: cerca de 700 solicitações por mês e ~10 min de trabalho manual por item hoje
- Princípio: o agente faz o trabalho operacional; escolher a oferta vencedora e aprovar o pedido continuam sendo ações humanas

## Pessoas
- TOTVS:
  - Denise Marcia Nasario Carneiro: líder do projeto
  - Vicente Albuquerque De Lacerda: gerente/coordenador
  - Gabriel Alves Soares: especificações funcionais (substituiu o Jeff)
  - Kaio Pablo Martins: especificações técnicas e versão v1.1 das funcionais
  - Louis Fernando Vicente: autor do documento de escopo original (OS de 25/05)
  - Bianca Rodrigues e Ademir Bonin: comercial/executivos de conta
- IBEN:
  - Wélliton Oliveira Silva: coordenador do lado do cliente, key user do RM e quem assina o aceite
  - Fernanda Piedemonte: Suprimentos
  - Marina Zonaro: Suprimentos
  - Joyce, Viviane, Amanda e Simone: insumos e orçamento
  - Perlini: ponto focal nas férias do Wélliton
- Compradores por carteira:
  - Materiais: Vagner Aguiar (aço, blocos, elétrico...), Paulo Camargo (concreto, hidráulico, cimento...), Jessica Miguel (esquadrias, portas, revestimentos...), Zeniane Silva (EPI, escritório, diversos)
  - Serviços/locações: Rafael Silva (mão de obra de estrutura/alvenaria/instalações), Suzane Andrade (terraplenagem, fundações, gesso...), Anderson Dias (locações de forma, escora, grua...)
- Status semanal: quartas às 14h

## Fluxo: 6 subprocessos em 3 agentes

### Agente 1 – Requisição e Cotação (subprocessos 1 a 3)
É o que tem a especificação técnica mais detalhada (v1.0, Kaio). O agente principal usa o modelo gpt-4o-mini; o Assistente de Cotação e o Reportador usam gemini-3.1-flash-lite.

Subagentes:
1. **Emissor de Requisições** (roda por CRON próprio)
   - Consulta TOTVS_700 (PRODUTOS_POR_TAREFA)
   - Gera o pedido com o processo `PrjProcGeraPedidoMaterialData` via JobScheduler, considerando 15 a 30 dias de antecedência e o mês da necessidade
2. **Movimentador de Pedidos**
   - Consulta TOTVS_700.1 (TCOP_REQ_PENDENTES)
   - Envia com o processo `PrjEnviaUnicoMovimentoProc`, em lotes de até 1.000 por coligada/projeto
3. **Classificador de Comprador**
   - Consulta TOTVS_701 (REQ_COMPRAS_PENDENTES: movimento 1.1.02 sem comprador)
   - `GET` e depois `PUT /api/mov/v1/Movements/{CODCOLIGADA}_{IDMOV}` gravando o comprador sugerido
4. **Assistente de Cotação**
   - Consulta TOTVS_702 (REQUISICOES_PENDENTES_ITENS) para os grupos e TOTVS_703 (OBTEM_MAPA_DE_COTACAO, `?parameters={LISTA_IDPRD}`) para os fornecedores
   - Usa um LLM para gerar a descrição (até 200 caracteres)
   - Cria a cotação com o processo `CmpAssistenteCotacaoProc`
   - Condição de pagamento: 099 para produto, 008 para serviço
5. **Comunicador de Fornecedores**
   - Consulta TOTVS_704 (COTACOES_PENDENTES_DE_ENVIO) e envia só aos fornecedores marcados como APTO
   - Chamada SOAP em `{url}/wsProcess/IwsProcess`, operação `ExecuteWithXmlParamsAsync`, processo `CmpCotacaoComunicarFornecedoresProc`
   - Registra o JobID e o ExecID retornados
6. **Reportador de Execução**
   - Espera 120s e consulta TOTVS_705 (`DATA_INICIO`/`DATA_FIM` no fuso America/Sao_Paulo)
   - Manda um relatório único por e-mail (ferramenta `enviar_email`)

Consultas SQL: `{url}/api/framework/v1/consultaSQLServer/RealizaConsulta/<COD>/0/M`. Jobs: `POST {url}/api/framework/v1/jobScheduler`.

**Importante:** o job ser aceito NÃO confirma que o processo terminou nem que o e-mail foi entregue. É preciso conferir no monitor de jobs.

### Agente 2 – Equalização (subprocessos 4 e 5) — FOCO ATUAL
Especificação técnica genérica, com lacunas. Modelo: Gemini 3.1 Flash Lite em todos os subagentes.

**Decisão de 24/11/2026 (Denise e Gabriel): o cliente NÃO vai adotar planilha padrão para os fornecedores por enquanto.**
- O agente precisa ler o que chegar por e-mail: PDF (inclusive escaneado), corpo do e-mail, Excel/planilha em formato livre
- A extração deve ser por LLM, com modelo que leia PDF/imagem, sem depender de layout fixo
- A tradução de produto (fornecedor → código RM) passa a ser obrigatória e central

**Estratégia de tradução de produto (implementada no `tradutor.py`):**
1. O casamento é feito só contra os itens DAQUELA cotação (poucos itens), não contra o catálogo inteiro
2. Ordem de tentativa:
   - o código do fornecedor existe no de-para do RM (`TPRDCFOCOLAB`, coluna **`CODPRDFORNECEDOR`** — não `CODPRODFORN`) e o produto está na cotação → direto
   - descrição quase igual e com os mesmos números → direto
   - LLM comparando descrição + especificação + unidade + quantidade, com nota de confiança e lista de divergências
3. Confiança baixa, especificação divergente (cor, espessura, kA, estrutural × vedação), dois itens no mesmo item da cotação, unidade sem conversão, quantidade ou preço incoerentes → não grava e avisa o comprador
4. Unidade: o LLM devolve o fator (milheiro → UN = 1000) e o código confere quantidade × fator e preço × quantidade contra o total da linha
5. A NF-e às vezes liga o código do fornecedor a produto genérico ("FATURAMENTO DIRETO..."), por isso o de-para só vale quando o produto está na cotação
6. Ainda não implementado: gravar o código do fornecedor depois que o comprador confirmar

**De-para no RM (verificado em 27/11):**
- `TPRDCFO.CODNOFORN` (Produto → Anexos → Clientes/Fornecedores, "Cód. no Cliente/Fornecedor"): 96 mil vínculos, **vazio em 100%**. A IBEN não usa
- `TPRDCFOCOLAB` (CODCOLIGADA, IDPRD, CODCFO, CODPRDFORNECEDOR): 60 registros em homologação, criados desde 14/09/2026, vários pelo **Ag.ia_FIS** na importação de XML de NF-e. Cresce sozinha com as notas

Subagentes:
1. **Leitor/Extrator**
   - Lê a caixa centralizada compras@ por IMAP
   - Identifica o número da cotação no assunto, no corpo ou no nome do anexo
   - Extrai preço unitário, prazo, validade, frete, condição de pagamento e contato
2. **Registrador**
   - Faz a tradução de produto pela tabela `TPRDCFOCOLAB` (`:CODPRODFORN`)
   - `PUT /api/cmp/v1/budgetNegotiation/budget/{id}` e `.../budgetItem/{id}` (ou `negotiatedItem/{id}`), deixando o item como "Cotado"
   - Grava o resumo nas observações internas e anexa as propostas
3. **Equalizador**
   - Calcula o quadro comparativo (é obrigatório antes de finalizar)
   - Equaliza item a item: urgência alta prioriza prazo
   - Compara com a última compra (TOTVS_HIST_COMPRAS)
4. **Recomendador**
   - Sugere o vencedor (`/api/supply/v1/quotations/{CODCOTACAO}/selectWinner` — **essa rota NÃO existe** no Swagger da base, verificado em 24/11)
   - Avisa o comprador quando o preço foge muito do esperado

O comprador valida a sugestão.

### Protótipo do Agente 2 (Python, repositório `agent-py-t96545-agente-compras`, atualizado em 30/11/2026)
- `agente2.py`: orquestrador. Lê a caixa (pasta de `.eml`, mesmo formato do IMAP), registra cada PDF (sem PDF, lê a proposta escrita no corpo do e-mail: corta a citação do pedido original, só chama o LLM se houver algo parecido com preço e grava o texto como .txt anexado na cotação), avisa pendências e, quando a cotação fecha (prazo de resposta vencido ou 3 propostas), equaliza e envia o quadro. `--salvar` grava no RM e move os e-mails para `processados/`; sem ele é simulação
- Falha ao processar um e-mail (só com `--salvar`): se for passageira (RM fora, licença, rede, API de PDF, LLM) o e-mail fica na caixa para a próxima rodada, com um aviso após `TENTATIVAS_ANTES_DE_AVISAR` (3) e desistência após `MAX_HORAS_TENTATIVA` (24); se for definitiva (dado que o agente não entende, `RmRecusouGravacao`) vai para `com_erro` e avisa na hora. Contagem em `estado.json` (`falhas`). Teste: `testes/teste_retentativa.py`
- Fornecedor sem resposta (`sem_resposta.py`, pedido do cliente em 16/12): a cada rodada procura no RM (`cotacoes_desde`, só `AGENTE_COLIGADAS`) cotações abertas criadas há até `SEM_RESPOSTA_JANELA_DIAS` (15) e, `SEM_RESPOSTA_DIAS` (3) depois da data da cotação, avisa o comprador sobre convidados sem preço, sem declínio e sem e-mail recebido. Dias úteis, sem feriados (definido pelo cliente em 16/12); `SEM_RESPOSTA_UTEIS=0` muda para corridos. Um aviso por cotação (`estado.json`, `sem_resposta`); adiado se houver e-mail não processado. Teste: `testes/teste_sem_resposta.py`. O filtro por data ainda não foi conferido no RM real
- `caixa_imap.py`: leitor IMAP (`agente2.py --imap`). Baixa os e-mails dos últimos `IMAP_DESDE_DIAS` (15) como `imap_<uid>.eml` com BODY.PEEK (não marca lido) e guarda os UIDs processados em `imap_estado.json`. Só mexe no servidor com `--salvar`, conforme `IMAP_ACAO`: `nada` (padrão, a caixa é compartilhada), `lido` ou `mover` (`IMAP_PASTA_OK`/`IMAP_PASTA_ERRO`). Senha (`IMAP_PASS`) ou OAuth2 XOAUTH2 (`IMAP_OAUTH_TOKEN`, necessário no Microsoft 365/Google). Testado só com servidor falso (`testes/teste_caixa_imap.py`); falta o acesso real
- `extrator.py`: chama a API de PDF (`svc-py-shared-pdf-extractor`, `localhost:8000`), texto + LLM com JSON Schema: itens, preço por unidade de venda, total da linha, frete (tipo, total, por item), condição de pagamento em dias, validade/prazo (dias ou data), dados do fornecedor, observações (preço alternativo, cobranças extras, itens por conta do cliente; vão para a TXTOBSERVACAO) e o trecho literal que justifica o frete (`frete_evidencia`): sem evidência de transporte, o frete não é gravado. Com colunas FOB e CIF, o tipo de frete é o da coluna do preço
- `identificador.py`: acha a cotação (`20xx.xxxxxx` no assunto > corpo > nome do arquivo > PDF) e o fornecedor entre os convidados (CNPJ > e-mail > telefone > nome). **O número da cotação recomeça em cada coligada** (em 2026: 6.437 cotações em 36 coligadas, 653 números repetidos; a 2026.000401 existe em 7). `localizar_cotacao` procura o número em todas as coligadas (`rm.cotacoes_por_codigo`) ou só nas de `AGENTE_COLIGADAS` (homologação: `42`), descarta as encerradas (STSCOTACAO 6) e desempata pelo fornecedor convidado; se sobrar mais de uma, não grava. Se o assunto citar a coligada ("Coligada 42", formato combinado com o cliente em 16/12; o envio é do Agente 1 e ainda não foi ajustado), ou se ela for informada, só ela é considerada, sem cair em outra. Daí em diante tudo roda na coligada da cotação (`rm.com_coligada`). O estado do `agente2.py` guarda `cotação;coligada`. Sem evidência clara, não grava. Teste sem RM: `testes/teste_localizar_cotacao.py`
- `tradutor.py`: tradução de produto (acima)
- `pagamento.py`: dias da condição → CODCPG do RM (`MovCPGData`; desempate pelos códigos usados: 099, 012, 003, 025)
- `registrador.py`: monta o diff e grava via SOAP (preço por item, prazo, validade, contato, nº do orçamento, CODCPG, FRETECIFOUFOB, VALORFRETE, observação) e anexa o PDF da proposta ao fornecedor (também quando há itens pendentes; não duplica se o mesmo arquivo já estiver anexado)
- `notificador.py`: e-mail ao comprador (pendências, proposta não identificada, sem itens lidos, e-mail sem PDF, quadro). Sem `SMTP_HOST` salva `.eml` em `avisos/`; em homologação só envia para `NOTIFICAR_PARA`
- `equalizador.py`: quadro comparativo por item (preço × quantidade pedida + frete rateado; FOB sem frete recebe frete estimado pela média das CIF), julgamento G (um fornecedor) ou P/I (por item), última compra, alertas. **Só sugere: não grava vencedor no RM**
- Proposta incompleta (`revisao_fornecedor.py`, cliente, 16/12): sem prazo de entrega, validade, pagamento, frete (serviço/locação não cobra) ou preço de item, o comprador é avisado; o fornecedor só recebe pedido de revisão com `RESPONDER_FORNECEDOR=1`, rodando com `--salvar` e `--notificar`, uma vez por cotação e fornecedor. Em homologação só vai para `RESPONDER_FORNECEDOR_PARA` (usar endereço diferente da caixa lida). Não vale para `POST /emails/processamento`. Teste: `testes/teste_revisao_fornecedor.py`
- Prazo mínimo de pagamento (cliente, 16/12): 15 dias para material e serviço (`PRAZO_PAGTO_MINIMO`). O quadro alerta na linha da proposta quando a primeira parcela vem antes; não exclui nem reordena. Condição sem dias no nome (medição, parcelas) ou sem CODCPG gravado não alerta. Teste: `testes/teste_prazo_pagamento.py`
- `quadro_html.py`: o mesmo quadro em HTML (tabelas e estilo inline, por causa do Outlook), como alternativa HTML do e-mail do quadro; o texto puro continua junto. Na fila da API o HTML só chega ao LYNN quando `app/` levar o campo `corpo_html`
- Parâmetros no `.env` (aguardam decisão do time): `FAIXA_DESVIO` (0,20), `TAXA_MENSAL` (0 = sem ajuste financeiro), `PRAZO_PAGTO_PADRAO` (28), `MIN_PROPOSTAS` (3), `TRADUCAO_CONFIANCA_MINIMA` (0,75)
- Teste em lote nos 18 processos de `C:\iben\agente2\PROCESSOS` (`python testes/avaliar_lote.py`, resultado em `resultados_lote/`, fora do git). Rodada de 01/12: 34 propostas sem erro (inclusive os 4 escaneados, lidos pelo OCR), 288 itens extraídos, preço × quantidade = total em 97% das linhas, 66% dos itens pedidos cobertos automaticamente (99/151; 70% nas mesmas propostas de 26/11), fora 2 pastas com a solicitação mal lida (0027 e 0088). As pendências dos escaneados são diferenças reais de especificação
- `testes/montar_caixa_402.py`: monta a caixa de teste com 7 e-mails (3 PDFs, sem número, dúvida, proposta no corpo, "não temos") para rodar `agente2.py --caixa caixa_teste` de ponta a ponta
- O LLM varia entre execuções (trocou preço, prazo e frete em rodadas diferentes): por isso as travas em código; nunca confiar só no LLM para números

### API do Agente 2 e Docker (01 a 03/12/2026)
O LYNN não executa Python: a lógica fica numa API FastAPI (`app/`, no mesmo repositório) que importa os módulos do agente, e o LYNN a chama por ferramentas HTTP. A linha de comando (`agente2.py`) continua funcionando. O código de `app/` é escrito pelo Jamil; Claude gera e valida numa cópia.

Rotas (todas em `/api/v1` exigem o cabeçalho `X-API-Key` = `API_KEY`; `GET /` é a saúde):
- `GET /cotacoes/{cod}/situacao?coligada=` — fechou? (prazo vencido ou MIN_PROPOSTAS), quantas propostas, assinatura
- `GET /cotacoes/{cod}/quadro?coligada=` — sugestão (global ou por item), alertas, texto, e-mail pronto, quadro completo em `detalhe`
- `POST /emails/processamento` — multipart `arquivo` (.eml) + `salvar` (padrão false = simulação)
- `POST /rodadas?salvar=` — inicia uma rodada **em segundo plano** (202 com `id`; 409 se houver outra; 503 sem `IMAP_*`)
- `GET /rodadas/{id}` — `em andamento` | `concluida` (com resultado) | `falhou` (com erro; rodada órfã após reinício vira falhou)
- `GET /avisos/pendentes?limite=` — fila de avisos das rodadas com `salvar=true`, `attachments` já no formato do Email Node; conta `sem_destinatario`
- `POST /avisos/{id}/enviado` — confirma o envio e tira da fila (repetir não é erro)

Decisões: avisos ao comprador **não são enviados pela API**. Em `quadro` e `emails/processamento` voltam na resposta (`para`, `assunto`, `corpo`, `pode_enviar`, `anexos` em base64). Nas rodadas com `salvar=true` cada aviso vai para a fila em disco **assim que é gerado**, antes de o e-mail ser marcado como processado; o LYNN busca, envia e confirma (entrega pelo menos uma vez: pode repetir, não perde). Rodada em segundo plano porque o nó de API do LYNN desiste em 30 s e um e-mail com PDF leva ~25 s. Uma gravação no RM por vez e uma rodada por vez; por isso **1 worker**. Erros: 401, 403 (coligada fora de `AGENTE_COLIGADAS`), 404, 409, 413, 422 (inclui recusa do RM), 502, 503 (sem `API_KEY` ou sem `IMAP_*`); falha durante a rodada aparece no `GET /rodadas/{id}`. Variáveis da API: `API_KEY`, `ESTADO_DIR` (precisa ser persistente: caixa, `rodadas/`, `fila/`), `MAX_EMAIL_MB` (25). Em homologação sem `NOTIFICAR_PARA`, os avisos caem em `sem_destinatario`. No `agente2.rodar()`, o estado é salvo antes de equalizar e a falha de uma cotação não derruba a rodada

Testes: `python testes/teste_api.py` (28 offline, com RM/LLM falsos e IMAP simulado; fixture anonimizada em `testes/fixtures/quadro_402.json`) e `$env:TESTE_INTEGRACAO=1` (mais 3 contra a 402; precisa da API de PDF). Também `testes/teste_localizar_cotacao.py` e `testes/teste_caixa_imap.py`. Local: `fastapi dev .\app\main.py --port 8001` (a 8000 é do leitor de PDF).

Docker: `docker compose up --build -d` no repositório do agente sobe `agente` (127.0.0.1:8001, volume `agente-dados` em `/dados`) e `leitor-pdf` (build de `../svc-py-shared-pdf-extractor`, só na rede interna: **não tem autenticação** e usa o token do LLM do ambiente). Build testado pelo Jamil em 03/12. No `.env` o comentário vai na linha de cima: o Compose lê `VAR=   # comentário` como valor.

Falta: publicar no "OCI" (provavelmente Oracle Cloud; confirmar) com HTTPS e segredos em cofre; criar o Flow no LYNN. O card "Desenvolvimento da API no OCI" descreve um registro de status por fornecedor em cada cotação (0 aguardando, 1 recebido, 2 em negociação), que **não está implementado** (confirmar com quem criou; "em negociação" não foi achado no RM).

#### LYNN: o que se sabe da plataforma (respostas da documentação do LYNN, 03/12/2026; o Jamil já tem acesso)
- Api client node (`api_client`) no Flow: **30 s de leitura + 5 s de conexão**; `error_policy` `stop_and_error` (padrão) ou `continue_on_error`; aceita cabeçalho com segredo e `multipart/form-data` (conteúdo com `{# @cast:bytes #}`)
- Há Wait node (`seconds`) e For-Each node (`source_array`, `loop_variable_name`, `loop_flow`, `next_continue`); repetição "até terminar" não foi documentada
- **Email Node** aceita `attachments` (`filename`, `content` base64, `content_type`); a Email Tool (chamada pelo LLM) não documenta anexo
- Email Reader tool/node: só IMAP, com usuário e senha (a API já lê a caixa, não usamos)
- Agendamento: CRON ou linguagem natural, com fuso; só para agente publicado; tem payload e lista de responsáveis
- Flow desenhado (sem LLM decidindo), a cada disparo: (1) `GET /api/v1/avisos/pendentes?limite=10`; (2) For-Each: Email Node e depois `POST /api/v1/avisos/{id}/enviado`; (3) `POST /api/v1/rodadas?salvar=true`. Falta criar no LYNN (sem ativar o agendamento) e conferir o que o Email Node faz quando o envio falha. O LYNN não alcança o localhost: depende da publicação

### ✅ Caminho que FUNCIONA para gravar orçamento: SOAP wsDataServer (validado em 24/11/2026)
Testado na cotação 2026.000401, fornecedor 0018740: preço 9,80 e prazo 7 gravados, DESVIO calculado pelo RM = 0,6411. Script de referência: `cotacao_test/rm_cotacao.py`; a versão usada pelo agente é o `rm_client.py`.
- Endpoint: `{url}/wsDataServer/IwsDataServer`, autenticação Basic com o Ag.ia_SUPRI. SOAPAction `http://www.totvs.com/IwsDataServer/<ReadRecord|SaveRecord|GetSchema|ReadView>`
- Contexto: `CODCOLIGADA=42;CODFILIAL=1;CODSISTEMA=T;CODUSUARIO=Ag.ia_SUPRI`
- **DataServer da cotação: `CmpCotacaoData`**. Chave do ReadRecord: **`CODCOTACAO;CODCOLIGADA`**, nessa ordem (ex.: `2026.000401;42`). Na ordem inversa dá "Input string was not in a correct format"
- DataServer do movimento: `MovMovimentoTBCData`, chave `CODCOLIGADA;IDMOV` (ex.: `42;8550`)
- Fluxo de gravação: ReadRecord → remover os blocos `_x0024_IMAGES` → alterar só as linhas do fornecedor → SaveRecord com o XML em CDATA → reler para conferir
- Sucesso: o SaveRecord devolve a chave (`2026.000401;42`). Erro de regra: devolve a mensagem + stack trace. A gravação é transacional (em erro, nada é gravado)
- **⚠️ DECIMAL:** o ReadRecord devolve com ponto (`9.8000`), mas o SaveRecord deste servidor lê em pt-BR (ponto = milhar). Mandar `9.8000` grava **98000**; `500.0000` virou 5.000.000 em todas as linhas reenviadas. Converter para vírgula antes de gravar, **mas nunca em campos de código** (`CODCOTACAO` "2026.000401" parece decimal; convertido, vira "2026,000401")
- **Regra do RM:** se o prazo de entrega for maior que 0, `DATAENTREGAORC` (TCORCAMENTO) e `DATAENTREGA` (itens) precisam ser = `DATCOTACAO` + prazo. Validade: `DATAVALIDADEORC` = `DATCOTACAO` + `VALPRAZOVALIDADE`. Quando o fornecedor informar uma data, converter em prazo (data − data da cotação)
- Boa prática: sempre simular e listar a diferença (campo: antes → depois) antes do SaveRecord, porque o registro inteiro é reenviado

**Tabelas do CmpCotacaoData (do GetSchema):**
- `TCCOTACAO` (cabeçalho): DATCOTACAO, DATLIMRESPTA, DATENTREGA, CODCOMPRADOR (nome em `MovVenData`/TVEN; e-mail vazio em homologação), STSCOTACAO (6 = encerrada), CODCPG, TXTOBSERVACAO, DESCRICAO, TIPOJULGAMENTO (**G = global em 544 de 565 cotações**; P em 17; I em 4 — as do Agente 1 saem com P), VALCUSTOFINANC e VALCUSTOFRETE (nunca usados)
- `TCCOTACAOITMMOV` (itens vindos da 1.1.02): IDMOV, NSEQITMMOV, NUMEROMOV, IDPRD, CODIGOPRD, NOMEFANTASIA, QUANTIDADE, PRECOUNITARIO (referência/orçado), CODUND
- `TCORCAMENTO` (1 por fornecedor; chave cotação+coligada+CODCFO+CODCOLCFO): VALPRAZOENTREGA, DATAENTREGAORC, VALPRAZOVALIDADE, DATAVALIDADEORC, CODCPG, FRETECIFOUFOB (**1 = CIF, 2 = FOB, 9 = Sem Frete**, conferido na tela em 27/11; NÃO segue a NF-e, que usa 0 = CIF e 1 = FOB), VALORFRETE (R$; a IBEN preenche até em FOB), VALFRETE (%), NOMEFANTASIA, CGCCFO, EMAIL, TELEFONE (cadastro do fornecedor), DESPESA, DSCCONTATO, TELCONTATO, EMAIL, CODMOVIMENTOCFO (nº do orçamento do fornecedor), TXTOBSERVACAO (resumo), STATUSRESPOSTA, DECLINADO, MOTIVODECLINIO
- `TCITMORCAMENTO` (fornecedor × item; chave inclui IDMOV, NSEQITMMOV, CODCOLMOV): **VALCOTACAO (preço unitário cotado)**, VALNEGOCIADO, QUANTIDADEORC, CODUNDORC, PRAZOENTREGA, DATAENTREGA, OBSERVACAO, STSITEM (2 = pendente, 0 = cotado), CFOVENCEDOR (**não é o vencedor durante a cotação**: o RM marca 1 em todo fornecedor que cotou; no encerramento só o escolhido fica com 1), CFOITEMVENCEDORCOT (o RM marca 1 no mais barato do item), DESVIO (= PRECOUNITARIO − VALCOTACAO, calculado pelo RM), PERCECONOMIA, VALEQUALIZADOCOT. Para sinalizar o vencedor, descobrir antes o processo do RM; não gravar CFOVENCEDOR direto
- `TCITMORCAMENTOAGRUPADO`: espelho de TCITMORCAMENTO por produto. Atualizar os dois juntos
- -1 em prazo = não informado
- Ainda sem explicação: `DATAVALIDADEORC` é enviado no SaveRecord mas volta vazio (VALPRAZOVALIDADE grava)

**Consultas SQL do Agente 2 (Gestão → Consultas SQL, visíveis a todas as coligadas, sistema T):**
- `AG2_TRAD_PRODUTO`: de-para da TPRDCFOCOLAB por fornecedor. `RealizaConsulta/AG2_TRAD_PRODUTO/0/T?parameters=CODCOLIGADA=42;CODCFO=0012410` (parâmetros sem aspas)
- `AG2_ULT_COMPRA`: últimos 5 pedidos aprovados (1.1.15) do produto em todas as coligadas. Parâmetro `IDPRD`
- O Ag.ia_SUPRI consegue criar consultas pelo SmartClient. Consulta nova com "Visível a todas Coligadas" só salva pelo botão **OK** (o Salvar não reage); duplo clique na lista executa em vez de editar

**Anexos da cotação (validado em 30/11/2026):** DataServer `CmpAnexosCotacaoData`, tabela `TCCOTACAOANEXO` (CODCOLIGADA, CODCOTACAO, CODCOLCFO, CODCFO, NSEQANEXO, NOMEARQUIVO, TAMANHOARQUIVO em MB com vírgula, ARQUIVO em base64). Chave `CODCOLIGADA;CODCOTACAO;CODCOLCFO;CODCFO;NSEQANEXO` (ex.: `42;2026.000402;0;0018740;1`), que é o que o SaveRecord devolve. O ReadView não traz o ARQUIVO; o ReadRecord traz. Na tela: Cotação → Anexos → Anexos da Cotação (a lista abre vazia até rodar um filtro). Ninguém tinha anexado nada em homologação antes. Métodos `anexos_cotacao` e `anexar_proposta` no `rm_client.py`

**Outros DataServers úteis (ReadView):** `MovCPGData` (condições de pagamento, TCPG), `MovVenData` (comprador, TVEN), `FinCFODataBR` (fornecedor, FCFO), `EstPrdDataBR` (produto)

**Fluxo de compra (TMOV):** 1.1.02 Solicitação → 1.1.10 OCC (Ordem de Compra Cotada, 1ª aprovação) → **1.1.15 PCA (Pedido de Compra Aprovado)** → 1.2.11 NFE (entrada de NF de materiais). Serviços: 1.2.29/1.2.35; contratos: 1.1.16

**API REST do Portal do Fornecedor (`budgetNegotiation`) — NÃO funciona com o Ag.ia_SUPRI:** todas as rotas, inclusive `checkPermission`, dão 401. Documentação abaixo só como referência.

**API real (Swagger "APIs Back-Office", verificado em 24/11):** as rotas `budgetNegotiation` são a API do Portal do Fornecedor (operações "ByCFO").
- Leitura:
  - `GET /api/cmp/v1/budgetNegotiation/{id}/{situacao}` (cotações por fornecedor)
  - `GET .../negotiations/{id}` e `.../negotiations/{id}/items`
  - `GET .../budgetItemList/{id}`
  - NÃO existe GET em `/budget/{id}` nem em `/budgetItem/{id}`
- Escrita:
  - `PUT .../budget/{id}` (CmpOrcamentoCotacaoDTO)
  - `PUT .../budgetItem/{id}` e `PUT .../multipleBudgetItens` (CmpItemOrcamentoCotacaoDTO)
  - `PUT .../negotiatedItem/{id}`
  - `POST .../attach` (CmpAnexoOrcamentoDTO: FileName, File em base64)
- Cabeçalho (CmpOrcamentoCotacaoDTO): QuotationCode, VendorCode, PaymentTermCode, DeliveryDate, ExpirationDate, FreightType, FreightValue, DiscountValue, ExpenseValue, StatusResponse, Declined, ReasonDeclined
- Item (CmpItemOrcamentoCotacaoDTO): QuotationValue, DeliveryTime, ProviderProductCode, BudgetedQuantity, Unavailable, PurchaseRequestId (vínculo com o 1.1.02), PriceDeviation e Saving (o RM calcula)
- O formato do `{id}` não foi descoberto (todas as tentativas deram 401)
- Não há rota para calcular o quadro comparativo. Pode ser processo via wsProcess

### Agente 3 – Ordem de Compra (subprocesso 6)
Só tem especificação funcional (v1.1). **Não há especificação técnica**, e a reunião de validação ficou pendente.
- Gera o Mov. 110 herdando da cotação: fornecedor, itens, quantidades, preços, prazo, frete e condição de pagamento
- Mantém o vínculo com o Mov. 102, o projeto e a tarefa da EAP
- Anexa as propostas e os relatórios do mapa (acaba com o PDF montado à mão)
- Valida o valor contra os parâmetros autorizados
- Envia ao TOTVS Aprovações (status 110 e, depois de aprovado, 15)
- Monitora o status e avisa em caso de reprovação ou de atraso
- Não reenvia automaticamente um pedido reprovado

## Ambiente e acesso (verificado em 24/11/2026)
- **Homologação:** `https://ibenengenharia173927.rm.cloudtotvs.com.br:1558`, banco CORPORERM-DEV. REST, Swagger (`/api/swagger/`) e TBC SOAP (`/wspageindex/`, `/wsProcess/IwsProcess`) ficam no mesmo host
- **⚠️ PRODUÇÃO:** `ibenengenharia173926.rm.cloudtotvs.com.br:8051`, banco CORPORERM-PRD. Era o link "TBC Soap" passado pelo Gabriel. NÃO USAR
- SmartClient instalado em `C:\TOTVS\RM.NET\RM.exe`. Ambiente marcado como "TESTE", coligada 42 – IZZI RESIDENCE, filial 1 (24 de Maio)
- Usuário do agente: `Ag.ia_SUPRI` (senha guardada fora daqui). Tem permissão só para o 1.1.02; para o Mov. 110 (OC) a lista vem vazia
- **Fornecedor de teste:** 0018740 ("68.729.015 KAIO PABLO MARTINS"). Usar só ele em testes de envio de e-mail, para não atingir fornecedor real
- Telas do RM: Compras → Solicitação de Compra (1.1.02), Cotação (filtro "Período"; abas Orçamentos e Itens de Movimento, onde "Mov. Origem" = nº da 1.1.02), Ordem de Compra. Comprador em Identificação → Tabelas
- **JobScheduler:**
  - `POST /api/framework/v1/jobScheduler` com o corpo `{"ProcessId": "<Classe>", "ExecutionParameter": {...}}`
  - `GET /api/framework/v1/jobScheduler?order=-jobScheduleId` lista os jobs, mais recentes primeiro
  - `GET /api/framework/v1/jobScheduler/{id}` traz o ExecutionParameter real de um job
  - `paramsProc/{processInfo}` volta vazio com só o nome da classe
  - O ExecutionParameter tem PrimaryKeyList, PrimaryKeyNames, PrimaryKeyTableName e Context._params (com $CODCOLIGADA, $CODFILIAL, $CODSISTEMA: M = Obras, T = Compras, F = Financeiro)
  - Limite de 1.000 chaves por processo
- Exemplo real do Comunicador (job 1176417, 23/11):
  - CodCotacao 2026.000401, Fornecedores [{CodCfo, Contatos}], DataLimiteResposta
  - AssuntoEmail "Pedido de Orçamento nº 2026.000401"
  - IdRelatorio 884 anexado (RelatorioAnexoEmail true), EmailSomenteContato true
  - CopiaComprador false, o que diverge da spec, que pede cópia obrigatória
- Coleção do Postman "IBEN · Agente de Compras" criada com as variáveis url_rest, url_soap, user, pass
- **REST de movimentos:**
  - O RM usa `|` nas chaves (`internalId "42|8550"`)
  - `GET /api/mov/v1/Movements/{id}` direto dá erro FE006 ("Index was outside the bounds")
  - O que funciona: `GET /api/mov/v1/Movements?companyId=42&movementId=8550&PageSize=1`
  - Campos: `salesman1Code` / `CODVEN1` = comprador; `purchaseStatus` / `STSCOMPRAS` = status de compras (C = em cotação); `classificationTable3Code` / `CODTB3FAT` = grupo do produto; `unitPrice` = preço orçado; `taskCode` / `CODTRF` = tarefa da EAP
- **Homologação tem e-mails mascarados:** os fornecedores reais da cotação 401 (ESTEVES 0002158, BLUKIT 0002594, TIGRE 0012410) estão com e-mail `iben.sistemas@iben.eng.br`. Só o fornecedor de teste 0018740 tem o e-mail do Kaio
- Estado da cotação 2026.000401 (sifão):
  - ESTEVES com 500,00, gravado em 19/11 (provável teste do Kaio; parece total digitado como unitário)
  - 0018740 com 9,80, prazo 7, validade 15
  - BLUKIT e TIGRE pendentes
  - As quantidades orçadas estavam 470.000 (bug do ponto decimal); corrigidas para 47 em 27/11
- **Cotação de teste 2026.000402 (blocos cerâmicos), criada em 26/11 para o Agente 2:**
  - Solicitação Mov. 000001414 (IDMOV 8588): 01.018.001.0438 (10.439,99 UN) e 01.018.001.0439 (720 UN), projeto 400.150
  - Espelha o processo real 349.008.1.00047 (PDFs em `C:\iben\agente2\PROCESSOS\349.008.1.00047 - Bloco Ceramico (Mov 0469)`)
  - Fornecedores: 0000153 Palma de Ouro, 0014170 Ermida, 0018740 (no lugar da Barro Belo, que não é cadastrada)
  - Propostas gravadas pelo agente; sugestão do equalizador: Ermida (09x19x39) + Palma (09x19x19) = R$ 32.303,77
  - Nunca rodar o Comunicador de Fornecedores nela

## Regras de negócio principais
- **Comprador:** vem só do Grupo de Produtos do RM (sem planilha externa). Férias e trocas se resolvem atualizando o cadastro do grupo
- **Escopo do agente:** atua em todas as requisições dos grupos autorizados, mesmo as que não criou
- **Fornecedores convidados:**
  - os dos 3 últimos mapas de cotação do produto, mais 2 sorteados do grupo
  - só entram os vinculados ao grupo e com e-mail comercial válido
- **Pagamento:** 28 dias para material; medição mensal + 15 dias para serviço
- **Prazo de resposta:** a decisão de 03/09 foi 10 dias ou 3 propostas, o que vier primeiro. A planilha de carteiras tem prazos por grupo de 5 a 20 dias
- **E-mail de cotação:**
  - texto padrão definido no RM
  - número da cotação obrigatório, e o fornecedor deve repeti-lo na resposta
  - checklist (frete, pagamento, prazo, validade)
  - cópia para o comprador; respostas vão para a caixa compras@
- **Automação:** só para insumos padronizados; os variáveis seguem modelo misto. Aprovação automática apenas dentro da faixa de preço; fora dela, análise humana
- **Fora do escopo:**
  - WhatsApp e negociação por chat com o fornecedor
  - Portal de Fornecedores
  - limpeza de cadastros (responsabilidade da IBEN)
  - Contas a Pagar e Contas a Receber
- **Erros:** registrar em log (data/hora, sistema, chave, mensagem), tentar de novo (quantas vezes e com que intervalo ainda não foi definido), notificar e seguir para o próximo item

## Inconsistências já identificadas nos documentos
1. Técnica do Agente 1: as descrições do Comunicador de Fornecedores e do Reportador de Execução estão trocadas
2. Técnica do Agente 2:
   - `getTraducaoProduto` usa TOTVS_704, código que no Agente 1 já é COTACOES_PENDENTES_DE_ENVIO
   - `calcularQuadroComparativo` não tem endpoint
   - `proporVencedor` usa `/api/supply/v1` (confirmar se existe no RM)
   - o objetivo ainda diz "Agente de Requisição e Cotação"
3. A funcional do Agente 2 pede itens que a técnica não cobre:
   - leitura de PDF (a técnica fala só de planilha)
   - resposta automática ao fornecedor quando a planilha vem incompleta
   - aviso aos fornecedores que não responderam até a data limite
4. Prazo de resposta: a regra de "10 dias ou 3 propostas" foi decidida para serviços e conflita com os prazos por grupo da planilha
5. Não está definido de onde vem a "urgência alta/baixa" usada na equalização
6. A faixa de preço que permite decisão automática não foi definida (G-9 / G-2)
7. A funcional fala em operação "online/contínua", mas as premissas e a técnica usam agendamento (CRON)
8. A técnica do Agente 2 cita `TPRDCFOCOLAB.CODPRODFORN`: a coluna real é `CODPRDFORNECEDOR`. O campo da tela de produto (`TPRDCFO.CODNOFORN`) existe, mas está vazio
9. "CFOVENCEDOR = 1 sinaliza o vencedor" não vale durante a cotação (todos os que cotaram ficam com 1)
10. O Agente 1 cria cotações com julgamento P (por item), mas 97% das cotações da IBEN usam G (global)
11. A especificação trata o número da cotação como identificador único, mas ele recomeça em cada coligada: o assunto "Pedido de Orçamento nº 2026.000401" não diz a coligada. Pedido ao cliente: incluir coligada/obra no texto padrão do e-mail

## Pendências do cliente (bloqueadoras)
- Limpeza do cadastro de fornecedores (grupos e e-mails comerciais): em standby
- Mapeamento dos insumos padronizados e do tipo de compra (volume único x ressuprimento): Wélliton com Joyce e Viviane
- Checklist de cotação por tipo de material (existe para concreto)
- Texto padrão do e-mail parametrizado no RM (incluir a coligada ou a obra no assunto, porque o número da cotação se repete entre coligadas)
- Planilha padrão de orçamento (G-7): **descartada por enquanto** (decisão de 24/11). O agente lê formato livre
- Avaliação de anexar PDFs automaticamente ao mapa de cotação
- Ambiente:
  - usuário de homologação com perfil de comprador, sem admin
  - TBC ativo
  - licença de integração
  - Go Global/RDP, se necessário
  - caixa compras@ com IMAP/SMTP
  - ambiente para publicar a API (OCI)

## Plano de atuação do Jamil (proposto em 23/11/2026)
- **Etapa 0 – Ambientação:**
  - pedir os acessos: LYNN, RM homologação, TBC, caixa compras@
  - alinhar com o Kaio e o Gabriel o que já está construído
  - estudar as consultas TOTVS_700 a 705
- **Etapa 1 – Agente 1:** rodar de ponta a ponta em homologação e testar os critérios de aceitação
- **Etapa 2 – Agente 2 (foco atual):**
  - Fase 1: ler a cotação 401 pela API (fornecedor 0018740); levar as decisões pendentes ao time (faixa de desvio, origem da urgência, como sinalizar o vencedor, quem responde a proposta incompleta); corrigir a especificação técnica
  - Fase 2: protótipo em Python fora do LYNN, em ciclo fechado com o fornecedor de teste: IMAP → identificar a cotação → extrair do PDF/e-mail com LLM → traduzir produto → gravar via SOAP SaveRecord (CmpCotacaoData) → anexar a proposta (CmpAnexosCotacaoData)
    - ✅ 24/11: gravação do orçamento no RM validada (`cotacao_test/rm_cotacao.py`)
    - ✅ 26–27/11: extração, identificação de cotação/fornecedor, tradução com travas, frete e condição de pagamento, avisos ao comprador, de-para pela TPRDCFOCOLAB
    - ✅ 27/11: orquestrador `agente2.py` testado com `--salvar` na cotação 402
    - ✅ 30/11: OCR de PDF escaneado na API de PDF (pypdfium2 + LLM com visão)
    - ✅ 30/11: PDF da proposta anexado na cotação (CmpAnexosCotacaoData), testado na 402 com os 3 fornecedores
    - ✅ 30/11: proposta escrita no corpo do e-mail (sem PDF), testada em simulação na 402. Planilha Excel fora por enquanto (as propostas devem vir só por e-mail)
    - ✅ 30/11: leitor IMAP pronto (`caixa_imap.py`), testado com servidor falso; falta host/usuário/autenticação da caixa compras@
    - Falta: testar o IMAP na caixa real (sem acesso), gravar o de-para após confirmação
  - Fase 3: equalização por item, histórico de compras, regra de urgência, sugestão e notificação
    - ✅ 27/11: quadro comparativo, sugestão (sem gravar vencedor), última compra (AG2_ULT_COMPRA)
    - Falta: regra de urgência (origem indefinida), ajuste financeiro (taxa indefinida), quadro em HTML
  - Fase 4: portar para o LYNN no padrão do Agente 1 e homologar com a Fernanda e a Marina
    - ✅ 02/12: API FastAPI (`app/`) com testes; ✅ 03/12: Dockerfiles e docker-compose testados
    - ✅ 03/12: rodadas em segundo plano e fila de avisos (o nó de API do LYNN desiste em 30 s)
    - Falta: ambiente de publicação, Flow no LYNN, homologação com Suprimentos
- **Etapa 3 – Agente 3:** fazer a reunião de validação, escrever a técnica e construir
- **Etapa 4:** homologação com a IBEN, aceite (Wélliton), entrada em produção e acompanhamento pós-implantação
- **Em paralelo:** acompanhar as pendências do cliente

## Glossário
- **Coligada:** empresa do grupo no RM
- **EAP:** Estrutura Analítica de Projeto (tarefas da obra)
- **TCOP:** módulo Obras e Projetos
- **Mov. 1.1.02 / 102:** requisição de compra
- **Mov. 110:** ordem de compra (na base: 1.1.10 OCC, Ordem de Compra Cotada; 1.1.15 PCA, Pedido de Compra Aprovado)
- **Mapa de cotação / quadro comparativo:** comparação das propostas dentro do RM
- **Tradução de produto:** de-para entre o código do fornecedor e o código interno
- **TBC:** TOTVS Business Connector (web services do RM)
- **TAA:** TOTVS Aprovações