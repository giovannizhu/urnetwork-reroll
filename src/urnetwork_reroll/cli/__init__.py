"""Thin CLI package backed directly by urnetwork_reroll.core (zero web imports)."""

from urnetwork_reroll.cli.main import main, run_cli, run_cli_async

__all__ = ["main", "run_cli", "run_cli_async"]
