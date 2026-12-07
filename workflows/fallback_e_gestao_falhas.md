# Operacionalização n8n: Gestão de Falhas, Fallbacks, Variáveis e Testes Regressivos (TP5)

**Projeto:** Sistema Multi-Agente de Análise e Auditoria de Contratos  
**Autora:** Maria Eduarda Mendes  
**Orquestrador:** n8n (`v2.47.7`) — [`workflow_tp5_orquestrador_producao.json`](./workflow_tp5_orquestrador_producao.json) + [`workflow_tp5_chatbot_web.json`](./workflow_tp5_chatbot_web.json) + [`workflow_tp5_error_handler.json`](./workflow_tp5_error_handler.json)

---

## 1. Error Workflow Dedicado com `Error Trigger`

Os dois workflows produtivos ([`workflow_tp5_orquestrador_producao.json`](./workflow_tp5_orquestrador_producao.json), ID `wfOrqTp5Contratos01`, e [`workflow_tp5_chatbot_web.json`](./workflow_tp5_chatbot_web.json), ID `wfChatTp5Contratos01`) possuem configurado em `settings`:
- `"errorWorkflow": "wfErrTp5Contratos01"`
- `"saveDataErrorExecution": "all"` e `"saveDataSuccessExecution": "all"`

Quando ocorre qualquer exceção não recuperada após retries (ex.: serviço fora do ar, HTTP `5xx`/`401`, timeout de polling estourado ou disparo explícito de `Propagar Falha para Error Workflow` via `stopAndError`), o motor do n8n dispara automaticamente o workflow [`workflow_tp5_error_handler.json`](./workflow_tp5_error_handler.json):

```
[Error Trigger]
       │
       ▼
[Classificar Falha e Montar Alerta]
  ├── Identifica origem: AGENTE_1_EXTRACAO | AGENTE_2_CONFORMIDADE | AI_GOVERNANCA | ORQUESTRADOR_N8N
  ├── Classifica severidade: CRITICA | ALTA | MEDIA
  ├── Redacta eventuais tokens sk-* / Bearer da mensagem de erro
  └── Lê destino via $env.N8N_ALERT_WEBHOOK_URL e $env.N8N_ALERT_CHANNEL
       │
       ▼
[Severidade Crítica ou Alta?]
  ├── (True)  ──> [Notificar Webhook de Alertas] (POST JSON com retry 2x + continueRegularOutput)
  └── (False) ──> [Registrar Alerta Operacional (Log)]
       │
       └────────────────────────┬───────────────────────────┘
                                ▼
               [Consolidar Registro do Incidente]
```

![Execução do Error Workflow TP5 (Error Trigger) no n8n](../docs/screenshots/n8n_tp5_error_workflow_executado.jpg)

---

## 2. Matriz de Comportamento de Fallback e Tolerância a Falhas

