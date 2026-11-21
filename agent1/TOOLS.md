# TOOLS.md — Contrato Formal das Ferramentas do Agente 1

Este documento especifica os contratos formais de entrada, saída, validações Pydantic v2, anotações de segurança e exemplos reais de todas as ferramentas pertencentes ao **Agente 1 (`agent1/`)**.

---

## 1. Inventário de Ferramentas Expostas

| Ferramenta | `@function_tool` (OpenAI SDK) | `@mcp.tool()` (FastMCP) | Função Base Python | Somente Leitura / Efeito |
| :--- | :--- | :--- | :--- | :--- |
| `normalizar_prazos_e_datas` | [`tools.py`](./tools.py) | [`mcp_server.py`](./mcp_server.py) | `normalizar_prazos_e_datas_fn` | Pura / Idempotente (`readOnlyHint=True`) |
| `extrair_e_validar_tabela_financeira` | [`tools.py`](./tools.py) | [`mcp_server.py`](./mcp_server.py) | `extrair_e_validar_tabela_financeira_fn` | Pura / Idempotente (`readOnlyHint=True`) |
| `consultar_cadastro_fornecedor` | [`tools.py`](./tools.py) | [`mcp_server.py`](./mcp_server.py) | `consultar_cadastro_fornecedor_fn` | Leitura SQLite (`readOnlyHint=True`) |
| `buscar_precedentes_contratuais_rag` | [`memoria_rag.py`](./memoria_rag.py) | *(uso interno do agente/RAG)* | `buscar_precedentes_contratuais_rag_fn` | Leitura vetorial SQLite |

### Garantias Globais do Servidor MCP ([`mcp_server.py`](./mcp_server.py))
- **Identificador MCP:** `FastMCP(name="agente1-extracao-contratos", strict_input_validation=True)` -> todos os `inputSchema` geram `"additionalProperties": false`.
- **Anotações (`ToolAnnotations`):** todas as 3 ferramentas MCP declaram `readOnlyHint=True`, `destructiveHint=False`, `idempotentHint=True`, `openWorldHint=False`.
- **Transportes:** `stdio` (padrão via [`.mcp.json`](./.mcp.json)) e `streamable-http` / `sse` (porta padrão `8011`, endpoint `/mcp`).
- **Isolamento de Stream (`stdio`):** todo `print(...)` interno é redirecionado via `contextlib.redirect_stdout(sys.stderr)` para preservar integridade JSON-RPC em `stdout`.

---

## 2. Contrato Formal: `normalizar_prazos_e_datas`

Calcula e normaliza datas de vigência contratual em ISO-8601 estrito (`YYYY-MM-DD`), preservando o dia exato dentro do limite real de cada mês (`calendar.monthrange`) e computando os dias corridos exatos.

### 2.1. Schema de Entrada (`NormalizarPrazosInput`)

| Campo | Tipo | Obrigatório | Padrão | Restrições Pydantic v2 | Descrição |
| :--- | :--- | :---: | :---: | :--- | :--- |
| `data_inicio_str` | `string` | Sim | — | `min_length=6` | `DD/MM/AAAA`, `YYYY-MM-DD`, `DD-MM-YYYY`, timestamp ISO ou extenso PT-BR com ordinal (`1º de setembro de 2026`). |
| `meses_vigencia` | `integer` | Sim | — | `ge=1`, `le=600` | Duração da vigência contratual em meses inteiros. |
| `dias_aviso_previo` | `integer` | Não | `30` | `ge=0`, `le=365` | Prazo de aviso prévio rescisório em dias corridos. |

> **Observação de protocolo MCP:** no FastMCP, os campos acima são enviados aninhados sob a chave `"dados": { ... }`. Na assinatura `@function_tool`, são recebidos diretamente como argumentos posicionais/nomeados com retorno `str` (JSON).

### 2.2. Schema de Saída (`NormalizarPrazosOutput`)

