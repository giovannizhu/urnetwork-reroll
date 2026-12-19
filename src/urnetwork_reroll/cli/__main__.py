"""Allow invoking the CLI via `python -m urnetwork_reroll.cli`."""

from urnetwork_reroll.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
