"""
Servidor MCP (Model Context Protocol) do Agente 2 — Avaliador de Conformidade e Risco Contratual.

Expoe as ferramentas deterministicas de auditoria normativa (POL-COMPLIANCE-2026-V2) e consulta
aos parametros vigentes da politica corporativa de riscos utilizando FastMCP e schemas tipados em Pydantic v2.

Transportes suportados:
- stdio (padrao para clientes MCP locais como Claude Code, Antigravity IDE e CLI)
- streamable-http / sse (para integracao remota via HTTP, ex.: n8n MCP Client)

Observacao tecnica de protocolo:
Em transporte stdio, stdout e reservado exclusivamente para frames JSON-RPC do MCP.
Qualquer log diagnostico interno emitido por `tools.py` e redirecionado para `sys.stderr`.
"""

import argparse
import contextlib
import sys
from pathlib import Path
from typing import List, Optional

from fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, field_validator, model_validator

diretorio_atual = Path(__file__).resolve().parent
if str(diretorio_atual) not in sys.path:
    sys.path.insert(0, str(diretorio_atual))

with contextlib.redirect_stdout(sys.stderr):
    if __package__:
        from .models import ItemAuditoria, NivelRisco, StatusConformidade
        from .tools import auditar_parametros_contratuais_fn, consultar_base_regras_negocio_fn
    else:
        from models import ItemAuditoria, NivelRisco, StatusConformidade
        from tools import auditar_parametros_contratuais_fn, consultar_base_regras_negocio_fn


# ============================================================================
# Schemas Pydantic v2 de Entrada e Saida (Contrato Formal MCP)
# ============================================================================


class AuditarParametrosInput(BaseModel):
    """Parametros estruturados do contrato submetidos ao motor de compliance."""

    valor_total_brl: float = Field(
        ...,
        ge=0.0,
        description="Valor monetario global do contrato em Reais (BRL >= 0).",
    )
    vigencia_meses: int = Field(
        ...,
        ge=1,
        le=600,
        description="Prazo de vigencia contratual em meses inteiros (1 a 600).",
    )
    aviso_previo_dias: int = Field(
        ...,
        ge=0,
        le=365,
        description="Prazo estipulado de aviso previo para rescisao em dias corridos (0 a 365).",
    )
    percentual_multa: float = Field(
        ...,
        ge=0.0,
        le=100.0,
        description="Percentual de multa rescisoria sobre o contrato (0.0 a 100.0).",
    )
    situacao_fornecedor: str = Field(
        default="ATIVA",
        min_length=2,
        description="Situacao cadastral do fornecedor homologado (ex.: 'ATIVA', 'SUSPENSA', 'INAPTA').",
    )
    score_compliance_fornecedor: float = Field(
        default=90.0,
        ge=0.0,
        le=100.0,
        description="Score historico de compliance do fornecedor na fonte estruturada (0.0 a 100.0).",
    )
    limite_alcada_fornecedor_brl: Optional[float] = Field(
        default=None,
        gt=0.0,
        description="Limite financeiro de alcada aprovado no cadastro para o fornecedor (opcional, BRL > 0).",
    )

    @field_validator("situacao_fornecedor")
    @classmethod
    def normalizar_situacao(cls, v: str) -> str:
        return (v or "").strip().upper()


class AuditarParametrosOutput(BaseModel):
    """Diagnostico deterministico estruturado emitido contra a politica POL-COMPLIANCE-2026-V2."""

    politica_aplicada: str = Field(..., description="Codigo da politica corporativa aplicada na auditoria.")
    total_verificacoes: int = Field(..., ge=1, description="Quantidade total de regras verificadas.")
    itens_conformes: int = Field(..., ge=0, description="Quantidade de regras em conformidade.")
    itens_alerta: int = Field(..., ge=0, description="Quantidade de regras em estado ALERTA.")
    itens_nao_conformes: int = Field(..., ge=0, description="Quantidade de violacoes NAO_CONFORME.")
    score_calculado: float = Field(
        ...,
        ge=0.0,
        le=100.0,
        description="Score numerico ponderado de conformidade (0 a 100).",
    )
    risco_geral_sugerido: NivelRisco = Field(
        ...,
        description="Nivel de risco consolidado (BAIXO, MEDIO, ALTO ou CRITICO).",
    )
    achados: List[ItemAuditoria] = Field(
        ...,
        description="Lista discriminada dos achados normativos por regra auditada.",
    )

    @model_validator(mode="after")
    def validar_invariantes_auditoria(self) -> "AuditarParametrosOutput":
        soma = self.itens_conformes + self.itens_alerta + self.itens_nao_conformes
        if soma != self.total_verificacoes or len(self.achados) != self.total_verificacoes:
            raise ValueError(
                f"Inconsistencia na auditoria: soma={soma}, len(achados)={len(self.achados)}, "
                f"total_verificacoes={self.total_verificacoes}."
            )
        cnt_c = sum(1 for item in self.achados if item.status == StatusConformidade.CONFORME)
        cnt_a = sum(1 for item in self.achados if item.status == StatusConformidade.ALERTA)
        cnt_n = sum(1 for item in self.achados if item.status == StatusConformidade.NAO_CONFORME)
        if (cnt_c, cnt_a, cnt_n) != (self.itens_conformes, self.itens_alerta, self.itens_nao_conformes):
            raise ValueError("Contadores de status divergem dos achados retornados.")
        return self


