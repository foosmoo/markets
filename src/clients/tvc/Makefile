# tvc targets. Run from the repository root:
#     make -C src/clients/tvc <target>
#
# The package lives in this directory; the virtualenv is the monorepo root's.
# OAuth tokens live in the OS keyring, never in a file.

ROOT ?= ../../..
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
	@echo "tvc targets. Run from the repository root:"
	@echo "    make -C src/clients/tvc <target>"
	@echo ""
	@echo "  test            run tests/clients/tvc"
	@echo "  coverage        line coverage for src/clients/tvc"
	@echo "  coverage-html   write an HTML coverage report"
	@echo "  run             show the CLI usage"
	@echo "  risk-metric     Relative Risk Metric offset sweep (INDEX:BTCUSD)"
	@echo "  e2e             run the live (network) tests"
	@echo ""
	@echo "Add -n to print a target's command without running it."

test:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/clients/tvc -v

coverage:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/clients/tvc --cov=src/clients/tvc --cov-report=term-missing

coverage-html:
	@cd $(ROOT) && $(PYTEST_ABS) tests/clients/tvc --cov=src/clients/tvc --cov-report=html

run:
	$(call run,$(PYTHON) -m clients.tvc --help)

risk-metric:
	$(call run,$(PYTHON) -m clients.tvc.risk_metric --symbol INDEX:BTCUSD)

e2e:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && MARKETS_E2E=1 $(PYTEST_ABS) tests/clients/tvc -m e2e -v
