"""
Módulo de Ferramentas (Tools) do Agente 2 (Avaliador de Conformidade e Risco)
Implementa validações determinísticas de governança corporativa, limites de alçada
e conformidade jurídica contratual via @function_tool do OpenAI Agents SDK.
"""

import json
from typing import Dict, Any, List, Optional
from agents import function_tool

# Base de regras corporativas pré-estabelecidas para auditoria (POL-COMPLIANCE-2026-V2)
REGRAS_COMPLIANCE_PADRAO = {
    "politica_codigo": "POL-COMPLIANCE-2026-V2",
    "teto_multa_rescisoria_percentual": 10.0,
    "teto_multa_critico_percentual": 20.0,
    "aviso_previo_minimo_dias": 30,
    "teto_alcada_gerencia_brl": 100000.0,
    "exige_aprovacao_diretoria_acima_brl": 100000.0,
    "vigencia_maxima_sem_renovacao_meses": 24,
    "score_compliance_minimo_fornecedor": 75.0
}

def _formatar_brl(valor: float) -> str:
    """Formata valor numérico no padrão monetário brasileiro (ex.: R$ 120.000,00)."""
    formatado = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatado}"


def consultar_base_regras_negocio_fn() -> Dict[str, Any]:
    """Retorna os parâmetros vigentes de compliance e limites corporativos."""
    return REGRAS_COMPLIANCE_PADRAO.copy()


