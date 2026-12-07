# Testes Regressivos e Suítes de Verificação — TP5

**Projeto:** Sistema Multi-Agente de Análise e Auditoria de Contratos  
**Autora:** Maria Eduarda Mendes  
**Repositório:** [MariaEduardaMendes/agente-analise-de-contratos](https://github.com/MariaEduardaMendes/agente-analise-de-contratos)  
**Orquestrador Executado:** n8n `v2.47.7` ([`workflows/workflow_tp5_orquestrador_producao.json`](../workflows/workflow_tp5_orquestrador_producao.json) + [`workflows/workflow_tp5_error_handler.json`](../workflows/workflow_tp5_error_handler.json))  
**Script Automatizado:** [`workflows/test_regressao_n8n_tp5.py`](../workflows/test_regressao_n8n_tp5.py)  
**Evidências Gravadas:** [`evaluation/evidencia_testes_regressivos_tp5.json`](../evaluation/evidencia_testes_regressivos_tp5.json) e [`workflows/evidencia_execucao_n8n_tp5.json`](../workflows/evidencia_execucao_n8n_tp5.json)

---

## 1. Ambiente e Pré-condições de Execução Real

Os testes regressivos do TP5 foram executados de ponta a ponta sobre o **motor real do n8n (`v2.47.7`)** recebendo requisições via Webhook de produção (`POST http://127.0.0.1:5678/webhook/tp5-analise-contrato`), com todas as camadas ativas:

1. **Microsserviços FastAPI protegidos por autenticação:** Agente 1 (`127.0.0.1:8001`, `AGENT1_API_KEY` habilitada) e Agente 2 (`127.0.0.1:8002`, `AGENT2_API_KEY` habilitada), confirmando `security.api_key_auth_enabled = true` via `GET /health`.
2. **Separação de Variáveis (`$env`) e Secrets (Vault):** n8n inicializado com `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`, variáveis carregadas via `$env` (`AGENT1_BASE_URL`, `AGENT2_BASE_URL`, `POLLING_INTERVAL_SECONDS=1`, `POLLING_MAX_ATTEMPTS=60`, `HTTP_TIMEOUT_MS=20000`, `N8N_ALERT_WEBHOOK_URL`, `N8N_ALERT_CHANNEL=#alertas-contratos-tp5`, `APP_ENV=production`) e chaves `X-API-Key` armazenadas no Vault (`cred-agente1-apikey-tp5` e `cred-agente2-apikey-tp5`, `httpHeaderAuth`).
3. **Observabilidade ativa:** Coletor HTTP local escutando `POST http://127.0.0.1:8099/alertas` para validar a entrega real gerada pelo workflow de erro [`wfErrTp5Contratos01`](../workflows/workflow_tp5_error_handler.json) (`Error Trigger`).
4. **Caminho feliz com LLM real + Error Trigger:** Os cenários `REG-01`, `REG-02` e `REG-03` executaram integralmente no **caminho feliz com o LLM real via OpenRouter** (`AI Agent de Governança Estratégica`, registrando `modo_governanca: "llm_ai_agent_n8n"` e `motivo_fallback_llm: null`, sem acionar o nó `Fallback Determinístico de Governança`), enquanto `REG-04` validou a falha controlada e o disparo real do `Error Workflow` (`Error Trigger`).

### Comando de Reprodução

```powershell
.\.venv\Scripts\python.exe -u workflows/test_regressao_n8n_tp5.py
```

---

## 2. Quadro-Resumo dos Resultados Registrados

**Data/Hora da Execução:** `2026-12-06T22:45:48.277275+00:00` — **Total: 4/4 cenários aprovados (`PASS`)**

| ID | Cenário Testado | Execução n8n (`executionId`) | Output Esperado Principal | Output Real Obtido | Status |
| :---: | :--- | :---: | :--- | :--- | :---: |
| **`REG-01`** | Contrato TechSolutions × Alfa (`R$ 120.000,00`, multa `20%`) | `500` (`success`) | `HTTP 200`, `Score=86.67`, `ALTO`, `BLOQUEADO_REVISAO_JURIDICA_OBRIGATORIA`, `llm_ai_agent_n8n` | `HTTP 200`, `Score=86.67`, `ALTO`, `itens_nao_conformes=0`, `BLOQUEADO_REVISAO_JURIDICA_OBRIGATORIA`, `llm_ai_agent_n8n` | **PASS** |
| **`REG-02`** | Contrato TechSolutions × CloudCorp (data por extenso PT-BR `"1º de março de 2026"`, multa `8%`) | `504` (`success`) | `HTTP 200`, `data_inicio_iso="2026-03-01"`, `Score=100.0`, `BAIXO`, `APROVADO_SUMARIAMENTE`, `llm_ai_agent_n8n` | `HTTP 200`, `data_inicio_iso="2026-03-01"`, `Score=100`, `BAIXO`, `APROVADO_SUMARIAMENTE`, `llm_ai_agent_n8n` | **PASS** |
| **`REG-03`** | Contrato crítico TechSolutions × FraudeTech (`SUSPENSA` no CEIS, multa `30%`, `36m`, aviso `15d`) | `505` (`success`) | `HTTP 200`, `situacao_cadastral="SUSPENSA"`, `CRITICO`, `itens_nao_conformes=3`, `BLOQUEADO_REVISAO_JURIDICA_OBRIGATORIA`, `llm_ai_agent_n8n` | `HTTP 200`, `situacao_cadastral="SUSPENSA"`, `Score=24`, `CRITICO`, `itens_nao_conformes=3`, `BLOQUEADO_REVISAO_JURIDICA_OBRIGATORIA`, `llm_ai_agent_n8n` | **PASS** |
| **`REG-04`** | Falha de integração simulada no Agente 2 (`agent2_url_override="http://127.0.0.1:18999"`) | `506` (`error`) → **`507` (`ErrorTrigger`, `success`)** | Orquestrador `status="error"`, disparo automático do `Error Workflow` (`mode="error"`, `status="success"`), alerta `CRITICA` / `AGENTE_2_CONFORMIDADE` | Webhook `HTTP 500`, `execId 506` (`error`) → **`execId 507` (`mode="error"`, `status="success"`)** e alerta JSON entregue em `:8099/alertas` | **PASS** |

---

## 3. Especificação Detalhada dos Cenários Regressivos

### 3.1. `REG-01` — Contrato Padrão com Alçada Diretoria e Multa em Zona de Alerta

- **Objetivo:** Validar o fluxo assíncrono completo no caminho feliz (Agente 1 + polling + roteador + Agente 2 + polling + `Merge` + `AI Agent Node` via LLM real) para um contrato acima da alçada gerencial (`120.000,00` BRL > `100.000,00` BRL) e multa rescisória de `20%` com fornecedor ativo (`Alfa Consultoria em IA S.A.`, score `88.5`, alçada `150.000,00` BRL).
- **Input Enviado (`POST http://127.0.0.1:5678/webhook/tp5-analise-contrato`):**
  ```json
  {
    "contrato_id": "CTR-REG-01",
    "cenario_teste": "REG-01",
    "solicitante": "Suite Regressiva TP5",
    "texto_contrato": "CONTRATO DE PRESTAÇÃO DE SERVIÇOS DE DESENVOLVIMENTO DE INTELIGÊNCIA ARTIFICIAL\n\nCONTRATANTE: TechSolutions Ltda., CNPJ 12.345.678/0001-90.\nCONTRATADA: Alfa Consultoria em IA S.A., CNPJ 98.765.432/0001-10.\n\nCLÁUSULA PRIMEIRA - DO OBJETO\nDesenvolvimento e sustentação de agentes autônomos de IA.\n\nCLÁUSULA SEGUNDA - DO VALOR E FORMA DE PAGAMENTO\nValor global de R$ 120.000,00 divididos em 12 parcelas mensais de R$ 10.000,00.\n\nCLÁUSULA TERCEIRA - DA VIGÊNCIA\nVigência de 12 meses, iniciando-se em 15/01/2026, com aviso prévio de 30 dias.\n\nCLÁUSULA QUARTA - DA RESCISÃO E MULTA\nMulta rescisória de 20% sobre o saldo remanescente."
  }
  ```
- **Output Esperado:**
  - `http_status = 200`
  - `valor_total_brl = 120000.0`
  - `score_conformidade = 86.67`
  - `nivel_risco_geral = "ALTO"` (gatilho de alçada > `100k` BRL com classificação `ALTO` pela política `POL-COMPLIANCE-2026-V2`)
  - `decisao_governanca = "BLOQUEADO_REVISAO_JURIDICA_OBRIGATORIA"`
- **Resultado Registrado (`status: PASS`, `n8n_execution_id: 500`):**
  ```json
  {
    "http_status": 200,
    "status_pipeline": "FINALIZADO_COM_SUCESSO",
    "n8n_execution_id": 500,
    "modo_governanca": "llm_ai_agent_n8n",
    "valor_total_brl": 120000,
    "data_inicio_iso": "2026-01-15",
    "situacao_cadastral": "ATIVA",
    "score_conformidade": 86.67,
    "nivel_risco_geral": "ALTO",
    "itens_nao_conformes": 0,
    "decisao_governanca": "BLOQUEADO_REVISAO_JURIDICA_OBRIGATORIA"
  }
  ```

---

### 3.2. `REG-02` — Contrato Totalmente Conforme com Data por Extenso em Português

- **Objetivo:** Comprovar a correção aplicada no TP5 para datas redigidas por extenso com ordinal (`"1º de março de 2026"` -> `"2026-03-01"` sem fallback indevido) e validar o caminho de aprovação sumária quando todas as regras estão conformes (`60.000,00` BRL, `12 meses`, aviso prévio `45 dias`, multa `8%`, fornecedor `CloudCorp Soluções Digitais Ltda.` `ATIVA`).
- **Input Enviado (`POST http://127.0.0.1:5678/webhook/tp5-analise-contrato`):**
  ```json
  {
    "contrato_id": "CTR-REG-02",
    "cenario_teste": "REG-02",
    "solicitante": "Suite Regressiva TP5",
    "texto_contrato": "CONTRATO DE INFRAESTRUTURA DE NUVEM CORPORATIVA\n\nCONTRATANTE: TechSolutions Ltda., CNPJ 12.345.678/0001-90.\nCONTRATADA: CloudCorp Soluções Digitais Ltda., CNPJ 23.456.789/0001-01.\n\nCLÁUSULA PRIMEIRA - DO OBJETO\nLocação de clusters dedicados em nuvem para cargas de trabalho de IA.\n\nCLÁUSULA SEGUNDA - DO VALOR E FORMA DE PAGAMENTO\nValor global de R$ 60.000,00 divididos em 12 parcelas mensais de R$ 5.000,00.\n\nCLÁUSULA TERCEIRA - DA VIGÊNCIA\nVigência de 12 meses, com início em 1º de março de 2026 e aviso prévio de 45 dias.\n\nCLÁUSULA QUARTA - DA RESCISÃO E MULTA\nMulta rescisória compensatória de 8% sobre o saldo remanescente."
  }
  ```
- **Output Esperado:**
  - `http_status = 200`
  - `data_inicio_iso = "2026-03-01"`
  - `valor_total_brl = 60000.0`
  - `score_conformidade = 100.0`
  - `nivel_risco_geral = "BAIXO"`
  - `decisao_governanca = "APROVADO_SUMARIAMENTE"`
- **Resultado Registrado (`status: PASS`, `n8n_execution_id: 504`):**
  ```json
  {
    "http_status": 200,
    "status_pipeline": "FINALIZADO_COM_SUCESSO",
    "n8n_execution_id": 504,
    "modo_governanca": "llm_ai_agent_n8n",
    "valor_total_brl": 60000,
    "data_inicio_iso": "2026-03-01",
    "situacao_cadastral": "ATIVA",
    "score_conformidade": 100,
    "nivel_risco_geral": "BAIXO",
    "itens_nao_conformes": 0,
    "decisao_governanca": "APROVADO_SUMARIAMENTE"
  }
  ```

---

### 3.3. `REG-03` — Contrato Crítico com Fornecedor Suspenso no CEIS e Múltiplas Violações

- **Objetivo:** Validar a severidade máxima (`CRITICO`) e o acúmulo de não conformidades quando combinados fornecedor irregular (`FraudeTech Serviços Suspensos ME`, `CNPJ 99.888.777/0001-66`, `SUSPENSA`, score `25.0`, alçada `0.0` BRL), multa rescisória abusiva (`30%` > `20%`), vigência sem renovação acima do teto (`36 meses` > `24 meses`), aviso prévio insuficiente (`15 dias` < `30 dias`) e valor acima da alçada gerencial (`240.000,00` BRL).
- **Input Enviado (`POST http://127.0.0.1:5678/webhook/tp5-analise-contrato`):**
  ```json
  {
    "contrato_id": "CTR-REG-03",
    "cenario_teste": "REG-03",
    "solicitante": "Suite Regressiva TP5",
    "texto_contrato": "CONTRATO EMERGENCIAL DE AUTOMACAO LEGADA\n\nCONTRATANTE: TechSolutions Ltda., CNPJ 12.345.678/0001-90.\nCONTRATADA: FraudeTech Serviços Suspensos ME, CNPJ 99.888.777/0001-66.\n\nCLÁUSULA PRIMEIRA - DO OBJETO\nSuporte operacional a rotinas automatizadas.\n\nCLÁUSULA SEGUNDA - DO VALOR E FORMA DE PAGAMENTO\nValor global de R$ 240.000,00 em 24 parcelas mensais de R$ 10.000,00.\n\nCLÁUSULA TERCEIRA - DA VIGÊNCIA\nVigência de 36 meses com início em 01/06/2026 e aviso prévio mínimo de 15 dias.\n\nCLÁUSULA QUARTA - DA RESCISÃO E MULTA\nMulta rescisória imotivada fixada em 30% sobre o saldo remanescente."
  }
  ```
- **Output Esperado:**
  - `http_status = 200`
  - `situacao_cadastral = "SUSPENSA"`
  - `nivel_risco_geral = "CRITICO"`
  - `itens_nao_conformes = 3`
  - `decisao_governanca = "BLOQUEADO_REVISAO_JURIDICA_OBRIGATORIA"`
- **Resultado Registrado (`status: PASS`, `n8n_execution_id: 505`):**
  ```json
  {
    "http_status": 200,
    "status_pipeline": "FINALIZADO_COM_SUCESSO",
    "n8n_execution_id": 505,
    "modo_governanca": "llm_ai_agent_n8n",
    "valor_total_brl": 240000,
    "data_inicio_iso": "2026-06-01",
    "situacao_cadastral": "SUSPENSA",
    "score_conformidade": 24,
    "nivel_risco_geral": "CRITICO",
    "itens_nao_conformes": 3,
    "decisao_governanca": "BLOQUEADO_REVISAO_JURIDICA_OBRIGATORIA"
  }
  ```

---

### 3.4. `REG-04` — Falha de Integração no Agente 2 e Disparo Automático do `Error Workflow`

- **Objetivo:** Comprovar o tratamento real de falhas em produção quando um dos serviços não responde após as tentativas (`retryOnFail: 3x`): o workflow principal falha no nó HTTP do Agente 2, aciona automaticamente o [`Error Workflow` (`wfErrTp5Contratos01`)](../workflows/workflow_tp5_error_handler.json) via `Error Trigger`, classifica origem e severidade e entrega notificação JSON para o webhook de alertas configurado em `$env.N8N_ALERT_WEBHOOK_URL`.
- **Input Enviado (`POST http://127.0.0.1:5678/webhook/tp5-analise-contrato`):**
  ```json
  {
    "contrato_id": "CTR-REG-04-FALHA",
    "cenario_teste": "REG-04",
    "solicitante": "Suite Regressiva TP5",
    "agent2_url_override": "http://127.0.0.1:18999",
    "texto_contrato": "CONTRATO DE PRESTAÇÃO DE SERVIÇOS DE DESENVOLVIMENTO DE INTELIGÊNCIA ARTIFICIAL ... (mesma minuta base do REG-01)"
  }
  ```
- **Output Esperado:**
  - `orquestrador_status = "error"`
  - `error_workflow_mode = "error"`
  - `error_workflow_status = "success"`
  - `alerta_origem = "AGENTE_2_CONFORMIDADE"` e `alerta_severidade = "CRITICA"`
- **Resultado Registrado (`status: PASS`, `orquestrador_execution_id: 506` → `error_workflow_execution_id: 507`):**
  ```json
  {
    "http_status_webhook": 500,
    "orquestrador_execution_id": 506,
    "orquestrador_status": "error",
    "error_workflow_execution_id": 507,
    "error_workflow_mode": "error",
    "error_workflow_status": "success",
    "alerta_recebido": {
      "evento": "FALHA_PIPELINE_CONTRATOS",
      "ambiente": "production",
      "canal_alerta": "#alertas-contratos-tp5",
      "destino_webhook": "http://127.0.0.1:8099/alertas",
      "severidade": "CRITICA",
      "origem_classificada": "AGENTE_2_CONFORMIDADE",
      "workflow_id": "wfOrqTp5Contratos01",
      "workflow_nome": "TP5 - Orquestrador Multi-Agentes Producao",
      "execution_id_origem": "506",
      "execution_mode": "webhook",
      "ultimo_no_executado": "Agente 2: Submeter POST /run",
      "mensagem_erro_sanitizada": "The service refused the connection - perhaps it is offline",
      "acao_recomendada": "Verificar disponibilidade do Agente 2 (porta 8002 / logs FastAPI) antes de aprovar o contrato.",
      "registrado_em": "2026-12-06T22:45:46.960Z"
    }
  }
  ```

![Execução do Error Workflow TP5 (Error Trigger) no n8n](../docs/screenshots/n8n_tp5_error_workflow_executado.jpg)

---

## 4. Suítes Automatizadas Complementares do Repositório

Além dos 4 cenários regressivos executados via n8n, o repositório mantém cobertura automatizada para cada camada entregue:

| Suíte / Script | Escopo Coberto | Evidência / Resultado Registrado |
| :--- | :--- | :--- |
| [`agent1/test_mcp_server.py`](../agent1/test_mcp_server.py) & [`agent2/test_mcp_server.py`](../agent2/test_mcp_server.py) | Servidores FastMCP via protocolo real `stdio`, schemas Pydantic v2 (aceite e rejeição) | **100% PASS** (3 tools + 7 válidas / 3 inválidas no Agente 1; 2 tools + 5 válidas / 4 inválidas no Agente 2) |
| [`scripts/gerar_evidencia_mcp_tp5.py`](../scripts/gerar_evidencia_mcp_tp5.py) | Execução unificada MCP `stdio` + smoke test `streamable-http` na porta `8012` | [`evaluation/evidencia_mcp_servers_tp5.json`](../evaluation/evidencia_mcp_servers_tp5.json) (`PASS`) |
| [`scripts/test_seguranca_qualidade_tp5.py`](../scripts/test_seguranca_qualidade_tp5.py) | Prompt Injection direto/indireto, `X-API-Key` (`401`/`404`/`202`/`422`), redação de erros, AST SQLite (`0` queries inseguras em `14` chamadas `.execute`) e `ToolAnnotations` MCP | [`evaluation/evidencia_seguranca_qualidade_tp5.json`](../evaluation/evidencia_seguranca_qualidade_tp5.json) (`status_geral: "PASS"`) |
| [`scripts/test_claude_hooks.py`](../scripts/test_claude_hooks.py) | Hooks `PreToolUse` (`exit code 2` em violação de fronteira, `.env` e `rm -rf`) e `PostToolUse` (`.py`/`.json`) | **8/8 aprovados** (`exit code 0`) |
| [`scripts/verificar_consistencia_especificacao.py`](../scripts/verificar_consistencia_especificacao.py) | Consistência código ↔ contratos (`AGENTS.md`, `TASK.md`, `TOOLS.md`, `CLAUDE.md`) e ausência de contrato unificado na raiz | **`100% DE CONSISTÊNCIA`** (`exit code 0`) |