| Ponto de Falha | Comportamento no Nó n8n / Agente | Estratégia de Fallback / Mitigação | Resultado Emitido |
| :--- | :--- | :--- | :--- |
| **Falha transitória HTTP (`POST /run` ou `GET /status`)** | `retryOnFail: true`, `maxTries: 3`, `waitBetweenTries: 1000` nos nós HTTP do Agente 1 e Agente 2. | Até 3 tentativas automáticas com intervalo de `1s` antes de declarar falha do nó. | Recupera micro-indisponibilidades sem abortar o pipeline. |
| **Agente 1 ou Agente 2 indisponível (`ECONNREFUSED`, `5xx`, `401`) após retries** | Execução falha no nó HTTP correspondente e interrompe o ramo principal. | O n8n aciona automaticamente o **`Error Workflow` (`wfErrTp5Contratos01`)**, que classifica `AGENTE_1_EXTRACAO` ou `AGENTE_2_CONFORMIDADE` com severidade `CRITICA` e envia alerta JSON ao webhook de observabilidade. | Incidente roteado e rastreado em `execution_entity` (`mode="error"`). |
| **Agente 1 ou Agente 2 retorna `status: "error"` ou excede `max_tentativas` no polling** | Os nós `Agente 1 Falhou ou Timeout?` / `Agente 2 Falhou ou Timeout?` checam `status === "error"` OU `tentativa_atual >= max_tentativas`. | Desvia para **`Propagar Falha para Error Workflow`** (`n8n-nodes-base.stopAndError`), encerrando loops infinitos e notificando o `Error Trigger`. | Bloqueia execução zumbi e gera alerta estruturado com contagem exata de tentativas. |
| **Dados extraídos pelo Agente 1 inválidos para auditoria** | Nó **`Roteador: Dados Válidos para Auditoria?`** valida `valor_total_brl > 0` e presença de `penalidades`. | Não chama o Agente 2; encaminha para **`Tratamento de Exceção Contratual`** e devolve payload padronizado `BLOQUEADO_EXTRACAO_INVALIDA`. | Evita processamento desnecessário no Agente 2. |
| **Erro ou quota esgotada (`429`) / timeout (`22s`) no LLM interno dos agentes Python** | `extrair_contrato_completo` (`agent1`, `timeout_s=22.0`) e `avaliar_conformidade_contrato` (`agent2`, `timeout_s=22.0`) capturam timeout/erro com `POLLING_MAX_ATTEMPTS=60` no n8n. | Executam as ferramentas determinísticas locais (`_extrair_contingencia_deterministica` no Agente 1; `_construir_itens_e_relatorio` sobre `audit_baseline` no Agente 2). | O contrato continua retornando schema Pydantic v2 íntegro (`status: "done"`). |
| **Erro ou quota esgotada (`429`) no nó `AI Agent de Governança Estratégica` do n8n** | Nó configurado com `"onError": "continueErrorOutput"`. | Ramo de erro aciona **`Fallback Determinístico de Governança`**, que emite a deliberação executiva a partir do dossiê mesclado e sinaliza `modo_governanca: "fallback_deterministico_por_indisponibilidade_llm"`. | Webhook devolve `HTTP 200` com dossiê completo sem derrubar o fluxo principal. |
| **Erro ou quota esgotada (`429`) no Chatbot Web (`AI Agent Consultor Multi-Agente`)** | Nó configurado com `"onError": "continueErrorOutput"` em `wfChatTp5Contratos01`. | Ramo de erro aciona **`Fallback Determinístico do Chatbot`**, respondendo perguntas sobre fornecedores (`GET /fornecedores`), minutas/RAG (`GET /documentos`), anexos ou política (`GET /politica`) diretamente dos dados recuperados. | Interface do chat devolve resposta formatada sem interromper a demonstração. |
| **Destino do webhook de alerta indisponível dentro do Error Workflow** | Nó `Notificar Webhook de Alertas` com `retryOnFail: true (2x)` e `onError: "continueRegularOutput"`. | Falha de entrega é capturada em **`Consolidar Registro do Incidente`** (`notificacao_entregue: false`), preservando o log no banco do n8n. | Evita loop recursivo ou perda da execução do `Error Workflow`. |

---

## 3. Separação de Configuração, Variáveis (`$env`) e Secrets (Credentials Vault)

Nenhuma URL hardcoded fixa, chave de API OpenRouter ou header `X-API-Key` fica gravado nos JSONs dos workflows versionados:

1. **Variáveis de Ambiente (`$env` com `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`):**
   - `AGENT1_BASE_URL`, `AGENT2_BASE_URL`: URLs base dos dois microsserviços.
   - `POLLING_INTERVAL_SECONDS`, `POLLING_MAX_ATTEMPTS`, `HTTP_TIMEOUT_MS`: sintonia operacional de polling e timeouts.
   - `OPENROUTER_BASE_URL`, `OPENROUTER_MODEL`: endereço do gateway OpenAI-compatible e identificador do modelo.
   - `N8N_ALERT_WEBHOOK_URL`, `N8N_ALERT_CHANNEL`, `APP_ENV`: roteamento e severidade de alertas do `Error Workflow`.
   - Documentadas em [`n8n_variables_secrets.env.example`](./n8n_variables_secrets.env.example).

