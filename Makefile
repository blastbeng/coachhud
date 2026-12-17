# CoachHUD — everything runs inside the single .venv at the repo root.
# PY is the only interpreter the targets use; scripts/require-venv.py guards it.
export PY ?= ./.venv/bin/python

.PHONY: help env deps check i18n lint test selftest doctor config gendocs docs hygiene qa visual format run clean release-check

help: ## Show the available targets
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-10s %s\n", $$1, $$2}'

env: ## Create or refresh ./.venv (never global installs)
	scripts/dev-env.sh
	@echo "PY=$(PY)"

deps: ## Install the Linux system packages in scripts/system-deps.txt (explicit, once)
	sh scripts/system-deps.sh --install

check: ## Run the whole chain exactly as CI does (scripts/run_steps.py all)
	$(PY) scripts/run_steps.py all

i18n: ## translation coverage + Qt .ts/.qm freshness
	$(PY) scripts/i18n-status.py --check
	$(PY) scripts/gen-ts.py --check

lint: ## ruff format --check + ruff check
	$(PY) scripts/run_steps.py lint

test: ## pytest, headless (offscreen Qt)
	$(PY) scripts/run_steps.py test

selftest: ## deterministic headless self-test
	$(PY) scripts/run_steps.py selftest

doctor: ## environment, config, provider and capture checks
	$(PY) scripts/run_steps.py doctor

config: ## config round-trip: dump, load and dump again is stable
	$(PY) scripts/run_steps.py config

hygiene: ## Public-content and fair-play hygiene gate
	$(PY) scripts/run_steps.py hygiene

qa: ## Walk the real window with real events and write artifacts/qa
	$(PY) scripts/run_steps.py qa

visual: ## Render the real widgets offscreen and check them
	$(PY) scripts/run_steps.py visual

gendocs: ## Regenerate the config and provider reference pages
	$(PY) scripts/gen-config-docs.py
	$(PY) scripts/gen-provider-docs.py

docs: ## Check pages against the code, then build the site with --strict
	$(PY) scripts/run_steps.py gendocs docs

format: ## Apply formatting and import sorting
	$(PY) -m ruff format .
	$(PY) -m ruff check --fix .

run: ## Run the app from the environment
	$(PY) -m coachhud

release-check: ## Is a release due? (0 due, 3 not due, 1 error; never part of check)
	$(PY) scripts/release-check.py

clean: ## Remove local build and cache artefacts (never .venv)
	rm -rf build dist site .pytest_cache .ruff_cache .coverage htmlcov
	find . -name __pycache__ -type d -not -path './.venv/*' -prune -exec rm -rf {} +
