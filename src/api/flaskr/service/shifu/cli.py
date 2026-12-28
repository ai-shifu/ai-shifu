"""Flask CLI entrypoints for offline shifu repair work."""

from __future__ import annotations

import json

import click
from redis.exceptions import RedisError

from .mcp import oauth
from .mcp.client_migration import persist_mcp_clients
from .repair import repair_shifu_outline_structure


def register_shifu_commands(console: object, app: object) -> None:
    """Register course-maintenance commands on the console group."""

    @console.group(name="shifu")
    def shifu_group() -> None:
        """Shifu maintenance commands for offline repair work."""

    @shifu_group.command(name="persist-mcp-clients")
    @click.option("--dry-run", is_flag=True, help="Count eligible registrations only.")
    def persist_mcp_clients_command(dry_run: bool) -> None:
        """Remove expiry from existing approved MCP client registrations."""
        try:
            counts = persist_mcp_clients(app, dry_run=dry_run)
        except (oauth.GrantError, RedisError):
            message = "Could not complete the migration. Check the MCP site and Redis."
            raise click.ClickException(message) from None
        click.echo(json.dumps(counts, sort_keys=True))

    @shifu_group.command(name="repair-outline-structure")
    @click.option(
        "--shifu-bid",
        "shifu_bids",
        multiple=True,
        help="Restrict repair to one or more shifu business identifiers.",
    )
    @click.option(
        "--user-bid",
        default=None,
        help="Operator user bid recorded on appended repair rows.",
    )
    @click.option(
        "--dry-run",
        is_flag=True,
        help="Preview the repair payload without writing data.",
    )
    def repair_outline_structure_command(
        shifu_bids: tuple[str, ...],
        user_bid: str | None,
        dry_run: bool,
    ) -> None:
        """Repair broken draft outline parent/position state and rebuild struct."""
        if not dry_run and not user_bid:
            message = "Pass --user-bid for non-dry-run outline repair."
            raise click.ClickException(message)

        payload = repair_shifu_outline_structure(
            app,
            user_bid=user_bid,
            shifu_bids=list(shifu_bids) or None,
            dry_run=dry_run,
        ).to_payload()
        click.echo(json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True))
