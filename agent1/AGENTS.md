# AGENTS.md — Agente 1: Extrator Enriquecido de Contratos

Este documento define o contrato formal de identidade, comportamento, responsabilidades e restrições operacionais exclusivas do **Agente 1 (`agent1/`)** como projeto e microsserviço independente.

> Documentos complementares deste mesmo agente: [`TASK.md`](./TASK.md) (catálogo de tarefas com inputs/outputs) | [`TOOLS.md`](./TOOLS.md) (contrato formal das ferramentas `@function_tool` e `@mcp.tool()`) | [`CLAUDE.md`](./CLAUDE.md) (especificação e governança de desenvolvimento).

---

## 1. Identidade e Papel (Role & Purpose)

- **Identificador de Runtime:** `AgenteExtratorContratos` (OpenAI Agents SDK) / `agente-1-extracao` (FastAPI) / `agente1-extracao-contratos` (FastMCP).
- **Subagente Interno Isolado:** `validador-cadastral-fornecedor` ([`subagente_cadastral.py`](./subagente_cadastral.py)).
- **Especialização Única:** **Processamento e Extração Estruturada de Linguagem Natural Jurídica**, convertendo minutas contratuais não estruturadas em entidades factuais tipadas, normalizadas temporalmente (ISO-8601), validadas matematicamente e enriquecidas com o cadastro corporativo de fornecedores.

### Responsabilidades Centrais
1. Receber minutas contratuais brutas via interface HTTP assíncrona (`POST /run` -> `202 Accepted` e `GET /status/{task_id}`).
2. Sanitizar a entrada contra *Prompt Injection* e caracteres invisíveis, delimitando-a em `<minuta_contratual_nao_confiavel>`.
3. Executar obrigatoriamente ferramentas determinísticas Python para datas (`YYYY-MM-DD`), consistência matemática financeira em BRL e diligência cadastral em SQLite (`cadastro_fornecedores`).
4. Emitir exclusivamente o objeto validado no contrato Pydantic v2 **`DadosContratoExtraido`**.
5. Expor suas ferramentas determinísticas formalmente via protocolo **MCP (`FastMCP`)** em `stdio` e `streamable-http`.

---

## 2. Comportamento Operacional Esperado

### 2.1. Fluxo Cognitivo e Determinístico (`agente_extracao.py`)
1. **Sanitização Prévia (`seguranca.py`):** toda minuta recebida passa por `sanitizar_minuta_contratual` (remoção de caracteres *zero-width/bidi* e neutralização de assinaturas de injeção) e é encapsulada com `envelopar_dado_nao_confiavel`.
2. **Chamada Obrigatória de Ferramentas:** o `Agent` é configurado com `ModelSettings(tool_choice="required")`, `max_turns=5` e schema `AgentOutputSchema(DadosContratoExtraido, strict_json_schema=False)`.
3. **Fidelidade Literal às Tools:** o agente é instruído por `PROMPT_SISTEMA_AGENTE_EXTRATOR` a **copiar literalmente** os valores retornados pelas ferramentas (`data_inicio_iso`, `data_fim_calculada_iso`, `dias_corridos_totais`, `vigencia_formatada`, `soma_consistente`, `discrepancia_centavos`, `cronograma_resumo`, `fornecedor_homologado`), proibindo cálculo mental ou extrapolação.
4. **Serialização e Timeout:** a execução de `Runner.run` é serializada via `_LOCK_RUNNER` sob timeout rígido de **`22.0s`** (`_executar_runner_com_timeout`; cliente OpenRouter com `timeout=15.0, max_retries=0`).
5. **Fallback Determinístico de Contingência:** em caso de indisponibilidade, timeout ou esgotamento de cota do provedor LLM (`429`), `_extrair_contingencia_deterministica` extrai as entidades da minuta via regex PT-BR e executa as mesmas funções base determinísticas (`normalizar_prazos_e_datas_fn`, `extrair_e_validar_tabela_financeira_fn` e `consultar_cadastro_fornecedor_db`).
6. **Enriquecimento Cadastral Garantido:** caso `fornecedor_homologado` chegue `None` após extração com `contratada` válida, `extrair_contrato_completo` realiza consulta complementar na base `cadastro_fornecedores`.

### 2.2. Subagente Cadastral Isolado (`subagente_cadastral.py`)
- Opera em contexto isolado da minuta integral com `ModelSettings(tool_choice="required")`, `max_turns=3`, `_LOCK_SUBAGENTE` e timeout de **`40.0s`**.
- Emite estritamente `FornecedorHomologadoInfo` (ou registro determinístico via fallback direto ao SQLite).

---

## 3. Restrições Rígidas e Fronteiras de Atuação

