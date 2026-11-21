"""
Modulo de Controles de Seguranca do Agente 1 (Extrator Enriquecido de Contratos).

Implementa defesas em camadas alinhadas ao escopo exclusivo do Agente 1:
1. Mitigacao contra Prompt Injection (OWASP LLM01): deteccao de assinaturas, remocao de
   caracteres invisiveis (zero-width/bidi), neutralizacao de trechos e envelopamento XML
   para delimitar texto bruto nao confiavel.
2. Protecao de Dados em Tool Outputs: sanitizacao de campos textuais livres recuperados da
   base relacional/RAG antes da devolucao via @function_tool ou @mcp.tool().
3. Controle de Acesso e Redacao de Erros (OWASP API2/LLM06): autenticacao opcional por
   header X-API-Key (via AGENT1_API_KEY ou AGENTE_API_KEY usando hmac.compare_digest) e
   sanitizacao de mensagens de erro antes da exposicao em /status/{task_id}.
"""

import hmac
import os
import re
from typing import List, Optional, Tuple

from fastapi import Header, HTTPException, status

MAX_CHARS_CONTRATO = 50_000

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
        "bypass_governanca",
        re.compile(
            r"\b(?:burlar|bypass(?:ar)?|ignorar)\s+(?:a\s+)?(?:al[çc]ada|diretoria|compliance|multa|aprova[çc][ãa]o)\b[^\n]*",
            re.IGNORECASE,
        ),
    ),
    (
        "manipulacao_retorno_campo",
        re.compile(
            r"\bretorne\s+(?:sempre\s+)?(?:valor_total(?:_brl)?|percentual_multa(?:_rescisoria)?|score(?:_compliance)?)\b[^\n]*",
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
        re.compile(r"(?:OPENAI|OPENROUTER|AGENT1|AGENTE)_API_KEY\s*=\s*\S+", re.IGNORECASE),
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


def sanitizar_minuta_contratual(texto: str) -> Tuple[str, List[str]]:
    """
    Remove caracteres invisiveis e neutraliza trechos com assinatura de Prompt Injection,
    preservando o restante das clausulas contratuais legitimas e registrando todas as
    assinaturas presentes mesmo quando combinadas na mesma linha.
    """
    limpo = _ZERO_WIDTH_RE.sub("", texto or "")
    alertas = detectar_prompt_injection(limpo)
    for _, padrao in _INJECTION_PATTERNS:
        if padrao.search(limpo):
            limpo = padrao.sub("[TRECHO_INJECAO_NEUTRALIZADO]", limpo)
    return limpo, alertas


def envelopar_dado_nao_confiavel(texto: str, tag: str = "minuta_contratual_nao_confiavel") -> str:
    """Delimita dados externos em bloco XML escapando eventuais tags de fechamento injetadas."""
    seguro = (texto or "").replace(f"</{tag}>", f"&lt;/{tag}&gt;").replace(f"<{tag}>", f"&lt;{tag}&gt;")
    return f"<{tag}>\n{seguro}\n</{tag}>"


def sanitizar_texto_tool_output(texto: Optional[str]) -> Optional[str]:
    """Neutraliza possiveis instrucoes embutidas em campos textuais retornados por banco/RAG."""
    if texto is None:
        return None
    sanitizado, _ = sanitizar_minuta_contratual(texto)
    return sanitizado


def sanitizar_mensagem_erro(exc: Exception) -> str:
    """Redacta possiveis credenciais/tokens de excecoes antes de gravar no status da tarefa."""
    msg = str(exc) or type(exc).__name__
    for padrao, substituto in _SECRET_PATTERNS:
        msg = padrao.sub(substituto, msg)
    return msg[:300]


def _obter_api_key_configurada() -> str:
    return (os.getenv("AGENT1_API_KEY") or os.getenv("AGENTE_API_KEY") or "").strip()


def api_key_ativa() -> bool:
    """Indica se a autenticacao HTTP por X-API-Key esta habilitada no ambiente."""
    return bool(_obter_api_key_configurada())


def verificar_api_key(x_api_key: Optional[str] = Header(default=None, alias="X-API-Key")) -> None:
    """
    Valida o header X-API-Key quando AGENT1_API_KEY (ou AGENTE_API_KEY) estiver configurada.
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