| Campo | Tipo | Restrições | Descrição |
| :--- | :--- | :--- | :--- |
| `data_inicio_iso` | `string` | `YYYY-MM-DD` | Data inicial normalizada em ISO-8601 estrito. |
| `data_fim_calculada_iso` | `string` | `YYYY-MM-DD` | Data final calculada respeitando último dia válido do mês destino. |
| `vigencia_meses` | `integer` | `ge=1` | Quantidade de meses considerada. |
| `dias_corridos_totais` | `integer` | `ge=1` | Diferença exata `(data_fim - data_inicio).days`. |
| `aviso_previo_dias` | `integer` | `ge=0` | Aviso prévio informado. |
| `vigencia_formatada` | `string` | — | Texto resumo formatado (`"De ... a ... (X meses / Y dias)"`). |
| `data_fallback_aplicado` | `boolean` | — | `true` somente se a data original for ilegível e aplicar default `2026-01-15`. |

### 2.3. Exemplo Verificado (Entrada / Saída / Erro)
- **Entrada MCP:**
  ```json
  {
    "dados": {
      "data_inicio_str": "1º de setembro de 2026",
      "meses_vigencia": 6,
      "dias_aviso_previo": 30
    }
  }
  ```
- **Saída MCP (`structuredContent`):**
  ```json
  {
    "data_inicio_iso": "2026-09-01",
    "data_fim_calculada_iso": "2027-03-01",
    "vigencia_meses": 6,
    "dias_corridos_totais": 181,
    "aviso_previo_dias": 30,
    "vigencia_formatada": "De 2026-09-01 a 2027-03-01 (6 meses / 181 dias)",
    "data_fallback_aplicado": false
  }
  ```
- **Rejeição de Entrada Inválida:** `meses_vigencia = 0` retorna erro de validação (`is_error=True`, `type=greater_than_equal`).

---

## 3. Contrato Formal: `extrair_e_validar_tabela_financeira`

Audita a consistência aritmética do parcelamento financeiro contratual e emite resumo monetário formatado no padrão brasileiro (`PT-BR`).

### 3.1. Schema de Entrada (`ValidarTabelaFinanceiraInput`)

| Campo | Tipo | Obrigatório | Padrão | Restrições Pydantic v2 | Descrição |
| :--- | :--- | :---: | :---: | :--- | :--- |
| `valor_total` | `number (float)` | Sim | — | `gt=0.0` | Valor global do contrato em Reais (`> 0`). |
| `parcelas_qtd` | `integer` | Sim | — | `ge=1` | Quantidade total de parcelas (`>= 1`). |
| `valor_parcela` | `number (float)` | Sim | — | `gt=0.0` | Valor unitário de cada parcela em Reais (`> 0`). |
| `periodicidade` | `string` | Não | `"mensal"` | `min_length=2` | Periodicidade do pagamento (`mensal`, `trimestral`, `por_etapa`). |

### 3.2. Schema de Saída (`ValidarTabelaFinanceiraOutput`)

| Campo | Tipo | Restrições | Descrição |
| :--- | :--- | :--- | :--- |
| `moeda` | `string` | — | `"BRL"`. |
| `valor_total_brl` | `number (float)` | `gt=0.0` | Valor global arredondado para 2 casas decimais. |
| `parcelas_quantidade` | `integer` | `ge=1` | Quantidade de parcelas validada. |
| `valor_parcela_brl` | `number (float)` | `gt=0.0` | Valor unitário arredondado para 2 casas decimais. |
| `periodicidade` | `string` | — | Periodicidade normalizada em minúsculas (`.strip().lower()`). |
| `soma_parcelas_calculada` | `number (float)` | `gt=0.0` | Resultado de `round(parcelas_qtd * valor_parcela, 2)`. |
| `soma_consistente` | `boolean` | — | `true` quando `|valor_total_brl - soma_parcelas_calculada| <= 0.05`. |
| `discrepancia_centavos` | `integer` | `ge=0` | Diferença absoluta em centavos inteiros exatos. |
| `cronograma_resumo` | `string` | — | Resumo monetário em PT-BR (`"12 parcelas de R$ 10.000,00 (mensal)"`). |

### 3.3. Exemplo Verificado (Entrada / Saída / Erro)
- **Entrada MCP:** `{ "dados": { "valor_total": 120000.0, "parcelas_qtd": 12, "valor_parcela": 10000.0, "periodicidade": "MENSAL" } }`
- **Saída MCP:**
  ```json
  {
    "moeda": "BRL",
    "valor_total_brl": 120000.0,
    "parcelas_quantidade": 12,
    "valor_parcela_brl": 10000.0,
    "periodicidade": "mensal",
    "soma_parcelas_calculada": 120000.0,
    "soma_consistente": true,
    "discrepancia_centavos": 0,
    "cronograma_resumo": "12 parcelas de R$ 10.000,00 (mensal)"
  }
  ```
