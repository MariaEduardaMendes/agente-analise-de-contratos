# CLAUDE.md — Agente 2: Avaliador de Conformidade e Risco Contratual

Este arquivo define o contrato de contexto, regras operacionais e especificações técnicas exclusivas do **Agente 2 (Avaliador de Conformidade e Risco)**.

---

## 1. Responsabilidade e Fronteiras de Atuação (Role & Boundary)

O **Agente 2** é um microsserviço especializado em **Auditoria de Governança, Compliance e Análise de Risco Contratual**.

### O que o Agente 2 FAZ:
- Recebe os dados já estruturados do contrato via HTTP (payload JSON entregue pelo orquestrador **n8n**).
- Confronta valores, prazos, penalidades e alçadas contra a base corporativa de regras de negócio.
- Executa ferramentas determinísticas em Python para cálculo de score de conformidade e detecção de violações normativas.
- Emite parecer executivo estruturado e fortemente tipado com **Pydantic v2** (`RelatorioConformidade`).
- Expõe endpoints assíncronos (`POST /run` com `202 Accepted` e `GET /status/{task_id}`) para orquestração externa determinística via **n8n**.

### O que o Agente 2 NÃO FAZ (Fronteira Estrita):
- **NÃO** processa texto bruto de minutas contratuais e **NÃO** faz extração de entidades (essa é a atribuição exclusiva do **Agente 1**).
- **NÃO** chama o Agente 1 diretamente nem depende de acoplamento em código com ele. Toda orquestração é realizada externamente pelo **n8n**.

---

## 2. Hierarquia e Estrutura de Arquivos

```text
agent2/
├── CLAUDE.md              # Este arquivo: fonte de verdade e especificações do Agente 2
├── AGENTS.md              # Contrato formal de papel, comportamento e restrições do Agente 2
├── TASK.md                # Catálogo formal de tarefas, inputs, outputs e regras do Agente 2
├── TOOLS.md               # Contrato formal Pydantic das tools (@function_tool e @mcp.tool)
├── main.py                # Serviço REST FastAPI (/run, /status, /health e /politica)
├── mcp_server.py          # Servidor MCP FastMCP (@mcp.tool() com schemas Pydantic v2)
├── seguranca.py           # Controles anti-Indirect Injection, X-API-Key e redação de erros
├── agente_auditoria.py     # Agente de auditoria com OpenAI Agents SDK e Runner.run
├── subagente_penalidades.py # Subagente com isolamento de contexto para auditoria de cláusulas penais
├── tools.py               # Ferramentas determinísticas Python de conformidade e alçada
├── models.py              # Schemas e validações estruturais tipadas com Pydantic v2
├── test_api.py            # Suíte de testes automatizados dos endpoints REST
├── test_mcp_server.py     # Suíte de testes de integração MCP sobre transporte stdio
├── .mcp.json              # Configuração isolada de descoberta do servidor MCP do Agente 2
├── requirements.txt       # Dependências Python específicas do microsserviço
├── .claude/               # Governança formal: settings.json, hooks, skills e agents
│   ├── settings.json      # Permissões allow, deny e ask (schema oficial Claude Code)
│   ├── hooks/             # Scripts de PreToolUse e PostToolUse (exit code 2 em bloqueio)
│   ├── skills/            # Skills descobertas pelo Claude Code (.claude/skills/)
│   │   └── auditoria-alcada-e-multa/
│   │       └── SKILL.md
│   └── agents/            # Subagentes descobertos pelo Claude Code (.claude/agents/)
│       └── auditor-clausulas-penais.md
├── skills/                # Espelho estruturado de skills do agente
│   └── auditoria-alcada-e-multa/
│       └── SKILL.md       # Regras de governança de alçadas, multas e mitigações
└── subagents/             # Documentação e especificação de subagentes isolados
    ├── README.md          # Justificativa do isolamento de contexto
    └── especialista_clausulas_penais.md # Definição YAML do subagente de penalidades
```

---

## 3. Ferramentas Python Integradas (`tools.py`)

