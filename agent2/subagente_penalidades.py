"""
Implementação do Subagente: Auditor de Cláusulas Penais (Agente 2)
Subagente com isolamento de contexto para auditoria e mitigação de multas rescisórias.
"""

import asyncio
import os
import sys
import json
import threading
from pathlib import Path
from dotenv import load_dotenv

root_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
load_dotenv(root_dir / ".env")

try:
    from agents import set_tracing_disabled
    set_tracing_disabled(True)
except Exception:
    pass

from openai import AsyncOpenAI
from agents import Agent, Runner, ModelSettings
from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel
from agents.agent_output import AgentOutputSchema

from tools import auditar_parametros_contratuais, auditar_parametros_contratuais_fn
from models import ItemAuditoria, StatusConformidade, NivelRisco

PROMPT_SUBAGENTE_PENALIDADES = """
Você é o Subagente Auditor de Cláusulas Penais e Rescisórias do Agente 2.
Seu contexto de avaliação é estritamente focado em penalidades contratuais e limitação de responsabilidade civil (POL-COMPLIANCE-2026-V2).

Faixas vigentes para multa rescisória:
- <= 10.0%: CONFORME / BAIXO
- 10.0% < multa <= 20.0%: ALERTA / MEDIO
- > 20.0%: NAO_CONFORME / ALTO (Art. 413 do Código Civil)

Sua responsabilidade:
1. Receber o percentual da multa rescisória e as condições de rescisão.
2. OBRIGATORIAMENTE invocar a ferramenta 'auditar_parametros_contratuais' para obter o diagnóstico técnico.
3. Emitir o objeto tipado 'ItemAuditoria' refletindo exatamente a classificação da regra 'Teto de Multa Rescisória' retornada pela ferramenta.
"""

def criar_subagente_penalidades() -> Agent:
    api_key = os.getenv("OPENAI_API_KEY")
    base_url = os.getenv("OPENAI_BASE_URL", "https://openrouter.ai/api/v1")
    model_name = os.getenv("OPENROUTER_MODEL", "nvidia/nemotron-3.5-lightning:free")
    client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=25.0, max_retries=1)
    model = OpenAIChatCompletionsModel(model=model_name, openai_client=client)

    return Agent(
        name="auditor-clausulas-penais",
        instructions=PROMPT_SUBAGENTE_PENALIDADES,
        tools=[auditar_parametros_contratuais],
        model_settings=ModelSettings(tool_choice="required"),
        output_type=AgentOutputSchema(ItemAuditoria, strict_json_schema=False),
        model=model
    )


_LOCK_SUBAGENTE = threading.Lock()


async def _executar_subagente_com_timeout(subagente: Agent, prompt: str, timeout_s: float = 40.0):
    """Executa subagente sob timeout rígido em loop assíncrono isolado por chamada."""
    return await asyncio.wait_for(Runner.run(subagente, prompt, max_turns=3), timeout=timeout_s)


def auditar_clausula_penal(percentual_multa: float, base_calculo: str = "saldo remanescente") -> ItemAuditoria:
    """Invoca o subagente especializado em penalidades, reusando a política oficial em fallback."""
    subagente = criar_subagente_penalidades()
    prompt_sub = (
        f"Avalie a conformidade da multa rescisória estipulada em {percentual_multa}% "
        f"calculada sobre '{base_calculo}'."
    )
    try:
        with _LOCK_SUBAGENTE:
            resultado = asyncio.run(_executar_subagente_com_timeout(subagente, prompt_sub, timeout_s=40.0))
        return resultado.final_output
    except Exception as exc:
        print(f"[SUBAGENTE PENALIDADES ALERTA] Fallback determinístico devido a ({type(exc).__name__}: {exc})")
        audit = auditar_parametros_contratuais_fn(
            valor_total_brl=50000.0,
            vigencia_meses=12,
            aviso_previo_dias=30,
            percentual_multa=percentual_multa,
        )
        achado_multa = next(
            a for a in audit["achados"] if a["regra"] == "Teto de Multa Rescisória"
        )
        return ItemAuditoria(
            regra=achado_multa["regra"],
            status=StatusConformidade(achado_multa["status"]),
            nivel_risco=NivelRisco(achado_multa["nivel_risco"]),
            descricao_analise=f"{achado_multa['descricao_analise']} (Base de cálculo: {base_calculo}).",
            fundamentacao=achado_multa["fundamentacao"],
        )

if __name__ == "__main__":
    print("=" * 80)
    print("TESTE DO SUBAGENTE AUDITOR DE PENALIDADES (ISOLAMENTO DE CONTEXTO)")
    print("=" * 80)
    item = auditar_clausula_penal(20.0, "saldo remanescente do contrato")
    print("\nResultado da Auditoria Especializada de Penalidade:")
    print(json.dumps(item.model_dump(), indent=2, ensure_ascii=False))
    print("\n[SUCESSO] Subagente operou com contexto isolado e emitiu ItemAuditoria tipado.")

