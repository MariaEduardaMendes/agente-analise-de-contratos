# TASK.md — Catálogo de Tarefas do Agente 1 (Extrator Enriquecido de Contratos)

Este documento especifica todas as tarefas executadas de forma autônoma pelo **Agente 1 (`agent1/`)**, detalhando gatilhos, entradas esperadas, saídas contratadas, invariantes e comportamento em falha.

---

## Visão Geral das Tarefas

| ID | Nome da Tarefa | Interface / Módulo Responsável | Schema de Entrada | Schema de Saída |
| :--- | :--- | :--- | :--- | :--- |
| **`TASK-A1-01`** | Extração assíncrona de minuta contratual | `main.py` (`POST /run`, `GET /status/{task_id}`) + `agente_extracao.py` | `RunRequest` | `RunResponse` -> `StatusResponse` (`DadosContratoExtraido`) |
| **`TASK-A1-02`** | Normalização temporal de vigência contratual | `tools.py` + `mcp_server.py` (`normalizar_prazos_e_datas`) | `NormalizarPrazosInput` / args tipados | `NormalizarPrazosOutput` / `PeriodoVigencia` |
| **`TASK-A1-03`** | Auditoria matemática de cronograma financeiro | `tools.py` + `mcp_server.py` (`extrair_e_validar_tabela_financeira`) | `ValidarTabelaFinanceiraInput` / args tipados | `ValidarTabelaFinanceiraOutput` / `CronogramaFinanceiro` |
| **`TASK-A1-04`** | Diligência e consulta cadastral de fornecedor | `tools.py` + `mcp_server.py` (`consultar_cadastro_fornecedor`) + `subagente_cadastral.py` | `ConsultarFornecedorInput` / `cnpj_cpf` | `ConsultarFornecedorOutput` / `FornecedorHomologadoInfo` |
| **`TASK-A1-05`** | Persistência de sessão multi-turno e busca semântica RAG | `memoria_rag.py` (`SQLiteSession`, `PipelineRAG`, `buscar_precedentes_contratuais_rag`) | `session_id` / `query: str` | Histórico JSON / Lista top-2 precedentes |
| **`TASK-A1-06`** | Defesa de entrada, controle de acesso e healthcheck | `seguranca.py` + `main.py` (`GET /health`) | Texto bruto + header `X-API-Key` | `200`/`202`/`401`/`422` + erro redactado |
| **`TASK-A1-07`** | Consulta direta de dados estruturados e não estruturados (somente leitura) | `main.py` (`GET /fornecedores`, `GET /documentos`) + `memoria_rag.py` | Header `X-API-Key` (opcional) | JSON com registros SQLite e minutas/RAG |

---

## `TASK-A1-01` — Extração Assíncrona de Minuta Contratual

- **Objetivo:** Receber o texto bruto de um contrato, sanitizá-lo, acionar obrigatoriamente as ferramentas de cálculo e consulta cadastral e produzir o envelope JSON tipado `DadosContratoExtraido` sem bloquear a conexão HTTP do chamador.
- **Gatilho:** Requisição `HTTP POST /run` (FastAPI porta `8001`) ou chamada interna `extrair_contrato_completo(texto_contrato)`.
- **Input Esperado (`RunRequest`):**
  ```json
  {
    "texto_contrato": "CONTRATO DE PRESTAÇÃO DE SERVIÇOS... Valor global de R$ 120.000,00 em 12 parcelas de R$ 10.000,00..."
  }
  ```
  - **Restrições:** `str` obrigatória, `min_length=10`, `max_length=50000`. Header `X-API-Key` obrigatório quando `AGENT1_API_KEY` estiver ativa.
