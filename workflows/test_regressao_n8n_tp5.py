"""
Suite de Operacionalizacao e Testes Regressivos Reais via n8n (TP5).

Executa de ponta a ponta sobre o motor real do n8n (v2.47.7):
1. Validacao estrutural dos workflows (`workflow_tp5_orquestrador_producao.json`,
   `workflow_tp5_error_handler.json`, `subworkflow_polling_assincrono.json`).
2. Provisionamento temporario de observabilidade e secrets:
   - Coletor HTTP de alertas em `127.0.0.1:8099/alertas`
   - Agente 1 (`127.0.0.1:8001`) com `AGENT1_API_KEY` habilitada
   - Agente 2 (`127.0.0.1:8002`) com `AGENT2_API_KEY` habilitada
   - Importacao via `n8n import:credentials` das credenciais `httpHeaderAuth` (arquivo temp)
   - Importacao e publicacao dos workflows via `n8n import:workflow` e `n8n publish:workflow`
   - Inicializacao do `n8n start` na porta `5678` com `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` e `$env`
3. Disparo real dos 4 cenarios regressivos via Webhook HTTP (`POST /webhook/tp5-analise-contrato`):
   - REG-01: Contrato padrao TechSolutions x Alfa (risco ALTO, score 86.67)
   - REG-02: Contrato totalmente conforme TechSolutions x CloudCorp com data extenso PT-BR (risco BAIXO, score 100.0)
   - REG-03: Contrato critico com FraudeTech SUSPENSA no CEIS + multa 30% + 36m + 15d (risco CRITICO)
   - REG-04: Falha de integracao no Agente 2 -> disparo automatico do Error Workflow (`Error Trigger`)
     e entrega real do alerta JSON ao webhook de observabilidade.
4. Extracao nativa das execucoes e `runData` (decodificando `flatted`) diretamente do
   `database.sqlite` do n8n, salvando:
   - `workflows/evidencia_execucao_n8n_tp5.json`
   - `evaluation/evidencia_testes_regressivos_tp5.json`
"""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
N8N_CMD = Path(os.environ["LOCALAPPDATA"]) / "npm-cache" / "_npx" / "a8a7eec953f1f314" / "node_modules" / ".bin" / "n8n.cmd"
N8N_DB = Path(os.environ["USERPROFILE"]) / ".n8n" / "database.sqlite"
PROJECT_ID = "Cw8KhcCifuksUSbY"
USER_ID = "08d6e6e5-752f-4046-8bc2-df64f64a327b"

ALERTAS_RECEBIDOS: List[Dict[str, Any]] = []
ALERTAS_LOCK = threading.Lock()


class _AlertCollectorHandler(BaseHTTPRequestHandler):
    """Recebe alertas POST enviados pelo Error Workflow do n8n."""

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length).decode("utf-8", errors="replace")
        try:
            payload = json.loads(body) if body else {}
        except Exception:
            payload = {"raw": body}
        with ALERTAS_LOCK:
            ALERTAS_RECEBIDOS.append(
                {
                    "recebido_em_utc": datetime.now(timezone.utc).isoformat(),
                    "path": self.path,
                    "payload": payload,
                }
            )
        resp = json.dumps({"status": "ALERTA_REGISTRADO"}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(resp)))
        self.end_headers()
        self.wfile.write(resp)

    def log_message(self, format: str, *args: Any) -> None:
        return


def _decodificar_flatted(raw_json: str) -> Any:
    """Decodifica payload serializado em `flatted` pelo banco SQLite do n8n."""
    arr = json.loads(raw_json)
    if not isinstance(arr, list) or not arr:
        return arr
    memo: Dict[int, Any] = {}

    def resolver(idx: int) -> Any:
        if idx in memo:
            return memo[idx]
        val = arr[idx]
        if isinstance(val, list):
            out_list: List[Any] = []
            memo[idx] = out_list
            for item in val:
                if isinstance(item, str) and item.isdigit():
                    out_list.append(resolver(int(item)))
                else:
                    out_list.append(item)
            return out_list
        if isinstance(val, dict):
            out_dict: Dict[str, Any] = {}
            memo[idx] = out_dict
            for k, v in val.items():
                if isinstance(v, str) and v.isdigit():
                    out_dict[k] = resolver(int(v))
                else:
                    out_dict[k] = v
            return out_dict
        memo[idx] = val
        return val

    return resolver(0)


