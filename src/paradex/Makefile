# Paradex CLI targets. Run from the repository root:
#     make -C src/paradex <target>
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
PRO ?=
INTERACTIVE ?=
MODEFLAG = $(if $(PRO), --pro)$(if $(INTERACTIVE), --interactive)
CLI = $(PYTHON) -m paradex $(ENVFLAG)$(MODEFLAG)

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

.PHONY: help help-commands test coverage coverage-html e2e run cli auth auth-check auth-set auth-migrate auth-keys \
        subkeys subkey-list subkey-show subkey-create subkey-rename subkey-cidrs subkey-revoke subkey-use \
        markets summary bbo orderbook klines funding-data trades system \
        account balances positions orders fills funding transfers options option \
        order-plan order-place order-modify order-show order-cancel order-cancel-all \
        deposit-check deposit-plan deposit-page deposit-status deposit-watch \
        withdraw-plan withdraw-submit transfer-plan transfer-submit \
        paraclear-deposit-plan paraclear-deposit-submit

help:
	@echo "Paradex package targets. Run from the repository root:"
	@echo "    make -C src/paradex <target>"
	@echo ""
	@echo "Build and engineering:"
	@echo "  test            run tests/paradex"
	@echo "  coverage        line coverage for src/paradex (missing lines shown)"
	@echo "  coverage-html   write an HTML coverage report"
	@echo "  run             show the CLI usage"
	@echo "  e2e             run the live (network) tests"
	@echo ""
	@echo "CLI targets (PARADEX_ENV defaults to testnet; override with PARADEX_ENV=mainnet, PRO=1, INTERACTIVE=1):"
	@echo "  cli ARGS=\"options list --underlying BTC\"      any invocation"
	@echo "  auth | auth-check                              credentials, optionally verified"
	@echo "  auth-set L2=0x... [L1=0x...] [SUBKEY=1] [CHECK=1]"
	@echo "  auth-migrate [DRY_RUN=1]                       upgrade a v1 or v2 store to OS keyring (v3)"
	@echo "  auth-keys [KIND=all|subkey|jwt|api_key] [WITH_REVOKED=1]  audit subkeys and API tokens"
	@echo "  subkeys [WITH_REVOKED=1]                       list registered subkeys"
	@echo "  subkey-show PUBKEY=0x...                       show one subkey"
	@echo "  subkey-create NAME=label [CIDR=...] [NO_USE=1] [PRESERVE_SIGNER=1] [ALLOW_MAINNET=1]"
	@echo "  subkey-rename PUBKEY=0x... NAME=label [ALLOW_MAINNET=1]"
	@echo "  subkey-cidrs PUBKEY=0x... (CIDR=... | CLEAR=1) [ALLOW_MAINNET=1]"
	@echo "  subkey-revoke PUBKEY=0x... [ALLOW_MAINNET=1]"
	@echo "  subkey-use (PUBKEY=0x... | MAIN=1)             switch active local signing key"
	@echo "  markets [MARKET=SYM] [KIND=PERP] [BASE=BTC,ETH] [LIMIT=N]"
	@echo "  summary [MARKET=ALL] [KIND=PERP] [BASE=BTC] [LIMIT=N]"
	@echo "  bbo MARKET=SYM"
	@echo "  orderbook MARKET=SYM [DEPTH=N]"
	@echo "  klines MARKET=SYM [RESOLUTION=60] [DAYS=7]"
	@echo "  funding-data MARKET=SYM [DAYS=7] [LIMIT=N]"
	@echo "  trades MARKET=SYM [DAYS=N] [LIMIT=N]"
	@echo "  system [CONFIG=1]"
	@echo "  account | balances"
	@echo "  positions [MARKET=SYM] [ALL=1] | orders [MARKET=SYM] [HISTORY=1] [CLIENT_ID=...] [STATUS=...]"
	@echo "  fills [MARKET=SYM] [LIMIT=N] | funding [MARKET=SYM] [LIMIT=N] | transfers [STATUS=...] [LIMIT=N]"
	@echo "  order-plan MARKET=SYM SIDE=buy|sell (SIZE=N | NOTIONAL=USD) [PRICE=P|mark] [INSTRUCTION=GTC|POST_ONLY|IOC] [CLIENT_ID=...] [REDUCE_ONLY=1] [MARGIN_MODE=auto|cross|portfolio]"
	@echo "  order-place MARKET=SYM SIDE=buy|sell (SIZE=N | NOTIONAL=USD) [PRICE=P|mark] [INSTRUCTION=GTC|POST_ONLY|IOC] [CLIENT_ID=...] [REDUCE_ONLY=1] [ALLOW_MAINNET=1]"
	@echo "  order-modify ORDER_ID=... [PRICE=P|mark] [SIZE=N | NOTIONAL=USD] [INSTRUCTION=...] [DRY_RUN=1] [MARGIN_MODE=auto|cross|portfolio] [ALLOW_MAINNET=1]"
	@echo "  order-show [ORDER_ID=... | CLIENT_ID=...] | order-cancel [ORDER_ID=... | CLIENT_ID=...] [ALLOW_MAINNET=1]"
	@echo "  order-cancel-all [MARKET=SYM] [ALLOW_MAINNET=1]"
	@echo "  options [UNDERLYING=BTC,ETH] [TYPE=C,P] [EXPIRY=YYYY-MM-DD]"
	@echo "          [MIN_DTE=N] [MAX_DTE=N] [STRIKE=MIN-MAX] [SORT=expiry] [LIMIT=N]"
	@echo "  option SYMBOL=BTC-USD-11DEC26-55000-C"
	@echo "  deposit-check [L1=0x...] [BLOCKS=N] [ASSET=auto|usdc|eth]"
	@echo "  deposit-plan AMOUNT=N [ASSET=eth] [ALLOWANCE=N] [L1=0x...]"
	@echo "  deposit-page AMOUNT=N [ASSET=eth] [ALLOWANCE=N] [PORT=N] [NO_OPEN=1] [ALLOW_MAINNET=1]"
	@echo "  deposit-status [L1=0x...] [LIMIT=N]"
	@echo "  deposit-watch [WATCH_TIMEOUT=S] [INTERVAL=S] [LIMIT=N]"
	@echo "  withdraw-plan L1=0x... AMOUNT=N"
	@echo "  withdraw-submit L1=0x... AMOUNT=N [ALLOW_MAINNET=1]"
	@echo "  transfer-plan TO=0x... AMOUNT=N"
	@echo "  transfer-submit TO=0x... AMOUNT=N [ALLOW_MAINNET=1]"
	@echo "  paraclear-deposit-plan (AMOUNT=N | ALL=1)"
	@echo "  paraclear-deposit-submit (AMOUNT=N | ALL=1) [ALLOW_MAINNET=1]"
	@echo ""
	@echo "Each CLI target echoes the command it runs; add -n to only print it."