1. **`auditar_parametros_contratuais` (`@function_tool`)**:
   - *Finalidade:* Realiza a auditoria determinística de parâmetros contratuais contra a política `POL-COMPLIANCE-2026-V2`, acionada diretamente pelo Agent via OpenAI Agents SDK:
     - Vigência máxima sem renovação formal (`<= 24` meses `CONFORME`; `> 24` `ALERTA`; `<= 0` `NAO_CONFORME`).
     - Teto de multa rescisória em 3 faixas (`<= 10.0%` `CONFORME`, `10.0%–20.0%` `ALERTA`, `> 20.0%` `NAO_CONFORME` Art. 413 CC).
     - Limite de alçada gerencial (exige ratificação da Diretoria Executiva acima de R$ 100.000,00).
     - Limite de alçada homologado do fornecedor (`valor_total_brl > limite_alcada_fornecedor_brl` gera `NAO_CONFORME` / `ALTO`).
     - Prazo mínimo de aviso prévio (`>= 30` dias).
     - Verificação da regularidade cadastral (`ATIVA`) e score de compliance (`>= 75.0`) na fonte estruturada de fornecedores.
   - *Assinatura:* `(valor_total_brl: float, vigencia_meses: int, aviso_previo_dias: int, percentual_multa: float, situacao_fornecedor: str = "ATIVA", score_compliance_fornecedor: float = 90.0, limite_alcada_fornecedor_brl: Optional[float] = None) -> str (JSON)`

2. **`consultar_base_regras_negocio_fn`**:
   - *Finalidade:* Fornece os parâmetros vigentes da política interna de riscos e compliance.

3. **Arquitetura do Agente 2:**
   - Instanciado como `Agent(name="AgenteAuditoriaRisco", tools=[auditar_parametros_contratuais], model_settings=ModelSettings(tool_choice="required"), output_type=AgentOutputSchema(RelatorioAuditoriaBrutoLLM, strict_json_schema=False))`.
   - Executa via `Runner.run` (com lock `_LOCK_RUNNER` e timeout de `22s`) para invocar obrigatoriamente a tool, interpretar o diagnóstico e redigir recomendações e parecer em Markdown; a saída final é sempre reconciliada e validada pelo contrato estrito `RelatorioConformidade`.

### 3.1. Servidor MCP (FastMCP — `mcp_server.py`)

O Agente 2 expõe seu motor de compliance e consulta normativa via **Model Context Protocol (MCP)** usando `FastMCP(name="agente2-compliance-risco", strict_input_validation=True)` com schemas formais em **Pydantic v2**:

| Tool `@mcp.tool()` | Schema de Entrada | Schema de Saída | Função Base Reutilizada |
| :--- | :--- | :--- | :--- |
| `auditar_parametros_contratuais` | `AuditarParametrosInput` | `AuditarParametrosOutput` | `tools.auditar_parametros_contratuais_fn` |
| `consultar_politica_compliance` | *(sem parâmetros)* | `PoliticaComplianceOutput` | `tools.consultar_base_regras_negocio_fn` |

- **Transportes suportados:** `stdio` (padrão via [`./.mcp.json`](./.mcp.json)) e `streamable-http` / `sse` (porta padrão `8012`, endpoint `/mcp`).
- **Isolamento de stream `stdio`:** Todo output diagnóstico emitido por `tools.py` é redirecionado para `sys.stderr` (`contextlib.redirect_stdout(sys.stderr)`).
- **Documentação completa do contrato:** Ver [`../integration/contrato_mcp.md`](../integration/contrato_mcp.md).

---

## 4. Contratos de API REST (Endpoints)

O serviço é exposto via **FastAPI** rodando por padrão na porta **`8002`** (diferenciada do Agente 1 para viabilizar execução simultânea).

### 4.1. `POST /run`
Dispara a auditoria de risco de forma assíncrona.
- **Status HTTP:** `202 Accepted`
- **Request Body (JSON):**
  ```json
  {
    "dados_contrato": {
      "titulo": "Contrato de Prestação de Serviços...",
      "financeiro": { "valor_total_brl": 120000.0 },
      "vigencia": { "vigencia_meses": 12, "aviso_previo_dias": 30 },
      "penalidades": { "percentual_multa_rescisoria": 20.0 }
    }
  }
  ```
- **Response Body (JSON):**
  ```json
  {
    "task_id": "a3344d60-8ba6-41ab-9b1a-285ada4c22b9",
    "status": "pending",
    "message": "Auditoria de conformidade iniciada com sucesso em segundo plano."
  }
  ```

