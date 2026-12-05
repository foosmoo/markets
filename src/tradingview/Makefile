# tradingview targets. Run from the repository root:
#     make -C src/tradingview <target>
#
# The package lives in this directory; the virtualenv is the monorepo root's.
# OAuth tokens live in the OS keyring, never in a file.

ROOT ?= ../..
VENV ?= $(ROOT)/.venv
VENV_ABS := $(abspath $(VENV))
PYTHON ?= $(VENV_ABS)/bin/python
PYTEST ?= $(VENV_ABS)/bin/pytest
PYTEST_ABS := $(PYTEST)

define run
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@echo "  \$$ $(1)" >&2
	@$(1)
endef

.PHONY: help test coverage coverage-html e2e run risk-metric

help:
	@echo "tradingview targets. Run from the repository root:"
	@echo "    make -C src/tradingview <target>"
	@echo ""
	@echo "  test            run tests/tradingview"
	@echo "  coverage        line coverage for src/tradingview"
	@echo "  coverage-html   write an HTML coverage report"
	@echo "  run             show the CLI usage"
	@echo "  risk-metric     Relative Risk Metric offset sweep (INDEX:BTCUSD)"
	@echo "  e2e             run the live (network) tests"
	@echo ""
	@echo "Add -n to print a target's command without running it."

test:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/tradingview -v

coverage:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/tradingview --cov=src/tradingview --cov-report=term-missing

coverage-html:
	@cd $(ROOT) && $(PYTEST_ABS) tests/tradingview --cov=src/tradingview --cov-report=html

run:
	$(call run,$(PYTHON) -m tradingview --help)

risk-metric:
	$(call run,$(PYTHON) -m tradingview.risk_metric --symbol INDEX:BTCUSD)

e2e:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && MARKETS_E2E=1 $(PYTEST_ABS) tests/tradingview -m e2e -v
