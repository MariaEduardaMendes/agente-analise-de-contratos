# TOOLS.md — Contrato Formal das Ferramentas do Agente 2

Este documento especifica os contratos formais de entrada, saída, validações Pydantic v2, anotações de segurança e exemplos verificados das ferramentas pertencentes ao **Agente 2 (`agent2/`)**.

---

## 1. Inventário de Ferramentas Expostas

| Ferramenta | `@function_tool` (OpenAI SDK) | `@mcp.tool()` (FastMCP) | Função Base Python | Somente Leitura / Efeito |
| :--- | :--- | :--- | :--- | :--- |
| `auditar_parametros_contratuais` | [`tools.py`](./tools.py) | [`mcp_server.py`](./mcp_server.py) | `auditar_parametros_contratuais_fn` | Pura / Idempotente (`readOnlyHint=True`) |
| `consultar_politica_compliance` | *(exposta via `consultar_base_regras_negocio_fn`)* | [`mcp_server.py`](./mcp_server.py) | `consultar_base_regras_negocio_fn` | Pura / Idempotente (`readOnlyHint=True`) |

### Garantias Globais do Servidor MCP ([`mcp_server.py`](./mcp_server.py))
- **Identificador MCP:** `FastMCP(name="agente2-compliance-risco", strict_input_validation=True)` -> `inputSchema` fechado (`"additionalProperties": false`).
- **Anotações (`ToolAnnotations`):** todas as ferramentas MCP declaram `readOnlyHint=True`, `destructiveHint=False`, `idempotentHint=True`, `openWorldHint=False`.
- **Transportes:** `stdio` (padrão via [`.mcp.json`](./.mcp.json)) e `streamable-http` / `sse` (porta padrão `8012`, endpoint `/mcp`).
- **Isolamento de Stream (`stdio`):** todo `print(...)` interno é redirecionado via `contextlib.redirect_stdout(sys.stderr)` para preservar `stdout` exclusivo para frames JSON-RPC.

---

## 2. Contrato Formal: `auditar_parametros_contratuais`

Executa o motor determinístico de conformidade contra a política **`POL-COMPLIANCE-2026-V2`**, avaliando vigência máxima, teto de multa em 3 faixas, alçada gerencial, alçada homologada do fornecedor (quando informada), aviso prévio mínimo e regularidade cadastral.

### 2.1. Schema de Entrada (`AuditarParametrosInput`)

| Campo | Tipo | Obrigatório | Padrão | Restrições Pydantic v2 | Descrição |
| :--- | :--- | :---: | :---: | :--- | :--- |
| `valor_total_brl` | `number (float)` | Sim | — | `ge=0.0` | Valor monetário global do contrato em Reais (BRL). |
| `vigencia_meses` | `integer` | Sim | — | `ge=1`, `le=600` | Prazo de vigência contratual em meses inteiros. |
| `aviso_previo_dias` | `integer` | Sim | — | `ge=0`, `le=365` | Prazo estipulado de aviso prévio para rescisão em dias corridos. |
| `percentual_multa` | `number (float)` | Sim | — | `ge=0.0`, `le=100.0` | Percentual da cláusula penal rescisória. |
| `situacao_fornecedor` | `string` | Não | `"ATIVA"` | `min_length=2` + normalização `.upper()` | Situação cadastral homologada (ex.: `ATIVA`, `SUSPENSA`). |
| `score_compliance_fornecedor` | `number (float)` | Não | `90.0` | `ge=0.0`, `le=100.0` | Score histórico de compliance do fornecedor. |
| `limite_alcada_fornecedor_brl` | `number \| null` | Não | `null` | `gt=0.0` (quando informado) | Limite financeiro homologado para o fornecedor no cadastro corporativo. |

> **Observação de protocolo MCP:** no FastMCP, os argumentos acima são enviados sob a chave `"dados": { ... }`. Na função Python `auditar_parametros_contratuais_fn` (e `@function_tool`), são passados diretamente e a saída é serializada em JSON na `@function_tool`.

### 2.2. Schema de Saída (`AuditarParametrosOutput`)