### 4.2. `GET /status/{task_id}`
Consulta o progresso e o parecer tipado da auditoria.
- **Status HTTP:** `200 OK` (ou `404 Not Found` se `task_id` inexistente)
- **Response Body — Concluído (`done`):**
  ```json
  {
    "task_id": "a3344d60-8ba6-41ab-9b1a-285ada4c22b9",
    "status": "done",
    "created_at": 1792437581.50,
    "completed_at": 1792437581.51,
    "data": {
      "contrato_titulo": "Contrato de Prestação de Serviços...",
      "score_conformidade": 84.0,
      "nivel_risco_geral": "ALTO",
      "total_regras_auditadas": 5,
      "itens_conformes": 3,
      "itens_alerta": 2,
      "itens_nao_conformes": 0,
      "itens_auditados": [
        {
          "regra": "Teto de Multa Rescisória",
          "status": "ALERTA",
          "nivel_risco": "MEDIO",
          "descricao_analise": "Multa rescisória fixada em 20.0%, superando a diretriz recomendada de até 10.0% sobre o saldo remanescente (faixa de tolerância crítica até 20.0%).",
          "fundamentacao": "Política Interna de Riscos Contratuais (Cap. IV, Art. 12)..."
        },
        {
          "regra": "Alçada de Aprovação Financeira",
          "status": "ALERTA",
          "nivel_risco": "ALTO",
          "descricao_analise": "Valor global do contrato (R$ 120.000,00) excede a alçada gerencial (R$ 100.000,00), demandando obrigatoriamente ratificação formal da Diretoria Executiva.",
          "fundamentacao": "Manual de Alçadas e Governança Financeira - Alçada Nível 1."
        }
      ],
      "recomendacoes_mitigacao": [
        "Negociar redução da cláusula penal para o patamar padrão de até 10%.",
        "Submeter o contrato à assinatura conjunta da Diretoria Executiva."
      ],
      "parecer_executivo_markdown": "# Parecer de Conformidade e Risco Contratual..."
    },
    "error": null
  }
  ```

### 4.3. Endpoint Somente Leitura de Política Normativa (`GET /politica`)
- Retorna em `HTTP 200 OK` os parâmetros vigentes de `POL-COMPLIANCE-2026-V2` (`consultar_base_regras_negocio_fn`), protegido por `X-API-Key` condicional (`AGENT2_API_KEY`) para uso por interfaces conversacionais e dashboards.

---

## 5. Estratégia de Context Engineering Adotada

1. **Separação Rígida de Conhecimento:** Este arquivo delimita expressamente que o Agente 2 opera somente sobre dados estruturados de contratos, mantendo foco na auditoria de conformidade e mitigação de risco.
2. **Contrato de Saída Tipado (`RelatorioConformidade`):** Garante invariantes de modelo via Pydantic v2 (ex: validação de que a soma dos itens auditados coincide com o total).
3. **Desacoplamento Determinístico para o n8n:** O design assíncrono via `POST /run` e polling `GET /status/{task_id}` viabiliza a orquestração limpa por nós HTTP do n8n sem dependência direta de código entre agentes.

---

## 6. Comandos Operacionais

- **Instalar Dependências:**
  ```bash
  pip install -r requirements.txt
  ```
- **Executar o Serviço FastAPI:**
  ```bash
  uvicorn main:app --host 0.0.0.0 --port 8002 --reload
  ```
- **Executar a Suíte de Testes dos Endpoints:**
  ```bash
  python test_api.py
  ```
- **Executar o Servidor MCP (`stdio` padrão ou `streamable-http` na porta `8012`):**
  ```bash
  python mcp_server.py
  python mcp_server.py --transport streamable-http --host 127.0.0.1 --port 8012
  ```
- **Executar a Suíte de Testes Reais do Protocolo MCP (`stdio`):**
  ```bash
  python test_mcp_server.py
  ```
- **Acessar Documentação Interativa:**
  Swagger UI em `http://localhost:8002/docs` e Redoc em `http://localhost:8002/redoc`.

---

## 7. Governança Formal do Claude Code: Permissões e Hooks (`.claude/settings.json`)

A especificação formal do Claude Code dentro do diretório `agent2/` é regida pelo arquivo `.claude/settings.json` e pelos scripts automatizados em `.claude/hooks/`.

