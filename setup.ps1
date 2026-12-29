# One-command setup and run (Windows PowerShell):
#   powershell -ExecutionPolicy Bypass -File setup.ps1
# Creates .venv, installs the optional LLM dependency, runs the tests, investigates every bundle
# and writes the approval packages to .\out (open out\index.html).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = $null
foreach ($cand in @("python", "py")) {
    if (Get-Command $cand -ErrorAction SilentlyContinue) { $py = $cand; break }
}
if (-not $py) { throw "Python 3.11+ not found on PATH. Install it from https://www.python.org/downloads/" }
& $py -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if ($LASTEXITCODE -ne 0) { throw "Anet needs Python 3.11 or newer (found: $(& $py --version))" }

if (-not (Test-Path .venv)) { & $py -m venv .venv }
$vpy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $vpy)) { Write-Host "note: could not create a virtualenv; using $py directly"; $vpy = $py }

# The core is standard-library only; the anthropic SDK is needed only for --mode llm.
& $vpy -m pip install --quiet -r requirements.txt
if ($LASTEXITCODE -ne 0) { Write-Host "note: optional dependency 'anthropic' not installed; offline mode still works" }

& $vpy -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) { throw "tests failed" }
Write-Host "`nOptional AI agent (Claude, OpenAI, Gemini, a local Ollama, your own class, or MCP): see docs\AGENTS.md"
Write-Host "  e.g. run-all --provider anthropic   (with ANTHROPIC_API_KEY set)   or   run-all --provider ollama --model <model>"
Write-Host "Test the agent adapters without a key:  .\.venv\Scripts\python.exe -m anet selftest-llm"
Write-Host "Reopen the review page later with:  .\.venv\Scripts\python.exe -m anet serve`n"
# Investigates every bundle, then opens the review page in the browser (Ctrl+C stops it).
& $vpy -m anet run-all --incidents incidents --out out
if ($LASTEXITCODE -ne 0) { throw "run-all failed" }
