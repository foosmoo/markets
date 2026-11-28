# CLI wrappers around paradex_cli.py.
#
# Environment management (venv, pip, pytest) lives in the Makefile; this file
# only invokes the tool. Each target echoes the command it runs, so `make`
# doubles as a CLI cheatsheet.
#
# Usage: make <target> [PARADEX_ENV=testnet|mainnet] [VAR=value]
#        make -f commands.mk <target>            (works on its own too)
#
# Run without -n to invoke the command; -n only prints what would run.

# When this file is included by the Makefile these are already set; when it is
# used on its own (make -f commands.mk ...) they are needed here, or PYTHON
# expands to nothing and the recipes lose their interpreter.
VENV ?= .venv
PYTHON ?= $(VENV)/bin/python

# Wrappers default to testnet: a mistake there cannot move real funds. Override
# with PARADEX_ENV=mainnet. Named PARADEX_ENV rather than ENV because ENV is a POSIX
# shell variable for startup files and can leak in from the environment.
PARADEX_ENV ?= testnet
ENVFLAG = $(if $(PARADEX_ENV),--env $(PARADEX_ENV))
CLI = $(PYTHON) paradex_cli.py $(ENVFLAG)

# The L1 address defaults from the credential store, per environment; L1=0x...
# overrides it, which is what you want when checking a wallet you have not stored.
L1 ?=
L1FLAG = $(if $(L1), --l1-address $(L1))

# Fail with a clear message rather than "No such file or directory" when the
# virtualenv has not been created.
define run
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' here first" >&2; exit 1; }
	@echo "  \$$ $(1)" >&2
	@$(1)
endef

.PHONY: help-commands cli auth auth-check auth-migrate markets summary bbo orderbook klines system \
        account balances positions orders fills options option \
        order-plan order-place order-modify order-show order-cancel order-cancel-all \
        deposit-check deposit-plan deposit-page deposit-status deposit-watch

help-commands:
	@echo "CLI targets. PARADEX_ENV defaults to testnet; override with PARADEX_ENV=mainnet."
	@echo "Each target echoes the command it runs, then runs it; add -n to only print it."
	@echo ""
	@echo "  make cli ARGS=\"options list --underlying BTC\"      any invocation"
	@echo "  make auth | auth-check                            credentials, optionally verified"
	@echo "  make auth-migrate [DRY_RUN=1]                     rename a v1 store to mainnet"
	@echo "  make markets [MARKET=SYM] [KIND=PERP] [BASE=BTC,ETH] [LIMIT=N]"
	@echo "  make summary [MARKET=ALL] [KIND=PERP] [BASE=BTC] [LIMIT=N]"
	@echo "  make bbo MARKET=SYM"
	@echo "  make orderbook MARKET=SYM [DEPTH=N]"
	@echo "  make klines MARKET=SYM [RESOLUTION=60] [DAYS=7]"
	@echo "  make system [CONFIG=1]"
	@echo "  make account | balances"
	@echo "  make positions [MARKET=SYM] [ALL=1] | orders [MARKET=SYM] | fills [MARKET=SYM] [LIMIT=N]"
	@echo "  make order-plan MARKET=SYM SIDE=buy|sell SIZE=N [PRICE=P|mark] [REDUCE_ONLY=1]"
	@echo "  make order-place  (same) [ALLOW_MAINNET=1]"
	@echo "  make order-modify ORDER_ID=... MARKET=SYM SIDE=buy|sell SIZE=N [DRY_RUN=1] [ALLOW_MAINNET=1]"
	@echo "  make order-show ORDER_ID=... | order-cancel ORDER_ID=... [ALLOW_MAINNET=1]"
	@echo "  make order-cancel-all [MARKET=SYM] [ALLOW_MAINNET=1]"
	@echo "  make options [UNDERLYING=BTC,ETH] [TYPE=C,P] [EXPIRY=YYYY-MM-DD]"
	@echo "               [MIN_DTE=N] [MAX_DTE=N] [STRIKE=MIN-MAX] [SORT=expiry] [LIMIT=N]"
	@echo "  make option SYMBOL=BTC-USD-11DEC26-55000-C"
	@echo "  make deposit-check [L1=0x...] [BLOCKS=N]"
	@echo "  make deposit-plan AMOUNT=N [ASSET=eth] [ALLOWANCE=N] [L1=0x...]"
	@echo "  make deposit-page AMOUNT=N [ASSET=eth] [ALLOWANCE=N] [PORT=N] [NO_OPEN=1] [ALLOW_MAINNET=1]"
	@echo "  make deposit-status [L1=0x...] [LIMIT=N]"
	@echo "  make deposit-watch [WATCH_TIMEOUT=S] [INTERVAL=S] [LIMIT=N]"

cli:
	@test -n "$(ARGS)" || { echo 'usage: make cli ARGS="options list --underlying BTC"'; exit 1; }
	$(call run,$(PYTHON) paradex_cli.py $(ENVFLAG) $(ARGS))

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
	$(call run,$(CLI) orders$(if $(MARKET), --market $(MARKET)))

order-plan:
	@[ -n "$(MARKET)" ] && [ -n "$(SIDE)" ] && [ -n "$(SIZE)" ] || { echo 'usage: make order-plan MARKET=SYM SIDE=buy|sell SIZE=N [PRICE=P|mark] [REDUCE_ONLY=1]'; exit 1; }
	$(call run,$(CLI) order plan --market $(MARKET) --side $(SIDE) --size $(SIZE)$(if $(PRICE), --price $(PRICE))$(if $(REDUCE_ONLY), --reduce-only))

order-place:
	@[ -n "$(MARKET)" ] && [ -n "$(SIDE)" ] && [ -n "$(SIZE)" ] || { echo 'usage: make order-place MARKET=SYM SIDE=buy|sell SIZE=N [PRICE=P|mark] [REDUCE_ONLY=1] [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) order place --market $(MARKET) --side $(SIDE) --size $(SIZE)$(if $(PRICE), --price $(PRICE))$(if $(REDUCE_ONLY), --reduce-only)$(if $(ALLOW_MAINNET), --allow-mainnet))

order-modify:
	@[ -n "$(ORDER_ID)" ] && [ -n "$(MARKET)" ] && [ -n "$(SIDE)" ] && [ -n "$(SIZE)" ] || { echo 'usage: make order-modify ORDER_ID=... MARKET=SYM SIDE=buy|sell SIZE=N [PRICE=P|mark] [DRY_RUN=1] [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) order modify $(ORDER_ID) --market $(MARKET) --side $(SIDE) --size $(SIZE)$(if $(PRICE), --price $(PRICE))$(if $(REDUCE_ONLY), --reduce-only)$(if $(DRY_RUN), --dry-run)$(if $(ALLOW_MAINNET), --allow-mainnet))

order-show:
	@[ -n "$(ORDER_ID)" ] || { echo 'usage: make order-show ORDER_ID=...'; exit 1; }
	$(call run,$(CLI) order show $(ORDER_ID))

order-cancel:
	@[ -n "$(ORDER_ID)" ] || { echo 'usage: make order-cancel ORDER_ID=... [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) order cancel $(ORDER_ID)$(if $(ALLOW_MAINNET), --allow-mainnet))

order-cancel-all:
	$(call run,$(CLI) order cancel-all$(if $(MARKET), --market $(MARKET))$(if $(ALLOW_MAINNET), --allow-mainnet))

fills:
	$(call run,$(CLI) fills$(if $(MARKET), --market $(MARKET))$(if $(LIMIT), --limit $(LIMIT)))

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