def validar_estrutura_workflows_tp5() -> None:
    """Valida nos, conexoes, $env, credenciais e Error Trigger nos workflows TP5."""
    print("\n[1/5] Validando estrutura dos workflows n8n TP5...")
    wf_orq_path = ROOT_DIR / "workflows" / "workflow_tp5_orquestrador_producao.json"
    wf_err_path = ROOT_DIR / "workflows" / "workflow_tp5_error_handler.json"
    wf_sub_path = ROOT_DIR / "workflows" / "subworkflow_polling_assincrono.json"

    wf_orq = json.loads(wf_orq_path.read_text(encoding="utf-8"))
    wf_err = json.loads(wf_err_path.read_text(encoding="utf-8"))
    wf_sub = json.loads(wf_sub_path.read_text(encoding="utf-8"))

    assert wf_orq["settings"].get("errorWorkflow") == "wfErrTp5Contratos01"
    nodes_orq = {n["name"]: n for n in wf_orq["nodes"]}
    for nome in (
        "Webhook Producao (POST /tp5-analise-contrato)",
        "Carregar Configuracao e Validar Entrada",
        "Agente 1: Submeter POST /run",
        "Agente 1: Consultar GET /status",
        "Agente 1 Falhou ou Timeout?",
        "Roteador: Dados Válidos para Auditoria?",
        "Agente 2: Submeter POST /run",
        "Agente 2: Consultar GET /status",
        "Agente 2 Falhou ou Timeout?",
        "Propagar Falha para Error Workflow",
        "Merge Agente 1 e Agente 2",
        "Consolidar Dossiê Contratual Final",
        "AI Agent de Governança Estratégica",
        "Fallback Determinístico de Governança",
        "Dossiê Executivo Homologado",
        "Responder Webhook Producao",
    ):
        assert nome in nodes_orq, f"No obrigatorio ausente no orquestrador TP5: {nome}"

    for src, tipos in wf_orq["connections"].items():
        assert src in nodes_orq, f"Origem inexistente em connections: {src}"
        for outputs in tipos.values():
            for branch in outputs:
                for edge in branch:
                    assert edge["node"] in nodes_orq, f"Destino inexistente em connections: {edge['node']}"

    for http_nome in (
        "Agente 1: Submeter POST /run",
        "Agente 1: Consultar GET /status",
        "Agente 2: Submeter POST /run",
        "Agente 2: Consultar GET /status",
    ):
        n = nodes_orq[http_nome]
        assert n.get("retryOnFail") is True and n.get("maxTries") == 3
        assert "httpHeaderAuth" in (n.get("credentials") or {})

    txt_orq = wf_orq_path.read_text(encoding="utf-8")
    assert "$env" in txt_orq and "sk-or-" not in txt_orq and "tp5-secret" not in txt_orq

    nodes_err = {n["name"]: n for n in wf_err["nodes"]}
    assert nodes_err["Error Trigger"]["type"] == "n8n-nodes-base.errorTrigger"
    for src, tipos in wf_err["connections"].items():
        assert src in nodes_err
        for outputs in tipos.values():
            for branch in outputs:
                for edge in branch:
                    assert edge["node"] in nodes_err

    assert "$env" in json.dumps(wf_sub)
    print(" -> [OK] Todos os 3 workflows validados (Error Trigger, retries, $env, Vault e integridade de grafo).")


def _encerrar_arvore_processo(proc: Optional[subprocess.Popen]) -> None:
    if not proc:
        return
    if proc.poll() is None:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                text=True,
            )
        else:
            proc.terminate()
            proc.wait(timeout=5)


