# Sistema Multi-Agente de Análise e Auditoria de Contratos

**Projeto de Bloco — Desenvolvimento de Agentes Inteligentes**  
**Autora:** Maria Eduarda Mendes  
**Repositório Oficial:** [github.com/MariaEduardaMendes/agente-analise-de-contratos](https://github.com/MariaEduardaMendes/agente-analise-de-contratos)  
**Status da Entrega:** **TP5 Concluído — Pronto para Apresentação Final** (Agentes Refinados via Claude Code, Servidores FastMCP, Segurança OWASP, Operacionalização n8n com `Error Trigger` + Testes Regressivos Reais, Contratos Formais Independentes e Retrospectiva Técnica TP1→TP5)

---

## 📖 Visão Geral

Este projeto implementa um **sistema multi-agente assíncrono, desacoplado e pronto para operação** dedicado à extração estruturada, consulta cadastral corporativa e auditoria de conformidade de contratos jurídicos.

Na consolidação final (**TP5**), os dois agentes operam como projetos independentes em plano dual (**REST assíncrono + Model Context Protocol**), coordenados exclusivamente pelo **n8n** em nível de produção:

1. **Agente 1 — Extrator Enriquecido de Contratos (`agent1/`, HTTP `:8001` | MCP `:8011`):**
   - Microsserviço FastAPI (`main.py`) com execução real via OpenAI Agents SDK (`Runner.run` / OpenRouter com `ModelSettings(tool_choice="required")`, lock e timeout de `22s`, além de `GET /fornecedores` e `GET /documentos`) e contingência determinística para indisponibilidade externa (`429 RateLimitError`).
   - Ferramentas determinísticas `@function_tool` (`tools.py`): `_parse_data_flexivel` com suporte a extenso PT-BR e `calendar.monthrange`, `_formatar_brl` com validação em centavos e guardas `> 0`, e consulta parametrizada ao `cadastro_fornecedores` + RAG vetorial (`rag_documentos`) + `SQLiteSession` em `banco_memoria_contratos.db`.
   - Servidor **FastMCP** (`mcp_server.py`, `agente1-extracao-contratos`) expondo `normalizar_prazos_e_datas`, `extrair_e_validar_tabela_financeira` e `consultar_cadastro_fornecedor` via `stdio` e `streamable-http` com schemas Pydantic v2 e `ToolAnnotations` somente leitura.
   - Controles de segurança em [`agent1/seguranca.py`](agent1/seguranca.py) (Prompt Injection OWASP LLM01, `X-API-Key` HMAC opcional, limite `50.000` chars e redação de tokens em erros).
   - Governança e contratos independentes em [`agent1/CLAUDE.md`](agent1/CLAUDE.md), [`agent1/AGENTS.md`](agent1/AGENTS.md), [`agent1/TASK.md`](agent1/TASK.md), [`agent1/TOOLS.md`](agent1/TOOLS.md), [`agent1/.claude/settings.json`](agent1/.claude/settings.json), hooks `PreToolUse`/`PostToolUse` (`exit code 2`), skill [`validacao-financeira-contratual`](agent1/.claude/skills/validacao-financeira-contratual/SKILL.md) e subagente isolado [`validador-cadastral-fornecedor`](agent1/.claude/agents/validador-cadastral-fornecedor.md).

2. **Agente 2 — Avaliador de Conformidade e Risco Contratual (`agent2/`, HTTP `:8002` | MCP `:8012`):**
   - Microsserviço FastAPI (`main.py`) isolado, alimentado exclusivamente pelo JSON estruturado roteado pelo n8n (sem acesso à minuta bruta nem importações do Agente 1).
   - Executa `AgenteAuditoriaRisco` (`Runner.run` + `ModelSettings(tool_choice="required")`, schema intermediário `RelatorioAuditoriaBrutoLLM` e reconciliação matemática determinística em `RelatorioConformidade`) aplicando a política `POL-COMPLIANCE-2026-V2` (3 faixas de multa rescisória, alçada gerencial de R$ 100.000,00, aviso prévio mínimo de `30 dias`, vigência máxima sem renovação de `24 meses`, regularidade e alçada do fornecedor).
   - Servidor **FastMCP** (`mcp_server.py`, `agente2-compliance-risco`) expondo `auditar_parametros_contratuais` e `consultar_politica_compliance` com schemas Pydantic v2 e `ToolAnnotations` somente leitura.
   - Controles de segurança em [`agent2/seguranca.py`](agent2/seguranca.py) (Prompt Injection indireto OWASP LLM01, limites `50.000` bytes / profundidade `6`, filtragem de recomendações, `X-API-Key` HMAC e redação de erros).
   - Governança e contratos independentes em [`agent2/CLAUDE.md`](agent2/CLAUDE.md), [`agent2/AGENTS.md`](agent2/AGENTS.md), [`agent2/TASK.md`](agent2/TASK.md), [`agent2/TOOLS.md`](agent2/TOOLS.md), [`agent2/.claude/settings.json`](agent2/.claude/settings.json), hooks `PreToolUse`/`PostToolUse`, skill [`auditoria-alcada-e-multa`](agent2/.claude/skills/auditoria-alcada-e-multa/SKILL.md) e subagente isolado [`auditor-clausulas-penais`](agent2/.claude/agents/auditor-clausulas-penais.md).

3. **Orquestração Produtiva, Observabilidade e Fallbacks no n8n (`workflows/`):**
   - **Workflow de Produção TP5 ([`workflows/workflow_tp5_orquestrador_producao.json`](workflows/workflow_tp5_orquestrador_producao.json)):** Recebe `POST /webhook/tp5-analise-contrato`, lê configurações via `$env` (`POLLING_MAX_ATTEMPTS=60`) e segredos via **Credentials Vault** (`cred-agente1-apikey-tp5`, `cred-agente2-apikey-tp5`, `cred-openrouter-tp4`), aplica `retryOnFail` (`3x`), polling com proteção contra timeout, roteamento condicional, `Merge` (`combineByPosition`) e `AI Agent Node` com **Fallback Determinístico de Governança** (`onError: continueErrorOutput`).
   - **Chatbot Web Visual (`workflows/workflow_tp5_chatbot_web.json`, `wfChatTp5Contratos01`):** Gatilho visual `@n8n/n8n-nodes-langchain.chatTrigger` (`http://127.0.0.1:5678/webhook/chatbot-contratos-tp5/chat`) que atende perguntas estruturadas (`GET /fornecedores`), não estruturadas (`GET /documentos`), regras de compliance (`GET /politica`), além de aceitar anexos `.txt`, `.md` e `.pdf` pelo botão de clipe (`📎`) roteando para análise assíncrona `Agente 1 -> Agente 2` com fallback determinístico de Q&A.
   - **Error Workflow Dedicado ([`workflows/workflow_tp5_error_handler.json`](workflows/workflow_tp5_error_handler.json)):** Captura falhas via **`Error Trigger`**, classifica origem e severidade, redacta tokens e envia alerta JSON parametrizado por `$env.N8N_ALERT_WEBHOOK_URL` (`executionId 506 -> ErrorTrigger executionId 507` validado em produção local).
   - **Workflows Base do TP4 preservados:** [`workflows/workflow_tp4_orquestrador_completo.json`](workflows/workflow_tp4_orquestrador_completo.json) e sub-workflow modular [`workflows/subworkflow_polling_assincrono.json`](workflows/subworkflow_polling_assincrono.json).

4. **Qualidade, Auditoria, Segurança, Testes e Retrospectiva (`RELATORIO_FINAL_TP5.md`, `tests/`, `docs/`, `evaluation/`, `integration/`):**
   - **Relatório Final Unificado para Moodle:** [`RELATORIO_FINAL_TP5.md`](RELATORIO_FINAL_TP5.md) (documento único autocontido reunindo aprimoramentos, MCP, segurança, testes regressivos e retrospectiva TP1→TP5).
   - Aprimoramentos individuais (Tarefa 1): [`docs/aprimoramentos_agentes_tp5.md`](docs/aprimoramentos_agentes_tp5.md).
   - Contrato MCP formal (Tarefa 2): [`integration/contrato_mcp.md`](integration/contrato_mcp.md).
   - Avaliação de qualidade e mitigação OWASP (Tarefa 3a): [`evaluation/avaliacao_qualidade_seguranca_tp5.md`](evaluation/avaliacao_qualidade_seguranca_tp5.md).
   - Fallbacks e testes regressivos reais no n8n: [`tests/testes_regressivos_tp5.md`](tests/testes_regressivos_tp5.md), [`tests/README.md`](tests/README.md) e [`workflows/fallback_e_gestao_falhas.md`](workflows/fallback_e_gestao_falhas.md).
   - Retrospectiva técnica completa TP1→TP5: [`docs/retrospectiva_tecnica_tp1_tp5.md`](docs/retrospectiva_tecnica_tp1_tp5.md).

---

## 🎥 Vídeo de Demonstração (Pitch Técnico — TP5)

> 🔗 **Link do Vídeo no YouTube (TP5):** [https://youtu.be/ReqjmeASjVU](https://youtu.be/ReqjmeASjVU)

---

## 🏛️ Arquitetura do Sistema (TP5)

```text
┌─────────────────────────────────────────────────────────────────────────────────┐
│                     n8n v2.47.7 — ÚNICO ORQUESTRADOR DO SISTEMA                 │
│   Configuração: $env (N8N_BLOCK_ENV_ACCESS_IN_NODE=false) + Credentials Vault   │
│                                                                                 │
│  [Webhook POST /tp5-analise-contrato] ─> POST /run (:8001, X-API-Key, Retry 3x) │
│                                               │ (202 Accepted -> Polling)       │
│                                               ▼                                 │
│                       [Roteador: Dados Válidos para Auditoria?]                 │
│                          ├── False ──> [Tratamento de Exceção Contratual]       │
│                          └── True ───┬──> [Empacotar Saída Agente 1] ─────────┐ │
│                                      ▼                                        │ │
│                       POST /run (:8002, X-API-Key, Retry 3x) -> [Polling]     │ │
│                                               │ (status == 'done')            ▼ │
│                                               └──────────> [Merge Agentes]      │
│                                                                 │               │
│  ┌───────────────────────────────────────┐                      ▼               │
│  │ Error Workflow (wfErrTp5Contratos01)  │     [AI Agent Governança Estratégica]│
│  │ [Error Trigger] -> Classifica/Redacta │       ├── Sucesso -> Dossiê LLM      │
│  │ -> Webhook Alertas / Incidentes       │       └── Erro/429 -> Fallback Det.  │
│  └───────────────────────────────────────┘                      │               │
│       ▲ (Qualquer falha HTTP/Timeout/stopAndError)              ▼               │
│       └────────────────────────────────────────── [Dossiê Executivo HTTP 200]   │
└─────────────────────────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────┐   ┌──────────────────────────────────┐
│ Plano MCP Agente 1 (agent1/mcp_server.py)│   │ Plano MCP Agente 2 (mcp_server)  │
│ FastMCP stdio / HTTP :8011 (/mcp)        │   │ FastMCP stdio / HTTP :8012 (/mcp)│
│ 3 @mcp.tool() Pydantic v2 + ToolAnnot.   │   │ 2 @mcp.tool() Pydantic v2 + RO   │
└──────────────────────────────────────────┘   └──────────────────────────────────┘
```

![Execução do Workflow Orquestrador de Produção TP5 no n8n](docs/screenshots/n8n_tp5_orquestrador_executado.jpg)

![Execução do Error Workflow TP5 (Error Trigger) no n8n](docs/screenshots/n8n_tp5_error_workflow_executado.jpg)

---

## 📁 Estrutura do Repositório (TP5)

```text
agente-analise-de-contratos/
├── RELATORIO_FINAL_TP5.md                      # Relatório Final Autocontido (Upload Moodle TP5)
├── README.md                                   # Visão geral executiva e guia de execução (TP5)
├── RELATORIO_TECNICO.md                        # Relatório Técnico Unificado Consolidado (TP1→TP5)
├── diagrama.md / diagrama.png                  # Especificação visual da arquitetura
├── .env.example                                # Template de variáveis (LLM, X-API-Key e APP_ENV)
├── .claude/settings.json                       # Permissões globais do workspace no Claude Code
│
├── docs/                                       # RETROSPECTIVA, APRIMORAMENTOS, GUIA E MINUTAS DEMO
│   ├── GUIA_APRESENTACAO_LABORATORIO.md        # Roteiro prático de apresentação no Chatbot Web
│   ├── minuta_demo_apresentacao.txt / .pdf     # Minutas de exemplo prontas para upload no chat
│   ├── retrospectiva_tecnica_tp1_tp5.md        # Retrospectiva técnica TP1 → TP5 e impacto do Claude Code
│   ├── aprimoramentos_agentes_tp5.md           # Registro das melhorias aplicadas na Tarefa 1 (TP5)
│   └── CONFIGURACAO_AMBIENTE.md                # Guia de ambiente Python e n8n
│
├── agent1/                                     # AGENTE 1 — Extrator Enriquecido (HTTP :8001 | MCP :8011)
│   ├── CLAUDE.md                               # Diretrizes operacionais de desenvolvimento (Claude Code)
│   ├── AGENTS.md / TASK.md / TOOLS.md          # Tríade contratual formal e independente do Agente 1
│   ├── main.py                                 # FastAPI (/run, /status, /health, /fornecedores, /documentos)
│   ├── mcp_server.py / .mcp.json               # Servidor FastMCP (3 tools) e descoberta MCP isolada
│   ├── seguranca.py                            # Prompt Injection Guard, X-API-Key HMAC e redação de erros
│   ├── agente_extracao.py                      # Extrator real via OpenAI Agents SDK + tool_choice="required"
│   ├── subagente_cadastral.py                  # Subagente isolado de homologação cadastral
│   ├── tools.py                                # @function_tool (datas PT-BR, finanças BRL, cadastro_fornecedores)
│   ├── models.py                               # Schemas Pydantic v2 (DadosContratoExtraido + invariantes)
│   ├── memoria_rag.py                          # SQLiteSession, cadastro_fornecedores e RAG (queries ?)
│   ├── test_api.py / test_mcp_server.py        # Suítes REST (:8001) e MCP (stdio)
│   └── .claude/                                # settings.json, hooks (exit 2), skills e subagente cadastral
│
├── agent2/                                     # AGENTE 2 — Auditor de Risco (HTTP :8002 | MCP :8012)
│   ├── CLAUDE.md                               # Diretrizes operacionais de desenvolvimento (Claude Code)
│   ├── AGENTS.md / TASK.md / TOOLS.md          # Tríade contratual formal e independente do Agente 2
│   ├── main.py                                 # FastAPI (/run, /status, /health, /politica com MCP/security)
│   ├── mcp_server.py / .mcp.json               # Servidor FastMCP (2 tools) e descoberta MCP isolada
│   ├── seguranca.py                            # Prompt Injection indireto Guard, limites JSON e X-API-Key
│   ├── agente_auditoria.py                     # Auditor real (RelatorioAuditoriaBrutoLLM + reconciliação)
│   ├── subagente_penalidades.py                # Subagente isolado de cláusulas penais (POL-COMPLIANCE-2026-V2)
│   ├── tools.py                                # @function_tool auditar_parametros_contratuais (3 faixas + 24m)
│   ├── models.py                               # Schemas Pydantic v2 (RelatorioConformidade)
│   ├── test_api.py / test_mcp_server.py        # Suítes REST (:8002) e MCP (stdio)
│   └── .claude/                                # settings.json, hooks (exit 2), skills e subagente penalidades
│
├── workflows/                                  # WORKFLOWS n8n, VARIÁVEIS E TESTES REGRESSIVOS
│   ├── workflow_tp5_orquestrador_producao.json # Pipeline produtivo (wfOrqTp5Contratos01, Vault + $env + Fallback)
│   ├── workflow_tp5_chatbot_web.json           # Chatbot Web (@n8n/chatTrigger + upload .txt/.md/.pdf + Q&A)
│   ├── workflow_tp5_error_handler.json         # Error Workflow dedicado (wfErrTp5Contratos01, Error Trigger)
│   ├── workflow_tp4_orquestrador_completo.json # Pipeline base do TP4
│   ├── subworkflow_polling_assincrono.json     # Sub-workflow modular reutilizável de polling
│   ├── n8n_variables_secrets.env.example       # Variáveis $env e segredos requeridos pelo n8n
│   ├── fallback_e_gestao_falhas.md             # Matriz de fallbacks e resultados regressivos (REG-01..REG-04)
│   ├── test_regressao_n8n_tp5.py               # Suíte de testes regressivos reais contra engine n8n
│   ├── test_orquestracao_pipeline.py           # Validação estrutural e E2E do TP4
│   ├── evidencia_execucao_n8n_tp5.json         # Evidência nativa do n8n v2.47.7 (executionId 500, 504..507)
│   └── README.md                               # Guia de operação dos workflows
│
├── tests/                                      # DOCUMENTAÇÃO DOS TESTES REGRESSIVOS (TP5)
│   ├── README.md                               # Índice da suíte regressiva (4/4 PASS)
│   └── testes_regressivos_tp5.md               # Cenários REG-01..REG-04 com inputs, esperados e resultados
│
├── scripts/                                    # VERIFICAÇÃO DE CONTRATOS, HOOKS, MCP E SEGURANÇA
│   ├── iniciar_apresentacao.ps1                # Sobe Agente 1 (:8001), Agente 2 (:8002) e n8n (:5678) no laboratório
│   ├── test_claude_hooks.py                    # Testes dos hooks PreToolUse (exit 2) e PostToolUse
│   ├── verificar_consistencia_especificacao.py # Auditoria Código ↔ CLAUDE.md + isolamento de AGENTS/TASK/TOOLS
│   ├── gerar_evidencia_mcp_tp5.py              # Testes stdio dos dois servidores + smoke HTTP MCP (:8012)
│   └── test_seguranca_qualidade_tp5.py         # Suíte adversarial (OWASP LLM01/API2/LLM07) e AST SQLite
│
├── evaluation/                                 # AVALIAÇÃO DE PROMPTS, QUALIDADE, SEGURANÇA E EVIDÊNCIAS
│   ├── avaliacao_qualidade_seguranca_tp5.md    # Checklist de qualidade (Q-01..Q-12), vulnerabilidades e melhorias
│   ├── evidencia_seguranca_qualidade_tp5.json  # Evidência da suíte adversarial e auditoria AST/MCP
│   ├── evidencia_mcp_servers_tp5.json          # Evidência real stdio + streamable-http dos servidores FastMCP
│   ├── evidencia_testes_regressivos_tp5.json   # Evidência consolidada dos testes regressivos n8n (REG-01..04)
│   ├── PIPELINE_PROMPTS_CONSOLIDADO.md         # Diagnóstico comparativo e seleção da Variante V4
│   └── comparativo_variantes_prrr.md           # Métricas A/B registradas
│
└── integration/                                # CONTRATOS DE INTEGRAÇÃO REST E MCP
    ├── contrato_api_agentes.md                 # Especificação REST assíncrona (/run, /status, /health)
    └── contrato_mcp.md                         # Especificação formal FastMCP + Pydantic v2 (TP5)
```

---

## 🚀 Como Executar os Microsserviços, Servidores MCP, Workflows e Suítes de Verificação

### Pré-requisitos
- Python 3.10+ (ambiente virtual `.venv` configurado na raiz) e n8n (`v2.47.7` utilizado nos testes de produção)
- Variáveis configuradas em `.env` conforme [`.env.example`](.env.example) (`OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENROUTER_MODEL`; opcionalmente `AGENT1_API_KEY` e `AGENT2_API_KEY`)

### 1. Iniciar os Microsserviços REST e Servidores MCP

```powershell
# Terminal 1 — Agente 1 REST (Porta 8001)
Set-Location agent1; ..\.venv\Scripts\python.exe -u -m uvicorn main:app --host 127.0.0.1 --port 8001

# Terminal 2 — Agente 2 REST (Porta 8002)
Set-Location agent2; ..\.venv\Scripts\python.exe -u -m uvicorn main:app --host 127.0.0.1 --port 8002

# Opcional — Servidores FastMCP em modo streamable-http
.\.venv\Scripts\python.exe agent1/mcp_server.py --transport streamable-http --host 127.0.0.1 --port 8011
.\.venv\Scripts\python.exe agent2/mcp_server.py --transport streamable-http --host 127.0.0.1 --port 8012
```
- Swagger Agente 1: `http://localhost:8001/docs` | Health: `http://localhost:8001/health`
- Swagger Agente 2: `http://localhost:8002/docs` | Health: `http://localhost:8002/health`

### 2. Executar as Suítes de Verificação Automatizada (TP5)

```powershell
# 1. Validar configuração formal do Claude Code (raiz, agent1/ e agent2/)
claude doctor

# 2. Testar hooks PreToolUse (bloqueio exit=2) e PostToolUse
.\.venv\Scripts\python.exe scripts/test_claude_hooks.py

# 3. Auditar consistência código ↔ contratos independentes (AGENTS.md, TASK.md, TOOLS.md, CLAUDE.md)
.\.venv\Scripts\python.exe scripts/verificar_consistencia_especificacao.py

# 4. Testar servidores FastMCP (stdio + streamable-http :8012) e contratos Pydantic v2
.\.venv\Scripts\python.exe scripts/gerar_evidencia_mcp_tp5.py

# 5. Executar suíte adversarial de segurança e qualidade (OWASP LLM01/API2/LLM07 + AST SQLite)
.\.venv\Scripts\python.exe scripts/test_seguranca_qualidade_tp5.py

# 6. Executar testes regressivos ponta a ponta no n8n real (wfOrqTp5Contratos01 + ErrorTrigger)
.\.venv\Scripts\python.exe workflows/test_regressao_n8n_tp5.py
```

### 3. Workflows n8n e Chatbot Web no Ambiente Local (`http://localhost:5678`)
1. Consulte [`workflows/n8n_variables_secrets.env.example`](workflows/n8n_variables_secrets.env.example) e [`docs/GUIA_APRESENTACAO_LABORATORIO.md`](docs/GUIA_APRESENTACAO_LABORATORIO.md), ou execute `.\scripts\iniciar_apresentacao.ps1` para subir os 3 serviços.
2. Importe e ative [`workflows/workflow_tp5_error_handler.json`](workflows/workflow_tp5_error_handler.json) (`wfErrTp5Contratos01`), [`workflows/workflow_tp5_orquestrador_producao.json`](workflows/workflow_tp5_orquestrador_producao.json) (`wfOrqTp5Contratos01`) e [`workflows/workflow_tp5_chatbot_web.json`](workflows/workflow_tp5_chatbot_web.json) (`wfChatTp5Contratos01`).
3. Abra o **Chatbot Web visual** em `http://127.0.0.1:5678/webhook/chatbot-contratos-tp5/chat` (consulta estruturada via `GET /fornecedores`, consulta não estruturada via `GET /documentos`, regras via `GET /politica`, envio de minutas no texto ou por anexo `.txt`/`.md`/`.pdf` no botão `📎` como `docs/minuta_demo_apresentacao.pdf`) ou envie requisições JSON para `POST http://localhost:5678/webhook/tp5-analise-contrato`.