### 7.1. Decisões de Permissão (Permissions Engine)
- **`allow` (Execução Autônoma):**
  - Leitura e busca de arquivos (`Read(*)`, `Glob(*)`, `Grep(*)`), comandos de inspeção (`Bash(git status*)`, `Bash(git diff*)`) e execução dos testes, motor de auditoria e servidor MCP (`Bash(python test_api.py*)`, `Bash(python agente_auditoria.py*)`, `Bash(python subagente_penalidades.py*)`, `Bash(python test_mcp_server.py*)`, `Bash(python mcp_server.py*)`).
  - *Justificativa:* Permite depuração contínua e verificação de regras de compliance sem interrupções manuais.
- **`deny` (Bloqueio Irrevogável):**
  - Leitura ou modificação em arquivos de segredos (`Read(.env*)`, `Edit(.env*)`).
  - Tentativas de edição no diretório do Agente 1 (`Edit(../agent1/**)`, `Edit(**/agent1/**)`, `Bash(*agent1*)`).
  - Comandos de terminal de alto risco (`Bash(rm -rf *)`, `Bash(del /f /q *)`, `Bash(git push --force*)`, `Bash(*DROP TABLE*)`).
  - *Justificativa:* Garante a soberania arquitetural do microsserviço de conformidade e impede acoplamento ou contaminação com o pipeline de extração (usando a sintaxe oficial `Edit(...)`, livre de warnings no `claude doctor`).
- **`ask` (Exigência de Confirmação Humana):**
  - Edição das ferramentas de compliance (`Edit(tools.py)`), alteração dos schemas de parecer (`Edit(models.py)`), camada HTTP (`Edit(main.py)`), contrato/servidor MCP (`Edit(mcp_server.py)`), módulo de segurança (`Edit(seguranca.py)`), instalação de dependências (`Bash(pip install*)`) e publicação remota (`Bash(git push*)`).
  - *Justificativa:* Políticas e parâmetros regulatórios (ex: tetos de multa de 10%/20% e alçadas de R$ 100.000,00) representam governança corporativa e exigem aprovação explícita para alteração.

### 7.2. Hooks Automatizados e Verificáveis
1. **Hook `PreToolUse` (`.claude/hooks/pre_tool_use.py`):**
   - Configurado segundo o schema oficial (`hooks: [{type: "command", command: "python .claude/hooks/pre_tool_use.py"}]`), intercepta ferramentas de escrita (`Edit|Write|MultiEdit`) e comandos de terminal (`Bash`) lendo `tool_input` via `stdin`.
   - Bloqueia imediatamente qualquer ação direcionada ao `agent1/`, a arquivos sensíveis (`.env`) ou comandos destrutivos, retornando **código de saída oficial `2`** (`sys.exit(2)`) com registro de auditoria em `.claude/hooks/logs/hook_audit.log`.
2. **Hook `PostToolUse` (`.claude/hooks/post_tool_use.py`):**
   - Disparado imediatamente após a execução bem-sucedida de ferramentas de escrita (`Edit|Write|MultiEdit`).
   - Executa validação sintática automática em Python (`py_compile`) e checagem estrutural de arquivos JSON, retornando `sys.exit(2)` em caso de falha.
   - Garante a integridade imediata dos schemas Pydantic e da lógica de cálculo de risco.

---

## 8. Evolução do Agente no TP4: Novas Capacidades e Decisões Técnicas

Neste ciclo (TP4), o Agente 2 consolidou as seguintes decisões técnicas fundamentais:

1. **Transformação Completa em Agent com OpenAI Agents SDK:**
   - O Agente 2 agora é instanciado como `Agent(name="AgenteAuditoriaRisco", tools=[auditar_parametros_contratuais], output_type=AgentOutputSchema(RelatorioConformidade, strict_json_schema=False))`.
   - Executa a auditoria via inferência real de LLM conectada ao OpenRouter (`Runner.run_sync(..., max_turns=3)`).
2. **Auditoria de Conformidade como `@function_tool`:**
   - A lógica analítica de governança foi encapsulada na ferramenta determinística `@function_tool auditar_parametros_contratuais`, acionada dinamicamente pelo modelo durante o raciocínio de auditoria.
