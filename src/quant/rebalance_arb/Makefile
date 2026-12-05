# Rebalance-arb targets. Run from the repository root:
#     make -C src/quant/rebalance_arb <target>
#
# The package lives in this directory; the virtualenv is the monorepo root's.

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

.PHONY: help test coverage coverage-html e2e run

help:
	@echo "Rebalance-arb targets. Run from the repository root:"
	@echo "    make -C src/quant/rebalance_arb <target>"
	@echo ""
	@echo "  test            run tests/quant/rebalance_arb"
	@echo "  coverage        line coverage for src/quant/rebalance_arb"
	@echo "  coverage-html   write an HTML coverage report"
	@echo "  run             run the NDX rebalance scanner"
	@echo "  e2e             run the live (network) tests"
	@echo ""
	@echo "Add -n to print a target's command without running it."

test:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/quant/rebalance_arb -v

coverage:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/quant/rebalance_arb --cov=src/quant/rebalance_arb --cov-report=term-missing

coverage-html:
	@cd $(ROOT) && $(PYTEST_ABS) tests/quant/rebalance_arb --cov=src/quant/rebalance_arb --cov-report=html

run:
	$(call run,$(PYTHON) -m quant.rebalance_arb)

e2e:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && MARKETS_E2E=1 $(PYTEST_ABS) tests/quant/rebalance_arb -m e2e -v
