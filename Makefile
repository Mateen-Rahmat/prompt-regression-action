.PHONY: setup test lint demo

setup:
	pip install -e ".[dev]"

test:
	pytest -q

lint:
	ruff check . && ruff format --check .

# Compare the example against a copy whose prompt drops two category descriptions.
demo:
	rm -rf pra-out/base && mkdir -p pra-out && cp -r example pra-out/base
	sed -i -e 's/^- billing: .*/- billing: money problems/' -e 's/^- technical: .*/- technical: something is broken/' pra-out/base/prompts/triage_system.txt
	@echo "== Baseline is the example; candidate is the degraded copy =="
	-pra --config pra-out/base/prompt-regression.yaml --baseline-config example/prompt-regression.yaml --base-ref main --out-dir pra-out/run --fail-on-regression
	@echo "== Summary written to pra-out/run/summary.md =="