- **Rejeição de Entrada Inválida:** `valor_total = -50.0` retorna erro de validação (`is_error=True`, `type=greater_than`).

---

## 4. Contrato Formal: `consultar_cadastro_fornecedor`

Consulta o banco relacional corporativo `cadastro_fornecedores` (SQLite) para retornar situação cadastral, score de compliance, limite de alçada e restrições jurídicas (com saída textual livre sanitizada via `sanitizar_texto_tool_output`).

### 4.1. Schema de Entrada (`ConsultarFornecedorInput`)

| Campo | Tipo | Obrigatório | Restrições Pydantic v2 | Descrição |
| :--- | :--- | :---: | :--- | :--- |
| `cnpj_cpf` | `string` | Sim | `min_length=11` + `@field_validator("validar_cnpj_cpf")` | CNPJ (`14` dígitos) ou CPF (`11` dígitos), pontuado ou somente dígitos. |

### 4.2. Schema de Saída (`ConsultarFornecedorOutput`)

| Campo | Tipo | Restrições | Descrição |
| :--- | :--- | :--- | :--- |
| `encontrado` | `boolean` | — | `true` se localizado em `cadastro_fornecedores`; `false` caso contrário. |
| `cnpj` | `string` | — | CNPJ/CPF consultado ou formatado conforme banco. |
| `razao_social` | `string \| null` | Padrão `null` | Razão social oficial homologada. |
| `nome_fantasia` | `string \| null` | Padrão `null` | Nome fantasia cadastrado. |
| `situacao_cadastral` | `string \| null` | Padrão `null` | Ex.: `ATIVA`, `SUSPENSA`. |
| `score_compliance` | `number \| null` | `ge=0.0, le=100.0` | Score histórico corporativo. |
| `limite_alcada_brl` | `number \| null` | `ge=0.0` | Limite financeiro homologado para o fornecedor em BRL. |
| `categoria_risco` | `string \| null` | Padrão `null` | `BAIXO`, `MEDIO` ou `ALTO`. |
| `data_homologacao` | `string \| null` | Padrão `null` | Data de homologação (`YYYY-MM-DD`). |
| `restricoes_juridicas` | `string \| null` | Padrão `null` | Apontamentos CEIS/CNJ sanitizados contra injeção indireta. |
| `mensagem` | `string \| null` | Padrão `null` | Mensagem informativa quando `encontrado == false`. |

### 4.3. Exemplo Verificado (Entrada / Saída / Erro)
- **Entrada MCP:** `{ "dados": { "cnpj_cpf": "98.765.432/0001-10" } }`
- **Saída MCP (`encontrado=true`):**
  ```json
  {
    "encontrado": true,
    "cnpj": "98.765.432/0001-10",
    "razao_social": "Alfa Consultoria em IA S.A.",
    "nome_fantasia": "Alfa IA",
    "situacao_cadastral": "ATIVA",
    "score_compliance": 88.5,
    "limite_alcada_brl": 150000.0,
    "categoria_risco": "MEDIO",
    "data_homologacao": "2024-05-10",
    "restricoes_juridicas": "Histórico de renegociação de multa rescisória em aditivo prévio (2025). Homologada com ressalva contratual.",
    "mensagem": null
  }
  ```
- **Rejeição de Entrada Inválida:** `cnpj_cpf = "12.345.678/00"` (10 dígitos) falha no `@field_validator` (`type=value_error`).

---

## 5. Contrato Formal (RAG Interno): `buscar_precedentes_contratuais_rag`

Ferramenta `@function_tool` definida em [`memoria_rag.py`](./memoria_rag.py) para recuperação semântica de precedentes e aditivos contratuais armazenados em `rag_documentos`:

- **Entrada:** `query: str` — termos ou pergunta jurídica em português.
- **Saída:** string JSON representando lista com até `top_k=2` documentos ordenados por `score_similaridade` (`documento_id`, `titulo`, `conteudo`, `categoria`, `metadados`, `score_similaridade`), usando `text-embedding-3-small` ou fallback vetorial determinístico SHA-256.
