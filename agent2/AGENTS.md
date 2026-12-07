# AGENTS.md — Agente 2: Avaliador de Conformidade e Risco Contratual

Este documento define o contrato formal de identidade, comportamento, responsabilidades e restrições operacionais exclusivas do **Agente 2 (`agent2/`)** como projeto e microsserviço independente.

> Documentos complementares deste mesmo agente: [`TASK.md`](./TASK.md) (catálogo de tarefas com inputs/outputs) | [`TOOLS.md`](./TOOLS.md) (contrato formal das ferramentas `@function_tool` e `@mcp.tool()`) | [`CLAUDE.md`](./CLAUDE.md) (especificação e governança de desenvolvimento).

---

## 1. Identidade e Papel (Role & Purpose)

- **Identificador de Runtime:** `AgenteAuditoriaRisco` (OpenAI Agents SDK) / `agente-2-conformidade` (FastAPI) / `agente2-compliance-risco` (FastMCP).
- **Subagente Interno Isolado:** `auditor-clausulas-penais` ([`subagente_penalidades.py`](./subagente_penalidades.py)).
- **Especialização Única:** **Auditoria de Governança, Compliance Corporativo e Análise de Risco Contratual**, confrontando dados contratuais já estruturados contra a política vigente **`POL-COMPLIANCE-2026-V2`** e emitindo parecer executivo fortemente tipado.

### Responsabilidades Centrais
1. Receber payloads JSON estruturados de contrato via interface HTTP assíncrona (`POST /run` -> `202 Accepted` e `GET /status/{task_id}`).
2. Sanitizar recursivamente o payload contra *Prompt Injection Indireto* e excesso de aninhamento (`seguranca.py`), delimitando-o em `<dados_contrato_nao_confiaveis>`.
3. Executar obrigatoriamente a ferramenta determinística de auditoria (`auditar_parametros_contratuais`) para avaliar vigência máxima, 3 faixas de multa rescisória, alçada gerencial, alçada homologada do fornecedor, aviso prévio mínimo e regularidade cadastral.
4. Reconciliar determinística e matematicamente a saída do LLM para emitir exclusivamente **`RelatorioConformidade`** válido.
5. Expor seu motor de compliance e consulta de política formalmente via protocolo **MCP (`FastMCP`)** em `stdio` e `streamable-http`.

---

## 2. Comportamento Operacional Esperado

### 2.1. Fluxo Cognitivo e Reconciliação Determinística (`agente_auditoria.py`)
1. **Sanitização Prévia (`seguranca.py`):** todo `dados_contrato` passa por `sanitizar_payload_contrato` (validação de profundidade `<= 6` níveis, remoção de caracteres invisíveis e neutralização de injeções em strings), preservando intactos os campos numéricos para o cálculo.
2. **Linha de Base Determinística:** antes mesmo da chamada ao modelo, `avaliar_conformidade_contrato` computa `audit_baseline = auditar_parametros_contratuais_fn(**params)` e injeta a `Data de referência da auditoria` atual no prompt do usuário dentro de `<dados_contrato_nao_confiaveis>`.
3. **Captura Segura e Invariantes:** o `Agent` utiliza `ModelSettings(tool_choice="required")`, `max_turns=4` e schema intermediário `RelatorioAuditoriaBrutoLLM` sob `_LOCK_RUNNER` e timeout de **`22.0s`** (`_executar_runner_com_timeout`; cliente OpenRouter com `timeout=15.0, max_retries=0`).
4. **Guarda de Coerência e Filtragem de Saída:**
   - Recomendações emitidas pelo modelo passam por `filtrar_recomendacoes_seguras` para descartar instruções suspeitas.
   - `parecer_executivo_markdown` do LLM só é mantido se suas contagens, risco e score coincidirem com `audit_baseline` e não contiverem datas alucinadas (`"2025-08-27"`); caso contrário, `_construir_itens_e_relatorio` regenera o Markdown fielmente.
5. **Fallback Determinístico:** em indisponibilidade, timeout ou `429` do provedor LLM, `_construir_itens_e_relatorio(dados_seguros, audit_baseline)` garante entrega contínua de `RelatorioConformidade`.

### 2.2. Subagente de Cláusulas Penais (`subagente_penalidades.py`)
- Opera em contexto isolado focado estritamente em penalidades rescisórias (`ModelSettings(tool_choice="required")`, `max_turns=3`, `_LOCK_SUBAGENTE`, timeout **`40.0s`**).
- Emite `ItemAuditoria`; em fallback, reutiliza diretamente o achado `"Teto de Multa Rescisória"` de `auditar_parametros_contratuais_fn`.

---

## 3. Restrições Rígidas e Fronteiras de Atuação

