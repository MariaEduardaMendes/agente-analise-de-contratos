"""
API REST do Agente 1: Extrator Enriquecido de Contratos
Serviço desacoplado construído com FastAPI e BackgroundTasks.

Endpoints:
- POST /run: Dispara a extração assíncrona do contrato, retornando 202 Accepted com task_id imediato.
- GET /status/{task_id}: Consulta o status do processamento ('pending', 'done', 'error') e o resultado extraído.
- GET /health: Healthcheck da aplicação.
"""

import sys
import uuid
import time
import sqlite3
import threading
from pathlib import Path
from typing import Dict, Any, List, Optional
from enum import Enum

from fastapi import FastAPI, BackgroundTasks, HTTPException, Depends, status
from pydantic import BaseModel, Field

# Garante que os módulos locais da pasta agent sejam importados corretamente
diretorio_atual = Path(__file__).resolve().parent
if str(diretorio_atual) not in sys.path:
    sys.path.insert(0, str(diretorio_atual))

from agente_extracao import extrair_contrato_completo
from memoria_rag import CAMINHO_BANCO_PADRAO, inicializar_fonte_estruturada_fornecedores
from models import DadosContratoExtraido
from seguranca import (
    MAX_CHARS_CONTRATO,
    api_key_ativa,
    sanitizar_mensagem_erro,
    sanitizar_texto_tool_output,
    verificar_api_key,
)

app = FastAPI(
    title="Agente 1 - Serviço REST de Extração de Contratos",
    description=(
        "Microsserviço HTTP para extração estruturada de entidades contratuais, "
        "resolução temporal de datas (ISO-8601) e validação matemática de cronograma financeiro."
    ),
    version="1.0.0"
)

class TaskStatus(str, Enum):
    PENDING = "pending"
    DONE = "done"
    ERROR = "error"

class RunRequest(BaseModel):
    texto_contrato: str = Field(
        ...,
        description="Texto bruto da minuta contratual a ser analisada e extraída.",
        min_length=10,
        max_length=MAX_CHARS_CONTRATO,
    )

class RunResponse(BaseModel):
    task_id: str
    status: TaskStatus
    message: str

class StatusResponse(BaseModel):
    task_id: str
    status: TaskStatus
    created_at: float
    completed_at: Optional[float] = None
    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

# Repositório em memória para persistência de status das tarefas
tarefas_db: Dict[str, Dict[str, Any]] = {}

def processar_contrato_background(task_id: str, texto_contrato: str):
    """
    Função executada de forma não-bloqueante em segundo plano (BackgroundTasks).
    Atualiza o estado da tarefa para 'done' ou 'error'.
    """
    try:
        # Simula ou executa a extração estruturada e enriquecimento com tools
        contrato_extraido: DadosContratoExtraido = extrair_contrato_completo(texto_contrato)
        
        tarefas_db[task_id]["status"] = TaskStatus.DONE
        tarefas_db[task_id]["completed_at"] = time.time()
        tarefas_db[task_id]["data"] = contrato_extraido.model_dump()
        print(f"[AGENTE 1 API] Tarefa {task_id} finalizada com SUCESSO.")
    except Exception as exc:
        erro_sanitizado = sanitizar_mensagem_erro(exc)
        tarefas_db[task_id]["status"] = TaskStatus.ERROR
        tarefas_db[task_id]["completed_at"] = time.time()
        tarefas_db[task_id]["error"] = erro_sanitizado
        print(f"[AGENTE 1 API] Erro ao processar tarefa {task_id}: {erro_sanitizado}")

@app.get("/health", tags=["Monitoramento"])
def health_check():
    """Verifica a integridade e disponibilidade do serviço."""
    return {
        "status": "healthy",
        "service": "agente-1-extracao",
        "timestamp": time.time(),
        "security": {
            "api_key_auth_enabled": api_key_ativa(),
            "prompt_injection_guard": True,
            "max_payload_chars": MAX_CHARS_CONTRATO,
        },
        "mcp_server": {
            "name": "agente1-extracao-contratos",
            "module": "mcp_server.py",
            "transports": ["stdio", "streamable-http"],
            "default_http_port": 8011,
            "tools": [
                "normalizar_prazos_e_datas",
                "extrair_e_validar_tabela_financeira",
                "consultar_cadastro_fornecedor",
            ],
        },
    }

@app.post(
    "/run",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=RunResponse,
    dependencies=[Depends(verificar_api_key)],
    tags=["Execução"],
    summary="Dispara a extração do contrato de forma assíncrona"
)
def run_extracao(requisicao: RunRequest, background_tasks: BackgroundTasks):
    """
    Recebe o texto bruto do contrato e inicia o processamento assíncrono.
    Retorna imediatamente 202 Accepted com o identificador 'task_id'.
    """
    task_id = str(uuid.uuid4())
    tarefas_db[task_id] = {
        "status": TaskStatus.PENDING,
        "created_at": time.time(),
        "completed_at": None,
        "data": None,
        "error": None
    }
    
    # Enfileira a tarefa assíncrona sem bloquear a resposta HTTP
    background_tasks.add_task(processar_contrato_background, task_id, requisicao.texto_contrato)
    
    return RunResponse(
        task_id=task_id,
        status=TaskStatus.PENDING,
        message="Processamento de extração iniciado com sucesso em segundo plano."
    )

