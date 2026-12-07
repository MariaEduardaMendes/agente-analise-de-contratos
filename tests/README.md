# Suíte de Testes Regressivos e Verificações (TP5)

Esta pasta reúne a documentação formal dos **testes regressivos** executados sobre a arquitetura multi-agente completa no **TP5** (n8n `v2.47.7` + Agente 1 + Agente 2 + `Error Workflow`).

## Documento Principal

- 📄 **[`testes_regressivos_tp5.md`](./testes_regressivos_tp5.md)** — Pré-condições operacionais, payloads exatos de entrada, outputs esperados, outputs reais capturados no banco `database.sqlite` do n8n (`executionId 500, 504..507`, com caminho feliz `llm_ai_agent_n8n` e `Error Trigger`) e índice completo das suítes unitárias, MCP, de segurança OWASP e de consistência contratual.

## Resumo dos Cenários Regressivos (`4/4 PASS`)

| Cenário | Descrição | Execução n8n | Status |
| :---: | :--- | :---: | :---: |
| **`REG-01`** | Contrato acima da alçada gerencial (`120.000,00` BRL) + multa `20%` (`Alfa Consultoria`) | `executionId 500` (`llm_ai_agent_n8n`) | **PASS** |
| **`REG-02`** | Contrato conforme com data por extenso PT-BR (`"1º de março de 2026"`) e multa `8%` (`CloudCorp`) | `executionId 504` (`llm_ai_agent_n8n`) | **PASS** |
| **`REG-03`** | Contrato crítico com fornecedor `SUSPENSA` no CEIS (`FraudeTech`), multa `30%`, `36 meses` e aviso `15d` | `executionId 505` (`llm_ai_agent_n8n`) | **PASS** |
| **`REG-04`** | Falha de conexão no Agente 2 disparando automaticamente `Error Workflow` (`wfErrTp5Contratos01`) via `Error Trigger` | `506` → `507` (`ErrorTrigger`) | **PASS** |

## Artefatos Relacionados

- Script executável: [`../workflows/test_regressao_n8n_tp5.py`](../workflows/test_regressao_n8n_tp5.py)
- Evidência estruturada: [`../evaluation/evidencia_testes_regressivos_tp5.json`](../evaluation/evidencia_testes_regressivos_tp5.json)
- Rastreamento completo do motor n8n (`runData`): [`../workflows/evidencia_execucao_n8n_tp5.json`](../workflows/evidencia_execucao_n8n_tp5.json)
- Política de fallback e variáveis `$env`: [`../workflows/fallback_e_gestao_falhas.md`](../workflows/fallback_e_gestao_falhas.md)

```powershell
# Reproduzir os 4 testes regressivos reais no n8n local
.\.venv\Scripts\python.exe -u workflows/test_regressao_n8n_tp5.py
```