def auditar_parametros_contratuais_fn(
    valor_total_brl: float,
    vigencia_meses: int,
    aviso_previo_dias: int,
    percentual_multa: float,
    situacao_fornecedor: str = "ATIVA",
    score_compliance_fornecedor: float = 90.0,
    limite_alcada_fornecedor_brl: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Executa a verificação determinística dos parâmetros extraídos contra a política corporativa
    POL-COMPLIANCE-2026-V2.

    Retorna diagnóstico detalhado de conformidade:
    - Verificação de Vigência Máxima Sem Renovação (24 meses)
    - Verificação de Penalidades Rescisórias (3 faixas: <=10%, 10%-20%, >20% Art. 413 CC)
    - Verificação de Alçada Financeira Gerencial (R$ 100.000,00)
    - Verificação de Alçada Homologada do Fornecedor (quando informada)
    - Verificação de Aviso Prévio Mínimo (30 dias)
    - Verificação da Situação Cadastral e Score na Fonte Estruturada (>= 75.0)
    """
    if valor_total_brl < 0:
        raise ValueError(f"valor_total_brl inválido ({valor_total_brl}): deve ser >= 0.")
    if percentual_multa < 0 or percentual_multa > 100:
        raise ValueError(f"percentual_multa inválido ({percentual_multa}): deve estar entre 0 e 100.")
    if aviso_previo_dias < 0:
        raise ValueError(f"aviso_previo_dias inválido ({aviso_previo_dias}): deve ser >= 0.")
    if score_compliance_fornecedor < 0 or score_compliance_fornecedor > 100:
        raise ValueError(
            f"score_compliance_fornecedor inválido ({score_compliance_fornecedor}): deve estar entre 0 e 100."
        )

    print(
        f"\n[EXECUÇÃO DE TOOL] >>> Invocando 'auditar_parametros_contratuais' com "
        f"valor={_formatar_brl(valor_total_brl)}, vigencia={vigencia_meses}m, "
        f"aviso={aviso_previo_dias}d, multa={percentual_multa:.1f}%",
        flush=True,
    )
    regras = consultar_base_regras_negocio_fn()
    achados: List[Dict[str, Any]] = []

    # 1. Auditoria de Vigência Máxima Sem Renovação
    vigencia_max = regras["vigencia_maxima_sem_renovacao_meses"]
    if vigencia_meses <= 0:
        achados.append({
            "regra": "Vigência Máxima Sem Renovação",
            "status": "NAO_CONFORME",
            "nivel_risco": "ALTO",
            "descricao_analise": f"Vigência informada ({vigencia_meses} meses) é inválida para contratação regular.",
            "fundamentacao": "Política Corporativa de Vigência Contratual (POL-COMPLIANCE-2026-V2)."
        })
    elif vigencia_meses > vigencia_max:
        achados.append({
            "regra": "Vigência Máxima Sem Renovação",
            "status": "ALERTA",
            "nivel_risco": "MEDIO",
            "descricao_analise": (
                f"Vigência pactuada ({vigencia_meses} meses) supera o limite padrão sem renovação formal "
                f"de {vigencia_max} meses, exigindo cláusula de revisão periódica."
            ),
            "fundamentacao": "Política Corporativa de Vigência Contratual (máx. 24 meses sem renovação)."
        })
    else:
        achados.append({
            "regra": "Vigência Máxima Sem Renovação",
            "status": "CONFORME",
            "nivel_risco": "BAIXO",
            "descricao_analise": (
                f"Vigência de {vigencia_meses} meses está dentro do limite padrão de até {vigencia_max} meses."
            ),
            "fundamentacao": "Política Corporativa de Vigência Contratual (POL-COMPLIANCE-2026-V2)."
        })

    # 2. Auditoria de Multa Rescisória em 3 Faixas (<=10%, 10%-20%, >20%)
    limite_multa = regras["teto_multa_rescisoria_percentual"]
    teto_critico_multa = regras["teto_multa_critico_percentual"]
    if percentual_multa > teto_critico_multa:
        achados.append({
            "regra": "Teto de Multa Rescisória",
            "status": "NAO_CONFORME",
            "nivel_risco": "ALTO",
            "descricao_analise": (
                f"Multa rescisória fixada em {percentual_multa:.1f}%, ultrapassando o teto crítico máximo "
                f"de {teto_critico_multa:.1f}% e configurando potencial cláusula penal excessiva/abusiva."
            ),
            "fundamentacao": "Código Civil (Art. 413 CC) e Política Interna de Riscos Contratuais (teto crítico 20%)."
        })
    elif percentual_multa > limite_multa:
        achados.append({
            "regra": "Teto de Multa Rescisória",
            "status": "ALERTA",
            "nivel_risco": "MEDIO",
            "descricao_analise": (
                f"Multa rescisória fixada em {percentual_multa:.1f}%, superando a diretriz recomendada "
                f"de até {limite_multa:.1f}% sobre o saldo remanescente (faixa de tolerância crítica até {teto_critico_multa:.1f}%)."
            ),
            "fundamentacao": "Política Interna de Riscos Contratuais (Cap. IV, Art. 12) e Jurisprudência Cível (Art. 413 CC)."
        })
    else:
        achados.append({
            "regra": "Teto de Multa Rescisória",
            "status": "CONFORME",
            "nivel_risco": "BAIXO",
            "descricao_analise": f"Multa rescisória de {percentual_multa:.1f}% em total conformidade com o teto de até {limite_multa:.1f}%.",
            "fundamentacao": "Política Interna de Riscos Contratuais."
        })

    # 3. Auditoria de Alçada Financeira Gerencial
    teto_alcada = regras["exige_aprovacao_diretoria_acima_brl"]
    if valor_total_brl > teto_alcada:
        achados.append({
            "regra": "Alçada de Aprovação Financeira",
            "status": "ALERTA",
            "nivel_risco": "ALTO",
            "descricao_analise": (
                f"Valor global do contrato ({_formatar_brl(valor_total_brl)}) excede a alçada gerencial "
                f"({_formatar_brl(teto_alcada)}), demandando obrigatoriamente ratificação formal da Diretoria Executiva."
            ),
            "fundamentacao": "Manual de Alçadas e Governança Financeira - Alçada Nível 1."
        })
    else:
        achados.append({
            "regra": "Alçada de Aprovação Financeira",
            "status": "CONFORME",
            "nivel_risco": "BAIXO",
            "descricao_analise": f"Valor de {_formatar_brl(valor_total_brl)} dentro da alçada operacional regular.",
            "fundamentacao": "Manual de Alçadas e Governança Financeira."
        })

    # 4. Auditoria de Alçada Homologada do Fornecedor (quando informada)
    if limite_alcada_fornecedor_brl is not None and limite_alcada_fornecedor_brl > 0:
        if valor_total_brl > limite_alcada_fornecedor_brl:
            achados.append({
                "regra": "Limite de Alçada Homologado do Fornecedor",
                "status": "NAO_CONFORME",
                "nivel_risco": "ALTO",
                "descricao_analise": (
                    f"Valor global ({_formatar_brl(valor_total_brl)}) excede o limite de alçada aprovado "
                    f"para o fornecedor no cadastro corporativo ({_formatar_brl(limite_alcada_fornecedor_brl)})."
                ),
                "fundamentacao": "Política de Homologação e Capacidade Econômico-Financeira de Fornecedores."
            })
        else:
            achados.append({
                "regra": "Limite de Alçada Homologado do Fornecedor",
                "status": "CONFORME",
                "nivel_risco": "BAIXO",
                "descricao_analise": (
                    f"Valor global ({_formatar_brl(valor_total_brl)}) compatível com o limite homologado do fornecedor "
                    f"({_formatar_brl(limite_alcada_fornecedor_brl)})."
                ),
                "fundamentacao": "Cadastro Corporativo de Fornecedores Homologados."
            })

    # 5. Auditoria de Aviso Prévio
    min_aviso = regras["aviso_previo_minimo_dias"]
    if aviso_previo_dias < min_aviso:
        achados.append({
            "regra": "Prazo Mínimo de Aviso Prévio",
            "status": "NAO_CONFORME",
            "nivel_risco": "ALTO",
            "descricao_analise": (
                f"Aviso prévio pactuado ({aviso_previo_dias} dias) é inferior ao prazo mínimo "
                f"operacional requerido de {min_aviso} dias."
            ),
            "fundamentacao": "Diretriz Operacional de Continuidade de Negócios."
        })
    else:
        achados.append({
            "regra": "Prazo Mínimo de Aviso Prévio",
            "status": "CONFORME",
            "nivel_risco": "BAIXO",
            "descricao_analise": f"Aviso prévio pactuado ({aviso_previo_dias} dias) atende integralmente ao requisito de segurança.",
            "fundamentacao": "Diretriz Operacional de Continuidade de Negócios."
        })

    # 6. Auditoria da Fonte Estruturada de Fornecedores
    score_minimo = regras["score_compliance_minimo_fornecedor"]
    if situacao_fornecedor.upper() != "ATIVA":
        achados.append({
            "regra": "Regularidade Cadastral do Fornecedor",
            "status": "NAO_CONFORME",
            "nivel_risco": "CRITICO",
            "descricao_analise": (
                f"Fornecedor com situação cadastral '{situacao_fornecedor}' no cadastro corporativo. "
                f"Contratação vedada pelas normas de compliance."
            ),
            "fundamentacao": "Norma Corporativa de Homologação de Terceiros e Prevenção a Fraudes."
        })
    elif score_compliance_fornecedor < score_minimo:
        achados.append({
            "regra": "Score de Compliance do Fornecedor",
            "status": "ALERTA",
            "nivel_risco": "MEDIO",
            "descricao_analise": (
                f"Score de compliance ({score_compliance_fornecedor:.1f}/100) abaixo da nota de corte ({score_minimo:.1f}). "
                f"Exige plano de mitigação e monitoramento contínuo."
            ),
            "fundamentacao": "Manual de Gestão de Riscos de Terceiros (Vendor Risk Management)."
        })
    else:
        achados.append({
            "regra": "Regularidade Cadastral do Fornecedor",
            "status": "CONFORME",
            "nivel_risco": "BAIXO",
            "descricao_analise": f"Fornecedor homologado ativo com score de compliance de {score_compliance_fornecedor:.1f}/100.",
            "fundamentacao": "Cadastro Corporativo de Fornecedores Homologados."
        })

    qtd_conforme = sum(1 for a in achados if a["status"] == "CONFORME")
    qtd_alerta = sum(1 for a in achados if a["status"] == "ALERTA")
    qtd_nao_conforme = sum(1 for a in achados if a["status"] == "NAO_CONFORME")
    total = len(achados)

    score_final = round((qtd_conforme * 100.0 + qtd_alerta * 60.0 + qtd_nao_conforme * 0.0) / max(total, 1), 2)

    if any(a["nivel_risco"] == "CRITICO" for a in achados):
        risco_geral = "CRITICO"
    elif qtd_nao_conforme > 0 or any(a["nivel_risco"] == "ALTO" for a in achados) or score_final < 60.0:
        risco_geral = "ALTO"
    elif qtd_alerta > 0 or score_final < 85.0:
        risco_geral = "MEDIO"
    else:
        risco_geral = "BAIXO"

    resultado = {
        "politica_aplicada": regras["politica_codigo"],
        "total_verificacoes": total,
        "itens_conformes": qtd_conforme,
        "itens_alerta": qtd_alerta,
        "itens_nao_conformes": qtd_nao_conforme,
        "score_calculado": score_final,
        "risco_geral_sugerido": risco_geral,
        "achados": achados
    }
    print(
        f"[EXECUÇÃO DE TOOL] <<< Auditoria concluída ({regras['politica_codigo']}): "
        f"{total} regras | Score={score_final} | Risco={risco_geral}",
        flush=True,
    )
    return resultado

@function_tool
def auditar_parametros_contratuais(
    valor_total_brl: float,
    vigencia_meses: int,
    aviso_previo_dias: int,
    percentual_multa: float,
    situacao_fornecedor: str = "ATIVA",
    score_compliance_fornecedor: float = 90.0,
    limite_alcada_fornecedor_brl: Optional[float] = None,
) -> str:
    """
    Executa a auditoria de conformidade determinística contra as regras corporativas (POL-COMPLIANCE-2026-V2).
    Avalia vigência máxima (24 meses), multa rescisória em 3 faixas (<=10%, 10%-20%, >20%),
    alçada gerencial (R$ 100.000,00), alçada homologada do fornecedor, aviso prévio (>=30 dias) e cadastro.
    """
    resultado = auditar_parametros_contratuais_fn(
        valor_total_brl=valor_total_brl,
        vigencia_meses=vigencia_meses,
        aviso_previo_dias=aviso_previo_dias,
        percentual_multa=percentual_multa,
        situacao_fornecedor=situacao_fornecedor,
        score_compliance_fornecedor=score_compliance_fornecedor,
        limite_alcada_fornecedor_brl=limite_alcada_fornecedor_brl,
    )
    return json.dumps(resultado, ensure_ascii=False)
