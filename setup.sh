#!/usr/bin/env sh
# One-command setup and run (Linux/macOS):   sh setup.sh
# Creates .venv, installs the optional LLM dependency, runs the tests, investigates every bundle
# and writes the approval packages to ./out (open out/index.html).
set -e
cd "$(dirname "$0")"

PY=python3
command -v "$PY" >/dev/null 2>&1 || PY=python
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || {
  echo "Sentinel needs Python 3.11 or newer (found: $("$PY" --version 2>&1))"; exit 1; }

if [ -d .venv ] || "$PY" -m venv .venv >/dev/null 2>&1; then
  . .venv/bin/activate
  PY=python
else
  echo "note: could not create a virtualenv (python3-venv missing?); using $PY directly"
fi

# The core is standard-library only; the anthropic SDK is needed only for --mode llm.
"$PY" -m pip install --quiet -r requirements.txt \
  || echo "note: optional dependency 'anthropic' not installed; offline mode still works"

"$PY" -m unittest discover -s tests
"$PY" -m sentinel run-all --incidents incidents --out out
echo
echo "Open out/index.html, or review and decide in the browser with:  $PY -m sentinel serve"
echo "Optional AI agent (Claude, OpenAI, Gemini, a local Ollama, your own class, or MCP): see docs/AGENTS.md"
echo "  e.g. run-all --provider anthropic   (with ANTHROPIC_API_KEY set)   or   run-all --provider ollama --model <model>"
echo "Test the agent adapters without a key:  $PY -m sentinel selftest-llm"
