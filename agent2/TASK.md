# TASK.md — Catálogo de Tarefas do Agente 2 (Avaliador de Conformidade e Risco)

Este documento especifica todas as tarefas executadas de forma autônoma pelo **Agente 2 (`agent2/`)**, detalhando gatilhos, entradas esperadas, saídas contratadas, regras aplicadas e comportamento em falha.

---

## Visão Geral das Tarefas

| ID | Nome da Tarefa | Interface / Módulo Responsável | Schema de Entrada | Schema de Saída |
| :--- | :--- | :--- | :--- | :--- |
| **`TASK-A2-01`** | Auditoria assíncrona de conformidade contratual | `main.py` (`POST /run`, `GET /status/{task_id}`) + `agente_auditoria.py` | `RunRequestConformidade` | `RunResponseConformidade` -> `StatusResponseConformidade` (`RelatorioConformidade`) |
| **`TASK-A2-02`** | Avaliação determinística contra política `POL-COMPLIANCE-2026-V2` | `tools.py` + `mcp_server.py` (`auditar_parametros_contratuais`) | `AuditarParametrosInput` / params tipados | `AuditarParametrosOutput` |
| **`TASK-A2-03`** | Consulta aos parâmetros normativos vigentes | `tools.py` + `mcp_server.py` (`consultar_politica_compliance`) | *(sem argumentos)* | `PoliticaComplianceOutput` |
| **`TASK-A2-04`** | Auditoria isolada de cláusula penal rescisória | `subagente_penalidades.py` (`auditar_clausula_penal`) | `percentual_multa`, `base_calculo` | `ItemAuditoria` |
| **`TASK-A2-05`** | Defesa anti-Indirect Injection, autenticação e healthcheck | `seguranca.py` + `main.py` (`GET /health`) | JSON estruturado + `X-API-Key` | `200`/`202`/`401`/`422` + recomendações filtradas |
| **`TASK-A2-06`** | Exposição REST da política de compliance (somente leitura) | `main.py` (`GET /politica`) + `tools.py` | Header `X-API-Key` (opcional) | JSON com parâmetros vigentes de `POL-COMPLIANCE-2026-V2` |

---

## `TASK-A2-01` — Auditoria Assíncrona de Conformidade Contratual

- **Objetivo:** Receber os dados estruturados de um contrato via HTTP, validar limites estruturais e sanitizar textos contra injeção indireta, executar a engine normativa e emitir o parecer executivo completo no contrato `RelatorioConformidade`.
- **Gatilho:** Requisição `HTTP POST /run` (FastAPI porta `8002`) ou chamada interna `avaliar_conformidade_contrato(dados_contrato)`.
- **Input Esperado (`RunRequestConformidade`):**
  ```json
  {
    "dados_contrato": {
      "titulo": "Contrato de Prestação de Serviços...",
      "financeiro": { "valor_total_brl": 120000.0 },
      "vigencia": { "vigencia_meses": 12, "aviso_previo_dias": 30 },
      "penalidades": { "percentual_multa_rescisoria": 20.0 },
      "fornecedor_homologado": {
        "situacao_cadastral": "ATIVA",
        "score_compliance": 88.5,
        "limite_alcada_brl": 150000.0
      }
    }
  }
  ```
  - **Restrições:** JSON serializado `<= 50.000` bytes e profundidade máxima `<= 6` níveis (`HTTP 422` se violado). Header `X-API-Key` obrigatório quando `AGENT2_API_KEY` estiver configurada.
- **Output Esperado:**
  1. Imediato (`POST /run`, HTTP **`202 Accepted`**):
     ```json
     {
       "task_id": "a3344d60-8ba6-41ab-9b1a-285ada4c22b9",
       "status": "pending",
       "message": "Auditoria de conformidade iniciada com sucesso em segundo plano."
     }
     ```
  2. Polling (`GET /status/{task_id}`, HTTP **`200 OK`** com `status == "done"`):
     - Retorna `task_id`, `status`, `created_at`, `completed_at`, `error: null` e `data` conforme **`RelatorioConformidade`**:
     ```json
     {
       "contrato_titulo": "Contrato de Prestação de Serviços...",
       "score_conformidade": 86.67,
       "nivel_risco_geral": "ALTO",
       "total_regras_auditadas": 6,
       "itens_conformes": 4,
       "itens_alerta": 2,
       "itens_nao_conformes": 0,
       "itens_auditados": [
         {
           "regra": "Vigência Máxima Sem Renovação",
           "status": "CONFORME",
           "nivel_risco": "BAIXO",
           "descricao_analise": "Vigência de 12 meses está dentro do limite padrão de até 24 meses.",
           "fundamentacao": "Política Corporativa de Vigência Contratual (POL-COMPLIANCE-2026-V2)."
         },
         {
           "regra": "Teto de Multa Rescisória",
           "status": "ALERTA",
           "nivel_risco": "MEDIO",
           "descricao_analise": "Multa rescisória fixada em 20.0%, superando a diretriz recomendada de até 10.0%...",
           "fundamentacao": "Política Interna de Riscos Contratuais (Cap. IV, Art. 12) e Jurisprudência Cível (Art. 413 CC)."
         }
       ],
       "recomendacoes_mitigacao": [
         "Adequar Teto de Multa Rescisória...",
         "Adequar Alçada de Aprovação Financeira..."
       ],
       "parecer_executivo_markdown": "# Parecer de Conformidade e Risco Contratual..."
     }
     ```
- **Falha / Contingência:** se o LLM falhar ou exceder `22s`, `_construir_itens_e_relatorio` constrói `RelatorioConformidade` integralmente a partir de `audit_baseline`; erros inesperados gravam `status = "error"` com `sanitizar_mensagem_erro(exc)`.