- **Output Esperado:**
  1. Imediato (`POST /run`, HTTP **`202 Accepted`**):
     ```json
     {
       "task_id": "13f30f50-268c-4c2c-bcde-caeafda925e1",
       "status": "pending",
       "message": "Processamento de extração iniciado com sucesso em segundo plano."
     }
     ```
  2. Polling (`GET /status/{task_id}`, HTTP **`200 OK`** com `status == "done"`):
     - Retorna `task_id`, `status`, `created_at`, `completed_at`, `error: null` e `data` conforme **`DadosContratoExtraido`**:
     ```json
     {
       "titulo": "CONTRATO DE PRESTAÇÃO DE SERVIÇOS...",
       "contratante": { "nome": "TechSolutions Ltda.", "cnpj_cpf": "12.345.678/0001-90", "papel": "CONTRATANTE" },
       "contratada": { "nome": "Alfa Consultoria em IA S.A.", "cnpj_cpf": "98.765.432/0001-10", "papel": "CONTRATADA" },
       "objeto": "Desenvolvimento e sustentação de agentes autônomos de IA.",
       "financeiro": {
         "moeda": "BRL",
         "valor_total_brl": 120000.0,
         "parcelas_quantidade": 12,
         "valor_parcela_brl": 10000.0,
         "periodicidade": "mensal",
         "soma_consistente": true,
         "discrepancia_centavos": 0,
         "cronograma_resumo": "12 parcelas de R$ 10.000,00 (mensal)"
       },
       "vigencia": {
         "data_inicio_iso": "2026-01-15",
         "data_fim_calculada_iso": "2027-01-15",
         "vigencia_meses": 12,
         "dias_corridos_totais": 365,
         "aviso_previo_dias": 30,
         "vigencia_formatada": "De 2026-01-15 a 2027-01-15 (12 meses / 365 dias)"
       },
       "penalidades": {
         "percentual_multa_rescisoria": 20.0,
         "base_calculo": "valor remanescente do contrato",
         "gatilho_aplicacao": "rescisao_imotivada"
       },
       "fornecedor_homologado": {
         "cnpj": "98.765.432/0001-10",
         "razao_social": "Alfa Consultoria em IA S.A.",
         "situacao_cadastral": "ATIVA",
         "score_compliance": 88.5,
         "limite_alcada_brl": 150000.0,
         "categoria_risco": "MEDIO",
         "restricoes_juridicas": "Histórico de renegociação de multa rescisória em aditivo prévio (2025). Homologada com ressalva contratual."
       },
       "secoes_analisadas": ["PREAMBULO", "OBJETO", "PRECO_E_CONDICOES", "VIGENCIA", "RESCISAO_E_PENALIDADES"]
     }
     ```
  3. Modo autônomo de sub-workflow: `GET /status/demo-subworkflow-*` cria e dispara automaticamente a tarefa em `contrato_exemplo.txt`.
- **Falha / Contingência:** se `Runner.run` falhar ou exceder `22s`, `_extrair_contingencia_deterministica` assume usando as mesmas tools; erros inesperados gravam `status = "error"` com `sanitizar_mensagem_erro(exc)`.

---

## `TASK-A1-02` — Normalização Temporal de Vigência Contratual

- **Objetivo:** Converter datas redigidas em diferentes formatos brasileiros/ISO para `YYYY-MM-DD`, computar a data de término real respeitando o último dia válido de cada mês (`calendar.monthrange`) e calcular `dias_corridos_totais`.
- **Input Esperado (`NormalizarPrazosInput`):**
  - `data_inicio_str` (`str`, `min_length=6`): aceita `DD/MM/AAAA`, `YYYY-MM-DD`, `DD-MM-YYYY`, timestamps ISO (`YYYY-MM-DDTHH:MM:SS...`) ou extenso PT-BR com ordinais (`"1º de setembro de 2026"`).
  - `meses_vigencia` (`int`, `1 <= meses <= 600`).
  - `dias_aviso_previo` (`int`, `0 <= dias <= 365`, padrão `30`).
- **Output Esperado (`NormalizarPrazosOutput` / `PeriodoVigencia`):**
  - `data_inicio_iso`, `data_fim_calculada_iso`, `vigencia_meses`, `dias_corridos_totais` exato, `aviso_previo_dias`, `vigencia_formatada` e `data_fallback_aplicado: bool`.
- **Invariante e Erro:** se `meses_vigencia < 1` ou `dias_aviso_previo < 0`, levanta `ValueError` (ou erro de validação Pydantic no MCP). Se a string de data for ilegível, aplica fallback `2026-01-15` sinalizando `data_fallback_aplicado = true`.

---

## `TASK-A1-03` — Auditoria Matemática de Cronograma Financeiro

- **Objetivo:** Verificar a integridade aritmética entre o valor global contratado e o produto `parcelas_qtd * valor_parcela`, calcular a discrepância exata em centavos inteiros e padronizar o resumo em Real Brasileiro (`PT-BR`).
- **Input Esperado (`ValidarTabelaFinanceiraInput`):**
  - `valor_total` (`float > 0.0`), `parcelas_qtd` (`int >= 1`), `valor_parcela` (`float > 0.0`), `periodicidade` (`str`, `min_length=2`, padrão `"mensal"`).
- **Output Esperado (`ValidarTabelaFinanceiraOutput` / `CronogramaFinanceiro`):**
  - `moeda: "BRL"`, `valor_total_brl`, `parcelas_quantidade`, `valor_parcela_brl`, `periodicidade` (normalizada em minúsculas), `soma_parcelas_calculada`, `soma_consistente` (`discrepancia_centavos <= 5`), `discrepancia_centavos` (`int >= 0`) e `cronograma_resumo` (ex.: `"12 parcelas de R$ 10.000,00 (mensal)"`).