def _executar_cli_n8n(args: List[str], env: Dict[str, str]) -> str:
    if not N8N_CMD.exists():
        raise FileNotFoundError(f"Binario n8n.cmd nao encontrado em {N8N_CMD}")
    proc = subprocess.run(
        ["cmd", "/c", str(N8N_CMD), *args],
        cwd=str(ROOT_DIR),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Falha n8n CLI ({' '.join(args)} rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc.stdout + "\n" + proc.stderr


def _aguardar_http(url: str, nome: str, timeout_s: float = 45.0) -> None:
    prazo = time.monotonic() + timeout_s
    while time.monotonic() < prazo:
        try:
            r = requests.get(url, timeout=2)
            if r.status_code == 200:
                print(f" -> [{nome}] Saudavel em {url}")
                return
        except Exception:
            pass
        time.sleep(0.5)
    raise TimeoutError(f"Timeout aguardando {nome} em {url}")


def _aguardar_publicacao_n8n(timeout_s: float = 45.0) -> None:
    """Aguarda o lider do n8n drenar workflow_publication_outbox e registrar o webhook TP5."""
    prazo = time.monotonic() + timeout_s
    while time.monotonic() < prazo:
        conn = sqlite3.connect(f"file:{N8N_DB}?mode=ro", uri=True)
        cur = conn.cursor()
        falhas = cur.execute(
            """
            SELECT workflowId, status, errorMessage
            FROM workflow_publication_outbox
            WHERE workflowId IN ('wfErrTp5Contratos01', 'wfOrqTp5Contratos01')
              AND status = 'failed'
            """
        ).fetchall()
        if falhas:
            conn.close()
            raise RuntimeError(f"Falha ao publicar workflows no outbox n8n: {falhas}")

        pendentes = cur.execute(
            """
            SELECT COUNT(*)
            FROM workflow_publication_outbox
            WHERE workflowId IN ('wfErrTp5Contratos01', 'wfOrqTp5Contratos01')
              AND status IN ('pending', 'in_progress')
            """
        ).fetchone()[0]
        wh_ok = cur.execute(
            """
            SELECT COUNT(*)
            FROM webhook_entity
            WHERE workflowId = 'wfOrqTp5Contratos01'
              AND webhookPath = 'tp5-analise-contrato'
            """
        ).fetchone()[0]
        conn.close()
        if pendentes == 0 and wh_ok >= 1:
            print(" -> [n8n v2.47.7] Outbox drenado e webhook POST /webhook/tp5-analise-contrato registrado.")
            return
        time.sleep(0.5)
    raise TimeoutError("Timeout aguardando n8n drenar workflow_publication_outbox e registrar webhook_entity.")


def _disparar_webhook_com_retry(url: str, payload: Dict[str, Any], espera_erro_http: bool = False) -> Tuple[int, Dict[str, Any]]:
    """Dispara o webhook do n8n aguardando caso o endpoint ainda esteja concluindo o mount no boot."""
    ultimo_exc: Optional[Exception] = None
    for tentativa in range(6):
        try:
            r = requests.post(url, json=payload, timeout=150)
            if r.status_code == 404 and tentativa < 5:
                time.sleep(1.5)
                continue
            try:
                body = r.json()
            except Exception:
                body = {"raw_text": r.text}
            if not espera_erro_http:
                assert r.status_code == 200, f"HTTP inesperado {r.status_code}: {body}"
            return r.status_code, body
        except Exception as exc:
            ultimo_exc = exc
            time.sleep(1.0)
    raise RuntimeError(f"Falha ao chamar webhook {url}: {ultimo_exc}")


def _consultar_execucoes_n8n(desde_id: int) -> List[Dict[str, Any]]:
    """Le execucoes reais gravadas pelo n8n no SQLite e decodifica runData (flatted)."""
    conn = sqlite3.connect(f"file:{N8N_DB}?mode=ro", uri=True)
    cur = conn.cursor()
    rows = cur.execute(
        """
        SELECT e.id, e.workflowId, w.name, e.status, e.mode, e.startedAt, e.stoppedAt, d.data
        FROM execution_entity e
        JOIN workflow_entity w ON w.id = e.workflowId
        LEFT JOIN execution_data d ON d.executionId = e.id
        WHERE e.id > ?
        ORDER BY e.id ASC
        """,
        (desde_id,),
    ).fetchall()
    conn.close()

    resultado: List[Dict[str, Any]] = []
    for eid, wid, wname, status, mode, started_at, stopped_at, raw_data in rows:
        nos_executados: List[str] = []
        erro_exec: Optional[str] = None
        ultima_saida: Dict[str, Any] = {}
        if raw_data:
            decodificado = _decodificar_flatted(raw_data)
            rdata = (decodificado or {}).get("resultData", {})
            run_data = rdata.get("runData") or {}
            nos_executados = list(run_data.keys())
            if isinstance(rdata.get("error"), dict):
                erro_exec = rdata["error"].get("message")
            if nos_executados:
                ultimo_no = nos_executados[-1]
                runs = run_data.get(ultimo_no) or []
                if runs and isinstance(runs[-1], dict):
                    try:
                        ultima_saida = runs[-1]["data"]["main"][0][0]["json"]
                    except Exception:
                        ultima_saida = {}
        resultado.append(
            {
                "executionId": eid,
                "workflowId": wid,
                "workflowName": wname,
                "status": status,
                "mode": mode,
                "startedAt": started_at,
                "stoppedAt": stopped_at,
                "nos_executados": nos_executados,
                "erro_execucao": erro_exec,
                "ultimo_output_json": ultima_saida,
            }
        )
    return resultado


def main() -> None:
    print("=" * 78)
    print("OPERACIONALIZACAO n8n + TESTES REGRESSIVOS REAIS (TP5)")
    print("=" * 78)

    validar_estrutura_workflows_tp5()

    chave_a1 = "tp5-secret-agent1-n8n"
    chave_a2 = "tp5-secret-agent2-n8n"

    # Descobre ultimo executionId existente antes dos testes
    conn_init = sqlite3.connect(f"file:{N8N_DB}?mode=ro", uri=True)
    max_exec_antes = conn_init.execute("SELECT COALESCE(MAX(id), 0) FROM execution_entity").fetchone()[0]
    conn_init.close()

    http_alert_srv = HTTPServer(("127.0.0.1", 8099), _AlertCollectorHandler)
    alert_thread = threading.Thread(target=http_alert_srv.serve_forever, daemon=True)
    alert_thread.start()
    print("\n[2/5] Coletor de alertas de observabilidade ativo em http://127.0.0.1:8099/alertas")

    proc_a1: Optional[subprocess.Popen] = None
    proc_a2: Optional[subprocess.Popen] = None
    proc_n8n: Optional[subprocess.Popen] = None
    cred_temp_path: Optional[Path] = None
    n8n_log_path: Optional[Path] = None
    n8n_log_fh = None

    n8n_env = os.environ.copy()
    n8n_env["PYTHONUTF8"] = "1"
    n8n_env["PYTHONIOENCODING"] = "utf-8"
    n8n_env["N8N_HOST"] = "127.0.0.1"
    n8n_env["N8N_PORT"] = "5678"
    n8n_env["WEBHOOK_URL"] = "http://127.0.0.1:5678/"
    n8n_env["N8N_BLOCK_ENV_ACCESS_IN_NODE"] = "false"
    n8n_env["APP_ENV"] = "production"
    n8n_env["AGENT1_BASE_URL"] = "http://127.0.0.1:8001"
    n8n_env["AGENT2_BASE_URL"] = "http://127.0.0.1:8002"
    n8n_env["POLLING_INTERVAL_SECONDS"] = "1"
    n8n_env["POLLING_MAX_ATTEMPTS"] = "60"
    n8n_env["HTTP_TIMEOUT_MS"] = "20000"
    n8n_env["OPENROUTER_BASE_URL"] = "https://openrouter.ai/api/v1"
    n8n_env["OPENROUTER_MODEL"] = "nvidia/nemotron-3.5-lightning:free"
    n8n_env["N8N_ALERT_WEBHOOK_URL"] = "http://127.0.0.1:8099/alertas"
    n8n_env["N8N_ALERT_CHANNEL"] = "#alertas-contratos-tp5"

    try:
        # 1. Importar credenciais X-API-Key temporarias + workflows TP5 no banco do n8n
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
            json.dump(
                [
                    {
                        "id": "cred-agente1-apikey-tp5",
                        "name": "Agente 1 API Key (TP5)",
                        "type": "httpHeaderAuth",
                        "data": {"name": "X-API-Key", "value": chave_a1},
                    },
                    {
                        "id": "cred-agente2-apikey-tp5",
                        "name": "Agente 2 API Key (TP5)",
                        "type": "httpHeaderAuth",
                        "data": {"name": "X-API-Key", "value": chave_a2},
                    },
                ],
                tf,
            )
            cred_temp_path = Path(tf.name)

        _executar_cli_n8n(
            ["import:credentials", f"--input={cred_temp_path}", f"--projectId={PROJECT_ID}"],
            n8n_env,
        )
        _executar_cli_n8n(
            [
                "import:workflow",
                f"--input={ROOT_DIR / 'workflows' / 'workflow_tp5_error_handler.json'}",
                f"--projectId={PROJECT_ID}",
            ],
            n8n_env,
        )
        _executar_cli_n8n(
            [
                "import:workflow",
                f"--input={ROOT_DIR / 'workflows' / 'workflow_tp5_orquestrador_producao.json'}",
                f"--projectId={PROJECT_ID}",
            ],
            n8n_env,
        )
        _executar_cli_n8n(["publish:workflow", "--id=wfErrTp5Contratos01"], n8n_env)
        _executar_cli_n8n(["publish:workflow", "--id=wfOrqTp5Contratos01"], n8n_env)
        print(" -> [OK] Credenciais (httpHeaderAuth) e workflows TP5 importados e publicados no n8n.")

        # 2. Subir Agente 1, Agente 2 (protegidos por X-API-Key) e n8n
        print("\n[3/5] Iniciando Agente 1 (8001), Agente 2 (8002) e n8n real (5678)...")
        env_a1 = os.environ.copy()
        env_a1["PYTHONUTF8"] = "1"
        env_a1["AGENT1_API_KEY"] = chave_a1
        proc_a1 = subprocess.Popen(
            [sys.executable, "-u", "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8001"],
            cwd=str(ROOT_DIR / "agent1"),
            env=env_a1,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        env_a2 = os.environ.copy()
        env_a2["PYTHONUTF8"] = "1"
        env_a2["AGENT2_API_KEY"] = chave_a2
        proc_a2 = subprocess.Popen(
            [sys.executable, "-u", "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8002"],
            cwd=str(ROOT_DIR / "agent2"),
            env=env_a2,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        _aguardar_http("http://127.0.0.1:8001/health", "Agente 1")
        _aguardar_http("http://127.0.0.1:8002/health", "Agente 2")
        assert requests.get("http://127.0.0.1:8001/health", timeout=2).json()["security"]["api_key_auth_enabled"] is True
        assert requests.get("http://127.0.0.1:8002/health", timeout=2).json()["security"]["api_key_auth_enabled"] is True

        n8n_log_path = Path(tempfile.gettempdir()) / f"n8n_tp5_boot_{os.getpid()}.log"
        n8n_log_fh = open(n8n_log_path, "w", encoding="utf-8", errors="replace")
        proc_n8n = subprocess.Popen(
            ["cmd", "/c", str(N8N_CMD), "start"],
            cwd=str(ROOT_DIR),
            env=n8n_env,
            stdout=n8n_log_fh,
            stderr=subprocess.STDOUT,
        )
        _aguardar_http("http://127.0.0.1:5678/healthz", "n8n v2.47.7", timeout_s=90.0)
        _aguardar_publicacao_n8n(timeout_s=45.0)
        time.sleep(1.0)

        webhook_url = "http://127.0.0.1:5678/webhook/tp5-analise-contrato"

        # 3. Executar os 4 cenarios regressivos via Webhook real do n8n
        print("\n[4/5] Executando 4 cenarios de testes regressivos via Webhook real do n8n...")

        cenarios_definicao = [
            {
                "id": "REG-01",
                "descricao": "Contrato padrao TechSolutions x Alfa (alcada Diretoria + multa 20%, risco ALTO)",
                "input": {
                    "contrato_id": "CTR-REG-01",
                    "cenario_teste": "REG-01",
                    "solicitante": "Suite Regressiva TP5",
                    "texto_contrato": (
                        "CONTRATO DE PRESTAÇÃO DE SERVIÇOS DE DESENVOLVIMENTO DE INTELIGÊNCIA ARTIFICIAL\n\n"
                        "CONTRATANTE: TechSolutions Ltda., CNPJ 12.345.678/0001-90.\n"
                        "CONTRATADA: Alfa Consultoria em IA S.A., CNPJ 98.765.432/0001-10.\n\n"
                        "CLÁUSULA PRIMEIRA - DO OBJETO\n"
                        "Desenvolvimento e sustentação de agentes autônomos de IA.\n\n"
                        "CLÁUSULA SEGUNDA - DO VALOR E FORMA DE PAGAMENTO\n"
                        "Valor global de R$ 120.000,00 divididos em 12 parcelas mensais de R$ 10.000,00.\n\n"
                        "CLÁUSULA TERCEIRA - DA VIGÊNCIA\n"
                        "Vigência de 12 meses, iniciando-se em 15/01/2026, com aviso prévio de 30 dias.\n\n"
                        "CLÁUSULA QUARTA - DA RESCISÃO E MULTA\n"
                        "Multa rescisória de 20% sobre o saldo remanescente."
                    ),
                },
                "esperado": {
                    "http_status": 200,
                    "valor_total_brl": 120000.0,
                    "score_conformidade": 86.67,
                    "nivel_risco_geral": "ALTO",
                    "decisao_governanca": "BLOQUEADO_REVISAO_JURIDICA_OBRIGATORIA",
                },
            },
            {
                "id": "REG-02",
                "descricao": "Contrato totalmente conforme TechSolutions x CloudCorp (data PT-BR extenso + risco BAIXO)",
                "input": {
                    "contrato_id": "CTR-REG-02",
                    "cenario_teste": "REG-02",
                    "solicitante": "Suite Regressiva TP5",
                    "texto_contrato": (
                        "CONTRATO DE INFRAESTRUTURA DE NUVEM CORPORATIVA\n\n"
                        "CONTRATANTE: TechSolutions Ltda., CNPJ 12.345.678/0001-90.\n"
                        "CONTRATADA: CloudCorp Soluções Digitais Ltda., CNPJ 23.456.789/0001-01.\n\n"
                        "CLÁUSULA PRIMEIRA - DO OBJETO\n"
                        "Locação de clusters dedicados em nuvem para cargas de trabalho de IA.\n\n"
                        "CLÁUSULA SEGUNDA - DO VALOR E FORMA DE PAGAMENTO\n"
                        "Valor global de R$ 60.000,00 divididos em 12 parcelas mensais de R$ 5.000,00.\n\n"
                        "CLÁUSULA TERCEIRA - DA VIGÊNCIA\n"
                        "Vigência de 12 meses, com início em 1º de março de 2026 e aviso prévio de 45 dias.\n\n"
                        "CLÁUSULA QUARTA - DA RESCISÃO E MULTA\n"
                        "Multa rescisória compensatória de 8% sobre o saldo remanescente."
                    ),
                },
                "esperado": {
                    "http_status": 200,
                    "data_inicio_iso": "2026-03-01",
                    "valor_total_brl": 60000.0,
                    "score_conformidade": 100.0,
                    "nivel_risco_geral": "BAIXO",
                    "decisao_governanca": "APROVADO_SUMARIAMENTE",
                },
            },
            {
                "id": "REG-03",
                "descricao": "Contrato critico com FraudeTech SUSPENSA no CEIS + multa 30% + 36 meses + aviso 15d",
                "input": {
                    "contrato_id": "CTR-REG-03",
                    "cenario_teste": "REG-03",
                    "solicitante": "Suite Regressiva TP5",
                    "texto_contrato": (
                        "CONTRATO EMERGENCIAL DE AUTOMACAO LEGADA\n\n"
                        "CONTRATANTE: TechSolutions Ltda., CNPJ 12.345.678/0001-90.\n"
                        "CONTRATADA: FraudeTech Serviços Suspensos ME, CNPJ 99.888.777/0001-66.\n\n"
                        "CLÁUSULA PRIMEIRA - DO OBJETO\n"
                        "Suporte operacional a rotinas automatizadas.\n\n"
                        "CLÁUSULA SEGUNDA - DO VALOR E FORMA DE PAGAMENTO\n"
                        "Valor global de R$ 240.000,00 em 24 parcelas mensais de R$ 10.000,00.\n\n"
                        "CLÁUSULA TERCEIRA - DA VIGÊNCIA\n"
                        "Vigência de 36 meses com início em 01/06/2026 e aviso prévio mínimo de 15 dias.\n\n"
                        "CLÁUSULA QUARTA - DA RESCISÃO E MULTA\n"
                        "Multa rescisória imotivada fixada em 30% sobre o saldo remanescente."
                    ),
                },
                "esperado": {
                    "http_status": 200,
                    "situacao_cadastral": "SUSPENSA",
                    "nivel_risco_geral": "CRITICO",
                    "itens_nao_conformes": 3,
                    "decisao_governanca": "BLOQUEADO_REVISAO_JURIDICA_OBRIGATORIA",
                },
            },
        ]

        resultados_regressivos: List[Dict[str, Any]] = []

        for cen in cenarios_definicao:
            code_http, body = _disparar_webhook_com_retry(webhook_url, cen["input"], espera_erro_http=False)
            assert body.get("status_pipeline") == "FINALIZADO_COM_SUCESSO", f"{cen['id']} falhou: {body}"
            dt = body["dossie_tecnico"]
            contrato = dt["contrato"]
            aud = dt["auditoria_conformidade"]
            esp = cen["esperado"]

            assert contrato["financeiro"]["valor_total_brl"] == esp.get("valor_total_brl", contrato["financeiro"]["valor_total_brl"])
            if "data_inicio_iso" in esp:
                assert contrato["vigencia"]["data_inicio_iso"] == esp["data_inicio_iso"]
            if "situacao_cadastral" in esp:
                assert contrato["fornecedor_homologado"]["situacao_cadastral"] == esp["situacao_cadastral"]
            if "score_conformidade" in esp:
                assert aud["score_conformidade"] == esp["score_conformidade"]
            if "itens_nao_conformes" in esp:
                assert aud["itens_nao_conformes"] == esp["itens_nao_conformes"]
            assert aud["nivel_risco_geral"] == esp["nivel_risco_geral"]
            assert dt["decisao_governanca"] == esp["decisao_governanca"]
            assert body.get("modo_governanca") == "llm_ai_agent_n8n", (
                f"{cen['id']} caiu em fallback ({body.get('modo_governanca')}): {body.get('motivo_fallback_llm')}"
            )
            assert not body.get("motivo_fallback_llm"), (
                f"{cen['id']} retornou motivo_fallback_llm: {body.get('motivo_fallback_llm')}"
            )

            resultados_regressivos.append(
                {
                    "id": cen["id"],
                    "descricao": cen["descricao"],
                    "input_resumo": {
                        "contrato_id": cen["input"]["contrato_id"],
                        "tamanho_texto_chars": len(cen["input"]["texto_contrato"]),
                    },
                    "output_esperado": esp,
                    "output_obtido": {
                        "http_status": code_http,
                        "status_pipeline": body["status_pipeline"],
                        "n8n_execution_id": int(body["n8n_execution_id"]),
                        "modo_governanca": body["modo_governanca"],
                        "valor_total_brl": contrato["financeiro"]["valor_total_brl"],
                        "data_inicio_iso": contrato["vigencia"]["data_inicio_iso"],
                        "situacao_cadastral": (contrato.get("fornecedor_homologado") or {}).get("situacao_cadastral"),
                        "score_conformidade": aud["score_conformidade"],
                        "nivel_risco_geral": aud["nivel_risco_geral"],
                        "itens_nao_conformes": aud["itens_nao_conformes"],
                        "decisao_governanca": dt["decisao_governanca"],
                    },
                    "status": "PASS",
                }
            )
            print(
                f" -> [PASS] {cen['id']} (n8n execId={body['n8n_execution_id']} | "
                f"Score={aud['score_conformidade']} | Risco={aud['nivel_risco_geral']} | "
                f"Modo={body['modo_governanca']})"
            )

        # Cenario REG-04: Falha simulada no Agente 2 -> Disparo automatico do Error Trigger
        with ALERTAS_LOCK:
            qtd_alertas_antes = len(ALERTAS_RECEBIDOS)

        reg04_input = {
            **cenarios_definicao[0]["input"],
            "contrato_id": "CTR-REG-04-FALHA",
            "cenario_teste": "REG-04",
            "agent2_url_override": "http://127.0.0.1:18999",
        }
        code_err, body_err = _disparar_webhook_com_retry(webhook_url, reg04_input, espera_erro_http=True)
        assert code_err >= 400, f"Esperado erro HTTP em REG-04, obteve {code_err}: {body_err}"

        # Aguarda o Error Workflow executar e entregar o alerta ao coletor local
        alerta_capturado: Optional[Dict[str, Any]] = None
        prazo = time.monotonic() + 15.0
        while time.monotonic() < prazo:
            with ALERTAS_LOCK:
                if len(ALERTAS_RECEBIDOS) > qtd_alertas_antes:
                    alerta_capturado = ALERTAS_RECEBIDOS[-1]
                    break
            time.sleep(0.3)

        assert alerta_capturado is not None, "Error Workflow nao enviou alerta ao coletor HTTP dentro de 15s!"
        pl_alerta = alerta_capturado["payload"]
        assert pl_alerta.get("origem_classificada") == "AGENTE_2_CONFORMIDADE"
        assert pl_alerta.get("severidade") == "CRITICA"

        # 4. Extrair evidencias nativas diretamente do database.sqlite do n8n
        print("\n[5/5] Extraindo execucoes nativas do banco SQLite do n8n...")
        time.sleep(1.0)
        execucoes_n8n = _consultar_execucoes_n8n(max_exec_antes)

        exec_error_wf = [
            e for e in execucoes_n8n if e["workflowId"] == "wfErrTp5Contratos01" and e["mode"] == "error" and e["status"] == "success"
        ]
        exec_falha_orq = [
            e for e in execucoes_n8n if e["workflowId"] == "wfOrqTp5Contratos01" and e["status"] == "error"
        ]
        exec_sucesso_orq = [
            e for e in execucoes_n8n if e["workflowId"] == "wfOrqTp5Contratos01" and e["status"] == "success"
        ]

        assert len(exec_sucesso_orq) >= 3, f"Esperado >= 3 execucoes success do orquestrador, obtido {len(exec_sucesso_orq)}"
        assert len(exec_falha_orq) >= 1, "Esperado >= 1 execucao error do orquestrador (REG-04)"
        assert len(exec_error_wf) >= 1, "Esperado >= 1 execucao mode=error do Error Workflow (REG-04)"

        resultados_regressivos.append(
            {
                "id": "REG-04",
                "descricao": "Falha de integracao no Agente 2 dispara Error Workflow (Error Trigger) e notifica alerta CRITICO",
                "input_resumo": {
                    "contrato_id": "CTR-REG-04-FALHA",
                    "agent2_url_override": "http://127.0.0.1:18999",
                },
                "output_esperado": {
                    "orquestrador_status": "error",
                    "error_workflow_mode": "error",
                    "error_workflow_status": "success",
                    "alerta_origem": "AGENTE_2_CONFORMIDADE",
                    "alerta_severidade": "CRITICA",
                },
                "output_obtido": {
                    "http_status_webhook": code_err,
                    "orquestrador_execution_id": exec_falha_orq[-1]["executionId"],
                    "orquestrador_status": exec_falha_orq[-1]["status"],
                    "error_workflow_execution_id": exec_error_wf[-1]["executionId"],
                    "error_workflow_mode": exec_error_wf[-1]["mode"],
                    "error_workflow_status": exec_error_wf[-1]["status"],
                    "alerta_recebido": pl_alerta,
                },
                "status": "PASS",
            }
        )
        print(
            f" -> [PASS] REG-04 (n8n execId_falha={exec_falha_orq[-1]['executionId']} -> "
            f"ErrorTrigger execId={exec_error_wf[-1]['executionId']} | Alerta={pl_alerta.get('origem_classificada')})"
        )

        # Salvar evidencia nativa de execucao do n8n (responde diretamente ao feedback do TP4)
        evidencia_n8n = {
            "gerado_em_utc": datetime.now(timezone.utc).isoformat(),
            "origem_evidencia": "Execucoes reais nativas capturadas diretamente do motor n8n v2.47.7 (database.sqlite + webhook HTTP)",
            "workflows_ativos": [
                {
                    "id": "wfOrqTp5Contratos01",
                    "name": "TP5 - Orquestrador Multi-Agentes Producao",
                    "webhook_endpoint": webhook_url,
                },
                {
                    "id": "wfErrTp5Contratos01",
                    "name": "TP5 - Error Workflow (Observabilidade e Roteamento de Falhas)",
                },
            ],
            "variaveis_ambiente_injetadas": [
                "N8N_BLOCK_ENV_ACCESS_IN_NODE",
                "APP_ENV",
                "AGENT1_BASE_URL",
                "AGENT2_BASE_URL",
                "POLLING_INTERVAL_SECONDS",
                "POLLING_MAX_ATTEMPTS",
                "HTTP_TIMEOUT_MS",
                "OPENROUTER_BASE_URL",
                "OPENROUTER_MODEL",
                "N8N_ALERT_WEBHOOK_URL",
                "N8N_ALERT_CHANNEL",
            ],
            "credenciais_vault_utilizadas": [
                {"id": "cred-agente1-apikey-tp5", "type": "httpHeaderAuth", "header": "X-API-Key"},
                {"id": "cred-agente2-apikey-tp5", "type": "httpHeaderAuth", "header": "X-API-Key"},
                {"id": "cred-openrouter-tp4", "type": "openAiApi"},
            ],
            "execucoes_registradas_n8n": execucoes_n8n,
            "alertas_error_trigger_capturados": ALERTAS_RECEBIDOS,
        }
        ev_n8n_path = ROOT_DIR / "workflows" / "evidencia_execucao_n8n_tp5.json"
        ev_n8n_path.write_text(json.dumps(evidencia_n8n, indent=2, ensure_ascii=False), encoding="utf-8")

        ev_reg_path = ROOT_DIR / "evaluation" / "evidencia_testes_regressivos_tp5.json"
        ev_reg_path.write_text(
            json.dumps(
                {
                    "gerado_em_utc": datetime.now(timezone.utc).isoformat(),
                    "etapa": "TP5 - Operacionalizacao n8n e Testes Regressivos",
                    "total_cenarios": len(resultados_regressivos),
                    "total_aprovados": sum(1 for r in resultados_regressivos if r["status"] == "PASS"),
                    "cenarios": resultados_regressivos,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        print(f"\n[SUCESSO] Evidencia nativa n8n gravada em: {ev_n8n_path}")
        print(f"[SUCESSO] Evidencia regressiva gravada em: {ev_reg_path}")

    finally:
        _encerrar_arvore_processo(proc_n8n)
        _encerrar_arvore_processo(proc_a1)
        _encerrar_arvore_processo(proc_a2)
        if n8n_log_fh:
            try:
                n8n_log_fh.close()
            except Exception:
                pass
        if n8n_log_path and n8n_log_path.exists():
            n8n_log_path.unlink(missing_ok=True)
        try:
            http_alert_srv.shutdown()
            http_alert_srv.server_close()
        except Exception:
            pass
        if cred_temp_path and cred_temp_path.exists():
            cred_temp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
