"""
Servidor MCP (Model Context Protocol) do Agente 1 — Extrator Enriquecido de Contratos.

Expoe as ferramentas deterministicas de extracao, normalizacao temporal, validacao financeira
e consulta ao cadastro relacional corporativo de fornecedores usando FastMCP com contratos
formais de entrada e saida tipados em Pydantic v2.

Transportes suportados:
- stdio (padrao para clientes MCP locais como Claude Code, Antigravity IDE e CLI)
- streamable-http / sse (para integracao remota via HTTP, ex.: n8n MCP Client)

Observacao tecnica de protocolo:
Em transporte stdio, stdout e reservado exclusivamente para frames JSON-RPC do MCP.
Qualquer log diagnostico interno das funcoes base de `tools.py` e `memoria_rag.py`
e redirecionado explicitamente para `sys.stderr`.
"""

import argparse
import contextlib
import json
import re
import sys
from pathlib import Path
from typing import Optional

from fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, field_validator

diretorio_atual = Path(__file__).resolve().parent
if str(diretorio_atual) not in sys.path:
    sys.path.insert(0, str(diretorio_atual))

with contextlib.redirect_stdout(sys.stderr):
    if __package__:
        from .seguranca import sanitizar_texto_tool_output
        from .tools import (
            consultar_cadastro_fornecedor_fn,
            extrair_e_validar_tabela_financeira_fn,
            normalizar_prazos_e_datas_fn,
        )
    else:
        from seguranca import sanitizar_texto_tool_output
        from tools import (
            consultar_cadastro_fornecedor_fn,
            extrair_e_validar_tabela_financeira_fn,
            normalizar_prazos_e_datas_fn,
        )


# ============================================================================
# Schemas Pydantic v2 de Entrada e Saida (Contrato Formal MCP)
# ============================================================================


class NormalizarPrazosInput(BaseModel):
    """Parametros de entrada para normalizacao de vigencia contratual."""

    data_inicio_str: str = Field(
        ...,
        min_length=6,
        description=(
            "Data de inicio contratual em DD/MM/AAAA, YYYY-MM-DD, timestamp ISO-8601 "
            "ou por extenso em portugues (ex.: '15/01/2026', '1º de setembro de 2026')."
        ),
    )
    meses_vigencia: int = Field(
        ...,
        ge=1,
        le=600,
        description="Duracao contratual em numero inteiro de meses (1 a 600).",
    )
    dias_aviso_previo: int = Field(
        default=30,
        ge=0,
        le=365,
        description="Prazo de aviso previo para rescisao em dias corridos (0 a 365).",
    )


class NormalizarPrazosOutput(BaseModel):
    """Resultado normalizado da vigencia contratual em ISO-8601."""

    data_inicio_iso: str = Field(..., description="Data de inicio no formato estrito YYYY-MM-DD.")
    data_fim_calculada_iso: str = Field(..., description="Data de termino calculada no formato estrito YYYY-MM-DD.")
    vigencia_meses: int = Field(..., ge=1, description="Vigencia em meses.")
    dias_corridos_totais: int = Field(..., ge=1, description="Dias corridos exatos entre inicio e termino.")
    aviso_previo_dias: int = Field(..., ge=0, description="Aviso previo em dias corridos.")
    vigencia_formatada: str = Field(..., description="Descricao consolidada da vigencia contratual.")
    data_fallback_aplicado: bool = Field(
        ...,
        description="Indica se houve fallback por impossibilidade de parsing da data informada.",
    )


class ValidarTabelaFinanceiraInput(BaseModel):
    """Parametros de entrada para auditoria matematica do cronograma financeiro."""

    valor_total: float = Field(..., gt=0.0, description="Valor global do contrato em Reais (BRL > 0).")
    parcelas_qtd: int = Field(..., ge=1, description="Quantidade total de parcelas (>= 1).")
    valor_parcela: float = Field(..., gt=0.0, description="Valor unitario de cada parcela em Reais (BRL > 0).")
    periodicidade: str = Field(
        default="mensal",
        min_length=2,
        description="Periodicidade das parcelas (ex.: 'mensal', 'trimestral', 'por_etapa').",
    )


class ValidarTabelaFinanceiraOutput(BaseModel):
    """Resultado da validacao matematica e formatacao BRL das parcelas."""

    moeda: str = Field(..., description="Codigo ISO da moeda contratual (BRL).")
    valor_total_brl: float = Field(..., gt=0.0, description="Valor global arredondado para 2 casas decimais.")
    parcelas_quantidade: int = Field(..., ge=1, description="Quantidade de parcelas informada.")
    valor_parcela_brl: float = Field(..., gt=0.0, description="Valor unitario da parcela arredondado.")
    periodicidade: str = Field(..., description="Periodicidade normalizada em minusculas.")
    soma_parcelas_calculada: float = Field(..., gt=0.0, description="Produto parcelas_quantidade * valor_parcela_brl.")
    soma_consistente: bool = Field(..., description="True se a diferenca absoluta for <= R$ 0,05.")
    discrepancia_centavos: int = Field(..., ge=0, description="Diferenca matematica exata em centavos inteiros.")
    cronograma_resumo: str = Field(..., description="Resumo monetario formatado no padrao PT-BR (R$ ...).")


