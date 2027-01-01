# Monorepo tooling. The package and its targets live in src/<project>/; this
# file only creates the shared venv and aggregates the project targets.

VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
PYTEST := $(VENV)/bin/pytest

PROJECTS := paradex clients/tvc clients/slack_bot quant/ibp quant/rebalance_arb quant/risk agents/paradex

.PHONY: help venv install test coverage coverage-html e2e run-paradex run-rebalance-arb run-ibp run-tvc run-slack-bot run-risk run-paradex-agent freeze help-commands

help:
	@echo "Available targets:"
	@echo "  make install        - Create $(VENV), install requirements and the src packages (editable)"
	@echo "  make test           - Run each project's tests"
	@echo "  make coverage       - Coverage for each project"
	@echo "  make coverage-html  - Write an HTML coverage report"
	@echo "  make e2e            - Run the opt-in live (network) tests for each project"
	@echo "  make run-paradex    - Show the Paradex CLI usage"
	@echo "  make run-rebalance-arb - Run the NDX rebalance scanner"
	@echo "  make run-ibp        - Run the Binance BTCUSDT session slicer"
	@echo "  make run-tvc        - Show the tvc (TradingView MCP) client usage"
	@echo "  make run-slack-bot  - Show the Slack bot CLI usage"
	@echo "  make run-risk       - Show the risk-metric (Relative Risk Metric) usage"
	@echo "  make run-paradex-agent - Show the paradex-agent CLI usage"
	@echo "  make freeze         - Save exact installed versions to requirements.txt"
	@echo "  make help-commands  - Point at the Paradex CLI make targets"

$(VENV)/bin/activate:
	python3 -m venv $(VENV)

venv: $(VENV)/bin/activate

install: venv
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt
	$(PIP) install -e . --no-deps

test:
	@for project in $(PROJECTS); do $(MAKE) -C src/$$project test || exit 1; done

coverage:
	@for project in $(PROJECTS); do $(MAKE) -C src/$$project coverage || exit 1; done

coverage-html:
	@for project in $(PROJECTS); do $(MAKE) -C src/$$project coverage-html || exit 1; done

e2e:
	@for project in $(PROJECTS); do $(MAKE) -C src/$$project e2e || exit 1; done

run-paradex:
	$(MAKE) -C src/paradex run

run-rebalance-arb:
	$(MAKE) -C src/quant/rebalance_arb run

run-ibp:
	$(MAKE) -C src/quant/ibp run

run-tvc:
	$(MAKE) -C src/clients/tvc run

run-slack-bot:
	$(MAKE) -C src/clients/slack_bot run

run-risk:
	$(MAKE) -C src/quant/risk run

run-paradex-agent:
	$(MAKE) -C src/agents/paradex run

freeze:
	$(PIP) freeze > requirements.txt

help-commands:
	@echo "Paradex CLI targets: make -C src/paradex help"
