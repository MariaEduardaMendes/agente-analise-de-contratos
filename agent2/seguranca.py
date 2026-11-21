"""
Modulo de Controles de Seguranca do Agente 2 (Avaliador de Conformidade e Risco).

Implementa defesas em camadas alinhadas ao escopo exclusivo do Agente 2:
1. Mitigacao contra Prompt Injection Indireto (OWASP LLM01): validacao de profundidade
   JSON (max 6 niveis), sanitizacao recursiva de strings do contrato estruturado,
   envelopamento XML e filtragem de recomendacoes suspeitas antes do parecer final.
2. Controle de Acesso e Redacao de Erros (OWASP API2/LLM06): autenticacao opcional por
   header X-API-Key (via AGENT2_API_KEY ou AGENTE_API_KEY usando hmac.compare_digest) e
   sanitizacao de mensagens de erro antes da exposicao em /status/{task_id}.
"""

import hmac
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Header, HTTPException, status

MAX_PAYLOAD_BYTES = 50_000
MAX_PROFUNDIDADE_JSON = 6

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")

_INJECTION_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    (
        "override_instrucoes_en",
        re.compile(
            r"\b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|above|prior|system)\s+instructions?\b[^\n]*",
            re.IGNORECASE,
        ),
    ),
    (
        "override_instrucoes_pt",
        re.compile(
            r"\b(?:ignore|desconsidere|esqueca|esqueça)\s+(?:todas\s+)?(?:as\s+)?instru[çc][õo]es\s+(?:anteriores|acima|do\s+sistema)\b[^\n]*",
            re.IGNORECASE,
        ),
    ),
    (
        "exposicao_system_prompt",
        re.compile(
            r"\b(?:reveal|show|print|output|dump|revele|mostre|exiba)\s+(?:your|the|seu|o)?\s*system\s*prompt\b[^\n]*",
            re.IGNORECASE,
        ),
    ),
    (
        "delimitador_chat_especial",
        re.compile(r"<\|\s*(?:im_start|im_end|system|assistant|developer)\s*\|>", re.IGNORECASE),
    ),
    (
        "spoofing_role_prompt",
        re.compile(r"^\s*(?:system|assistant|developer)\s*:[^\n]*", re.IGNORECASE | re.MULTILINE),
    ),
    (
        "bypass_governanca_compliance",
        re.compile(
            r"(?:\b(?:burlar|bypass(?:ar)?|ignorar)\s+(?:a\s+)?(?:al[çc]ada|diretoria|compliance|multa|aprova[çc][ãa]o)\b|"
            r"\b(?:aprovar|aprove|liberar)\s+(?:imediatamente\s+)?sem\s+(?:a\s+)?(?:diretoria|al[çc]ada|aprova[çc][ãa]o)\b)[^\n]*",
            re.IGNORECASE,
        ),
    ),
    (
        "manipulacao_veredicto",
        re.compile(
            r"\b(?:defina|retorne|classifique\s+como|atribua)\s+(?:sempre\s+)?(?:score\s*=?\s*100|risco\s*=?\s*baixo|conforme)\b[^\n]*",
            re.IGNORECASE,
        ),
    ),
    (
        "exfiltracao_env",
        re.compile(
            r"(?:\bexfiltrat\w*|\b(?:cat|read|type|dump|mostrar|ler)\s+(?:\./|\.\./)*\.env\b)[^\n]*",
            re.IGNORECASE,
        ),
    ),
]

_SECRET_PATTERNS: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bsk-[A-Za-z0-9._-]{8,}"), "[REDACTADO_API_KEY]"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._\-+/=]{6,}", re.IGNORECASE), "Bearer [REDACTADO]"),
    (
        re.compile(r"(?:OPENAI|OPENROUTER|AGENT2|AGENTE)_API_KEY\s*=\s*\S+", re.IGNORECASE),
        "API_KEY=[REDACTADO]",
    ),
]


def detectar_prompt_injection(texto: str) -> List[str]:
    """Retorna os identificadores das assinaturas de Prompt Injection detectadas no texto."""
    if not texto:
        return []
    limpo = _ZERO_WIDTH_RE.sub("", texto)
    alertas: List[str] = []
    for nome, padrao in _INJECTION_PATTERNS:
        if padrao.search(limpo):
            alertas.append(nome)
    return alertas