class ConsultarFornecedorInput(BaseModel):
    """Parametro de consulta ao cadastro relacional corporativo de fornecedores."""

    cnpj_cpf: str = Field(
        ...,
        min_length=11,
        description="CNPJ (14 digitos) ou CPF (11 digitos), pontuado ou somente digitos.",
    )

    @field_validator("cnpj_cpf")
    @classmethod
    def validar_cnpj_cpf(cls, v: str) -> str:
        texto = (v or "").strip()
        digitos = re.sub(r"\D", "", texto)
        if len(digitos) not in (11, 14):
            raise ValueError(
                f"Documento invalido '{v}': deve conter 11 digitos (CPF) ou 14 digitos (CNPJ)."
            )
        return texto


class ConsultarFornecedorOutput(BaseModel):
    """Registro cadastral e de compliance recuperado do SQLite corporativo."""

    encontrado: bool = Field(..., description="Indica se o fornecedor foi localizado na base homologada.")
    cnpj: str = Field(..., description="CNPJ ou CPF consultado.")
    razao_social: Optional[str] = Field(default=None, description="Razao social oficial cadastrada.")
    nome_fantasia: Optional[str] = Field(default=None, description="Nome fantasia do fornecedor.")
    situacao_cadastral: Optional[str] = Field(default=None, description="Situacao cadastral (ex.: ATIVA, SUSPENSA).")
    score_compliance: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Score historico de compliance corporativo (0 a 100).",
    )
    limite_alcada_brl: Optional[float] = Field(
        default=None,
        ge=0.0,
        description="Limite financeiro de alcada homologado para o fornecedor em BRL.",
    )
    categoria_risco: Optional[str] = Field(default=None, description="Classificacao de risco cadastral.")
    data_homologacao: Optional[str] = Field(default=None, description="Data de homologacao no cadastro.")
    restricoes_juridicas: Optional[str] = Field(default=None, description="Apontamentos ou restricoes CEIS/CNJ.")
    mensagem: Optional[str] = Field(default=None, description="Mensagem informativa quando nao encontrado.")


# ============================================================================
# Instancia do Servidor FastMCP e Exposicao das Ferramentas
# ============================================================================

mcp = FastMCP(
    name="agente1-extracao-contratos",
    instructions=(
        "Servidor MCP do Agente 1 (Extrator Enriquecido de Contratos). "
        "Expoe ferramentas deterministicas de normalizacao temporal ISO-8601, "
        "validacao matematica de cronogramas financeiros em BRL e consulta ao "
        "cadastro corporativo de fornecedores homologados."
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
    name="normalizar_prazos_e_datas",
    description=(
        "Normaliza datas contratuais (DD/MM/AAAA, YYYY-MM-DD, timestamps ISO ou por extenso em PT-BR) "
        "para ISO-8601 estrito, calcula data de termino pelo calendario real (calendar.monthrange) "
        "e retorna dias corridos exatos."
    ),
    annotations=_ANNOTATIONS_READONLY,
)
def normalizar_prazos_e_datas(dados: NormalizarPrazosInput) -> NormalizarPrazosOutput:
    """Expoe a tool deterministica de normalizacao temporal do Agente 1 via MCP."""
    with contextlib.redirect_stdout(sys.stderr):
        payload_json = normalizar_prazos_e_datas_fn(
            data_inicio_str=dados.data_inicio_str,
            meses_vigencia=dados.meses_vigencia,
            dias_aviso_previo=dados.dias_aviso_previo,
        )
    return NormalizarPrazosOutput.model_validate(json.loads(payload_json))


@mcp.tool(
    name="extrair_e_validar_tabela_financeira",
    description=(
        "Valida a consistencia matematica entre o valor global do contrato e o produto das parcelas, "
        "retornando discrepancia em centavos inteiros e resumo formatado no padrao BRL."
    ),
    annotations=_ANNOTATIONS_READONLY,
)
def extrair_e_validar_tabela_financeira(dados: ValidarTabelaFinanceiraInput) -> ValidarTabelaFinanceiraOutput:
    """Expoe a tool deterministica de validacao financeira do Agente 1 via MCP."""
    with contextlib.redirect_stdout(sys.stderr):
        payload_json = extrair_e_validar_tabela_financeira_fn(
            valor_total=dados.valor_total,
            parcelas_qtd=dados.parcelas_qtd,
            valor_parcela=dados.valor_parcela,
            periodicidade=dados.periodicidade,
        )
    return ValidarTabelaFinanceiraOutput.model_validate(json.loads(payload_json))


@mcp.tool(
    name="consultar_cadastro_fornecedor",
    description=(
        "Consulta a tabela relacional corporativa cadastro_fornecedores no SQLite para verificar "
        "situacao cadastral, score de compliance, limite de alcada homologado e restricoes juridicas."
    ),
    annotations=_ANNOTATIONS_READONLY,
)
def consultar_cadastro_fornecedor(dados: ConsultarFornecedorInput) -> ConsultarFornecedorOutput:
    """Expoe a tool deterministica de consulta cadastral do Agente 1 via MCP."""
    with contextlib.redirect_stdout(sys.stderr):
        payload_json = consultar_cadastro_fornecedor_fn(cnpj_cpf=dados.cnpj_cpf)
    dados_brutos = json.loads(payload_json)
    if isinstance(dados_brutos.get("restricoes_juridicas"), str):
        dados_brutos["restricoes_juridicas"] = sanitizar_texto_tool_output(dados_brutos["restricoes_juridicas"])
    return ConsultarFornecedorOutput.model_validate(dados_brutos)


def main() -> None:
    """Ponto de entrada CLI para execucao em stdio (padrao) ou streamable-http."""
    parser = argparse.ArgumentParser(
        description="Servidor MCP (FastMCP) do Agente 1 - Extrator Enriquecido de Contratos"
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
        default=8011,
        help="Porta TCP quando transport for streamable-http ou sse (padrao: 8011).",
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
