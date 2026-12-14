# Paradex CLI targets. Run from the repository root:
#     make -C src/paradex_cli <target>
#
# The package lives in this directory; the virtualenv is the monorepo root's.
# Every CLI target echoes the command it runs, so `make -C ...` doubles as a
# cheatsheet; add -n to only print it.

# The package lives here; the virtualenv is the monorepo root's.
ROOT ?= ../..
VENV ?= $(ROOT)/.venv
# Normalise the venv path. Python 3.14 warns when sys.prefix contains "..",
# which is what a relative ../../.venv produces when this Makefile invokes it.
VENV_ABS := $(abspath $(VENV))
PYTHON ?= $(VENV_ABS)/bin/python
PYTEST ?= $(VENV_ABS)/bin/pytest
PYTEST_ABS := $(PYTEST)

# Wrappers default to testnet: a mistake there cannot move real funds. Override
# with PARADEX_ENV=mainnet. Named PARADEX_ENV rather than ENV because ENV is a POSIX
# shell variable for startup files and can leak in from the environment.
PARADEX_ENV ?= testnet
ENVFLAG = $(if $(PARADEX_ENV),--env $(PARADEX_ENV))
CLI = $(PYTHON) -m paradex_cli $(ENVFLAG)

# The L1 address defaults from the credential store, per environment; L1=0x...
# overrides it, which is what you want when checking a wallet you have not stored.
L1 ?=
L1FLAG = $(if $(L1), --l1-address $(L1))

# Fail with a clear message rather than "No such file or directory" when the
# virtualenv has not been created.
define run
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@echo "  \$$ $(1)" >&2
	@$(1)
endef

.PHONY: help help-commands test coverage coverage-html e2e run cli auth auth-check auth-migrate markets summary bbo orderbook klines system \
        account balances positions orders fills funding transfers options option \
        order-plan order-place order-modify order-show order-cancel order-cancel-all \
        deposit-check deposit-plan deposit-page deposit-status deposit-watch

help:
	@echo "Paradex package targets. Run from the repository root:"
	@echo "    make -C src/paradex_cli <target>"
	@echo ""
	@echo "Build and engineering:"
	@echo "  test            run tests/paradex_cli"
	@echo "  coverage        line coverage for src/paradex_cli (missing lines shown)"
	@echo "  coverage-html   write an HTML coverage report"
	@echo "  run             show the CLI usage"
	@echo "  e2e             run the live (network) tests"
	@echo ""
	@echo "CLI targets (PARADEX_ENV defaults to testnet; override with PARADEX_ENV=mainnet):"
	@echo "  cli ARGS=\"options list --underlying BTC\"      any invocation"
	@echo "  auth | auth-check                              credentials, optionally verified"
	@echo "  auth-migrate [DRY_RUN=1]                       rename a v1 store to mainnet"
	@echo "  markets [MARKET=SYM] [KIND=PERP] [BASE=BTC,ETH] [LIMIT=N]"
	@echo "  summary [MARKET=ALL] [KIND=PERP] [BASE=BTC] [LIMIT=N]"
	@echo "  bbo MARKET=SYM"
	@echo "  orderbook MARKET=SYM [DEPTH=N]"
	@echo "  klines MARKET=SYM [RESOLUTION=60] [DAYS=7]"
	@echo "  system [CONFIG=1]"
	@echo "  account | balances"
	@echo "  positions [MARKET=SYM] [ALL=1] | orders [MARKET=SYM] [HISTORY=1] [CLIENT_ID=...] [STATUS=...]"
	@echo "  fills [MARKET=SYM] [LIMIT=N] | funding [MARKET=SYM] [LIMIT=N] | transfers [STATUS=...] [LIMIT=N]"
	@echo "  order-plan MARKET=SYM SIDE=buy|sell (SIZE=N | NOTIONAL=USD) [PRICE=P|mark] [INSTRUCTION=GTC|POST_ONLY|IOC] [CLIENT_ID=...] [REDUCE_ONLY=1]"
	@echo "  order-place  (same) [ALLOW_MAINNET=1]"
	@echo "  order-modify ORDER_ID=... [PRICE=P|mark] [SIZE=N | NOTIONAL=USD] [INSTRUCTION=...] [DRY_RUN=1] [ALLOW_MAINNET=1]"
	@echo "  order-show [ORDER_ID=... | CLIENT_ID=...] | order-cancel [ORDER_ID=... | CLIENT_ID=...] [ALLOW_MAINNET=1]"
	@echo "  order-cancel-all [MARKET=SYM] [ALLOW_MAINNET=1]"
	@echo "  options [UNDERLYING=BTC,ETH] [TYPE=C,P] [EXPIRY=YYYY-MM-DD]"
	@echo "          [MIN_DTE=N] [MAX_DTE=N] [STRIKE=MIN-MAX] [SORT=expiry] [LIMIT=N]"
	@echo "  option SYMBOL=BTC-USD-11DEC26-55000-C"
	@echo "  deposit-check [L1=0x...] [BLOCKS=N]"
	@echo "  deposit-plan AMOUNT=N [ASSET=eth] [ALLOWANCE=N] [L1=0x...]"
	@echo "  deposit-page AMOUNT=N [ASSET=eth] [ALLOWANCE=N] [PORT=N] [NO_OPEN=1] [ALLOW_MAINNET=1]"
	@echo "  deposit-status [L1=0x...] [LIMIT=N]"
	@echo "  deposit-watch [WATCH_TIMEOUT=S] [INTERVAL=S] [LIMIT=N]"
	@echo ""
	@echo "Each CLI target echoes the command it runs; add -n to only print it."

