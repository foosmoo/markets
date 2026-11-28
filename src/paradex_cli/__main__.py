"""Allow ``python -m paradex_cli`` to run the CLI."""

from paradex_cli.cli import main

raise SystemExit(main())
