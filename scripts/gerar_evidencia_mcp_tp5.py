"""
Gerador de Evidencia Real dos Servidores MCP dos Agentes 1 e 2 (TP5).

Executa:
1. Suite real MCP `stdio` do Agente 1 (`agent1/test_mcp_server.py`) em subprocesso isolado.
2. Suite real MCP `stdio` do Agente 2 (`agent2/test_mcp_server.py`) em subprocesso isolado.
3. Smoke test real sobre transporte HTTP (`streamable-http`) subindo temporariamente
   `agent2/mcp_server.py --transport streamable-http --host 127.0.0.1 --port 8012`,
   conectando via `fastmcp.Client("http://127.0.0.1:8012/mcp")` e encerrando o servidor no `finally`.
4. Grava o relatorio completo em `evaluation/evidencia_mcp_servers_tp5.json`.
"""

import asyncio
import importlib.metadata as meta
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from fastmcp import Client

ROOT_DIR = Path(__file__).resolve().parent.parent


def _executar_suite_isolada(agente_dir: str, funcao: str) -> Dict[str, Any]:
    """Executa a suite stdio do agente em subprocesso limpo e captura JSON estruturado."""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    codigo = (
        f"import asyncio, json, sys; sys.path.insert(0, r'{ROOT_DIR / agente_dir}'); "
        f"import test_mcp_server as t; "
        f"res = asyncio.run(t.{funcao}()); "
        f"print('__MCP_JSON__' + json.dumps(res, ensure_ascii=False))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", codigo],
        cwd=str(ROOT_DIR / agente_dir),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Falha ao executar suite MCP de {agente_dir} (rc={proc.returncode}):\n"
            f"STDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
        )

    for linha in reversed(proc.stdout.splitlines()):
        if linha.startswith("__MCP_JSON__"):
            return json.loads(linha[len("__MCP_JSON__") :])

    raise RuntimeError(
        f"Saida JSON nao encontrada na suite MCP de {agente_dir}:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    )


def _aguardar_porta_aberta(host: str, port: int, timeout_s: float = 20.0) -> None:
    """Aguarda a porta TCP aceitar conexoes antes de iniciar o cliente HTTP MCP."""
    prazo = time.monotonic() + timeout_s
    while time.monotonic() < prazo:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.25)
    raise TimeoutError(f"Servidor MCP HTTP nao abriu porta {host}:{port} em {timeout_s}s.")


async def _smoke_test_streamable_http_agente2(host: str = "127.0.0.1", port: int = 8012) -> Dict[str, Any]:
    """Sobe `agent2/mcp_server.py` em `streamable-http`, valida ferramentas e encerra no finally."""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    srv_proc = subprocess.Popen(
        [
            sys.executable,
            str(ROOT_DIR / "agent2" / "mcp_server.py"),
            "--transport",
            "streamable-http",
            "--host",
            host,
            "--port",
            str(port),
        ],
        cwd=str(ROOT_DIR / "agent2"),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )

    try:
        _aguardar_porta_aberta(host, port, timeout_s=25.0)
        url = f"http://{host}:{port}/mcp"
        async with Client(url) as client:
            tools = await client.list_tools()
            nomes_tools = sorted(t.name for t in tools)
            assert "auditar_parametros_contratuais" in nomes_tools
            assert "consultar_politica_compliance" in nomes_tools

            res_pol = await client.call_tool("consultar_politica_compliance", {})
            assert not res_pol.is_error
            pol_data = res_pol.structured_content or json.loads(res_pol.content[0].text)
            assert pol_data["politica_codigo"] == "POL-COMPLIANCE-2026-V2"

            res_aud = await client.call_tool(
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
            assert not res_aud.is_error
            aud_data = res_aud.structured_content or json.loads(res_aud.content[0].text)
            assert aud_data["score_calculado"] == 84.0
            assert aud_data["risco_geral_sugerido"] == "ALTO"

            return {
                "status": "PASS",
                "endpoint": url,
                "tools_descobertas": nomes_tools,
                "politica_retornada": pol_data,
                "auditoria_sample": {
                    "score_calculado": aud_data["score_calculado"],
                    "risco_geral_sugerido": aud_data["risco_geral_sugerido"],
                    "total_verificacoes": aud_data["total_verificacoes"],
                },
            }
    finally:
        if srv_proc.poll() is None:
            srv_proc.terminate()
            try:
                srv_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                srv_proc.kill()
                srv_proc.wait(timeout=5)


def main() -> None:
    print("=" * 72)
    print("GERACAO DE EVIDENCIA MCP (TP5) - PROTOCOLO REAL STDIO + STREAMABLE-HTTP")
    print("=" * 72)

    evidencia_a1 = _executar_suite_isolada("agent1", "executar_suite_mcp_agente1")
    print(f"[OK] Agente 1 stdio validado ({len(evidencia_a1['tools_descobertas'])} tools).")

    evidencia_a2 = _executar_suite_isolada("agent2", "executar_suite_mcp_agente2")
    print(f"[OK] Agente 2 stdio validado ({len(evidencia_a2['tools_descobertas'])} tools).")

    smoke_http = asyncio.run(_smoke_test_streamable_http_agente2(host="127.0.0.1", port=8012))
    print(f"[OK] Agente 2 streamable-http validado em {smoke_http['endpoint']}.")

    relatorio = {
        "gerado_em_utc": datetime.now(timezone.utc).isoformat(),
        "etapa": "TP5 - Servidor MCP com FastMCP e Schemas Pydantic v2",
        "ambiente": {
            "python": sys.version.split()[0],
            "fastmcp": meta.version("fastmcp"),
            "mcp": meta.version("mcp"),
            "pydantic": meta.version("pydantic"),
        },
        "servidores_stdio": {
            "agent1": evidencia_a1,
            "agent2": evidencia_a2,
        },
        "smoke_test_streamable_http": smoke_http,
        "resumo": {
            "total_servidores": 2,
            "total_tools_mcp": (
                len(evidencia_a1["tools_descobertas"]) + len(evidencia_a2["tools_descobertas"])
            ),
            "total_casos_validos_stdio": (
                len(evidencia_a1["casos_validos"]) + len(evidencia_a2["casos_validos"])
            ),
            "total_rejeicoes_pydantic_mcp": (
                len(evidencia_a1["casos_invalidos_rejeitados"])
                + len(evidencia_a2["casos_invalidos_rejeitados"])
            ),
            "streamable_http_status": smoke_http["status"],
        },
    }

    destino = ROOT_DIR / "evaluation" / "evidencia_mcp_servers_tp5.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(relatorio, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[SUCESSO] Evidencia gravada em: {destino}")


if __name__ == "__main__":
    main()
