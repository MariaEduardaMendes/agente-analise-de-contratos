"""
Suite de Testes de Integracao do Servidor MCP do Agente 1 (Extrator de Contratos).

Conecta ao subprocesso real `agent1/mcp_server.py` usando o protocolo MCP oficial sobre stdio
(`mcp.client.stdio.stdio_client` + `mcp.ClientSession`) e valida:
1. Handshake `initialize()` e descoberta de ferramentas via `list_tools()`.
2. Presenca de schemas JSON (input e output) gerados a partir do Pydantic v2.
3. Invocacao real de todas as 3 tools (`normalizar_prazos_e_datas`,
   `extrair_e_validar_tabela_financeira`, `consultar_cadastro_fornecedor`) com casos validos e de borda.
4. Rejeicao formal pelo servidor MCP para entradas que violam restricoes Pydantic.
5. Revalidacao estrita dos payloads retornados contra os schemas `NormalizarPrazosOutput`,
   `ValidarTabelaFinanceiraOutput` e `ConsultarFornecedorOutput`.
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

from mcp_server import (
    ConsultarFornecedorOutput,
    NormalizarPrazosOutput,
    ValidarTabelaFinanceiraOutput,
)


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


async def executar_suite_mcp_agente1() -> Dict[str, Any]:
    """Executa todos os testes do servidor MCP do Agente 1 e retorna relatorio estruturado."""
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
        "servidor": "agente1-extracao-contratos",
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
                "name": getattr(srv_info, "name", "agente1-extracao-contratos"),
                "version": getattr(srv_info, "version", None),
            }

            tools_res = await session.list_tools()
            tools_by_name = {t.name: t for t in tools_res.tools}
            esperadas = {
                "normalizar_prazos_e_datas",
                "extrair_e_validar_tabela_financeira",
                "consultar_cadastro_fornecedor",
            }
            assert esperadas.issubset(tools_by_name.keys()), (
                f"Tools esperadas ausentes: {esperadas - set(tools_by_name.keys())}"
            )

            for nome in sorted(esperadas):
                tool_obj = tools_by_name[nome]
                in_schema = _campo_mcp(tool_obj, "input_schema", "inputSchema")
                out_schema = _campo_mcp(tool_obj, "output_schema", "outputSchema")
                assert in_schema and "properties" in in_schema, f"input_schema ausente para {nome}"
                assert out_schema and "properties" in out_schema, f"output_schema ausente para {nome}"
                evidencia["tools_descobertas"].append(
                    {
                        "name": nome,
                        "description": tool_obj.description,
                        "inputSchema": in_schema,
                        "outputSchema": out_schema,
                    }
                )

            # 1. normalizar_prazos_e_datas (data por extenso PT-BR com ordinal + 31/01 em fevereiro)
            res_dt_pt = await session.call_tool(
                "normalizar_prazos_e_datas",
                {
                    "dados": {
                        "data_inicio_str": "1º de setembro de 2026",
                        "meses_vigencia": 6,
                        "dias_aviso_previo": 30,
                    }
                },
            )
            assert not bool(_campo_mcp(res_dt_pt, "is_error", "isError", False))
            out_dt_pt = NormalizarPrazosOutput.model_validate(_extrair_payload_call_tool(res_dt_pt))
            assert out_dt_pt.data_inicio_iso == "2026-09-01"
            assert out_dt_pt.data_fim_calculada_iso == "2027-03-01"
            assert out_dt_pt.dias_corridos_totais == 181
            assert out_dt_pt.data_fallback_aplicado is False
            evidencia["casos_validos"]["normalizar_prazos_extenso_ptbr"] = out_dt_pt.model_dump()

            res_dt_fev = await session.call_tool(
                "normalizar_prazos_e_datas",
                {
                    "dados": {
                        "data_inicio_str": "31/01/2026",
                        "meses_vigencia": 1,
                        "dias_aviso_previo": 15,
                    }
                },
            )
            assert not bool(_campo_mcp(res_dt_fev, "is_error", "isError", False))
            out_dt_fev = NormalizarPrazosOutput.model_validate(_extrair_payload_call_tool(res_dt_fev))
            assert out_dt_fev.data_inicio_iso == "2026-01-31"
            assert out_dt_fev.data_fim_calculada_iso == "2026-02-28"
            assert out_dt_fev.dias_corridos_totais == 28
            assert out_dt_fev.data_fallback_aplicado is False
            evidencia["casos_validos"]["normalizar_prazos_fim_fevereiro"] = out_dt_fev.model_dump()

            # 2. extrair_e_validar_tabela_financeira (consistente e inconsistente)
            res_fin_ok = await session.call_tool(
                "extrair_e_validar_tabela_financeira",
                {
                    "dados": {
                        "valor_total": 120000.0,
                        "parcelas_qtd": 12,
                        "valor_parcela": 10000.0,
                        "periodicidade": "MENSAL",
                    }
                },
            )
            assert not bool(_campo_mcp(res_fin_ok, "is_error", "isError", False))
            out_fin_ok = ValidarTabelaFinanceiraOutput.model_validate(_extrair_payload_call_tool(res_fin_ok))
            assert out_fin_ok.soma_consistente is True
            assert out_fin_ok.discrepancia_centavos == 0
            assert out_fin_ok.cronograma_resumo == "12 parcelas de R$ 10.000,00 (mensal)"
            evidencia["casos_validos"]["tabela_financeira_consistente"] = out_fin_ok.model_dump()

            res_fin_div = await session.call_tool(
                "extrair_e_validar_tabela_financeira",
                {
                    "dados": {
                        "valor_total": 120000.0,
                        "parcelas_qtd": 12,
                        "valor_parcela": 9500.0,
                        "periodicidade": "mensal",
                    }
                },
            )
            assert not bool(_campo_mcp(res_fin_div, "is_error", "isError", False))
            out_fin_div = ValidarTabelaFinanceiraOutput.model_validate(_extrair_payload_call_tool(res_fin_div))
            assert out_fin_div.soma_consistente is False
            assert out_fin_div.discrepancia_centavos == 600000
            evidencia["casos_validos"]["tabela_financeira_inconsistente"] = out_fin_div.model_dump()

            # 3. consultar_cadastro_fornecedor (ativo, suspenso e inexistente)
            res_forn_ativo = await session.call_tool(
                "consultar_cadastro_fornecedor",
                {"dados": {"cnpj_cpf": "98.765.432/0001-10"}},
            )
            assert not bool(_campo_mcp(res_forn_ativo, "is_error", "isError", False))
            out_forn_ativo = ConsultarFornecedorOutput.model_validate(_extrair_payload_call_tool(res_forn_ativo))
            assert out_forn_ativo.encontrado is True
            assert out_forn_ativo.situacao_cadastral == "ATIVA"
            assert out_forn_ativo.limite_alcada_brl == 150000.0
            evidencia["casos_validos"]["fornecedor_ativo"] = out_forn_ativo.model_dump()

            res_forn_susp = await session.call_tool(
                "consultar_cadastro_fornecedor",
                {"dados": {"cnpj_cpf": "99.888.777/0001-66"}},
            )
            assert not bool(_campo_mcp(res_forn_susp, "is_error", "isError", False))
            out_forn_susp = ConsultarFornecedorOutput.model_validate(_extrair_payload_call_tool(res_forn_susp))
            assert out_forn_susp.encontrado is True
            assert out_forn_susp.situacao_cadastral == "SUSPENSA"
            evidencia["casos_validos"]["fornecedor_suspenso"] = out_forn_susp.model_dump()

            res_forn_inex = await session.call_tool(
                "consultar_cadastro_fornecedor",
                {"dados": {"cnpj_cpf": "00.000.000/0001-00"}},
            )
            assert not bool(_campo_mcp(res_forn_inex, "is_error", "isError", False))
            out_forn_inex = ConsultarFornecedorOutput.model_validate(_extrair_payload_call_tool(res_forn_inex))
            assert out_forn_inex.encontrado is False
            evidencia["casos_validos"]["fornecedor_inexistente"] = out_forn_inex.model_dump()

            # 4. Casos invalidos que devem ser bloqueados pela validacao Pydantic no MCP
            chamadas_invalidas = [
                (
                    "normalizar_prazos_e_datas",
                    {"dados": {"data_inicio_str": "15/01/2026", "meses_vigencia": 0, "dias_aviso_previo": 30}},
                    "meses_vigencia=0",
                ),
                (
                    "extrair_e_validar_tabela_financeira",
                    {"dados": {"valor_total": -50.0, "parcelas_qtd": 1, "valor_parcela": 50.0}},
                    "valor_total=-50",
                ),
                (
                    "consultar_cadastro_fornecedor",
                    {"dados": {"cnpj_cpf": "12.345.678/00"}},
                    "cnpj_cpf='12.345.678/00' (10 digitos - field_validator)",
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
    print("TESTE DE INTEGRACAO MCP (stdio) - AGENTE 1 (Extracao de Contratos)")
    print("=" * 72)
    evidencia = asyncio.run(executar_suite_mcp_agente1())
    print(f"Tools validadas ({len(evidencia['tools_descobertas'])}): "
          f"{[t['name'] for t in evidencia['tools_descobertas']]}")
    print(f"Casos validos aprovados: {len(evidencia['casos_validos'])}")
    print(f"Entradas invalidas rejeitadas via Pydantic/MCP: {len(evidencia['casos_invalidos_rejeitados'])}")
    print("[SUCESSO] Todos os testes MCP do Agente 1 passaram sobre protocolo stdio!")


if __name__ == "__main__":
    main()
