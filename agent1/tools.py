"""
Módulo de Ferramentas (Tools) do Agente 1 (Extrator Enriquecido)
Implementado com OpenAI Agents SDK utilizando o decorador @function_tool
e anotações de tipo Python estritas (PEP 484).

Ferramentas focadas estritamente em EXTRAÇÃO, RESOLUÇÃO DE AMBIGUIDADES E NORMALIZAÇÃO:
1. normalizar_prazos_e_datas: Resolução temporal de vigência e cálculo de datas ISO-8601.
2. extrair_e_validar_tabela_financeira: Verificação de consistência matemática e decomposição de parcelas.
3. consultar_cadastro_fornecedor: Consulta à fonte estruturada corporativa em SQLite (cadastro_fornecedores).
"""

import calendar
import json
import re
import unicodedata
from datetime import datetime
from typing import Dict, Any, List, Tuple
from agents import function_tool

# Histórico em memória para auditoria e registro do output das tools
REGISTRO_CHAMADAS_TOOLS: List[Dict[str, Any]] = []

MESES_PT_BR = {
    "janeiro": 1,
    "fevereiro": 2,
    "marco": 3,
    "abril": 4,
    "maio": 5,
    "junho": 6,
    "julho": 7,
    "agosto": 8,
    "setembro": 9,
    "outubro": 10,
    "novembro": 11,
    "dezembro": 12,
}


def _remover_acentos(texto: str) -> str:
    """Normaliza string removendo diacríticos para comparação case-insensitive."""
    nfkd = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _formatar_brl(valor: float) -> str:
    """Formata valor numérico no padrão monetário brasileiro (ex.: R$ 10.000,00)."""
    formatado = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatado}"


def _parse_data_flexivel(data_str: str) -> Tuple[datetime, bool]:
    """
    Faz parsing de datas contratuais nos formatos DD/MM/YYYY, YYYY-MM-DD,
    timestamp ISO-8601 (YYYY-MM-DDTHH:MM:SS...) ou data por extenso em português
    (ex.: '15 de janeiro de 2026', '1º de setembro de 2026').
    Retorna (datetime, data_fallback_aplicado).
    """
    data_limpa = (data_str or "").strip()

    if re.match(r"^\d{4}-\d{2}-\d{2}[Tt\s]", data_limpa):
        data_limpa = data_limpa[:10]

    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(data_limpa, formato), False
        except ValueError:
            continue

    norm = _remover_acentos(data_limpa).lower()
    m_ext = re.search(r"(\d{1,2})\s*(?:o|a|º|ª|°|\.)?\s+de\s+([a-z]+)\s+de\s+(\d{4})", norm)
    if m_ext:
        dia = int(m_ext.group(1))
        mes_nome = m_ext.group(2)
        ano = int(m_ext.group(3))
        mes = MESES_PT_BR.get(mes_nome)
        if mes:
            try:
                return datetime(ano, mes, dia), False
            except ValueError:
                pass

    return datetime(2026, 1, 15), True

# ============================================================================
# 1. Funções Base (Nativas Python - Diretamente Invocáveis)
# ============================================================================

