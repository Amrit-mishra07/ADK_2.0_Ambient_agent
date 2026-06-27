.PHONY: install playground test-run

install:
	uv sync

playground:
	uv run adk web expense_agent --host 127.0.0.1 --port 8080

test-run:
	agents-cli run '{"data": {"amount": 150.0, "submitter": "alice@company.com", "category": "software", "description": "IDE License", "date": "2026-06-06"}}'

run-service:
	uv run uvicorn expense_agent.main:app --host 0.0.0.0 --port 8080

generate-traces:
	uv run --env-file .env python tests/eval/generate_traces.py

grade:
	set -a; . ./.env; set +a; agents-cli eval grade --traces artifacts/traces/generated_traces.json --config tests/eval/eval_config.yaml