- **Invariante e Erro:** `CronogramaFinanceiro.reconciliar_consistencia_financeira` recalcula `discrepancia_centavos` e `soma_consistente` no modelo Pydantic mesmo que o LLM erre a multiplicação; entradas `<= 0` são rejeitadas antecipadamente.

---

## `TASK-A1-04` — Diligência e Consulta Cadastral de Fornecedor

- **Objetivo:** Consultar a fonte relacional corporativa (`cadastro_fornecedores` em [`banco_memoria_contratos.db`](./banco_memoria_contratos.db)) pelo CNPJ/CPF normalizado (removendo pontuação) para obter situação cadastral, score histórico, limite de alçada e restrições CEIS/CNJ.
- **Execução:** Via tool `consultar_cadastro_fornecedor` ou subagente isolado `validador-cadastral-fornecedor` (`homologar_fornecedor` em [`subagente_cadastral.py`](./subagente_cadastral.py)).
- **Input Esperado (`ConsultarFornecedorInput`):**
  - `cnpj_cpf`: string com exatamente `11` dígitos (CPF) ou `14` dígitos (CNPJ) numéricos após remoção de máscara.
- **Output Esperado (`ConsultarFornecedorOutput` / `FornecedorHomologadoInfo`):**
  - Quando localizado: `encontrado: true`, `cnpj`, `razao_social`, `nome_fantasia`, `situacao_cadastral` (`ATIVA`, `SUSPENSA`, etc.), `score_compliance` (`0..100`), `limite_alcada_brl` (`>= 0`), `categoria_risco`, `data_homologacao` e `restricoes_juridicas` (sanitizada contra injeção).
  - Quando ausente na base: `encontrado: false`, `cnpj`, `mensagem: "Fornecedor não localizado na base corporativa homologada."` (ou `PENDENTE_HOMOLOGACAO` no subagente).

---

## `TASK-A1-05` — Persistência de Sessão Multi-Turno e Busca Semântica (RAG)

- **Objetivo:** Manter histórico conversacional entre turnos (`SQLiteSession` em `sessoes_historico`) e recuperar precedentes contratuais/jurisprudência indexados na base vetorial (`PipelineRAG` em `rag_documentos`, [`memoria_rag.py`](./memoria_rag.py)).
- **Input Esperado:** `session_id: str` para histórico multi-turno; `query: str` para busca semântica (`buscar_precedentes_contratuais_rag`).
- **Output Esperado:** Lista ordenada de até `top_k=2` precedentes contendo `documento_id`, `titulo`, `conteudo`, `categoria`, `metadados` e `score_similaridade` via embeddings OpenAI ou fallback vetorial determinístico SHA-256. Todas as queries SQL usam placeholders `?`.

---

## `TASK-A1-06` — Defesa de Entrada, Autenticação e Healthcheck

- **Objetivo:** Impedir ataques de *Prompt Injection*, proteger acesso HTTP por credencial e publicar metadados operacionais de saúde, segurança e descoberta MCP.
- **Inputs & Outputs:**
  - `sanitizar_minuta_contratual(texto)` -> `(texto_sanitizado, alertas)`.
  - `verificar_api_key(X-API-Key)` -> libera requisição ou retorna `HTTP 401 Unauthorized`.
  - `GET /health` -> `HTTP 200 OK` com `status: "healthy"`, `service: "agente-1-extracao"`, `security` (`api_key_auth_enabled`, `prompt_injection_guard`, `max_payload_chars: 50000`) e `mcp_server` (`name`, `tools`, `transports`, `default_http_port: 8011`).

---

## `TASK-A1-07` — Consulta Direta Somente Leitura para Orquestradores e Chatbot Web

- **Objetivo:** Expor diretamente os dados estruturados corporativos e os documentos não estruturados armazenados no Agente 1 para fluxos conversacionais e inspeção visual sem alterar estado.
- **Gatilhos e Saídas (`X-API-Key` condicional):**
  - `GET /fornecedores` -> `HTTP 200 OK` com `fonte: "cadastro_fornecedores (SQLite)"`, `total` e `fornecedores` (lista completa ordenada de CNPJs, scores, alçadas e situação cadastral).
  - `GET /documentos` -> `HTTP 200 OK` com `contratos_nao_estruturados` (conteúdo de `contrato_exemplo.txt` e `contrato_exemplo_2.txt`) e `precedentes_rag` (documentos textuais indexados em `rag_documentos`).