help-commands: help

test:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/paradex -v

coverage:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && $(PYTEST_ABS) tests/paradex --cov=src/paradex --cov-report=term-missing

coverage-html:
	@cd $(ROOT) && $(PYTEST_ABS) tests/paradex --cov=src/paradex --cov-report=html

run:
	$(call run,$(PYTHON) -m paradex --help)

cli:
	@test -n "$(ARGS)" || { echo 'usage: make cli ARGS="options list --underlying BTC"'; exit 1; }
	$(call run,$(CLI) $(ARGS))

auth:
	$(call run,$(CLI) auth status)

auth-check:
	$(call run,$(CLI) auth status --check)

auth-set:
	@test -n "$(L2)" || { echo 'usage: make auth-set L2=0x... [L1=0x...] [SUBKEY=1] [CHECK=1]'; exit 1; }
	$(call run,$(CLI) auth set --address $(L2)$(L1FLAG)$(if $(SUBKEY), --subkey)$(if $(CHECK), --check))

auth-migrate:
	$(call run,$(CLI) auth migrate$(if $(DRY_RUN), --dry-run))

auth-keys:
	$(call run,$(CLI) auth keys$(if $(KIND), --kind $(KIND))$(if $(WITH_REVOKED), --with-revoked))

subkeys:
	$(call run,$(CLI) auth subkey list$(if $(WITH_REVOKED), --with-revoked))

subkey-list: subkeys

subkey-show:
	@test -n "$(PUBKEY)" || { echo 'usage: make subkey-show PUBKEY=0x...'; exit 1; }
	$(call run,$(CLI) auth subkey show $(PUBKEY))