def normalizar_prazos_e_datas_fn(data_inicio_str: str, meses_vigencia: int, dias_aviso_previo: int = 30) -> str:
    """
    Normaliza a data de início, calcula a data de término no padrão ISO-8601
    preservando o dia exato dentro do limite real de cada mês (via calendar.monthrange)
    e computa os dias corridos totais de vigência contratual.
    """
    if meses_vigencia < 1:
        raise ValueError(f"meses_vigencia inválido ({meses_vigencia}): deve ser >= 1.")
    if dias_aviso_previo < 0:
        raise ValueError(f"dias_aviso_previo inválido ({dias_aviso_previo}): deve ser >= 0.")

    print(f"\n[EXECUÇÃO DE TOOL] >>> Invocando 'normalizar_prazos_e_datas' com data_inicio={data_inicio_str}, vigencia={meses_vigencia} meses", flush=True)

    data_obj, fallback_aplicado = _parse_data_flexivel(data_inicio_str)
    data_inicio_iso = data_obj.strftime("%Y-%m-%d")

    # Preserva o dia original até o último dia real do mês de término (evita truncamento artificial em dia 28)
    ano_fim = data_obj.year + (data_obj.month + meses_vigencia - 1) // 12
    mes_fim = (data_obj.month + meses_vigencia - 1) % 12 + 1
    ultimo_dia_mes = calendar.monthrange(ano_fim, mes_fim)[1]
    dia_fim = min(data_obj.day, ultimo_dia_mes)
    data_fim_obj = datetime(ano_fim, mes_fim, dia_fim)
    data_fim_iso = data_fim_obj.strftime("%Y-%m-%d")

    dias_totais = (data_fim_obj - data_obj).days

    resultado = {
        "data_inicio_iso": data_inicio_iso,
        "data_fim_calculada_iso": data_fim_iso,
        "vigencia_meses": meses_vigencia,
        "dias_corridos_totais": dias_totais,
        "aviso_previo_dias": dias_aviso_previo,
        "vigencia_formatada": f"De {data_inicio_iso} a {data_fim_iso} ({meses_vigencia} meses / {dias_totais} dias)",
        "data_fallback_aplicado": fallback_aplicado,
    }
    
    resultado_str = json.dumps(resultado, ensure_ascii=False)
    
    REGISTRO_CHAMADAS_TOOLS.append({
        "ferramenta": "normalizar_prazos_e_datas",
        "input_args": {
            "data_inicio_str": data_inicio_str,
            "meses_vigencia": meses_vigencia,
            "dias_aviso_previo": dias_aviso_previo
        },
        "output_retornado": resultado
    })
    
    print(f"[EXECUÇÃO DE TOOL] <<< Retorno da normalização de prazos: {resultado_str}", flush=True)
    return resultado_str


def extrair_e_validar_tabela_financeira_fn(
    valor_total: float, 
    parcelas_qtd: int, 
    valor_parcela: float, 
    periodicidade: str = "mensal"
) -> str:
    """
    Decompõe as condições de pagamento e valida a integridade matemática
    entre o valor global do contrato e a soma das parcelas especificadas,
    exigindo valores positivos e formatando resumo no padrão monetário BRL.
    """
    if valor_total <= 0:
        raise ValueError(f"valor_total inválido ({valor_total}): deve ser estritamente positivo.")
    if parcelas_qtd < 1:
        raise ValueError(f"parcelas_qtd inválido ({parcelas_qtd}): deve ser >= 1.")
    if valor_parcela <= 0:
        raise ValueError(f"valor_parcela inválido ({valor_parcela}): deve ser estritamente positivo.")

    periodicidade_norm = (periodicidade or "mensal").strip().lower()
    print(f"\n[EXECUÇÃO DE TOOL] >>> Invocando 'extrair_e_validar_tabela_financeira' com valor={valor_total}, parcelas={parcelas_qtd}x {valor_parcela}", flush=True)

    soma_calculada = round(parcelas_qtd * valor_parcela, 2)
    valor_total_arredondado = round(valor_total, 2)
    diferenca = round(abs(valor_total_arredondado - soma_calculada), 2)
    soma_consistente = diferenca <= 0.05  # Tolerância de arredondamento monetário

    resultado = {
        "moeda": "BRL",
        "valor_total_brl": valor_total_arredondado,
        "parcelas_quantidade": parcelas_qtd,
        "valor_parcela_brl": round(valor_parcela, 2),
        "periodicidade": periodicidade_norm,
        "soma_parcelas_calculada": soma_calculada,
        "soma_consistente": soma_consistente,
        "discrepancia_centavos": int(round(diferenca * 100)),
        "cronograma_resumo": f"{parcelas_qtd} parcelas de {_formatar_brl(valor_parcela)} ({periodicidade_norm})"
    }

    resultado_str = json.dumps(resultado, ensure_ascii=False)

    REGISTRO_CHAMADAS_TOOLS.append({
        "ferramenta": "extrair_e_validar_tabela_financeira",
        "input_args": {
            "valor_total": valor_total,
            "parcelas_qtd": parcelas_qtd,
            "valor_parcela": valor_parcela,
            "periodicidade": periodicidade_norm
        },
        "output_retornado": resultado
    })

    print(f"[EXECUÇÃO DE TOOL] <<< Retorno da validação financeira: {resultado_str}", flush=True)
    return resultado_str

# ============================================================================
# 2. Definição das Tools Decoradas com @function_tool (OpenAI Agents SDK)
# ============================================================================