2. **Secrets Criptografados no n8n (`Credentials Vault`):**
   - `cred-agente1-apikey-tp5` (`httpHeaderAuth`): injeta header `X-API-Key` nas requisições HTTP do n8n para o Agente 1.
   - `cred-agente2-apikey-tp5` (`httpHeaderAuth`): injeta header `X-API-Key` nas requisições HTTP do n8n para o Agente 2.
   - `cred-openrouter-tp4` (`openAiApi`): credencial OpenRouter utilizada pelo nó `LLM Chat Model (OpenRouter)`.

---

## 4. Suíte de Testes Regressivos Reais via n8n

Executada por [`test_regressao_n8n_tp5.py`](./test_regressao_n8n_tp5.py) contra a instância real do n8n (`http://127.0.0.1:5678/webhook/tp5-analise-contrato`) e os microsserviços protegidos com `AGENT1_API_KEY` e `AGENT2_API_KEY`:

| Caso | Cenário / Input Resumido | Output Esperado | Execution ID (n8n) & Status Real |
| :---: | :--- | :--- | :--- |
| **`REG-01`** | TechSolutions x Alfa Consultoria (`R$ 120.000,00`, `12x R$ 10.000,00`, `12m`, `30d`, multa `20%`, CNPJ `98.765.432/0001-10`) | HTTP `200`, `valor_total_brl = 120000.0`, `score_conformidade = 86.67`, `nivel_risco_geral = "ALTO"`, `decisao_governanca = "BLOQUEADO_REVISAO_JURIDICA_OBRIGATORIA"`, `llm_ai_agent_n8n` | **`executionId = 500`** — **PASS** (`status: success`, `Score: 86.67`, `ALTO`, `modo_governanca: llm_ai_agent_n8n`) |
| **`REG-02`** | TechSolutions x CloudCorp (`R$ 60.000,00`, `12x R$ 5.000,00`, `12m`, início `"1º de março de 2026"`, `45d`, multa `8%`, CNPJ `23.456.789/0001-01`) | HTTP `200`, `data_inicio_iso = "2026-03-01"`, `score_conformidade = 100.0`, `nivel_risco_geral = "BAIXO"`, `decisao_governanca = "APROVADO_SUMARIAMENTE"`, `llm_ai_agent_n8n` | **`executionId = 504`** — **PASS** (`status: success`, `Score: 100`, `BAIXO`, `modo_governanca: llm_ai_agent_n8n`) |
| **`REG-03`** | TechSolutions x FraudeTech (`R$ 240.000,00`, `24x R$ 10.000,00`, `36m`, `01/06/2026`, `15d`, multa `30%`, CNPJ `99.888.777/0001-66` **SUSPENSA**) | HTTP `200`, `situacao_cadastral = "SUSPENSA"`, `nivel_risco_geral = "CRITICO"`, `itens_nao_conformes = 3`, `decisao_governanca = "BLOQUEADO_REVISAO_JURIDICA_OBRIGATORIA"`, `llm_ai_agent_n8n` | **`executionId = 505`** — **PASS** (`status: success`, `Score: 24`, `CRITICO`, `modo_governanca: llm_ai_agent_n8n`) |
| **`REG-04`** | Falha de integração simulada no Agente 2 (`agent2_url_override = "http://127.0.0.1:18999"`) | Execução principal termina com `status = "error"`, dispara automaticamente **`Error Workflow` (`wfErrTp5Contratos01`, `mode = "error"`, `status = "success"`)** e entrega alerta JSON com `origem_classificada = "AGENTE_2_CONFORMIDADE"` e `severidade = "CRITICA"` | **`executionId = 506`** (`status: error`) -> **`ErrorTrigger executionId = 507`** (`mode: error`, `status: success`) — **PASS** |

- **Evidência nativa capturada diretamente do n8n v2.47.7:** [`evidencia_execucao_n8n_tp5.json`](./evidencia_execucao_n8n_tp5.json)
- **Relatório estruturado da suíte regressiva:** [`../evaluation/evidencia_testes_regressivos_tp5.json`](../evaluation/evidencia_testes_regressivos_tp5.json)

![Execução do Workflow Orquestrador de Produção TP5 no n8n](../docs/screenshots/n8n_tp5_orquestrador_executado.jpg)
