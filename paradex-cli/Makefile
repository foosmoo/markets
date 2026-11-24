VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
PYTEST := $(VENV)/bin/pytest
L1_ADDRESS=0x0e0D537566d706353Dcb98Ce9E8706f25A7bd24b # mainnet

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

deposit-status:
	$(PYTHON) paradex_cli.py deposit status --l1-address 0x0e0D537566d706353Dcb98Ce9E8706f25A7bd24b
