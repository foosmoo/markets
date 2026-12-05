# ibp targets. Run from the repository root:
#     make -C src/quant/ibp <target>
#
# The package lives in this directory; the virtualenv is the monorepo root's.
# Runtime data goes to <repo>/data (override with IBP_DATA_DIR).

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
	@echo "ibp targets. Run from the repository root:"
	@echo "    make -C src/quant/ibp <target>"
	@echo ""
	@echo "  test            run tests/quant/ibp"
	@echo "  coverage        line coverage for src/quant/ibp"
	@echo "  coverage-html   write an HTML coverage report"
	@echo "  run             run the Binance BTCUSDT session slicer"
	@echo "  e2e             run the live (network) tests"
	@echo ""
	@echo "Add -n to print a target's command without running it."

test:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/quant/ibp -v

coverage:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/quant/ibp --cov=src/quant/ibp --cov-report=term-missing

coverage-html:
	@cd $(ROOT) && $(PYTEST_ABS) tests/quant/ibp --cov=src/quant/ibp --cov-report=html

run:
	$(call run,$(PYTHON) -m quant.ibp)

e2e:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && MARKETS_E2E=1 $(PYTEST_ABS) tests/quant/ibp -m e2e -v