help-commands: help

test:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/paradex_cli -v

coverage:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/paradex_cli --cov=src/paradex_cli --cov-report=term-missing

coverage-html:
	@cd $(ROOT) && $(PYTEST_ABS) tests/paradex_cli --cov=src/paradex_cli --cov-report=html

run:
	$(call run,$(PYTHON) -m paradex_cli --help)

cli:
	@test -n "$(ARGS)" || { echo 'usage: make cli ARGS="options list --underlying BTC"'; exit 1; }
	$(call run,$(CLI) $(ARGS))

auth:
	$(call run,$(CLI) auth status)

auth-check:
	$(call run,$(CLI) auth status --check)

auth-migrate:
	$(call run,$(CLI) auth migrate$(if $(DRY_RUN), --dry-run))

markets:
	$(call run,$(CLI) markets$(if $(MARKET), --market $(MARKET))$(if $(KIND), --kind $(KIND))$(if $(BASE), --base $(BASE))$(if $(LIMIT), --limit $(LIMIT)))

summary:
	$(call run,$(CLI) summary$(if $(MARKET), --market $(MARKET))$(if $(KIND), --kind $(KIND))$(if $(BASE), --base $(BASE))$(if $(LIMIT), --limit $(LIMIT)))

bbo:
	@test -n "$(MARKET)" || { echo 'usage: make bbo MARKET=BTC-USD-PERP'; exit 1; }
	$(call run,$(CLI) bbo $(MARKET))

orderbook:
	@test -n "$(MARKET)" || { echo 'usage: make orderbook MARKET=SYM [DEPTH=N]'; exit 1; }
	$(call run,$(CLI) orderbook $(MARKET)$(if $(DEPTH), --depth $(DEPTH)))

klines:
	@test -n "$(MARKET)" || { echo 'usage: make klines MARKET=SYM [RESOLUTION=60] [DAYS=7]'; exit 1; }
	$(call run,$(CLI) klines $(MARKET)$(if $(RESOLUTION), --resolution $(RESOLUTION))$(if $(DAYS), --days $(DAYS)))

system:
	$(call run,$(CLI) system$(if $(CONFIG), --config))

account:
	$(call run,$(CLI) account)

balances:
	$(call run,$(CLI) balances)

positions:
	$(call run,$(CLI) positions$(if $(MARKET), --market $(MARKET))$(if $(ALL), --all))

orders:
	$(call run,$(CLI) orders$(if $(HISTORY), --history)$(if $(MARKET), --market $(MARKET))$(if $(CLIENT_ID), --client-id $(CLIENT_ID))$(if $(STATUS), --status $(STATUS))$(if $(SIDE), --side $(SIDE))$(if $(LIMIT), --limit $(LIMIT)))

order-plan:
	@[ -n "$(MARKET)" ] && [ -n "$(SIDE)" ] && { [ -n "$(SIZE)" ] || [ -n "$(NOTIONAL)" ]; } || { echo 'usage: make order-plan MARKET=SYM SIDE=buy|sell (SIZE=N | NOTIONAL=USD) [PRICE=P|mark] [INSTRUCTION=GTC|POST_ONLY|IOC] [CLIENT_ID=...] [REDUCE_ONLY=1]'; exit 1; }
	$(call run,$(CLI) order plan --market $(MARKET) --side $(SIDE)$(if $(SIZE), --size $(SIZE))$(if $(NOTIONAL), --notional $(NOTIONAL))$(if $(PRICE), --price $(PRICE))$(if $(INSTRUCTION), --instruction $(INSTRUCTION))$(if $(CLIENT_ID), --client-id $(CLIENT_ID))$(if $(REDUCE_ONLY), --reduce-only))

