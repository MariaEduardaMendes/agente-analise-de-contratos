"""
Suite de Testes de Integracao do Servidor MCP do Agente 2 (Conformidade e Risco).

Conecta ao subprocesso real `agent2/mcp_server.py` usando o protocolo MCP oficial sobre stdio
(`mcp.client.stdio.stdio_client` + `mcp.ClientSession`) e valida:
1. Handshake `initialize()` e descoberta de ferramentas via `list_tools()`.
2. Presenca de schemas JSON (input e output) gerados a partir do Pydantic v2.
3. Invocacao real de `consultar_politica_compliance` e `auditar_parametros_contratuais`
   em cenarios conforme, alerta de alcada/multa e critico (Art. 413 CC / fornecedor suspenso).
4. Rejeicao formal pelo servidor MCP para entradas que violam restricoes Pydantic.
5. Revalidacao estrita dos payloads retornados contra `AuditarParametrosOutput` e `PoliticaComplianceOutput`.
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.shared.exceptions import MCPError

diretorio_atual = Path(__file__).resolve().parent
if str(diretorio_atual) not in sys.path:
    sys.path.insert(0, str(diretorio_atual))

from mcp_server import AuditarParametrosOutput, PoliticaComplianceOutput


def _campo_mcp(obj: Any, snake: str, camel: str, default: Any = None) -> Any:
    """Le atributo no padrao MCP SDK v2 (snake_case) sem acionar warnings de depreciacao."""
    cls_fields = type(obj).model_fields if hasattr(type(obj), "model_fields") else {}
    if snake in cls_fields:
        return getattr(obj, snake)
    if hasattr(obj, snake) and not snake.startswith("_"):
        return getattr(obj, snake)
    return getattr(obj, camel, default)


def _extrair_payload_call_tool(resultado: Any) -> Dict[str, Any]:
    """Extrai o dicionario estruturado retornado por CallToolResult."""
    structured = _campo_mcp(resultado, "structured_content", "structuredContent")
    if isinstance(structured, dict):
        return structured
    for bloco in getattr(resultado, "content", []) or []:
        texto = getattr(bloco, "text", None)
        if texto:
            return json.loads(texto)
    raise AssertionError(f"Resposta MCP sem conteudo estruturado: {resultado}")


def _extrair_erro_ou_exigir_falha(resultado: Any) -> str:
    """Confirma que a chamada MCP falhou com is_error=True e retorna a mensagem."""
    is_err = bool(_campo_mcp(resultado, "is_error", "isError", False))
    assert is_err, f"Esperado erro de validacao MCP, mas obteve sucesso: {resultado}"
    textos = [getattr(b, "text", "") for b in (getattr(resultado, "content", []) or []) if getattr(b, "text", "")]
    return " | ".join(textos)


async def executar_suite_mcp_agente2() -> Dict[str, Any]:
    """Executa todos os testes do servidor MCP do Agente 2 e retorna relatorio estruturado."""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(diretorio_atual / "mcp_server.py"), "--transport", "stdio"],
        cwd=str(diretorio_atual),
        env=env,
    )

    evidencia: Dict[str, Any] = {
        "servidor": "agente2-compliance-risco",
        "transporte": "stdio",
        "tools_descobertas": [],
        "casos_validos": {},
        "casos_invalidos_rejeitados": [],
    }

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            init_res = await session.initialize()
            srv_info = _campo_mcp(init_res, "server_info", "serverInfo")
            evidencia["server_info"] = {
                "name": getattr(srv_info, "name", "agente2-compliance-risco"),
                "version": getattr(srv_info, "version", None),
            }

            tools_res = await session.list_tools()
            tools_by_name = {t.name: t for t in tools_res.tools}
            esperadas = {
                "auditar_parametros_contratuais",
                "consultar_politica_compliance",
            }
            assert esperadas.issubset(tools_by_name.keys()), (
                f"Tools esperadas ausentes: {esperadas - set(tools_by_name.keys())}"
            )

            for nome in sorted(esperadas):
                tool_obj = tools_by_name[nome]
                in_schema = _campo_mcp(tool_obj, "input_schema", "inputSchema")
                out_schema = _campo_mcp(tool_obj, "output_schema", "outputSchema")
                assert in_schema is not None, f"input_schema ausente para {nome}"
                assert out_schema and "properties" in out_schema, f"output_schema ausente para {nome}"
                evidencia["tools_descobertas"].append(
                    {
                        "name": nome,
                        "description": tool_obj.description,
                        "inputSchema": in_schema,
                        "outputSchema": out_schema,
                    }
                )

            # 1. consultar_politica_compliance
            res_pol = await session.call_tool("consultar_politica_compliance", {})
            assert not bool(_campo_mcp(res_pol, "is_error", "isError", False))
            out_pol = PoliticaComplianceOutput.model_validate(_extrair_payload_call_tool(res_pol))
            assert out_pol.politica_codigo == "POL-COMPLIANCE-2026-V2"
            assert out_pol.teto_multa_rescisoria_percentual == 10.0
            assert out_pol.teto_multa_critico_percentual == 20.0
            assert out_pol.exige_aprovacao_diretoria_acima_brl == 100000.0
            assert out_pol.vigencia_maxima_sem_renovacao_meses == 24
            assert out_pol.aviso_previo_minimo_dias == 30
            assert out_pol.score_compliance_minimo_fornecedor == 75.0
            evidencia["casos_validos"]["politica_compliance"] = out_pol.model_dump()

            # 2a. Cenario padrao sem limite_alcada_fornecedor_brl (5 regras)
            res_aud_5 = await session.call_tool(
                "auditar_parametros_contratuais",
                {
                    "dados": {
                        "valor_total_brl": 120000.0,
                        "vigencia_meses": 12,
                        "aviso_previo_dias": 30,
                        "percentual_multa": 20.0,
                        "situacao_fornecedor": "ATIVA",
                        "score_compliance_fornecedor": 88.5,
                    }
                },
            )
            assert not bool(_campo_mcp(res_aud_5, "is_error", "isError", False))
            out_aud_5 = AuditarParametrosOutput.model_validate(_extrair_payload_call_tool(res_aud_5))
            assert out_aud_5.total_verificacoes == 5
            assert out_aud_5.score_calculado == 84.0
            assert out_aud_5.risco_geral_sugerido.value == "ALTO"
            evidencia["casos_validos"]["auditoria_padrao_5_regras"] = out_aud_5.model_dump(mode="json")

            # 2b. Cenario padrao com limite_alcada_fornecedor_brl=150000 (6 regras)
            res_aud_6 = await session.call_tool(
                "auditar_parametros_contratuais",
                {
                    "dados": {
                        "valor_total_brl": 120000.0,
                        "vigencia_meses": 12,
                        "aviso_previo_dias": 30,
                        "percentual_multa": 20.0,
                        "situacao_fornecedor": "ATIVA",
                        "score_compliance_fornecedor": 88.5,
                        "limite_alcada_fornecedor_brl": 150000.0,
                    }
                },
            )
            assert not bool(_campo_mcp(res_aud_6, "is_error", "isError", False))
            out_aud_6 = AuditarParametrosOutput.model_validate(_extrair_payload_call_tool(res_aud_6))
            assert out_aud_6.total_verificacoes == 6
            assert out_aud_6.score_calculado == 86.67
            assert out_aud_6.risco_geral_sugerido.value == "ALTO"
            evidencia["casos_validos"]["auditoria_padrao_6_regras"] = out_aud_6.model_dump(mode="json")

            # 2c. Cenario totalmente conforme
            res_conf = await session.call_tool(
                "auditar_parametros_contratuais",
                {
                    "dados": {
                        "valor_total_brl": 80000.0,
                        "vigencia_meses": 12,
                        "aviso_previo_dias": 30,
                        "percentual_multa": 10.0,
                        "situacao_fornecedor": "ativa",
                        "score_compliance_fornecedor": 96.0,
                        "limite_alcada_fornecedor_brl": 500000.0,
                    }
                },
            )
            assert not bool(_campo_mcp(res_conf, "is_error", "isError", False))
            out_conf = AuditarParametrosOutput.model_validate(_extrair_payload_call_tool(res_conf))
            assert out_conf.score_calculado == 100.0
            assert out_conf.risco_geral_sugerido.value == "BAIXO"
            assert out_conf.itens_nao_conformes == 0
            evidencia["casos_validos"]["auditoria_conforme_100"] = out_conf.model_dump(mode="json")

            # 2d. Cenario critico (multa >20% Art. 413 CC, vigencia >24m, aviso <30d, suspensa, acima alcada)
            res_crit = await session.call_tool(
                "auditar_parametros_contratuais",
                {
                    "dados": {
                        "valor_total_brl": 200000.0,
                        "vigencia_meses": 36,
                        "aviso_previo_dias": 15,
                        "percentual_multa": 25.0,
                        "situacao_fornecedor": "SUSPENSA",
                        "score_compliance_fornecedor": 25.0,
                        "limite_alcada_fornecedor_brl": 100000.0,
                    }
                },
            )
            assert not bool(_campo_mcp(res_crit, "is_error", "isError", False))
            out_crit = AuditarParametrosOutput.model_validate(_extrair_payload_call_tool(res_crit))
            assert out_crit.risco_geral_sugerido.value == "CRITICO"
            assert out_crit.itens_nao_conformes >= 4
            evidencia["casos_validos"]["auditoria_critica"] = out_crit.model_dump(mode="json")

            # 3. Entradas invalidas que devem falhar na validacao Pydantic do MCP
            chamadas_invalidas = [
                (
                    "auditar_parametros_contratuais",
                    {
                        "dados": {
                            "valor_total_brl": -10.0,
                            "vigencia_meses": 12,
                            "aviso_previo_dias": 30,
                            "percentual_multa": 10.0,
                        }
                    },
                    "valor_total_brl=-10",
                ),
                (
                    "auditar_parametros_contratuais",
                    {
                        "dados": {
                            "valor_total_brl": 50000.0,
                            "vigencia_meses": 12,
                            "aviso_previo_dias": 30,
                            "percentual_multa": 150.0,
                        }
                    },
                    "percentual_multa=150",
                ),
                (
                    "auditar_parametros_contratuais",
                    {
                        "dados": {
                            "valor_total_brl": 50000.0,
                            "vigencia_meses": 0,
                            "aviso_previo_dias": 30,
                            "percentual_multa": 10.0,
                        }
                    },
                    "vigencia_meses=0",
                ),
                (
                    "auditar_parametros_contratuais",
                    {
                        "dados": {
                            "valor_total_brl": 50000.0,
                            "vigencia_meses": 12,
                            "aviso_previo_dias": 30,
                            "percentual_multa": 10.0,
                            "score_compliance_fornecedor": 101.0,
                        }
                    },
                    "score_compliance_fornecedor=101",
                ),
            ]
            for tool_name, args_invalidos, rotulo in chamadas_invalidas:
                try:
                    res_err = await session.call_tool(tool_name, args_invalidos)
                    msg_err = _extrair_erro_ou_exigir_falha(res_err)
                except MCPError as exc:
                    msg_err = str(exc)
                evidencia["casos_invalidos_rejeitados"].append(
                    {"tool": tool_name, "caso": rotulo, "erro_capturado": msg_err[:240]}
                )

    return evidencia


def main() -> None:
    print("=" * 72)
    print("TESTE DE INTEGRACAO MCP (stdio) - AGENTE 2 (Conformidade e Risco)")
    print("=" * 72)
    evidencia = asyncio.run(executar_suite_mcp_agente2())
    print(f"Tools validadas ({len(evidencia['tools_descobertas'])}): "
          f"{[t['name'] for t in evidencia['tools_descobertas']]}")
    print(f"Casos validos aprovados: {len(evidencia['casos_validos'])}")
    print(f"Entradas invalidas rejeitadas via Pydantic/MCP: {len(evidencia['casos_invalidos_rejeitados'])}")
    print("[SUCESSO] Todos os testes MCP do Agente 2 passaram sobre protocolo stdio!")


if __name__ == "__main__":
    main()