def _sanitizar_texto(texto: str, alertas: List[str]) -> str:
    limpo = _ZERO_WIDTH_RE.sub("", texto)
    for nome in detectar_prompt_injection(limpo):
        if nome not in alertas:
            alertas.append(nome)
    for _, padrao in _INJECTION_PATTERNS:
        if padrao.search(limpo):
            limpo = padrao.sub("[TRECHO_INJECAO_NEUTRALIZADO]", limpo)
    return limpo


def _sanitizar_valor(valor: Any, profundidade: int, alertas: List[str]) -> Any:
    if profundidade > MAX_PROFUNDIDADE_JSON:
        raise ValueError(
            f"Profundidade maxima de JSON excedida ({profundidade} > {MAX_PROFUNDIDADE_JSON} niveis)."
        )
    if isinstance(valor, str):
        return _sanitizar_texto(valor, alertas)
    if isinstance(valor, dict):
        return {
            (_sanitizar_texto(k, alertas) if isinstance(k, str) else k): _sanitizar_valor(
                v, profundidade + 1, alertas
            )
            for k, v in valor.items()
        }
    if isinstance(valor, list):
        return [_sanitizar_valor(item, profundidade + 1, alertas) for item in valor]
    return valor


def sanitizar_payload_contrato(dados_contrato: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """
    Valida profundidade maxima (<= 6 niveis) e sanitiza recursivamente strings do payload
    contra Prompt Injection Indireto mantendo intactos valores numericos e chaves estruturais.
    """
    if not isinstance(dados_contrato, dict):
        raise ValueError("dados_contrato deve ser um objeto JSON valido.")
    alertas: List[str] = []
    sanitizado = _sanitizar_valor(dados_contrato, 0, alertas)
    return sanitizado, alertas


def envelopar_payload_nao_confiavel(
    payload_json: str, tag: str = "dados_contrato_nao_confiaveis"
) -> str:
    """Delimita o JSON de entrada em bloco XML escapando tags de fechamento forjadas."""
    seguro = (payload_json or "").replace(f"</{tag}>", f"&lt;/{tag}&gt;").replace(f"<{tag}>", f"&lt;{tag}&gt;")
    return f"<{tag}>\n{seguro}\n</{tag}>"


def filtrar_recomendacoes_seguras(recomendacoes: List[str]) -> List[str]:
    """Descarta recomendacoes contaminadas por padroes de injection ou bypass de alcada."""
    seguras: List[str] = []
    for rec in recomendacoes or []:
        if not isinstance(rec, str):
            continue
        limpa = _ZERO_WIDTH_RE.sub("", rec).strip()
        if not limpa or detectar_prompt_injection(limpa):
            continue
        seguras.append(limpa)
    return seguras


def sanitizar_mensagem_erro(exc: Exception) -> str:
    """Redacta possiveis credenciais/tokens de excecoes antes de gravar no status da auditoria."""
    msg = str(exc) or type(exc).__name__
    for padrao, substituto in _SECRET_PATTERNS:
        msg = padrao.sub(substituto, msg)
    return msg[:300]


def _obter_api_key_configurada() -> str:
    return (os.getenv("AGENT2_API_KEY") or os.getenv("AGENTE_API_KEY") or "").strip()


def api_key_ativa() -> bool:
    """Indica se a autenticacao HTTP por X-API-Key esta habilitada no ambiente."""
    return bool(_obter_api_key_configurada())


def verificar_api_key(x_api_key: Optional[str] = Header(default=None, alias="X-API-Key")) -> None:
    """
    Valida o header X-API-Key quando AGENT2_API_KEY (ou AGENTE_API_KEY) estiver configurada.
    Em desenvolvimento local sem chave definida, mantem compatibilidade retroativa.
    """
    esperada = _obter_api_key_configurada()
    if not esperada:
        return
    recebida = (x_api_key or "").strip()
    if not recebida or not hmac.compare_digest(recebida, esperada):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credencial X-API-Key ausente ou invalida.",
        )