3. **Skill Reutilizável de Alçadas e Penalidades:**
   - Criada a skill `auditoria-alcada-e-multa` ([`.claude/skills/auditoria-alcada-e-multa/SKILL.md`](./.claude/skills/auditoria-alcada-e-multa/SKILL.md) e espelho em [`skills/auditoria-alcada-e-multa/SKILL.md`](./skills/auditoria-alcada-e-multa/SKILL.md)), que padroniza os critérios regulatórios de teto de multa (10%), alçada executiva (R$ 100.000,00) e ações de mitigação.
4. **Subagente Especialista em Penalidades Rescisórias:**
   - Implementado o subagente isolado `auditor-clausulas-penais` ([`.claude/agents/auditor-clausulas-penais.md`](./.claude/agents/auditor-clausulas-penais.md), [`subagents/especialista_clausulas_penais.md`](./subagents/especialista_clausulas_penais.md) e [`subagente_penalidades.py`](./subagente_penalidades.py)), isolando a dogmática jurídica de multas rescisórias para evitar viés de compensação por outros termos comerciais.
5. **Orquestração Assíncrona via n8n:**
   - O Agente 2 consome estritamente o payload validado pelo Agente 1 e despachado pelo n8n via `POST /run` (202 Accepted) e `GET /status/{task_id}`, compondo o dossiê executivo final.

---

## 9. Evolução e Aprimoramentos no TP5 (Revisão com Claude Code)

Com base nos resultados reais observados no TP4 (`evidencia_execucao_orquestrador_tp4.json` e revisão do Claude Code dentro de `agent2/`), foram implementadas as seguintes melhorias estruturais:

| Comportamento Observado nos Testes | Alteração Aplicada | Arquivo / Função | Resultado Esperado |
| :--- | :--- | :--- | :--- |
| LLM inventava limiares ausentes da política (`15%`, `25%`, score `90`) e alucinava data fixa (`2025-08-27`) no `parecer_executivo_markdown` ao pular a tool. | Ancorados os limites exatos da política `POL-COMPLIANCE-2026-V2` no prompt, configurado `ModelSettings(tool_choice="required")` para obrigar invocação da tool no turno 1, injetada a data de referência no input e aplicada guarda de coerência em `parecer_executivo_markdown`. | `agente_auditoria.py` (`PROMPT_SISTEMA_AGENTE_AUDITOR`, `criar_agente_auditor`, `avaliar_conformidade_contrato`) | Parecer aderente às regras reais, com invocação garantida da tool e sem datas ou limiares fabricados. |
| LLM produziu `total_regras_auditadas = 8` com apenas `7` itens em `itens_auditados` e contagens `5/2/1` divergentes da lista (`3/3/1`). | Captura da síntese do modelo via `RelatorioAuditoriaBrutoLLM`, reconciliação determinística via `_construir_itens_e_relatorio` e reforço de `validar_consistencia_quantitativa` em `RelatorioConformidade` exigindo `len(itens_auditados) == total_regras_auditadas` e contagem exata de status. | `models.py` (`RelatorioAuditoriaBrutoLLM`, `RelatorioConformidade`), `agente_auditoria.py` | Execução real do LLM sem fallback por contagem e rejeição imediata de inconsistências no contrato de saída. |
| `auditar_parametros_contratuais_fn` ignorava `vigencia_meses`, não separava multa `> 20%` como `NAO_CONFORME` (previsto em `SKILL.md`), não confrontava `limite_alcada_brl` do fornecedor, aceitava entradas negativas e formatava valores em padrão US (`R$ 120,000.00`). | Implementada validação de vigência máxima (`24 meses`), 3 faixas de multa (`<=10%`, `10%-20%`, `>20%` Art. 413 CC), verificação opcional de `limite_alcada_fornecedor_brl`, guardas de entrada (`valor_total_brl >= 0`, `percentual_multa` `0..100`, `aviso_previo_dias >= 0`, `score` `0..100`), formatação `_formatar_brl` e cálculo de `risco_geral_sugerido` considerando qualquer achado `ALTO`. | `tools.py` (`auditar_parametros_contratuais_fn`, `_formatar_brl`), `skills/auditoria-alcada-e-multa/SKILL.md` | Alinhamento total entre código Python, skill declarativa, padrão monetário BRL e matriz de risco. |
| Subagente de penalidades possuía faixas duplicadas no fallback e não usava `ModelSettings(tool_choice="required")` nem lock/timeout isolado. | Alinhado `subagente_penalidades.py` com `ModelSettings(tool_choice="required")`, `_LOCK_SUBAGENTE`, timeout de `40s` e reuso direto do achado `"Teto de Multa Rescisória"` de `auditar_parametros_contratuais_fn` no fallback. | `subagente_penalidades.py` | Fonte única de verdade para regras de multa e execução resiliente do subagente. |
| Warnings do `claude doctor` sobre regras `Write(...)` redundantes em `.claude/settings.json`. | Removidas regras `Write(...)`, mantendo exclusivamente `Edit(...)` nas listas `deny` e `ask`. | `.claude/settings.json` | Zero warnings na validação formal do Claude Code. |