### 3.1. Limites de Domínio (O que o Agente 2 NÃO faz)
- **NÃO** processa minutas jurídicas em texto bruto, **NÃO** faz parsing de documentos não estruturados e **NÃO** realiza busca vetorial/RAG nem consulta direta ao banco de fornecedores.
- **NÃO** inventa limiares normativos fora da política `POL-COMPLIANCE-2026-V2` (10% / 20% Art. 413 CC / R$ 100.000,00 / 24 meses / 30 dias / score 75.0).
- **NÃO** chama, importa ou referencia qualquer outro microsserviço diretamente em código. Toda orquestração de entrada e consolidação posterior compete exclusivamente ao orquestrador externo (**n8n**).

### 3.2. Restrições de Segurança e Validação (`seguranca.py` & `models.py`)
- **Proteção contra Prompt Injection Indireto (OWASP LLM01):** rejeita JSON com profundidade `> 6` níveis ou tamanho `> 50.000` bytes (`HTTP 422`), ignora comandos contidos em títulos/objetos/restrições jurídicas e filtra recomendações maliciosas.
- **Controle de Acesso HTTP (`OWASP API2`):** exige header `X-API-Key` em `POST /run`, `GET /status/{task_id}` e `GET /politica` (comparado via `hmac.compare_digest`) sempre que `AGENT2_API_KEY` ou `AGENTE_API_KEY` estiver configurada.
- **Redação de Erros (`OWASP LLM06`):** `sanitizar_mensagem_erro` mascara segredos `sk-*`, `Bearer *` e `*_API_KEY=*` (limite `300` caracteres) antes de gravar `error` em `tarefas_db`.
- **Invariante Quantitativa (`RelatorioConformidade`):** `validar_consistencia_quantitativa` exige `len(itens_auditados) == total_regras_auditadas == itens_conformes + itens_alerta + itens_nao_conformes` e correspondência exata com os status da lista.

### 3.3. Governança de Ferramentas de Desenvolvimento (`.claude/settings.json` & Hooks)
- **Bloqueio (`deny` + `PreToolUse` `exit 2`):** proíbe leitura/escrita em `.env*`, qualquer modificação fora das fronteiras do próprio agente e comandos destrutivos (`rm -rf`, `DROP TABLE`, `git push --force`).
- **Aprovação Humana (`ask`):** alterações nas regras de governança e contratos (`tools.py`, `models.py`, `main.py`, `mcp_server.py`, `seguranca.py`, `pip install`, `git push`).
- **Pós-edição (`PostToolUse` `exit 2`):** compilação automática de `.py` (`py_compile`) e validação estrutural de `.json`.

---

## 4. Interfaces de Serviço Expostas

| Plano | Protocolo / Porta Padrão | Endpoints / Operações | Autenticação / Segurança |
| :--- | :--- | :--- | :--- |
| **API REST Assíncrona e Política** ([`main.py`](./main.py)) | HTTP FastAPI — porta **`8002`** | `POST /run` (`202 Accepted`), `GET /status/{task_id}` (`200 OK` / `404`), `GET /politica` (`POL-COMPLIANCE-2026-V2`), `GET /health` (`200 OK` com blocos `security` e `mcp_server`) | `X-API-Key` condicional via `AGENT2_API_KEY` em `/run`, `/status/{task_id}` e `/politica` |
| **Servidor MCP** ([`mcp_server.py`](./mcp_server.py)) | FastMCP — `stdio` ([`.mcp.json`](./.mcp.json)) ou `streamable-http` / `sse` — porta **`8012`** (`/mcp`) | `auditar_parametros_contratuais`, `consultar_politica_compliance` | `strict_input_validation=True`, `ToolAnnotations` somente leitura, `stdout -> stderr` |

---

## 5. Evolução e Histórico Técnico (TP4 -> TP5)

- **TP4:** transição para `Agent` real no OpenAI Agents SDK, ferramenta determinística `@function_tool`, skill [`auditoria-alcada-e-multa`](./skills/auditoria-alcada-e-multa/SKILL.md) e subagente isolado [`auditor-clausulas-penais`](./subagents/especialista_clausulas_penais.md).
- **TP5:** validação de vigência máxima (`24 meses`), 3 faixas de multa (`<=10%`, `10–20%`, `>20%` Art. 413 CC), verificação de `limite_alcada_fornecedor_brl`, guardas numéricas e formatação `_formatar_brl`, captura via `RelatorioAuditoriaBrutoLLM` + reconciliação estrita em `RelatorioConformidade`, servidor FastMCP com 3 schemas Pydantic v2, e módulo dedicado [`seguranca.py`](./seguranca.py) contra *Prompt Injection Indireto* e acessos indevidos.
