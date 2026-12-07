# Script de inicializacao rapida para apresentacao em laboratorio (Windows PowerShell)
# Sobe Agente 1 (:8001), Agente 2 (:8002) e n8n (:5678) com Chatbot Web liberado.

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PythonExe = Join-Path $Root ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    throw "Ambiente virtual .venv nao encontrado em $PythonExe"
}

$N8nBin = Join-Path $env:LOCALAPPDATA "npm-cache\_npx\a8a7eec953f1f314\node_modules\.bin\n8n.cmd"
if (-not (Test-Path $N8nBin)) {
    $N8nCmd = Get-Command n8n -ErrorAction SilentlyContinue
    if ($N8nCmd) {
        $N8nBin = $N8nCmd.Source
    } else {
        $N8nBin = "npx"
    }
}

Write-Host "[1/3] Iniciando Agente 1 (http://127.0.0.1:8001)..." -ForegroundColor Cyan
Start-Process -FilePath $PythonExe `
    -ArgumentList "-u -m uvicorn main:app --host 127.0.0.1 --port 8001" `
    -WorkingDirectory (Join-Path $Root "agent1")

Write-Host "[2/3] Iniciando Agente 2 (http://127.0.0.1:8002)..." -ForegroundColor Cyan
Start-Process -FilePath $PythonExe `
    -ArgumentList "-u -m uvicorn main:app --host 127.0.0.1 --port 8002" `
    -WorkingDirectory (Join-Path $Root "agent2")

Write-Host "[3/3] Iniciando n8n com `$env liberado (http://127.0.0.1:5678)..." -ForegroundColor Cyan
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:N8N_HOST = "127.0.0.1"
$env:N8N_PORT = "5678"
$env:WEBHOOK_URL = "http://127.0.0.1:5678/"
$env:N8N_BLOCK_ENV_ACCESS_IN_NODE = "false"
$env:APP_ENV = "production"
$env:AGENT1_BASE_URL = "http://127.0.0.1:8001"
$env:AGENT2_BASE_URL = "http://127.0.0.1:8002"
$env:POLLING_INTERVAL_SECONDS = "1"
$env:POLLING_MAX_ATTEMPTS = "60"
$env:HTTP_TIMEOUT_MS = "20000"
$env:OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
$env:OPENROUTER_MODEL = "nvidia/nemotron-3.5-lightning:free"
$env:N8N_ALERT_WEBHOOK_URL = "http://127.0.0.1:8099/alertas"
$env:N8N_ALERT_CHANNEL = "#alertas-contratos-tp5"

$n8nArgs = if ($N8nBin -eq "npx") { "n8n start" } else { "start" }
Start-Process -FilePath "cmd.exe" -ArgumentList "/c `"$N8nBin`" $n8nArgs" -WorkingDirectory $Root

Write-Host "`nAguardando servicos responderem..." -ForegroundColor Yellow
$deadline = (Get-Date).AddSeconds(60)
while ((Get-Date) -lt $deadline) {
    try {
        $r1 = Invoke-WebRequest -Uri "http://127.0.0.1:8001/health" -UseBasicParsing -TimeoutSec 2
        $r2 = Invoke-WebRequest -Uri "http://127.0.0.1:8002/health" -UseBasicParsing -TimeoutSec 2
        $rn = Invoke-WebRequest -Uri "http://127.0.0.1:5678/healthz" -UseBasicParsing -TimeoutSec 2
        if ($r1.StatusCode -eq 200 -and $r2.StatusCode -eq 200 -and $rn.StatusCode -eq 200) {
            Write-Host "`nSERVICOS PRONTOS PARA A APRESENTACAO!" -ForegroundColor Green
            Write-Host " -> Chatbot Web (visual para o professor): http://127.0.0.1:5678/webhook/chatbot-contratos-tp5/chat"
            Write-Host " -> Workflow do Chatbot no Editor n8n:   http://127.0.0.1:5678/workflow/wfChatTp5Contratos01"
            Write-Host " -> Orquestrador Assincrono:            http://127.0.0.1:5678/workflow/wfOrqTp5Contratos01"
            Write-Host " -> Error Workflow (Error Trigger):      http://127.0.0.1:5678/workflow/wfErrTp5Contratos01"
            exit 0
        }
    } catch {
        Start-Sleep -Seconds 1
    }
}

Write-Warning "Algum servico demorou mais de 60s para subir. Verifique as janelas abertas."
exit 1