---

## `TASK-A2-02` — Avaliação Determinística contra `POL-COMPLIANCE-2026-V2`

- **Objetivo:** Confrontar os parâmetros numéricos e cadastrais do contrato contra todas as regras corporativas vigentes, produzindo achados individuais, score ponderado (`0..100`) e nível de risco consolidado.
- **Regras Avaliadas (5 regras base + 6ª condicional quando `limite_alcada_fornecedor_brl > 0`):**
  1. `Vigência Máxima Sem Renovação`: `1..24` meses (`CONFORME/BAIXO`), `> 24` (`ALERTA/MEDIO`), `<= 0` (`NAO_CONFORME/ALTO`).
  2. `Teto de Multa Rescisória`: `<= 10.0%` (`CONFORME/BAIXO`), `10.0% < x <= 20.0%` (`ALERTA/MEDIO`), `> 20.0%` (`NAO_CONFORME/ALTO`, Art. 413 CC).
  3. `Alçada de Aprovação Financeira`: `<= R$ 100.000,00` (`CONFORME/BAIXO`), `> R$ 100.000,00` (`ALERTA/ALTO` — exige Diretoria Executiva).
  4. `Limite de Alçada Homologado do Fornecedor` *(quando `limite_alcada_fornecedor_brl > 0`)*: compatível (`CONFORME/BAIXO`) ou excedido (`NAO_CONFORME/ALTO`).
  5. `Prazo Mínimo de Aviso Prévio`: `>= 30` dias (`CONFORME/BAIXO`), `< 30` dias (`NAO_CONFORME/ALTO`).
  6. `Regularidade Cadastral do Fornecedor`: `situacao != "ATIVA"` (`NAO_CONFORME/CRITICO`), `score < 75.0` (`ALERTA/MEDIO`), caso contrário (`CONFORME/BAIXO`).
- **Cálculo de Score e Risco:**
  - `score_calculado = round((itens_conformes * 100.0 + itens_alerta * 60.0) / max(total, 1), 2)`.
  - `risco_geral_sugerido`: `CRITICO` se algum achado for `CRITICO`; senão `ALTO` se houver `NAO_CONFORME`, qualquer achado `ALTO` ou `score < 60.0`; senão `MEDIO` se houver `ALERTA` ou `score < 85.0`; caso contrário `BAIXO`.

---

## `TASK-A2-03` — Consulta aos Parâmetros Normativos Vigentes

- **Objetivo:** Retornar a fotografia exata dos limiares de governança aplicados pela política `POL-COMPLIANCE-2026-V2` via `consultar_politica_compliance` (`PoliticaComplianceOutput`).
- **Input Esperado:** Nenhum parâmetro obrigatório.
- **Output Esperado:** Objeto tipado contendo `politica_codigo`, `teto_multa_rescisoria_percentual`, `teto_multa_critico_percentual`, `aviso_previo_minimo_dias`, `teto_alcada_gerencia_brl`, `exige_aprovacao_diretoria_acima_brl`, `vigencia_maxima_sem_renovacao_meses` e `score_compliance_minimo_fornecedor`.

---

## `TASK-A2-04` — Auditoria Especializada e Isolada de Cláusula Penal

- **Objetivo:** Analisar isoladamente uma cláusula penal via subagente `auditor-clausulas-penais` (`auditar_clausula_penal` em [`subagente_penalidades.py`](./subagente_penalidades.py)), evitando compensação indevida por descontos ou prazos comerciais favoráveis.
- **Input Esperado:** `percentual_multa: float`, `base_calculo: str = "saldo remanescente"`.
- **Output Esperado:** Objeto `ItemAuditoria` tipado refletindo as 3 faixas (`<= 10%`, `10%–20%`, `> 20%` Art. 413 CC), reutilizando `auditar_parametros_contratuais_fn` em caso de fallback.

---

## `TASK-A2-05` — Defesa contra Injeção Indireta, Autenticação e Healthcheck

- **Objetivo:** Sanitizar payloads JSON estruturados antes do envio ao LLM, filtrar recomendações de saída, proteger endpoints com `X-API-Key` e publicar estado operacional em `GET /health`.
- **Inputs & Outputs:**
  - `sanitizar_payload_contrato(dados)` -> `(dados_seguros, alertas)` (rejeita profundidade `> 6`).
  - `filtrar_recomendacoes_seguras(lista)` -> remove recomendações contaminadas.
  - `verificar_api_key(X-API-Key)` -> `HTTP 401 Unauthorized` se `AGENT2_API_KEY` estiver ativa e divergir.
  - `GET /health` -> `HTTP 200 OK` com `status: "healthy"`, `service: "agente-2-conformidade"`, `security` (`api_key_auth_enabled`, `prompt_injection_guard`, `max_payload_bytes: 50000`) e `mcp_server` (`name`, `tools`, `transports`, `default_http_port: 8012`).

---

## `TASK-A2-06` — Consulta REST Somente Leitura da Política Corporativa

- **Objetivo:** Permitir que fluxos visuais e orquestradores consultem os parâmetros vigentes da política `POL-COMPLIANCE-2026-V2` diretamente via HTTP sem submeter um job assíncrono de auditoria.
- **Gatilho e Saída:** `GET /politica` (`X-API-Key` condicional) -> `HTTP 200 OK` com `{"politica": ...}` contendo os tetos de multa rescisória (`10%` e `20%`), alçada gerencial (`100000.0`), aviso prévio mínimo (`30`), vigência máxima sem renovação (`24`) e score mínimo do fornecedor (`75.0`).
