# Retrospectiva Técnica e Evolução do Projeto (TP1 → TP5)

**Projeto:** Sistema Multi-Agente de Análise e Auditoria de Contratos  
**Autora:** Maria Eduarda Mendes  
**Repositório Oficial:** [MariaEduardaMendes/agente-analise-de-contratos](https://github.com/MariaEduardaMendes/agente-analise-de-contratos)  
**Data de Consolidação:** 21/11/2026  
**Escopo:** Registro histórico das decisões arquiteturais, mudanças de rumo, impacto do uso do Claude Code por agente e lições aprendidas para a Apresentação Final.

---

## 1. Linha do Tempo Evolutiva do Projeto (TP1 → TP5)

A construção do sistema não seguiu um crescimento linear de código em um único arquivo: cada TP resolveu um gargalo arquitetural exposto pela entrega anterior.

| Fase | Período / Commits de Referência | Arquitetura Predominante | Problema Central Enfrentado | Salto Técnico Alcançado |
| :---: | :--- | :--- | :--- | :--- |
| **TP1** | `16/08/2026` (`e86bbb8`, `a3610db`, `9991e79`) | Script Python único (`agent/agente_extracao.py`) + `CLAUDE.md` único na raiz | Viabilizar a primeira leitura automatizada de minutas com LLM e limpar a estrutura inicial | Adoção do **OpenAI Agents SDK** via gateway OpenRouter, separando `agent/`, `prompts/` e `spec/`. |
| **TP2** | `02/10/2026` (`a15f091`, `f33cd9d`) | Agente único enriquecido (`tools.py`, `models.py`, `memoria_rag.py`, `pipeline_raciocinio.py`) | Alucinações matemáticas e temporais em texto livre; ausência de memória entre execuções | `@function_tool` determinísticas, *Least-to-Most* + *Chain-of-Thought*, `SQLiteSession` + RAG vetorial (`rag_documentos`), Pydantic v2 e benchmark A/B (`IGQ`). |
| **TP3** | `19/10/2026` (`0a38f10`) | Dois microsserviços FastAPI assíncronos (`agent1/` `:8001`, `agent2/` `:8002`) + n8n inicial | *Scope bleed* (extrator emitindo parecer jurídico), timeouts síncronos e contexto acoplado na raiz | Desacoplamento REST assíncrono (`POST /run` `202 Accepted` + `GET /status/{task_id}`), remoção do `CLAUDE.md` da raiz e criação de `agent1/CLAUDE.md` e `agent2/CLAUDE.md`. |
| **TP4** | `10/11/2026`–`13/11/2026` (`50caba1` → `a334d95`) | Orquestração assíncrona total no n8n (`AI Agent Node` + sub-workflow) + governança Claude Code | Mocks estáticos residuais, falta de fonte cadastral relacional (Rubrica 12), concorrência em `Runner.run_sync` e divergência de hooks/schemas | Execução 100% real com `Runner.run`, tabela `cadastro_fornecedores`, ciclo polling/`Merge`/`AI Agent` no n8n, hooks `PreToolUse`/`PostToolUse` (`exit 2`), skills, subagentes isolados e locks/timeouts. |
| **TP5** | `21/11/2026`–`06/12/2026` (consolidação final + Chatbot Web) | Sistema auditado, dual (**REST Assíncrono + FastMCP**), n8n produtivo com **Chatbot Web** (`wfChatTp5Contratos01`), `Error Trigger` e tríades contratuais | Escolha facultativa de tools, lacunas de parsing PT-BR, drift entre `SKILL.md` e Python, superfície de ataque (OWASP LLM/API), falta de testes regressivos nativos e necessidade de gatilho visual Web | `ModelSettings(tool_choice="required")`, `RelatorioAuditoriaBrutoLLM`, servidores **FastMCP** (`8011`/`8012`), `seguranca.py` (OWASP LLM01/API2/LLM07), `Error Trigger` + `$env`/Vault + Chatbot Web (`@n8n/chatTrigger` com upload `.txt`/`.md`/`.pdf` e `/fornecedores`, `/documentos`, `/politica`) no n8n v2.47.7 (`executionId 500, 504..507`) e contratos `AGENTS.md`/`TASK.md`/`TOOLS.md` por agente. |

---

## 2. Decisões Técnicas Relevantes por TP e Suas Justificativas

### 2.1. TP1 — Estruturação Inicial do Agente Extrator
- **Decisão T1.1 — Adotar o OpenAI Agents SDK com gateway OpenAI-compatible (OpenRouter) no lugar de requisições HTTP manuais:**
  - *Justificativa:* Padronizar definições de `Agent` e ciclo de execução desde o início reduziu código de infraestrutura (*boilerplate*) para chamadas de modelo e facilitou a futura introdução de `@function_tool`, `Runner` e `SQLiteSession` no TP2 sem reescrever o cliente LLM (`e86bbb8` → [`agent1/agente_extracao.py`](../agent1/agente_extracao.py)).
- **Decisão T1.2 — Eliminar arquivos duplicados da raiz e corrigir resolução relativa de caminhos:**
  - *Justificativa:* Na primeira entrega (`e86bbb8`), módulos e minutas haviam sido salvos tanto na raiz quanto em `agent/`, `prompts/` e `spec/`. Os commits `a3610db` e `9991e79` centralizaram os arquivos nas subpastas com resolução ancorada em `Path(__file__).resolve().parent`, evitando falhas de execução dependentes do diretório corrente (`cwd`).

### 2.2. TP2 — Ferramentas Determinísticas, Memória Dupla e Tipagem Forte
- **Decisão T2.1 — Delegar aritmética financeira e calendário para `@function_tool` em Python com saída validada em Pydantic v2:**
  - *Alternativa descartada:* Extração via prompt monolítico (Variante V1) ou few-shot sem ferramentas (Variante V2).
  - *Justificativa:* No benchmark empírico registrado em [`evaluation/avaliacao_metricas_prompt.py`](../evaluation/avaliacao_metricas_prompt.py) e [`evaluation/PIPELINE_PROMPTS_CONSOLIDADO.md`](../evaluation/PIPELINE_PROMPTS_CONSOLIDADO.md), a Variante V1 obteve `IGQ = 0.150` (com falha recorrente em datas relativas e soma de parcelas), enquanto a **Variante V4 (Tools + Pydantic v2)** atingiu `IGQ = 1.000` (`+566%`; `TCS = 1.00`, `TIT = 1.00`, `AFC = 1.00`, `ASC = 1.00`). No comparativo A/B real da minuta piloto (`RELATORIO_TECNICO.md`, Seção 7.2), o salto foi de `0.200` (Variante A) para `1.000` (Variante B, `+400%`).
- **Decisão T2.2 — Persistência dupla em SQLite local (`SQLiteSession` + `rag_documentos`) em vez de banco vetorial externo:**
  - *Justificativa:* Utilizar [`agent1/banco_memoria_contratos.db`](../agent1/banco_memoria_contratos.db) como repositório único portátil permitiu demonstrar memória conversacional multi-turno (`SQLiteSession`) e busca vetorial com embeddings sobre `rag_documentos` sem exigir containers externos (Qdrant/Pinecone) na fase de prototipagem (`a15f091`).

### 2.3. TP3 — Separação em Microsserviços REST Assíncronos e Descentralização de Contexto
- **Decisão T3.1 — Decompor o sistema em dois microsserviços FastAPI desacoplados com protocolo `202 Accepted` + polling:**
  - *Alternativa descartada:* Manter um único agente Python fazendo extração e julgamento jurídico ou chamar o Agente 2 diretamente por `import`/HTTP síncrono dentro do Agente 1.
  - *Justificativa:* Diagnóstico formalizado em [`evaluation/PIPELINE_PROMPTS_CONSOLIDADO.md`](../evaluation/PIPELINE_PROMPTS_CONSOLIDADO.md) mostrou *Scope Bleed*: ao extrair e auditar no mesmo contexto, o LLM misturava fatos literais da minuta com opiniões normativas. Além disso, execuções encadeadas de LLM levam dezenas de segundos (`14.97s` + `26.78s` observados no TP4), tornando endpoints síncronos vulneráveis a timeout HTTP. O padrão `POST /run` (`202`) + `GET /status/{task_id}` via `BackgroundTasks` em [`agent1/main.py`](../agent1/main.py) (`:8001`) e [`agent2/main.py`](../agent2/main.py) (`:8002`) isolou responsabilidades e viabilizou a orquestração externa (`0a38f10`).
- **Decisão T3.2 — Remover `CLAUDE.md` único da raiz e criar contratos separados por agente (`agent1/CLAUDE.md` e `agent2/CLAUDE.md`):**
  - *Justificativa:* Um arquivo global induzia assistentes de código a tratar ambos os serviços como uma base única acoplada. A descentralização em `0a38f10` estabeleceu isolamento de contexto desde a especificação.

### 2.4. TP4 — Execução Real Sem Mocks, Orquestração n8n Completa e Governança Claude Code
- **Decisão T4.1 — Eliminar simulações estáticas e adicionar fonte estruturada de negócio (`cadastro_fornecedores`):**
  - *Justificativa:* Em atendimento direto aos feedbacks de TP2/TP3 e à **Rubrica 12**, o commit `50caba1` substituiu retornos estáticos por execuções reais via `Runner.run` nos dois agentes, adicionou a tabela relacional `cadastro_fornecedores` em `banco_memoria_contratos.db`, alinhou a documentação da tabela `rag_documentos` (corrigindo o nome antigo `precedentes_contratuais`) e validou dupla intenção com duas minutas distintas (`contrato_exemplo.txt` e `contrato_exemplo_2.txt`).
- **Decisão T4.2 — Tornar o n8n o único orquestrador com `Merge`, `AI Agent Node` e sub-workflow reutilizável de polling:**
  - *Justificativa:* Em vez de embutir lógica de retry e junção em scripts Python intermediários, [`workflows/workflow_tp4_orquestrador_completo.json`](../workflows/workflow_tp4_orquestrador_completo.json) centralizou submissão, loops de polling, roteamento condicional de integridade, `Merge` (`combineByPosition`) e deliberação final via `@n8n/n8n-nodes-langchain.agent` conectado ao OpenRouter e à tool corporativa (`95d591c`, `917577d`), enquanto [`workflows/subworkflow_polling_assincrono.json`](../workflows/subworkflow_polling_assincrono.json) encapsulou o loop de polling (`3f0e716`).
- **Decisão T4.3 — Governança executável no Claude Code + serialização de `Runner.run` com lock e timeout:**
  - *Justificativa:* Durante os testes de orquestração e validação de ferramentas no TP4, duas fragilidades apareceram na prática: (1) webhooks/scripts concorrentes disparando `Runner.run_sync` em threads FastAPI causavam disputas de event loop, resolvidas com `threading.Lock` e timeout explícito no commit `2027fa8`; (2) regras de fronteira apenas documentais podiam ser ignoradas, levando à criação de `.claude/settings.json` conforme schema oficial e hooks `PreToolUse`/`PostToolUse` com bloqueio formal `exit code 2` (`b7b8ee0`, `fbc8a74`) e subagentes de contexto isolado (`df0cb6a`).

### 2.5. TP5 — Qualidade, Protocolo MCP, Segurança OWASP, Produção n8n e Contratos Formais
- **Decisão T5.1 — Obrigatoriedade de ferramentas (`tool_choice="required"`) e schema intermediário `RelatorioAuditoriaBrutoLLM`:**
  - *Justificativa:* Mesmo com boas instruções, o LLM ainda podia pular ferramentas ou produzir contagens inconsistentes (ex.: declarar `total_regras_auditadas = 8` listando apenas `7` itens em `itens_auditados`). Ao configurar `ModelSettings(tool_choice="required")` e dissociar a saída livre do LLM (`RelatorioAuditoriaBrutoLLM`) da reconciliação determinística em [`agent2/agente_auditoria.py`](../agent2/agente_auditoria.py) (`_construir_itens_e_relatorio`) + `RelatorioConformidade.validar_consistencia_quantitativa`, manteve-se a síntese linguística do modelo sem permitir corrupção matemática ([`docs/aprimoramentos_agentes_tp5.md`](./aprimoramentos_agentes_tp5.md)).
- **Decisão T5.2 — Arquitetura dual REST + FastMCP (`mcp 2.3.0` / `fastmcp 4.2.4`) com `redirect_stdout(sys.stderr)`:**
  - *Justificativa:* Expor as ferramentas determinísticas como servidores MCP independentes ([`agent1/mcp_server.py`](../agent1/mcp_server.py) e [`agent2/mcp_server.py`](../agent2/mcp_server.py)) sem reescrever regras exigiu preservar `stdout` limpo para JSON-RPC no transporte `stdio`: envolver imports e funções `*_fn` com `contextlib.redirect_stdout(sys.stderr)` manteve os logs diagnósticos visíveis em `stderr` sem corromper frames MCP, enquanto `strict_input_validation=True` e `ToolAnnotations` somente leitura garantiram contratos fechados ([`integration/contrato_mcp.md`](../integration/contrato_mcp.md)).
- **Decisão T5.3 — Defesa em profundidade (OWASP LLM/API), operacionalização n8n com `Error Trigger` e tríade contratual por agente:**
  - *Justificativa:* Auditoria de segurança revelou três vetores reais (Prompt Injection direto/indireto, endpoints REST sem autenticação/redação de erros e risco de Tool Poisoning MCP), mitigados em [`agent1/seguranca.py`](../agent1/seguranca.py) e [`agent2/seguranca.py`](../agent2/seguranca.py) e registrados em [`evaluation/avaliacao_qualidade_seguranca_tp5.md`](../evaluation/avaliacao_qualidade_seguranca_tp5.md). No n8n (`v2.47.7`), [`workflows/workflow_tp5_orquestrador_producao.json`](../workflows/workflow_tp5_orquestrador_producao.json) separou segredos em Credentials Vault (`httpHeaderAuth`) e variáveis em `` `$env` ``, adicionou fallback determinístico ao nó `AI Agent` (`onError: continueErrorOutput`) e vinculou [`workflows/workflow_tp5_error_handler.json`](../workflows/workflow_tp5_error_handler.json) (`Error Trigger`), comprovado com execuções reais (`executionId 500, 504..507`). Por fim, `agent1/{AGENTS,TASK,TOOLS}.md` e `agent2/{AGENTS,TASK,TOOLS}.md` consolidaram fronteiras estritas validadas pelo script de consistência.

---

## 3. O Que Mudou ao Longo do Projeto e Por Quê

| Dimensão | Como Começou (TP1 / TP2) | Estado Intermediário (TP3 / TP4) | Estado Final (TP5) | Por Quê Mudou (Evidência / Gatilho Técnico) |
| :--- | :--- | :--- | :--- | :--- |
| **Topologia e Comunicação** | Script Python único executado em CLI (`agent/agente_extracao.py`). | Dois servidores FastAPI (`8001` e `8002`) orquestrados por n8n assíncrono + sub-workflow. | Arquitetura dual: **FastAPI assíncrono** (`8001`/`8002`, incluindo `/fornecedores`, `/documentos` e `/politica`) + **FastMCP** (`stdio` e `streamable-http` `8011`/`8012`) + **n8n v2.47.7** (`wfOrqTp5Contratos01`, **Chatbot Web** `wfChatTp5Contratos01` com upload `.txt`/`.md`/`.pdf`, e `Error Trigger`). | Evitar *scope bleed*, contornar timeouts de chamadas LLM síncronas, oferecer gatilho visual web para demonstração e padronizar reuso via MCP. |
| **Realismo de Execução e Confiabilidade** | Dependência de prompt livre (TP1) e simulações/mocks parciais em demos iniciais (TP2). | `Runner.run` real conectado ao OpenRouter nos dois agentes, mas com escolha facultativa de tools e disputa de thread no `Runner.run_sync`. | `ModelSettings(tool_choice="required")`, locks + timeouts (`22s`/`40s` e `POLLING_MAX_ATTEMPTS=60`), invariantes Pydantic v2 e **fallback determinístico** nos agentes e nos nós `AI Agent`. | Feedback da banca exigiu LLM real (Rubrica 12); concorrência revelou travamento em event loops e testes reais mostraram cota `429 RateLimitError` / timeouts no OpenRouter free tier. |
| **Parsing, Cálculos e Regras de Domínio** | Datas aceitas apenas em 3 formatos numéricos, `min(day, 28)`, fallback silencioso `2026-01-15`, moeda US (`10,000.00`), 2 faixas de multa. | Extrator e auditor com tools separadas, porém com divergência entre `SKILL.md` (vigência 24m, 3 faixas) e `tools.py`, além de alucinação de data (`2025-08-27`). | `_parse_data_flexivel` PT-BR com ordinais e timestamp ISO, `calendar.monthrange`, `_formatar_brl` PT-BR, guardas `<= 0` e política `POL-COMPLIANCE-2026-V2` completa (`3` faixas, vigência `24m`, alçada do fornecedor). | Minutas com `"1º de setembro de 2026"` caíam silenciosamente em fallback; auditorias reais divergiram da `SKILL.md` e de normas monetárias brasileiras. |
| **Documentação e Fronteiras** | `CLAUDE.md` global na raiz + `spec/` e `prompts/` soltos; nome de tabela divergente (`precedentes_contratuais`). | `CLAUDE.md` por agente, alinhamento SQLite (`rag_documentos`), introdução de `.claude/settings.json` e hooks. | Tríade formal independente **`AGENTS.md`, `TASK.md`, `TOOLS.md`** + `CLAUDE.md` dentro de `agent1/` e `agent2/`, auditada automaticamente contra contaminação cruzada. | Reduzir carga de contexto desnecessária, impedir edições cruzadas entre agentes e eliminar *drift* entre documentação e assinatura real do código. |
| **Segurança e Observabilidade** | Sem proteção contra injeção em texto livre, endpoints sem header de autenticação e chaves no ambiente local. | Hooks `PreToolUse` protegendo `.env*` e fronteiras durante o desenvolvimento. | Sanitização/delimitação XML contra Prompt Injection direto/indireto, `X-API-Key` HMAC, redação `sk-*`/`Bearer`, `ToolAnnotations` read-only, `Error Trigger` e credenciais no Vault do n8n. | Avaliação formal OWASP expôs riscos de manipulação de recomendações (`VULN-01`), acesso aberto (`VULN-02`) e Tool Poisoning MCP (`VULN-03`), além de necessidade de alertas centralizados. |
| **Estratégia de Testes do n8n** | Scripts locais Python em `agent1/`. | Teste E2E simulado via Python ([`workflows/test_orquestracao_pipeline.py`](../workflows/test_orquestracao_pipeline.py)) e execução manual no editor. | Suíte regressiva real [`workflows/test_regressao_n8n_tp5.py`](../workflows/test_regressao_n8n_tp5.py) contra webhook ativo do n8n `v2.47.7` (`executionId 500, 504..507` + `ErrorTrigger`). | Feedback do TP4 apontou falta de evidência gravada nativamente pelo motor n8n e necessidade de validar falhas reais (`REG-04`). |

---

## 4. Impacto do Uso do Claude Code como Parceiro de Desenvolvimento em Cada Agente

Durante o TP4 e o TP5, o Claude Code deixou de ser um gerador pontual de código e passou a operar como **parceiro de engenharia isolado por contexto de projeto** (`agent1/` e `agent2/` separadamente), sob regras explícitas de governança:

### 4.1. Governança Que Permitiu Colaboração Segura
- Cada diretório (`agent1/` e `agent2/`) carregou exclusivamente seu próprio `CLAUDE.md`, `.claude/settings.json` (`allow`, `deny`, `ask`), hooks `PreToolUse`/`PostToolUse`, skills e `.mcp.json`.
- Tentativas de edição fora da fronteira do agente ativo, manipulação de `.env*` ou comandos destrutivos foram interceptadas pelo hook [`pre_tool_use.py`](../agent1/.claude/hooks/pre_tool_use.py) com código oficial `exit code 2`, enquanto [`post_tool_use.py`](../agent1/.claude/hooks/post_tool_use.py) bloqueou imediatamente falhas sintáticas em `.py`/`.json`.
- A evolução do próprio setup no TP4/TP5 (`fbc8a74` → TP5) exigiu corrigir o schema aninhado de hooks, migrar skills/subagentes para descoberta nativa em `.claude/` e remover regras redundantes `Write(...)` sinalizadas por `claude.cmd doctor` (`v2.1.304`), alcançando **`RC=0` sem warnings** na raiz, em `agent1/` e em `agent2/`.

### 4.2. Impacto Concreto no Agente 1 (`agent1/`)
- **Revisão orientada a evidências reais:** Ao confrontar os arquivos de `agent1/` com `evidencia_testes_endpoints.json` e `evidencia_execucao_orquestrador_tp4.json`, o trabalho com Claude Code identificou bugs silenciosos que passavam pelos testes felizes:
  1. `min(data_obj.day, 28)` truncando fins de vigência nos dias 29–31;
  2. Ausência de parser para datas por extenso PT-BR (`"1º de setembro de 2026"`), acionando silenciosamente fallback `2026-01-15`;
  3. Formatação monetária americana (`10,000.00`) em `cronograma_resumo` divergindo da `SKILL.md`;
  4. Falta de guardas `<= 0` em `extrair_e_validar_tabela_financeira_fn` e aceitação de `papel` em minúsculas;
  5. Código morto residual (`calcular_dias_meses`) e ausência de lock/timeout no `subagente_cadastral.py`.
- **Resultado no código e contratos:** As correções foram aplicadas e imediatamente espelhadas em `SKILL.md`, `CLAUDE.md`, `AGENTS.md`, `agent1/mcp_server.py` e `agent1/seguranca.py`, fechando a distância entre prompt, schema Pydantic e runtime Python.

### 4.3. Impacto Concreto no Agente 2 (`agent2/`)
- **Auditoria de coerência entre norma e execução:** Operando isoladamente dentro de `agent2/`, o diagnóstico com Claude Code expôs três falhas críticas:
  1. O LLM podia alucinar limiares (`15%`, `25%`) e fabricar data fixa `"2025-08-27"` no parecer executivo quando não era forçado a chamar a tool;
  2. O schema direto `RelatorioConformidade` quebrava com `ModelBehaviorError` quando o LLM reportava contagens inconsistentes (ex.: `total_regras_auditadas = 8` para `7` itens), resolvido pelo padrão de dois estágios `RelatorioAuditoriaBrutoLLM` → reconciliação determinística;
  3. `agent2/tools.py` aplicava apenas 2 faixas de multa e ignorava `vigencia_meses` e `limite_alcada_fornecedor_brl`, apesar de a skill já descrever vigência de 24 meses e 3 faixas — desalinhamento eliminado com a política `POL-COMPLIANCE-2026-V2` e unificado também no fallback de `subagente_penalidades.py`.

### 4.4. Síntese Crítica Sobre Parceria com Agente de Código
O principal aprendizado prático foi **nunca delegar arquitetura sem contrato verificável**: o Claude Code acelerou significativamente a detecção de bugs sutis, refatoração de Pydantic/FastMCP e geração de testes regressivos, **mas a confiabilidade veio da combinação entre especificação escrita (`CLAUDE.md`, `AGENTS.md`), hooks bloqueantes (`exit 2`), `claude doctor` e scripts objetivos de consistência** (`scripts/verificar_consistencia_especificacao.py`, `scripts/test_claude_hooks.py`).

---

## 5. O Que Faríamos Diferente se Recomeçássemos (e Por Quê)

| # | O Que Faríamos Diferente Desde o Início | Causa / Problema Enfrentado no Projeto Atual | Ganho Técnico Esperado |
| :---: | :--- | :--- | :--- |
| **1** | **Persistir `tarefas_db` em SQLite (WAL) ou Redis com `Idempotency-Key` já no TP3** | Nos dois microsserviços (`main.py`), `tarefas_db` nasceu como dicionário Python em RAM — registrado no checklist do TP5 como gap **`Q-11` (`PARCIAL`)** e melhoria **`M-01`**. Reiniciar `uvicorn` ou escalar workers derruba `GET /status/{task_id}` para `HTTP 404`. | Tolerância real a reinícios, suporte a múltiplos workers Uvicorn e prevenção contra reprocessamento duplicado em retries do n8n. |
| **2** | **Eliminar mocks desde o TP2 e testar sob carga concorrente e `429` cedo** | Demos iniciais do TP2 continham valores estáticos que mascararam falhas reais de contagem pelo LLM e concorrência de `Runner.run_sync` descoberta apenas no TP4 (`2027fa8`). Além disso, o uso de modelo gratuito no OpenRouter gerou esgotamento diário de cota (`429`) nos testes finais. | Validação realista da taxa de acerto do LLM, detecção imediata de race conditions em event loops e desenho nativo de fallback determinístico desde as primeiras entregas. |
| **3** | **Estruturar `tools.py` com `logging` em `stderr` e schemas Pydantic de I/O pensando em MCP desde o TP2** | As ferramentas iniciais usavam `print()` direto para `stdout` e assinaturas primitivas. Ao adicionar FastMCP no TP5, foi necessário encapsular chamadas em `contextlib.redirect_stdout(sys.stderr)` para não corromper o canal JSON-RPC `stdio` e criar modelos Pydantic dedicados em `mcp_server.py`. | Exposição MCP natural sem camada adaptadora de redirecionamento e contratos únicos desde o primeiro `@function_tool`. |
| **4** | **Aplicar Threat Modeling (OWASP LLM/API) e modo `APP_ENV=production` fail-closed desde o TP3** | Controles de Prompt Injection (`VULN-01`), autenticação `X-API-Key` (`VULN-02`), redação de segredos e `ToolAnnotations` (`VULN-03`) entraram apenas no TP5. Para preservar compatibilidade com testes manuais do TP4, `verificar_api_key` manteve modo permissivo quando `AGENT*_API_KEY` não está configurada (gap **`Q-12`** / **`M-02`**). | Segurança *by design* em endpoints REST e `/mcp` HTTP desde a subida dos primeiros serviços, bloqueando boot sem credenciais quando `APP_ENV=production`. |
| **5** | **Validar workflows diretamente na engine local do n8n desde o TP3/TP4** | No TP4, parte da validação foi feita via simulador HTTP em Python; ao subir o n8n `v2.47.7` em operação real no TP5, surgiram detalhes próprios da engine (`N8N_BLOCK_ENV_ACCESS_IN_NODE=false`, `resourceLocator` de credencial em `2027fa8`, dreno assíncrono de `workflow_publication_outbox` para registrar webhooks). | Detecção imediata de incompatibilidades de schema de nós do n8n e rastreabilidade nativa em `execution_entity` desde a primeira orquestração. |
| **6** | **Manter fonte única para Skills e Subagentes sem diretórios espelhados manuais** | Por exigência de estrutura do projeto + descoberta nativa do Claude Code (`fbc8a74`), cada agente manteve pares espelhados (`skills/` + `.claude/skills/` e `subagents/` + `.claude/agents/`), aumentando o risco de edição em apenas uma cópia sem checagem do script auditor. | Zero duplicação documental, menos pontos de *drift* e manutenção simplificada de políticas como `auditoria-alcada-e-multa`. |

---

## 6. Mapa de Consolidação para a Apresentação Final

Toda a trilha técnica descrita nesta retrospectiva é auditável diretamente pelos artefatos especializados do repositório:

| Dimensão do Sistema | Documento / Evidência Canônica |
| :--- | :--- |
| **Refinamento Individual dos Agentes (TP5 — Tarefa 1)** | [`docs/aprimoramentos_agentes_tp5.md`](./aprimoramentos_agentes_tp5.md) |
| **Contrato de Integração MCP (`FastMCP` + Pydantic v2)** | [`integration/contrato_mcp.md`](../integration/contrato_mcp.md) e [`evaluation/evidencia_mcp_servers_tp5.json`](../evaluation/evidencia_mcp_servers_tp5.json) |
| **Avaliação de Qualidade, OWASP e Segurança** | [`evaluation/avaliacao_qualidade_seguranca_tp5.md`](../evaluation/avaliacao_qualidade_seguranca_tp5.md) e [`evaluation/evidencia_seguranca_qualidade_tp5.json`](../evaluation/evidencia_seguranca_qualidade_tp5.json) |
| **Operacionalização n8n, Chatbot Web, Error Trigger e Testes Regressivos** | [`workflows/workflow_tp5_chatbot_web.json`](../workflows/workflow_tp5_chatbot_web.json), [`workflows/fallback_e_gestao_falhas.md`](../workflows/fallback_e_gestao_falhas.md), [`workflows/evidencia_execucao_n8n_tp5.json`](../workflows/evidencia_execucao_n8n_tp5.json) e [`evaluation/evidencia_testes_regressivos_tp5.json`](../evaluation/evidencia_testes_regressivos_tp5.json) |
| **Contratos Independentes do Agente 1 (`agent1/`)** | [`agent1/AGENTS.md`](../agent1/AGENTS.md), [`agent1/TASK.md`](../agent1/TASK.md), [`agent1/TOOLS.md`](../agent1/TOOLS.md), [`agent1/CLAUDE.md`](../agent1/CLAUDE.md) |
| **Contratos Independentes do Agente 2 (`agent2/`)** | [`agent2/AGENTS.md`](../agent2/AGENTS.md), [`agent2/TASK.md`](../agent2/TASK.md), [`agent2/TOOLS.md`](../agent2/TOOLS.md), [`agent2/CLAUDE.md`](../agent2/CLAUDE.md) |
| **Relatório Técnico Consolidado e Auditoria Automática** | [`RELATORIO_TECNICO.md`](../RELATORIO_TECNICO.md), [`scripts/verificar_consistencia_especificacao.py`](../scripts/verificar_consistencia_especificacao.py) e [`scripts/test_claude_hooks.py`](../scripts/test_claude_hooks.py) |