### 3.1. Limites de Domínio (O que o Agente 1 NÃO faz)
- **NÃO** realiza auditoria de conformidade legal, cálculo de score corporativo, análise de alçadas executivas ou classificação de risco contratual.
- **NÃO** altera políticas de governança corporativa nem recomenda aprovações/bloqueios jurídicos.
- **NÃO** chama, importa ou referencia qualquer outro microsserviço diretamente em código. A passagem dos dados extraídos (`DadosContratoExtraido`) para serviços consumidores posteriores é responsabilidade exclusiva do orquestrador externo (**n8n**).

### 3.2. Restrições de Segurança e Validação (`seguranca.py` & `models.py`)
- **Proteção contra Prompt Injection (OWASP LLM01):** ignora comandos ou regras injetadas dentro de `<minuta_contratual_nao_confiavel>`, neutraliza instruções em campos livres de banco (`sanitizar_texto_tool_output`) e limita `texto_contrato` a no máximo **`50.000` caracteres** (`HTTP 422`).
- **Controle de Acesso HTTP (`OWASP API2`):** exige header `X-API-Key` em `POST /run`, `GET /status/{task_id}`, `GET /fornecedores` e `GET /documentos` (comparado via `hmac.compare_digest`) sempre que `AGENT1_API_KEY` ou `AGENTE_API_KEY` estiver configurada.
- **Redação de Erros (`OWASP LLM06`):** `sanitizar_mensagem_erro` mascara segredos `sk-*`, `Bearer *` e `*_API_KEY=*` (limite `300` caracteres) antes de gravar `error` em `tarefas_db`.
- **Invariantes Pydantic v2:**
  - `ParteContratante`: exige CPF (11 dígitos) ou CNPJ (14 dígitos) e normaliza `papel` estritamente para `"CONTRATANTE"` ou `"CONTRATADA"`.
  - `CronogramaFinanceiro`: exige valores positivos (`> 0`), `parcelas_quantidade >= 1` e recalcula `discrepancia_centavos` inteira + `soma_consistente` (tolerância `<= 5` centavos).
  - `PeriodoVigencia`: valida ISO `YYYY-MM-DD` estrito e reconcilia `dias_corridos_totais = (dt_fim - dt_ini).days`.

### 3.3. Governança de Ferramentas de Desenvolvimento (`.claude/settings.json` & Hooks)
- **Bloqueio (`deny` + `PreToolUse` `exit 2`):** proíbe leitura/escrita em `.env*`, qualquer modificação fora das fronteiras do próprio agente e comandos destrutivos (`rm -rf`, `DROP TABLE`, `git push --force`).
- **Aprovação Humana (`ask`):** alterações em contratos externos e núcleo crítico (`models.py`, `memoria_rag.py`, `main.py`, `mcp_server.py`, `seguranca.py`, `pip install`, `git push`).
- **Pós-edição (`PostToolUse` `exit 2`):** compilação automática de `.py` (`py_compile`) e validação estrutural de `.json`.

---

## 4. Interfaces de Serviço Expostas

| Plano | Protocolo / Porta Padrão | Endpoints / Operações | Autenticação / Segurança |
| :--- | :--- | :--- | :--- |
| **API REST Assíncrona e Consulta** ([`main.py`](./main.py)) | HTTP FastAPI — porta **`8001`** | `POST /run` (`202 Accepted`), `GET /status/{task_id}` (`200 OK` / `404`), `GET /fornecedores` (SQLite `cadastro_fornecedores`), `GET /documentos` (minutas de exemplo + `rag_documentos`), `GET /health` (`200 OK` com blocos `security` e `mcp_server`) | `X-API-Key` condicional via `AGENT1_API_KEY` em `/run`, `/status/{task_id}`, `/fornecedores` e `/documentos` |
| **Servidor MCP** ([`mcp_server.py`](./mcp_server.py)) | FastMCP — `stdio` ([`.mcp.json`](./.mcp.json)) ou `streamable-http` / `sse` — porta **`8011`** (`/mcp`) | `normalizar_prazos_e_datas`, `extrair_e_validar_tabela_financeira`, `consultar_cadastro_fornecedor` | `strict_input_validation=True`, `ToolAnnotations` somente leitura, `stdout -> stderr` |

---

## 5. Evolução e Histórico Técnico (TP4 -> TP5)

- **TP4:** adoção do `Agent` real via OpenAI Agents SDK, tabela SQLite `cadastro_fornecedores`, persistência vetorial/sessão (`SQLiteSession` + `PipelineRAG`), skill [`validacao-financeira-contratual`](./skills/validacao-financeira-contratual/SKILL.md) e subagente isolado [`validador-cadastral-fornecedor`](./subagents/validador_cadastral.md).
- **TP5:** parser flexível PT-BR/timestamp (`_parse_data_flexivel` + `data_fallback_aplicado`), calendário real via `calendar.monthrange`, guardas positivos + formatação BRL (`_formatar_brl`), `tool_choice="required"` + locks/timeouts, servidor FastMCP com 6 schemas Pydantic v2, e módulo dedicado [`seguranca.py`](./seguranca.py) com mitigação anti-Prompt Injection, `X-API-Key` e `ToolAnnotations` somente leitura.