@app.get(
    "/status/{task_id}",
    response_model=StatusResponse,
    dependencies=[Depends(verificar_api_key)],
    tags=["Monitoramento"],
    summary="Consulta o status e o resultado de uma tarefa"
)
def get_status(task_id: str):
    """
    Consulta o estado de processamento de uma tarefa específica.
    Estados possíveis: 'pending', 'done', 'error'.
    """
    if task_id not in tarefas_db:
        if task_id.startswith("demo-subworkflow-"):
            caminho_contrato = diretorio_atual / "contrato_exemplo.txt"
            texto_padrao = caminho_contrato.read_text(encoding="utf-8")
            tarefas_db[task_id] = {
                "status": TaskStatus.PENDING,
                "created_at": time.time(),
                "completed_at": None,
                "data": None,
                "error": None
            }
            threading.Thread(
                target=processar_contrato_background,
                args=(task_id, texto_padrao),
                daemon=True
            ).start()
        else:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Tarefa com task_id '{task_id}' não encontrada."
            )
    
    info = tarefas_db[task_id]
    return StatusResponse(
        task_id=task_id,
        status=info["status"],
        created_at=info["created_at"],
        completed_at=info["completed_at"],
        data=info["data"],
        error=info["error"]
    )


@app.get(
    "/fornecedores",
    dependencies=[Depends(verificar_api_key)],
    tags=["Dados Estruturados"],
    summary="Consulta fornecedores homologados na tabela relacional SQLite (somente leitura)",
)
def listar_fornecedores(q: Optional[str] = None) -> Dict[str, Any]:
    """Retorna registros da fonte estruturada `cadastro_fornecedores` com filtro textual opcional."""
    inicializar_fonte_estruturada_fornecedores()
    termo = (q or "").strip().lower()
    fornecedores: List[Dict[str, Any]] = []
    with sqlite3.connect(str(CAMINHO_BANCO_PADRAO), check_same_thread=False) as conn:
        rows = conn.execute(
            """
            SELECT cnpj, razao_social, nome_fantasia, situacao_cadastral,
                   score_compliance, limite_alcada_brl, categoria_risco,
                   data_homologacao, restricoes_juridicas
            FROM cadastro_fornecedores
            ORDER BY razao_social ASC
            """
        ).fetchall()
        for row in rows:
            restricao_limpa = sanitizar_texto_tool_output(str(row[8] or ""))
            registro = {
                "cnpj": row[0],
                "razao_social": row[1],
                "nome_fantasia": row[2],
                "situacao_cadastral": row[3],
                "score_compliance": row[4],
                "limite_alcada_brl": row[5],
                "categoria_risco": row[6],
                "data_homologacao": row[7],
                "restricoes_juridicas": restricao_limpa,
            }
            if termo:
                alvo = " ".join(str(v or "") for v in registro.values()).lower()
                if termo not in alvo:
                    continue
            fornecedores.append(registro)
    return {
        "fonte": "cadastro_fornecedores (SQLite)",
        "total": len(fornecedores),
        "fornecedores": fornecedores,
    }


@app.get(
    "/documentos",
    dependencies=[Depends(verificar_api_key)],
    tags=["Dados Não Estruturados"],
    summary="Lista minutas contratuais em texto livre e precedentes RAG (somente leitura)",
)
def listar_documentos_nao_estruturados(q: Optional[str] = None) -> Dict[str, Any]:
    """Retorna os arquivos de contrato em texto bruto e os documentos da tabela `rag_documentos`."""
    termo = (q or "").strip().lower()
    contratos: List[Dict[str, Any]] = []
    for nome_arquivo in ("contrato_exemplo.txt", "contrato_exemplo_2.txt"):
        caminho = diretorio_atual / nome_arquivo
        if caminho.exists():
            conteudo = caminho.read_text(encoding="utf-8")
            if termo and termo not in nome_arquivo.lower() and termo not in conteudo.lower():
                continue
            contratos.append(
                {
                    "arquivo": f"agent1/{nome_arquivo}",
                    "tamanho_chars": len(conteudo),
                    "conteudo": conteudo,
                }
            )

    precedentes: List[Dict[str, Any]] = []
    if CAMINHO_BANCO_PADRAO.exists():
        with sqlite3.connect(str(CAMINHO_BANCO_PADRAO), check_same_thread=False) as conn:
            tabela = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='rag_documentos'"
            ).fetchone()
            if tabela:
                rows = conn.execute(
                    "SELECT documento_id, titulo, categoria, conteudo FROM rag_documentos ORDER BY id ASC"
                ).fetchall()
                for doc_id, titulo, categoria, conteudo in rows:
                    conteudo_limpo = sanitizar_texto_tool_output(str(conteudo or ""))
                    item = {
                        "documento_id": doc_id,
                        "titulo": titulo,
                        "categoria": categoria,
                        "conteudo": conteudo_limpo,
                    }
                    if termo:
                        alvo = " ".join(str(v or "") for v in item.values()).lower()
                        if termo not in alvo:
                            continue
                    precedentes.append(item)

    return {
        "fonte": "contratos_texto_e_rag",
        "total_contratos": len(contratos),
        "total_precedentes_rag": len(precedentes),
        "contratos_nao_estruturados": contratos,
        "precedentes_rag": precedentes,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8001, reload=True)