---

## 10. Mapeamento de Requisitos do Projeto vs. Funcionalidades Implementadas

A tabela abaixo estabelece a matriz de rastreabilidade entre os requisitos de projeto e a arquitetura concreta do Agente 2:

| Requisito do Projeto | Componente / Arquivo no Agente 2 | Descrição da Implementação | Status |
| :--- | :--- | :--- | :---: |
| **Ingestão de Dados Estruturados** | `main.py` (`POST /run`) | Endpoint REST que recebe payload tipado via n8n sem processar texto bruto. | Concluído |
| **Agente de Conformidade Real** | `agente_auditoria.py` | Instância real de `Agent` com OpenAI Agents SDK, lock/timeout e reconciliação contra `POL-COMPLIANCE-2026-V2`. | Concluído |
| **Regras de Negócio como Tool** | `tools.py` (`auditar_parametros_contratuais`) | Ferramenta Python tipada decorada com `@function_tool` para auditoria determinística completa. | Concluído |
| **Auditoria de Vigência Máxima** | `tools.py` | Confronto de `vigencia_meses` contra o teto corporativo de 24 meses sem renovação formal. | Concluído |
| **Auditoria de Alçada Financeira e Fornecedor** | `tools.py` | Confronto contra o teto gerencial de R$ 100.000,00 e `limite_alcada_fornecedor_brl`. | Concluído |
| **Auditoria de Teto de Multa em 3 Faixas** | `tools.py` | Avaliação `<= 10%` (`CONFORME`), `10%–20%` (`ALERTA`) e `> 20%` (`NAO_CONFORME`, Art. 413 CC). | Concluído |
| **Verificação de Regularidade do Fornecedor**| `tools.py` | Auditoria do score de compliance (`>= 75.0`) e situação cadastral (`ATIVA`). | Concluído |
| **Parecer Executivo Tipado** | `models.py` (`RelatorioConformidade`) | Schema Pydantic v2 com invariantes quantitativas exatas entre lista, contadores e risco. | Concluído |
| **Subagente Especializado** | `subagente_penalidades.py`, `subagents/` | Subagente com contexto isolado para auditoria especializada de cláusulas penais. | Concluído |
| **Skill Reutilizável** | `skills/auditoria-alcada-e-multa/` | Especificação formal YAML sincronizada com regras de multa, alçada, fornecedor e vigência. | Concluído |
| **Governança Claude Code** | `.claude/settings.json`, `.claude/hooks/` | Permissões estritas (`allow`, `deny`, `ask` sem warnings) e hooks `PreToolUse` (fronteira) e `PostToolUse` (sintaxe). | Concluído |
| **Orquestração n8n** | `workflows/workflow_tp4_orquestrador_completo.json`, `workflows/workflow_tp5_orquestrador_producao.json` | Pipeline assíncrono completo com polling, fallback, error handler e testes regressivos no n8n. | Concluído |
| **Exposição via Protocolo MCP** | `mcp_server.py`, `.mcp.json`, `test_mcp_server.py` | Servidor FastMCP (`agente2-compliance-risco`) com 2 tools `@mcp.tool()`, `ToolAnnotations` read-only e 3 schemas Pydantic v2. | Concluído |
| **Segurança e Contratos Formais** | `seguranca.py`, `AGENTS.md`, `TASK.md`, `TOOLS.md` | Anti-Indirect Injection, profundidade JSON, `X-API-Key`, redação de erros e tríade formal de contratos. | Concluído |

