# Contrato de Integração MCP (Model Context Protocol) — TP5

**Projeto:** Sistema Multi-Agente de Análise e Auditoria de Contratos  
**Versão:** TP5  
**Protocolo:** Model Context Protocol (`mcp 2.3.0` + `fastmcp 4.2.4` + Pydantic v2)  

---

## 1. Visão Geral da Arquitetura Dual (REST Assíncrono + MCP)

Sem romper o desacoplamento entre microsserviços, cada agente expõe suas capacidades determinísticas por dois planos complementares:

1. **Plano de Orquestração HTTP Assíncrona (`main.py` — FastAPI):**
   - Portas `8001` (Agente 1) e `8002` (Agente 2) via `POST /run` (`202 Accepted`) e `GET /status/{task_id}`.
   - `GET /health` agora publica metadados de descoberta do servidor MCP correspondente (`mcp_server`).
2. **Plano de Ferramentas Padronizadas (`mcp_server.py` — FastMCP):**
   - Servidores independentes implementados com `@mcp.tool()` e validação estrita de entrada e saída via **Pydantic v2** (`strict_input_validation=True`).
   - O **Agente 1** (`agent1/mcp_server.py`) importa exclusivamente funções de `agent1/tools.py`.
   - O **Agente 2** (`agent2/mcp_server.py`) importa exclusivamente módulos de `agent2/tools.py` e `agent2/models.py`.
   - Zero dependência cruzada em código entre `agent1/` e `agent2/`.

### Política de Transporte e Isolamento de Stream (`stdio` vs. `streamable-http`)

| Aspecto | Configuração Adotada | Justificativa Técnica |
| :--- | :--- | :--- |
| **Transporte Padrão (`stdio`)** | `python mcp_server.py --transport stdio` (`show_banner=False`) | Protocolo nativo para clientes locais (Claude Code, Antigravity IDE e CLI) sobre pipes JSON-RPC. |
| **Transporte HTTP (`streamable-http`)** | `python mcp_server.py --transport streamable-http --host 127.0.0.1 --port 8011\|8012` (rota `/mcp`) | Permite consumo por clientes remotos, containers Docker ou nós `MCP Client` no n8n. |
| **Redirecionamento `stdout -> stderr`** | `contextlib.redirect_stdout(sys.stderr)` envolvendo imports e todas as funções `*_fn` | Preserva `stdout` exclusivo para mensagens JSON-RPC do MCP, enquanto logs `[EXECUÇÃO DE TOOL]` continuam visíveis em `stderr`. |
| **Encoding UTF-8 no Windows** | `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8` | Garante serialização sem falhas CP1252 em acentos e ordinais PT-BR (ex.: `"1º de setembro de 2026"`). |

---

## 2. Servidor MCP do Agente 1 (`agent1/mcp_server.py`)

- **Nome MCP (`FastMCP`):** `agente1-extracao-contratos`
- **Arquivo de Descoberta:** [`../agent1/.mcp.json`](../agent1/.mcp.json)
- **Porta HTTP padrão (`streamable-http`):** `8011` (`http://127.0.0.1:8011/mcp`)

### 2.1. Ferramentas Expostas (`@mcp.tool()`)

| Tool MCP | Função Base Reutilizada | Schema de Entrada (Pydantic v2) | Schema de Saída (Pydantic v2) |
| :--- | :--- | :--- | :--- |
| `normalizar_prazos_e_datas` | `agent1/tools.py:normalizar_prazos_e_datas_fn` | `NormalizarPrazosInput` | `NormalizarPrazosOutput` |
| `extrair_e_validar_tabela_financeira` | `agent1/tools.py:extrair_e_validar_tabela_financeira_fn` | `ValidarTabelaFinanceiraInput` | `ValidarTabelaFinanceiraOutput` |
| `consultar_cadastro_fornecedor` | `agent1/tools.py:consultar_cadastro_fornecedor_fn` | `ConsultarFornecedorInput` | `ConsultarFornecedorOutput` |

### 2.2. Contratos de Entrada e Saída do Agente 1

> **Nota sobre invocação FastMCP:** Cada ferramenta recebe o parâmetro nomeado `dados` correspondendo ao modelo Pydantic de entrada e retorna saída estruturada (`structuredContent` + texto JSON) validada pelo modelo de saída (`outputSchema`).