class PoliticaComplianceOutput(BaseModel):
    """Parametros vigentes da politica corporativa de governanca e compliance contratual."""

    politica_codigo: str = Field(..., description="Identificador da revisao normativa vigente.")
    teto_multa_rescisoria_percentual: float = Field(..., ge=0.0, le=100.0)
    teto_multa_critico_percentual: float = Field(..., ge=0.0, le=100.0)
    aviso_previo_minimo_dias: int = Field(..., ge=0)
    teto_alcada_gerencia_brl: float = Field(..., gt=0.0)
    exige_aprovacao_diretoria_acima_brl: float = Field(..., gt=0.0)
    vigencia_maxima_sem_renovacao_meses: int = Field(..., ge=1)
    score_compliance_minimo_fornecedor: float = Field(..., ge=0.0, le=100.0)


# ============================================================================
# Instancia do Servidor FastMCP e Exposicao das Ferramentas
# ============================================================================

mcp = FastMCP(
    name="agente2-compliance-risco",
    instructions=(
        "Servidor MCP do Agente 2 (Avaliador de Conformidade e Risco Contratual). "
        "Expoe ferramentas deterministicas de auditoria contra a politica POL-COMPLIANCE-2026-V2 "
        "(vigencia maxima, 3 faixas de multa rescisoria, alcada gerencial, alcada do fornecedor, "
        "aviso previo minimo e regularidade cadastral)."
    ),
    strict_input_validation=True,
)


_ANNOTATIONS_READONLY = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)


@mcp.tool(
    name="auditar_parametros_contratuais",
    description=(
        "Executa auditoria deterministica de conformidade contra a politica POL-COMPLIANCE-2026-V2, "
        "avaliando vigencia (<=24m), 3 faixas de multa (<=10%, 10%-20%, >20% Art. 413 CC), "
        "alcada gerencial (R$ 100.000,00), alcada homologada do fornecedor, aviso previo (>=30d) e cadastro."
    ),
    annotations=_ANNOTATIONS_READONLY,
)
def auditar_parametros_contratuais(dados: AuditarParametrosInput) -> AuditarParametrosOutput:
    """Expoe a engine deterministica de compliance do Agente 2 via MCP."""
    with contextlib.redirect_stdout(sys.stderr):
        diagnostico = auditar_parametros_contratuais_fn(
            valor_total_brl=dados.valor_total_brl,
            vigencia_meses=dados.vigencia_meses,
            aviso_previo_dias=dados.aviso_previo_dias,
            percentual_multa=dados.percentual_multa,
            situacao_fornecedor=dados.situacao_fornecedor,
            score_compliance_fornecedor=dados.score_compliance_fornecedor,
            limite_alcada_fornecedor_brl=dados.limite_alcada_fornecedor_brl,
        )
    return AuditarParametrosOutput.model_validate(diagnostico)


@mcp.tool(
    name="consultar_politica_compliance",
    description=(
        "Retorna os limiares e parametros oficiais vigentes da politica corporativa de riscos "
        "(POL-COMPLIANCE-2026-V2) aplicados nas auditorias do Agente 2."
    ),
    annotations=_ANNOTATIONS_READONLY,
)
def consultar_politica_compliance() -> PoliticaComplianceOutput:
    """Expoe a consulta aos parametros vigentes de compliance via MCP."""
    with contextlib.redirect_stdout(sys.stderr):
        regras = consultar_base_regras_negocio_fn()
    return PoliticaComplianceOutput.model_validate(regras)


def main() -> None:
    """Ponto de entrada CLI para execucao em stdio (padrao) ou streamable-http."""
    parser = argparse.ArgumentParser(
        description="Servidor MCP (FastMCP) do Agente 2 - Avaliador de Conformidade e Risco"
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http", "sse"],
        default="stdio",
        help="Transporte MCP utilizado pelo servidor (padrao: stdio).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host de bind quando transport for streamable-http ou sse (padrao: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8012,
        help="Porta TCP quando transport for streamable-http ou sse (padrao: 8012).",
    )
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run(transport="stdio", show_banner=False)
    else:
        mcp.run(
            transport=args.transport,
            show_banner=False,
            host=args.host,
            port=args.port,
        )


if __name__ == "__main__":
    main()
