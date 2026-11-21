VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
PYTEST := $(VENV)/bin/pytest

.PHONY: help venv install test run freeze

help:
	@echo "Available targets:"
	@echo "  make install  - Upgrade pip and install requirements.txt into $(VENV)"
	@echo "  make test     - Run pytest suite using $(VENV)"
	@echo "  make run      - Show paradex_cli.py usage using $(VENV)"
	@echo "  make freeze   - Save exact installed versions to requirements.txt"

$(VENV)/bin/activate:
	python3 -m venv $(VENV)

venv: $(VENV)/bin/activate

install: venv
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt

test:
	$(PYTEST) -v

run:
	$(PYTHON) paradex_cli.py --help

freeze:
	$(PIP) freeze > requirements.txt