#### Tool `normalizar_prazos_e_datas`
- **`NormalizarPrazosInput`:**
  - `data_inicio_str: str` (`min_length=6`) — aceita `DD/MM/AAAA`, `YYYY-MM-DD`, timestamps ISO ou extenso PT-BR (com ordinal `1º`, `1ª`, `1.`).
  - `meses_vigencia: int` (`ge=1`, `le=600`).
  - `dias_aviso_previo: int = 30` (`ge=0`, `le=365`).
- **`NormalizarPrazosOutput`:**
  - `data_inicio_iso`, `data_fim_calculada_iso` (`YYYY-MM-DD`), `vigencia_meses`, `dias_corridos_totais` (`ge=1`), `aviso_previo_dias`, `vigencia_formatada`, `data_fallback_aplicado: bool`.
- **Exemplo de chamada:**
  ```json
  {
    "dados": {
      "data_inicio_str": "1º de setembro de 2026",
      "meses_vigencia": 6,
      "dias_aviso_previo": 30
    }
  }
  ```
- **Exemplo de saída:**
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

#### Tool `extrair_e_validar_tabela_financeira`
- **`ValidarTabelaFinanceiraInput`:**
  - `valor_total: float` (`gt=0.0`), `parcelas_qtd: int` (`ge=1`), `valor_parcela: float` (`gt=0.0`), `periodicidade: str = "mensal"` (`min_length=2`).
- **`ValidarTabelaFinanceiraOutput`:**
  - `moeda`, `valor_total_brl`, `parcelas_quantidade`, `valor_parcela_brl`, `periodicidade`, `soma_parcelas_calculada`, `soma_consistente`, `discrepancia_centavos: int` (`ge=0`), `cronograma_resumo` (`"12 parcelas de R$ 10.000,00 (mensal)"`).

#### Tool `consultar_cadastro_fornecedor`
- **`ConsultarFornecedorInput`:**
  - `cnpj_cpf: str` (`min_length=11`) + `@field_validator("cnpj_cpf")` exigindo exatamente **11 dígitos (CPF)** ou **14 dígitos (CNPJ)** após remoção de pontuação.
- **`ConsultarFornecedorOutput`:**
  - `encontrado: bool`, `cnpj`, `razao_social`, `nome_fantasia`, `situacao_cadastral`, `score_compliance` (`0..100`), `limite_alcada_brl` (`>= 0`), `categoria_risco`, `data_homologacao`, `restricoes_juridicas`, `mensagem`.

---

## 3. Servidor MCP do Agente 2 (`agent2/mcp_server.py`)

- **Nome MCP (`FastMCP`):** `agente2-compliance-risco`
- **Arquivo de Descoberta:** [`../agent2/.mcp.json`](../agent2/.mcp.json)
- **Porta HTTP padrão (`streamable-http`):** `8012` (`http://127.0.0.1:8012/mcp`)

### 3.1. Ferramentas Expostas (`@mcp.tool()`)

| Tool MCP | Função Base Reutilizada | Schema de Entrada | Schema de Saída |
| :--- | :--- | :--- | :--- |
| `auditar_parametros_contratuais` | `agent2/tools.py:auditar_parametros_contratuais_fn` | `AuditarParametrosInput` | `AuditarParametrosOutput` |
| `consultar_politica_compliance` | `agent2/tools.py:consultar_base_regras_negocio_fn` | *(sem argumentos)* | `PoliticaComplianceOutput` |

### 3.2. Contratos de Entrada e Saída do Agente 2

#### Tool `auditar_parametros_contratuais`
- **`AuditarParametrosInput`:**
  - `valor_total_brl: float` (`ge=0.0`)
  - `vigencia_meses: int` (`ge=1`, `le=600`)
  - `aviso_previo_dias: int` (`ge=0`, `le=365`)
  - `percentual_multa: float` (`ge=0.0`, `le=100.0`)
  - `situacao_fornecedor: str = "ATIVA"` (normalizado em maiúsculas)
  - `score_compliance_fornecedor: float = 90.0` (`ge=0.0`, `le=100.0`)
  - `limite_alcada_fornecedor_brl: Optional[float] = None` (`gt=0.0` quando informado)
