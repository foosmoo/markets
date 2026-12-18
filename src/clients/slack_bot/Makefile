# clients.slack_bot targets. Run from the repository root:
#     make -C src/clients/slack_bot <target>
#
# The package lives in this directory; the virtualenv is the monorepo root's.
# Tokens live in the OS keyring, never in a file.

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
	@echo "clients.slack_bot targets. Run from the repository root:"
	@echo "    make -C src/clients/slack_bot <target>"
	@echo ""
	@echo "  test            run tests/clients/slack_bot"
	@echo "  coverage        line coverage for src/clients/slack_bot"
	@echo "  coverage-html   write an HTML coverage report"
	@echo "  run             show the CLI usage"
	@echo "  e2e             run the live (network) tests"
	@echo ""
	@echo "Add -n to print a target's command without running it."

test:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/clients/slack_bot -v

coverage:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/clients/slack_bot --cov=src/clients/slack_bot --cov-report=term-missing

coverage-html:
	@cd $(ROOT) && $(PYTEST_ABS) tests/clients/slack_bot --cov=src/clients/slack_bot --cov-report=html

run:
	$(call run,$(PYTHON) -m clients.slack_bot --help)

e2e:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && MARKETS_E2E=1 $(PYTEST_ABS) tests/clients/slack_bot -m e2e -v
