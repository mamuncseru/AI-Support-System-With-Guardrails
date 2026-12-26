# Switching to live Claude mode

By default (`SUPPORT_LIVE=0`), `ChatService` uses `ScriptedClient` so tests,
evals, and local development run with zero API cost. Switching to the real
Anthropic API requires only environment variables — no code changes.

## Configuration

`support_system/config.py` loads settings with the `SUPPORT_` prefix (and reads
`.env` if present):

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `SUPPORT_LIVE` | `false` (`0`) | Set to `1` / `true` to use `AnthropicClient` instead of `ScriptedClient` |
| `ANTHROPIC_API_KEY` | *(unset)* | Standard Anthropic SDK key, required when `SUPPORT_LIVE=1` |
| `SUPPORT_MODEL` | `claude-opus-4-8` | Anthropic model ID passed to `messages.create` |
| `SUPPORT_MAX_TOKENS` | `16000` | Max output tokens per API call |
| `SUPPORT_INJECTION_BLOCK_THRESHOLD` | `0.7` | Guardrail block threshold |
| `SUPPORT_CONFIDENCE_ESCALATION_THRESHOLD` | `0.55` | Escalation floor on `AgentAnswer.confidence` |
| `SUPPORT_MAX_TOOL_ITERATIONS` | `6` | Cap on tool-loop rounds per request |

## Live smoke test

```bash
SUPPORT_LIVE=1 ANTHROPIC_API_KEY=sk-ant-... \
  python -c "from support_system.service import ChatService; \
             print(ChatService().handle_message('What is the return window?').reply)"
```

## Live FastAPI server

```bash
SUPPORT_LIVE=1 ANTHROPIC_API_KEY=sk-ant-... \
  uvicorn support_system.api.app:app --reload
```

Confirm live mode on `/health`:

```bash
curl -s localhost:8000/health
# {"status":"ok","live":true,"model":"claude-opus-4-8","docs_chunks":31}
```

## Running the eval suite against the live API

```bash
SUPPORT_LIVE=1 ANTHROPIC_API_KEY=sk-ant-... \
  python evals/run_evals.py --live --threshold 0.95
```

Every conversation will call `claude-opus-4-8` with adaptive thinking
(`thinking={"type": "adaptive"}`), strict tool schemas (`strict: True`), and
structured JSON synthesis (`output_config`), and `results/eval_report.json`
will report the real USD cost computed from `PRICING`.

!!! note "API key hygiene"
    Never commit `.env` or paste an `ANTHROPIC_API_KEY` into tracked files.
    `.env` is listed in `.gitignore`.