- **`AuditarParametrosOutput`:**
  - `politica_aplicada` (`"POL-COMPLIANCE-2026-V2"`), `total_verificacoes`, `itens_conformes`, `itens_alerta`, `itens_nao_conformes`, `score_calculado`, `risco_geral_sugerido` (`NivelRisco`), `achados: List[ItemAuditoria]`.
  - `@model_validator` assegura invariante quantitativa (`itens_conformes + itens_alerta + itens_nao_conformes == total_verificacoes == len(achados)` e correspondência exata com `achados[i].status`).
- **Exemplo de chamada:**
  ```json
  {
    "dados": {
      "valor_total_brl": 120000.0,
      "vigencia_meses": 12,
      "aviso_previo_dias": 30,
      "percentual_multa": 20.0,
      "situacao_fornecedor": "ATIVA",
      "score_compliance_fornecedor": 88.5
    }
  }
  ```

#### Tool `consultar_politica_compliance`
- Não recebe argumentos.
- Retorna `PoliticaComplianceOutput` com os 8 parâmetros normativos vigentes da política `POL-COMPLIANCE-2026-V2`.

---

## 4. Como Conectar Clientes MCP aos Servidores

### 4.1. Claude Code / Antigravity IDE (`.mcp.json` por Agente)

Cada microsserviço mantém seu próprio `.mcp.json` isolado para evitar exposição cruzada dentro da sessão do agente:

- [`../agent1/.mcp.json`](../agent1/.mcp.json):
  ```json
  {
    "mcpServers": {
      "agente1-extracao": {
        "command": "python",
        "args": ["mcp_server.py"],
        "env": {
          "PYTHONUTF8": "1",
          "PYTHONIOENCODING": "utf-8"
        }
      }
    }
  }
  ```
- [`../agent2/.mcp.json`](../agent2/.mcp.json):
  ```json
  {
    "mcpServers": {
      "agente2-compliance": {
        "command": "python",
        "args": ["mcp_server.py"],
        "env": {
          "PYTHONUTF8": "1",
          "PYTHONIOENCODING": "utf-8"
        }
      }
    }
  }
  ```

### 4.2. Cliente Python Oficial (`mcp.ClientSession` via `stdio`)

```python
import asyncio, os, sys
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

async def consultar_auditoria():
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    params = StdioServerParameters(
        command=sys.executable,
        args=["agent2/mcp_server.py", "--transport", "stdio"],
        env=env,
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            res = await session.call_tool(
                "consultar_politica_compliance",
                {},
            )
            print(res.structured_content)

asyncio.run(consultar_auditoria())
```

### 4.3. Integração Remota / n8n MCP Client (`streamable-http`)

Suba os servidores MCP em modo HTTP em terminais separados:

```powershell
# Agente 1 (porta HTTP MCP 8011)
.\.venv\Scripts\python.exe agent1/mcp_server.py --transport streamable-http --host 127.0.0.1 --port 8011

# Agente 2 (porta HTTP MCP 8012)
.\.venv\Scripts\python.exe agent2/mcp_server.py --transport streamable-http --host 127.0.0.1 --port 8012
```

No nó **MCP Client Tool** do n8n (ou cliente FastMCP HTTP), configure:
- **Transport:** `HTTP Streamable`
- **SSE/HTTP Endpoint:** `http://host.docker.internal:8011/mcp` (Agente 1) ou `http://host.docker.internal:8012/mcp` (Agente 2)

---

## 5. Suítes Automatizadas e Evidência de Execução

- [`../agent1/test_mcp_server.py`](../agent1/test_mcp_server.py): valida handshake `initialize()`, `list_tools()`, `inputSchema`/`outputSchema`, execuções reais e rejeições Pydantic para o Agente 1 sobre `stdio`.
- [`../agent2/test_mcp_server.py`](../agent2/test_mcp_server.py): valida handshake, política vigente, auditorias de 5 e 6 regras (incluindo cenário conforme e crítico) e rejeições Pydantic para o Agente 2 sobre `stdio`.
- [`../scripts/gerar_evidencia_mcp_tp5.py`](../scripts/gerar_evidencia_mcp_tp5.py): executa ambas as suítes `stdio`, realiza smoke test real via `streamable-http` na porta `8012` e salva a evidência em [`../evaluation/evidencia_mcp_servers_tp5.json`](../evaluation/evidencia_mcp_servers_tp5.json).
