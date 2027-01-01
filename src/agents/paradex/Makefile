# paradex-agent targets. Run from the repository root:
#     make -C src/agents/paradex <target>
#
# The package lives in this directory; the virtualenv is the monorepo root's.
# LLM API keys live in the OS keyring (markets.paradex_agent), never in a file.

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
	@echo "paradex-agent targets. Run from the repository root:"
	@echo "    make -C src/agents/paradex <target>"
	@echo ""
	@echo "  test            run tests/agents/paradex"
	@echo "  coverage        line coverage for src/agents/paradex"
	@echo "  coverage-html   write an HTML coverage report"
	@echo "  run             show the CLI usage"
	@echo "  e2e             run the live (network) tests"
	@echo ""
	@echo "Add -n to print a target's command without running it."

test:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/agents/paradex -v

coverage:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/agents/paradex --cov=src/agents/paradex --cov-report=term-missing

coverage-html:
	@cd $(ROOT) && $(PYTEST_ABS) tests/agents/paradex --cov=src/agents/paradex --cov-report=html

run:
	$(call run,$(PYTHON) -m agents.paradex --help)

e2e:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && MARKETS_E2E=1 $(PYTEST_ABS) tests/agents/paradex -m e2e -v