order-place:
	@[ -n "$(MARKET)" ] && [ -n "$(SIDE)" ] && { [ -n "$(SIZE)" ] || [ -n "$(NOTIONAL)" ]; } || { echo 'usage: make order-place MARKET=SYM SIDE=buy|sell (SIZE=N | NOTIONAL=USD) [PRICE=P|mark] [INSTRUCTION=GTC|POST_ONLY|IOC] [CLIENT_ID=...] [REDUCE_ONLY=1] [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) order place --market $(MARKET) --side $(SIDE)$(if $(SIZE), --size $(SIZE))$(if $(NOTIONAL), --notional $(NOTIONAL))$(if $(PRICE), --price $(PRICE))$(if $(INSTRUCTION), --instruction $(INSTRUCTION))$(if $(CLIENT_ID), --client-id $(CLIENT_ID))$(if $(REDUCE_ONLY), --reduce-only)$(if $(ALLOW_MAINNET), --allow-mainnet))

order-modify:
	@[ -n "$(ORDER_ID)" ] && { [ -n "$(PRICE)" ] || [ -n "$(SIZE)" ] || [ -n "$(NOTIONAL)" ]; } || { echo 'usage: make order-modify ORDER_ID=... [PRICE=P|mark] [SIZE=N | NOTIONAL=USD] [INSTRUCTION=...] [DRY_RUN=1] [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) order modify $(ORDER_ID)$(if $(MARKET), --market $(MARKET))$(if $(SIDE), --side $(SIDE))$(if $(SIZE), --size $(SIZE))$(if $(NOTIONAL), --notional $(NOTIONAL))$(if $(PRICE), --price $(PRICE))$(if $(INSTRUCTION), --instruction $(INSTRUCTION))$(if $(CLIENT_ID), --client-id $(CLIENT_ID))$(if $(REDUCE_ONLY), --reduce-only)$(if $(DRY_RUN), --dry-run)$(if $(ALLOW_MAINNET), --allow-mainnet))

order-show:
	@[ -n "$(ORDER_ID)" ] || [ -n "$(CLIENT_ID)" ] || { echo 'usage: make order-show ORDER_ID=... (or CLIENT_ID=...)'; exit 1; }
	$(call run,$(CLI) order show$(if $(ORDER_ID), $(ORDER_ID))$(if $(CLIENT_ID), --client-id $(CLIENT_ID)))

order-cancel:
	@[ -n "$(ORDER_ID)" ] || [ -n "$(CLIENT_ID)" ] || { echo 'usage: make order-cancel ORDER_ID=... (or CLIENT_ID=...) [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) order cancel$(if $(ORDER_ID), $(ORDER_ID))$(if $(CLIENT_ID), --client-id $(CLIENT_ID))$(if $(ALLOW_MAINNET), --allow-mainnet))

order-cancel-all:
	$(call run,$(CLI) order cancel-all$(if $(MARKET), --market $(MARKET))$(if $(ALLOW_MAINNET), --allow-mainnet))

fills:
	$(call run,$(CLI) fills$(if $(MARKET), --market $(MARKET))$(if $(LIMIT), --limit $(LIMIT)))

funding:
	$(call run,$(CLI) funding$(if $(MARKET), --market $(MARKET))$(if $(LIMIT), --limit $(LIMIT)))

transfers:
	$(call run,$(CLI) transfers$(if $(STATUS), --status $(STATUS))$(if $(LIMIT), --limit $(LIMIT)))

options:
	$(call run,$(CLI) options list$(if $(UNDERLYING), --underlying $(UNDERLYING))$(if $(TYPE), --type $(TYPE))$(if $(EXPIRY), --expiry $(EXPIRY))$(if $(MIN_DTE), --min-dte $(MIN_DTE))$(if $(MAX_DTE), --max-dte $(MAX_DTE))$(if $(STRIKE), --strike $(STRIKE))$(if $(SORT), --sort $(SORT))$(if $(LIMIT), --limit $(LIMIT)))

option:
	@test -n "$(SYMBOL)" || { echo 'usage: make option SYMBOL=BTC-USD-11DEC26-55000-C'; exit 1; }
	$(call run,$(CLI) options show $(SYMBOL))

deposit-check:
	$(call run,$(CLI) deposit check$(L1FLAG)$(if $(BLOCKS), --blocks $(BLOCKS)))

deposit-plan:
	@test -n "$(AMOUNT)" || { echo 'usage: make deposit-plan AMOUNT=N [ASSET=eth] [ALLOWANCE=N] [L1=0x...]'; exit 1; }
	$(call run,$(CLI) deposit plan$(L1FLAG) --amount $(AMOUNT)$(if $(ASSET), --asset $(ASSET))$(if $(ALLOWANCE), --allowance $(ALLOWANCE)))

deposit-page:
	@test -n "$(AMOUNT)" || { echo 'usage: make deposit-page AMOUNT=N [ASSET=eth] [ALLOWANCE=N] [PORT=N] [NO_OPEN=1]'; exit 1; }
	$(call run,$(CLI) deposit page$(L1FLAG) --amount $(AMOUNT)$(if $(ASSET), --asset $(ASSET))$(if $(ALLOWANCE), --allowance $(ALLOWANCE))$(if $(PORT), --port $(PORT))$(if $(NO_OPEN), --no-open)$(if $(ALLOW_MAINNET), --allow-mainnet))

deposit-status:
	$(call run,$(CLI) deposit status$(L1FLAG)$(if $(LIMIT), --limit $(LIMIT)))

deposit-watch:
	$(call run,$(CLI) deposit watch$(if $(WATCH_TIMEOUT), --watch-timeout $(WATCH_TIMEOUT))$(if $(INTERVAL), --interval $(INTERVAL))$(if $(LIMIT), --limit $(LIMIT)))

e2e:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && MARKETS_E2E=1 $(PYTEST_ABS) tests/paradex_cli -m e2e -v