subkey-create:
	@test -n "$(NAME)" || { echo 'usage: make subkey-create NAME=label [CIDR=...] [NO_USE=1] [PRESERVE_SIGNER=1] [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) auth subkey create --name "$(NAME)"$(if $(CIDR), --cidr $(CIDR))$(if $(NO_USE), --no-use)$(if $(PRESERVE_SIGNER), --preserve-signer)$(if $(ALLOW_MAINNET), --allow-mainnet))

subkey-rename:
	@[ -n "$(PUBKEY)" ] && [ -n "$(NAME)" ] || { echo 'usage: make subkey-rename PUBKEY=0x... NAME=label [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) auth subkey rename $(PUBKEY) --name "$(NAME)"$(if $(ALLOW_MAINNET), --allow-mainnet))

subkey-cidrs:
	@[ -n "$(PUBKEY)" ] && { [ -n "$(CIDR)" ] || [ -n "$(CLEAR)" ]; } || { echo 'usage: make subkey-cidrs PUBKEY=0x... (CIDR=... | CLEAR=1) [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) auth subkey cidrs $(PUBKEY)$(if $(CIDR), --cidr $(CIDR))$(if $(CLEAR), --clear)$(if $(ALLOW_MAINNET), --allow-mainnet))

subkey-revoke:
	@test -n "$(PUBKEY)" || { echo 'usage: make subkey-revoke PUBKEY=0x... [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) auth subkey revoke $(PUBKEY)$(if $(ALLOW_MAINNET), --allow-mainnet))

subkey-use:
	@[ -n "$(PUBKEY)" ] || [ -n "$(MAIN)" ] || { echo 'usage: make subkey-use (PUBKEY=0x... | MAIN=1)'; exit 1; }
	$(call run,$(CLI) auth subkey use$(if $(PUBKEY), --public-key $(PUBKEY))$(if $(MAIN), --main))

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

funding-data:
	@test -n "$(MARKET)" || { echo 'usage: make funding-data MARKET=SYM [DAYS=7] [LIMIT=N]'; exit 1; }
	$(call run,$(CLI) funding-data $(MARKET)$(if $(DAYS), --days $(DAYS))$(if $(LIMIT), --limit $(LIMIT)))

trades:
	@test -n "$(MARKET)" || { echo 'usage: make trades MARKET=SYM [DAYS=N] [LIMIT=N]'; exit 1; }
	$(call run,$(CLI) trades $(MARKET)$(if $(DAYS), --days $(DAYS))$(if $(LIMIT), --limit $(LIMIT)))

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
	@[ -n "$(MARKET)" ] && [ -n "$(SIDE)" ] && { [ -n "$(SIZE)" ] || [ -n "$(NOTIONAL)" ]; } || { echo 'usage: make order-plan MARKET=SYM SIDE=buy|sell (SIZE=N | NOTIONAL=USD) [PRICE=P|mark] [INSTRUCTION=GTC|POST_ONLY|IOC] [CLIENT_ID=...] [REDUCE_ONLY=1] [MARGIN_MODE=auto|cross|portfolio]'; exit 1; }
	$(call run,$(CLI) order plan --market $(MARKET) --side $(SIDE)$(if $(SIZE), --size $(SIZE))$(if $(NOTIONAL), --notional $(NOTIONAL))$(if $(PRICE), --price $(PRICE))$(if $(INSTRUCTION), --instruction $(INSTRUCTION))$(if $(CLIENT_ID), --client-id $(CLIENT_ID))$(if $(REDUCE_ONLY), --reduce-only)$(if $(MARGIN_MODE), --margin-mode $(MARGIN_MODE)))

order-place:
	@[ -n "$(MARKET)" ] && [ -n "$(SIDE)" ] && { [ -n "$(SIZE)" ] || [ -n "$(NOTIONAL)" ]; } || { echo 'usage: make order-place MARKET=SYM SIDE=buy|sell (SIZE=N | NOTIONAL=USD) [PRICE=P|mark] [INSTRUCTION=GTC|POST_ONLY|IOC] [CLIENT_ID=...] [REDUCE_ONLY=1] [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) order place --market $(MARKET) --side $(SIDE)$(if $(SIZE), --size $(SIZE))$(if $(NOTIONAL), --notional $(NOTIONAL))$(if $(PRICE), --price $(PRICE))$(if $(INSTRUCTION), --instruction $(INSTRUCTION))$(if $(CLIENT_ID), --client-id $(CLIENT_ID))$(if $(REDUCE_ONLY), --reduce-only)$(if $(ALLOW_MAINNET), --allow-mainnet))

order-modify:
	@[ -n "$(ORDER_ID)" ] && { [ -n "$(PRICE)" ] || [ -n "$(SIZE)" ] || [ -n "$(NOTIONAL)" ]; } || { echo 'usage: make order-modify ORDER_ID=... [PRICE=P|mark] [SIZE=N | NOTIONAL=USD] [INSTRUCTION=...] [DRY_RUN=1] [MARGIN_MODE=auto|cross|portfolio] [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) order modify $(ORDER_ID)$(if $(MARKET), --market $(MARKET))$(if $(SIDE), --side $(SIDE))$(if $(SIZE), --size $(SIZE))$(if $(NOTIONAL), --notional $(NOTIONAL))$(if $(PRICE), --price $(PRICE))$(if $(INSTRUCTION), --instruction $(INSTRUCTION))$(if $(CLIENT_ID), --client-id $(CLIENT_ID))$(if $(REDUCE_ONLY), --reduce-only)$(if $(DRY_RUN), --dry-run)$(if $(MARGIN_MODE), --margin-mode $(MARGIN_MODE))$(if $(ALLOW_MAINNET), --allow-mainnet))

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
	$(call run,$(CLI) deposit check$(L1FLAG)$(if $(BLOCKS), --blocks $(BLOCKS))$(if $(ASSET), --asset $(ASSET)))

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

withdraw-plan:
	@[ -n "$(L1)" ] && [ -n "$(AMOUNT)" ] || { echo 'usage: make withdraw-plan L1=0x... AMOUNT=N'; exit 1; }
	$(call run,$(CLI) withdraw plan --l1-address $(L1) --amount $(AMOUNT))

withdraw-submit:
	@[ -n "$(L1)" ] && [ -n "$(AMOUNT)" ] || { echo 'usage: make withdraw-submit L1=0x... AMOUNT=N [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) withdraw submit --l1-address $(L1) --amount $(AMOUNT)$(if $(ALLOW_MAINNET), --allow-mainnet))

transfer-plan:
	@[ -n "$(TO)" ] && [ -n "$(AMOUNT)" ] || { echo 'usage: make transfer-plan TO=0x... AMOUNT=N'; exit 1; }
	$(call run,$(CLI) transfer plan --to $(TO) --amount $(AMOUNT))

transfer-submit:
	@[ -n "$(TO)" ] && [ -n "$(AMOUNT)" ] || { echo 'usage: make transfer-submit TO=0x... AMOUNT=N [ALLOW_MAINNET=1]'; exit 1; }
	$(call run,$(CLI) transfer submit --to $(TO) --amount $(AMOUNT)$(if $(ALLOW_MAINNET), --allow-mainnet))

paraclear-deposit-plan:
	$(if $(or $(and $(AMOUNT),$(ALL)),$(and $(if $(AMOUNT),,1),$(if $(ALL),,1))),$(error usage: make paraclear-deposit-plan (AMOUNT=N | ALL=1)))
	$(call run,$(CLI) paraclear-deposit plan$(if $(AMOUNT), --amount $(AMOUNT))$(if $(ALL), --all))

paraclear-deposit-submit:
	$(if $(or $(and $(AMOUNT),$(ALL)),$(and $(if $(AMOUNT),,1),$(if $(ALL),,1))),$(error usage: make paraclear-deposit-submit (AMOUNT=N | ALL=1) [ALLOW_MAINNET=1]))
	$(call run,$(CLI) paraclear-deposit submit$(if $(AMOUNT), --amount $(AMOUNT))$(if $(ALL), --all)$(if $(ALLOW_MAINNET), --allow-mainnet))

e2e:
	@test -x "$(PYTHON)" || { echo "no $(PYTHON) — run 'make install' at the repository root first" >&2; exit 1; }
	@cd $(ROOT) && MARKETS_E2E=1 $(PYTEST_ABS) tests/paradex -m e2e -v
