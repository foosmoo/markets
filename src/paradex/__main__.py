"""Allow ``python -m paradex`` to run the CLI."""

from paradex.cli import main

raise SystemExit(main())