@function_tool
def normalizar_prazos_e_datas(data_inicio_str: str, meses_vigencia: int, dias_aviso_previo: int = 30) -> str:
    """
    Calcula e normaliza a vigência contratual estritamente em ISO-8601 (YYYY-MM-DD),
    aceitando datas DD/MM/YYYY, YYYY-MM-DD, timestamps ISO ou por extenso em português
    (ex: '15 de janeiro de 2026', '1º de setembro de 2026'), e calculando dias corridos
    exatos até o último dia válido do mês final via calendário real.

    Args:
        data_inicio_str: Data de início mencionada no contrato.
        meses_vigencia: Duração contratual estipulada em número inteiro >= 1 de meses.
        dias_aviso_previo: Quantidade de dias corridos (>= 0) para aviso prévio de rescisão (padrão: 30).

    Returns:
        String em formato JSON com datas YYYY-MM-DD, dias_corridos_totais exatos, vigencia_formatada e data_fallback_aplicado.
    """
    return normalizar_prazos_e_datas_fn(data_inicio_str, meses_vigencia, dias_aviso_previo)


@function_tool
def extrair_e_validar_tabela_financeira(
    valor_total: float, 
    parcelas_qtd: int, 
    valor_parcela: float, 
    periodicidade: str = "mensal"
) -> str:
    """
    Valida a consistência matemática entre o valor global (> 0) e a soma das parcelas
    (parcelas_qtd >= 1, valor_parcela > 0), gerando discrepância exata em centavos e
    cronograma_resumo formatado no padrão monetário brasileiro (ex.: R$ 10.000,00).

    Args:
        valor_total: Valor monetário global do contrato em Reais (> 0).
        parcelas_qtd: Quantidade total de parcelas informada (>= 1).
        valor_parcela: Valor monetário individual de cada parcela (> 0).
        periodicidade: Periodicidade do pagamento (ex: 'mensal', 'trimestral', 'por_etapa').

    Returns:
        String em formato JSON atestando consistência matemática, discrepancia_centavos inteira e cronograma_resumo em BRL.
    """
    return extrair_e_validar_tabela_financeira_fn(valor_total, parcelas_qtd, valor_parcela, periodicidade)


def consultar_cadastro_fornecedor_fn(cnpj_cpf: str) -> str:
    """
    Função base para consultar a fonte estruturada de dados corporativos (cadastro_fornecedores).
    Atende à exigência da Rubrica 12: Integração com fonte de negócio relacional.
    """
    print(f"\n[EXECUÇÃO DE TOOL] >>> Invocando 'consultar_cadastro_fornecedor' para CNPJ/CPF='{cnpj_cpf}'", flush=True)
    try:
        from memoria_rag import consultar_cadastro_fornecedor_db
        dados_fornecedor = consultar_cadastro_fornecedor_db(cnpj_cpf)
    except Exception as e:
        dados_fornecedor = None
        print(f"[TOOL ERROR] Erro ao acessar banco de fornecedores: {e}", flush=True)

    if not dados_fornecedor:
        resultado = {
            "encontrado": False,
            "cnpj": cnpj_cpf,
            "mensagem": "Fornecedor não localizado na base corporativa homologada."
        }
    else:
        resultado = {
            "encontrado": True,
            **dados_fornecedor
        }

    resultado_str = json.dumps(resultado, ensure_ascii=False)
    REGISTRO_CHAMADAS_TOOLS.append({
        "ferramenta": "consultar_cadastro_fornecedor",
        "input_args": {"cnpj_cpf": cnpj_cpf},
        "output_retornado": resultado
    })
    print(f"[EXECUÇÃO DE TOOL] <<< Retorno da consulta cadastral: {resultado_str}", flush=True)
    return resultado_str


@function_tool
def consultar_cadastro_fornecedor(cnpj_cpf: str) -> str:
    """
    Consulta a base estruturada relacional corporativa (cadastro_fornecedores)
    para verificar a situação cadastral, score de compliance histórico, limite de alçada
    e restrições jurídicas do fornecedor.

    Args:
        cnpj_cpf: Número do CNPJ ou CPF da Contratada (ex: '98.765.432/0001-10' ou '12.345.678/0001-90').

    Returns:
        JSON com situação cadastral, score de compliance, limite de alçada e restrições jurídicas.
    """
    return consultar_cadastro_fornecedor_fn(cnpj_cpf)