| Campo | Tipo | Restrições / Invariante | Descrição |
| :--- | :--- | :--- | :--- |
| `politica_aplicada` | `string` | — | `"POL-COMPLIANCE-2026-V2"`. |
| `total_verificacoes` | `integer` | `ge=1` (`== len(achados)`) | Total de regras verificadas (`5` ou `6`). |
| `itens_conformes` | `integer` | `ge=0` | Quantidade de itens com status `CONFORME`. |
| `itens_alerta` | `integer` | `ge=0` | Quantidade de itens com status `ALERTA`. |
| `itens_nao_conformes` | `integer` | `ge=0` | Quantidade de itens com status `NAO_CONFORME`. |
| `score_calculado` | `number (float)` | `ge=0.0, le=100.0` | Score ponderado de aderência normativa. |
| `risco_geral_sugerido` | `NivelRisco` | `BAIXO \| MEDIO \| ALTO \| CRITICO` | Classificação consolidada de risco. |
| `achados` | `List[ItemAuditoria]` | Contagem validada por `@model_validator` | Lista de achados (`regra`, `status`, `nivel_risco`, `descricao_analise`, `fundamentacao`). |

### 2.3. Exemplos Verificados (Entrada / Saída / Erro)

#### Exemplo A — Contrato com Multa 20% e Acima da Alçada Gerencial (`6` regras)
- **Entrada MCP:**
  ```json
  {
    "dados": {
      "valor_total_brl": 120000.0,
      "vigencia_meses": 12,
      "aviso_previo_dias": 30,
      "percentual_multa": 20.0,
      "situacao_fornecedor": "ATIVA",
      "score_compliance_fornecedor": 88.5,
      "limite_alcada_fornecedor_brl": 150000.0
    }
  }
  ```
- **Saída MCP (`structuredContent`):** `total_verificacoes: 6`, `itens_conformes: 4`, `itens_alerta: 2`, `itens_nao_conformes: 0`, `score_calculado: 86.67`, `risco_geral_sugerido: "ALTO"`.

#### Exemplo B — Contrato Crítico (Fornecedor `SUSPENSA`, Multa `25%`, `36m`, `15d`)
- **Entrada MCP:** `valor_total_brl: 200000.0, vigencia_meses: 36, aviso_previo_dias: 15, percentual_multa: 25.0, situacao_fornecedor: "SUSPENSA", score_compliance_fornecedor: 25.0, limite_alcada_fornecedor_brl: 100000.0`
- **Saída MCP:** `total_verificacoes: 6`, `itens_conformes: 0`, `itens_alerta: 2`, `itens_nao_conformes: 4`, `score_calculado: 20.0`, `risco_geral_sugerido: "CRITICO"`.

#### Rejeição de Entradas Inválidas (Pydantic / MCP)
- `valor_total_brl = -10.0` -> `is_error=True` (`greater_than_equal`).
- `percentual_multa = 150.0` -> `is_error=True` (`less_than_equal`).
- `vigencia_meses = 0` -> `is_error=True` (`greater_than_equal`).
- `score_compliance_fornecedor = 101.0` -> `is_error=True` (`less_than_equal`).

---

## 3. Contrato Formal: `consultar_politica_compliance`

Retorna integralmente os parâmetros oficiais vigentes da política **`POL-COMPLIANCE-2026-V2`**.

### 3.1. Schema de Entrada
- Nenhum argumento (`{}` no protocolo MCP).

### 3.2. Schema de Saída (`PoliticaComplianceOutput`)

| Campo | Tipo | Valor Vigente | Descrição |
| :--- | :--- | :---: | :--- |
| `politica_codigo` | `string` | `"POL-COMPLIANCE-2026-V2"` | Código identificador da norma aplicada. |
| `teto_multa_rescisoria_percentual` | `number` (`0..100`) | `10.0` | Teto padrão recomendado para cláusula penal. |
| `teto_multa_critico_percentual` | `number` (`0..100`) | `20.0` | Limite acima do qual configura abuso (`Art. 413 CC`). |
| `aviso_previo_minimo_dias` | `integer` (`>= 0`) | `30` | Prazo mínimo aceito de aviso prévio rescisório. |
| `teto_alcada_gerencia_brl` | `number` (`> 0`) | `100000.0` | Teto de aprovação gerencial sem Diretoria. |
| `exige_aprovacao_diretoria_acima_brl` | `number` (`> 0`) | `100000.0` | Valor a partir do qual exige ratificação da Diretoria Executiva. |
| `vigencia_maxima_sem_renovacao_meses` | `integer` (`>= 1`) | `24` | Prazo máximo padrão sem termo de revisão/renovação. |
| `score_compliance_minimo_fornecedor` | `number` (`0..100`) | `75.0` | Nota de corte cadastral mínima do fornecedor. |
