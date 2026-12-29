"""Flask CLI commands for migrations and maintenance tasks."""

import asyncio
import logging
import tempfile
from functools import partial
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

import click
from flask import Flask
from sqlalchemy import create_engine, text
from werkzeug.datastructures import FileStorage

from flaskr.service.billing.cli import register_billing_commands
from flaskr.service.shifu.cli import register_shifu_commands
from flaskr.service.shifu.shifu_import_export_funcs import export_shifu, import_shifu

from .import_user import import_user
from .unified_migration_task import MigrationConfig, UnifiedMigrationTask
from .update_shifu_demo import update_demo_shifu

if TYPE_CHECKING:
    from flaskr.service.user.admin_bootstrap import BootstrapAdminResult


def setup_migration_logging() -> None:
    """Set up logging for migration commands."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        handlers=[
            logging.FileHandler(Path(tempfile.gettempdir()) / "flask_migration.log"),
            logging.StreamHandler(),
        ],
    )


def _print_admin_credentials(app: Flask, result: "BootstrapAdminResult") -> None:
    """Print the admin credentials to the console, never to application logs."""
    if result.password_from_config:
        password_lines = [
            "  Password: the value of BOOTSTRAP_ADMIN_PASSWORD",
            "Sign in with password login, then remove BOOTSTRAP_ADMIN_PASSWORD",
            "from the environment. If you remove it before the first sign-in,",
            "the next start replaces this password with a random one.",
        ]
    else:
        password_lines = [
            f"  Password: {result.password}",
            "Sign in with password login, then change this password from the",
            "account menu. Until the first sign-in, every start replaces it",
            "with a new one; use the one printed last.",
        ]
    lines = [
        "=" * 64,
        "AI-Shifu administrator account created"
        if result.created
        else "AI-Shifu administrator account has a new password",
        f"  Username: {result.username}",
        *password_lines,
    ]
    enabled_methods = {
        method.strip().lower()
        for method in str(app.config.get("LOGIN_METHODS_ENABLED") or "").split(",")
    }
    if "password" not in enabled_methods:
        lines.append(
            "Password login is disabled: add `password` to "
            "LOGIN_METHODS_ENABLED and restart before signing in."
        )
    lines.append("=" * 64)
    click.echo("\n".join(lines))


def enable_commands(app: Flask) -> None:
    """Register the application's command-line commands."""

    @app.cli.group()
    def console() -> None:
        """AI Shifu Console management commands."""

    register_billing_commands(console)
    register_shifu_commands(console, app)

    @console.command(name="import_user")
    @click.argument("mobile")
    @click.argument("course_id")
    @click.argument("discount_code")
    @click.argument("user_nick_name")
    def import_user_command(
        mobile: object, course_id: object, discount_code: object, user_nick_name: object
    ) -> None:
        """Import user and enable course."""
        import_user(app, mobile, course_id, discount_code, user_nick_name)

    @console.command(name="migrate")
    @click.option("--batch-size", default=1000, help="Batch size for processing")
    @click.option("--max-workers", default=3, help="Maximum worker threads")
    @click.option(
        "--force-full", is_flag=True, help="Force full migration instead of incremental"
    )
    @click.option("--output-file", help="Save migration report to file")
    @click.option(
        "--dry-run",
        is_flag=True,
        help="Show what would be migrated without actually doing it",
    )
    def migrate_command(
        batch_size: object,
        max_workers: object,
        force_full: object,
        output_file: object,
        dry_run: object,
    ) -> None:
        """Run unified legacy data migration."""
        setup_migration_logging()
        logger = logging.getLogger(__name__)

        if dry_run:
            click.echo("DRY RUN MODE - No data will be actually migrated")

        migration_failed = False
        try:
            database_url = app.config["SQLALCHEMY_DATABASE_URI"]

            # Create migration configuration
            migration_config = MigrationConfig(
                batch_size=batch_size,
                max_workers=max_workers,
                max_retries=3,
                retry_delay=1.0,
                consistency_check_sample_size=100,
            )

            # Initialize migration task
            migration_task = UnifiedMigrationTask(database_url, migration_config)
            migration_task.force_full_migration = force_full

            if dry_run:
                # Just show what tables would be migrated
                click.echo("\nTables that would be migrated:")
                for source_table, table_config in migration_task.table_mappings.items():
                    target_table = table_config["target"]
                    click.echo(f"  {source_table} -> {target_table}")
                click.echo("\nConfiguration:")
                click.echo(f"  Batch size: {batch_size}")
                click.echo(f"  Max workers: {max_workers}")
                click.echo(f"  Force full: {force_full}")
                return

            # Run the actual migration
            logger.info("Starting unified legacy data migration via Flask CLI...")

            # Execute migration
            migration_results = asyncio.run(migration_task.migrate_all_tables())

            # Verify data consistency
            logger.info("Verifying data consistency...")
            consistency_results = asyncio.run(migration_task.verify_data_consistency())

            # Generate report
            report = migration_task.generate_migration_report(
                migration_results, consistency_results
            )

            # Save or display report
            if output_file:
                with Path(output_file).open("w", encoding="utf-8") as f:
                    f.write(report)
                click.echo(f"Migration report saved to: {output_file}")
            else:
                click.echo("\n" + "=" * 80)
                click.echo(report)
                click.echo("=" * 80)

            # Check success and display summary
            failed_tables = []
            for table_name, result in migration_results.items():
                if result.success_rate < 95.0:
                    failed_tables.append(f"{table_name} ({result.success_rate:.1f}%)")

            failed_consistency = []
            for table_name, result in consistency_results.items():
                if not result.is_consistent:
                    failed_consistency.append(table_name)

            if failed_tables:
                click.echo(
                    click.style(
                        f"❌ Migration failed for tables: {', '.join(failed_tables)}",
                        fg="red",
                    )
                )
                migration_failed = True
            else:
                if failed_consistency:
                    click.echo(
                        click.style(
                            f"⚠️  Consistency check failed for: {', '.join(failed_consistency)}",
                            fg="yellow",
                        )
                    )

                # Success summary
                total_migrated = sum(
                    r.synced_records for r in migration_results.values()
                )
                total_records = sum(r.total_records for r in migration_results.values())
                overall_rate = (
                    (total_migrated / total_records * 100) if total_records > 0 else 0
                )

                click.echo(
                    click.style(
                        f"✅ Migration completed: {total_migrated}/{total_records} records ({overall_rate:.1f}%)",
                        fg="green",
                    )
                )

        except Exception as e:
            logger.exception("Migration failed")
            message = f"Migration failed: {e}"
            raise click.ClickException(message) from e
        finally:
            if "migration_task" in locals():
                migration_task.close()

        if migration_failed:
            error_message = "Migration failed"
            raise click.ClickException(error_message)

    @console.command(name="verify")
    def verify_command() -> None:
        """Verify data consistency between old and new tables."""
        setup_migration_logging()
        logger = logging.getLogger(__name__)

        try:
            # Get database URL from Flask config
            from flaskr.common.config import get_config

            config = get_config()
            database_url = config.SQLALCHEMY_DATABASE_URI

            # Initialize migration task
            migration_task = UnifiedMigrationTask(database_url)

            logger.info("Running data consistency verification...")
            consistency_results = asyncio.run(migration_task.verify_data_consistency())

            click.echo("\nData Consistency Verification Results:")
            click.echo("=" * 50)

            all_passed = True
            for result in consistency_results.values():
                if result.is_consistent:
                    status_icon = click.style("✅", fg="green")
                    status_text = click.style("PASSED", fg="green")
                else:
                    status_icon = click.style("❌", fg="red")
                    status_text = click.style("FAILED", fg="red")
                    all_passed = False

                click.echo(f"{status_icon} {status_text}: {result.table_pair}")
                click.echo(f"   Count: {result.old_count} -> {result.new_count}")

                if result.data_mismatches:
                    click.echo(f"   Mismatches: {len(result.data_mismatches)}")

            if all_passed:
                click.echo(
                    click.style("\n🎉 All consistency checks passed!", fg="green")
                )
            else:
                click.echo(
                    click.style("\n⚠️  Some consistency checks failed.", fg="yellow")
                )
                click.echo("Consider re-running the migration for failed tables.")

        except Exception as e:
            logger.exception("Verification failed")
            message = f"Verification failed: {e}"
            raise click.ClickException(message) from e
        finally:
            if "migration_task" in locals():
                migration_task.close()

    @console.command(name="status")
    def status_command() -> None:
        """Show migration status and table counts."""
        setup_migration_logging()
        logger = logging.getLogger(__name__)

        try:
            # Get database URL from Flask config
            from flaskr.common.config import get_config

            config = get_config()
            database_url = config.SQLALCHEMY_DATABASE_URI

            # Create engine for direct queries
            engine = create_engine(database_url)

            # Initialize migration task to get table mappings
            migration_task = UnifiedMigrationTask(database_url)

            click.echo("\nMigration Status Overview:")
            click.echo("=" * 60)

            for source_table, table_config in migration_task.table_mappings.items():
                target_table = table_config["target"]

                try:
                    # Get counts
                    source_count = migration_task._get_table_count(source_table)
                    target_count = migration_task._get_table_count(
                        target_table, "deleted = 0"
                    )

                    # Calculate percentage
                    percentage = (
                        (target_count / source_count * 100) if source_count > 0 else 0
                    )

                    # Format output
                    if percentage >= 95:
                        status_icon = click.style("✅", fg="green")
                    elif percentage >= 50:
                        status_icon = click.style("⚠️", fg="yellow")
                    else:
                        status_icon = click.style("❌", fg="red")

                    click.echo(f"{status_icon} {source_table} -> {target_table}")
                    click.echo(
                        f"   Records: {target_count:,}/{source_count:,} ({percentage:.1f}%)"
                    )

                except Exception as e:
                    click.echo(f"❌ {source_table} -> {target_table}")
                    click.echo(f"   Error: {e}")

            # Check migration sync log
            try:
                with engine.connect() as conn:
                    result = conn.execute(
                        text(
                            "SELECT sync_type, MAX(sync_time) as last_sync, MAX(last_synced_id) as last_id "
                            "FROM migration_sync_log GROUP BY sync_type"
                        )
                    ).fetchall()

                    if result:
                        click.echo("\nLast Migration Activity:")
                        click.echo("-" * 40)
                        for row in result:
                            click.echo(
                                f"{row.sync_type}: {row.last_sync} (ID: {row.last_id or 'N/A'})"
                            )
                    else:
                        click.echo("\nNo migration activity recorded.")

            except Exception as e:
                click.echo(f"\nCould not read migration log: {e}")

        except Exception as e:
            logger.exception("Status check failed")
            message = f"Status check failed: {e}"
            raise click.ClickException(message) from e
        finally:
            if "migration_task" in locals():
                migration_task.close()

    @console.command(name="export_shifu")
    @click.argument("shifu_id")
    @click.argument("file_path")
    def export_shifu_command(shifu_id: object, file_path: object) -> None:
        """Export a shifu to a JSON file.

        Args:
            shifu_id: Shifu business identifier
            file_path: Path to save the JSON file

        """
        try:
            click.echo(f"Exporting shifu {shifu_id} to {file_path}...")
            result = export_shifu(app, shifu_id, file_path)
            if result == "success":
                click.echo(
                    click.style(
                        f"✅ Shifu exported successfully to {file_path}", fg="green"
                    )
                )
            else:
                click.echo(
                    click.style(
                        f"⚠️  Export completed with message: {result}", fg="yellow"
                    )
                )
        except Exception as e:
            click.echo(click.style(f"❌ Export failed: {e}", fg="red"))
            message = f"Export failed: {e}"
            raise click.ClickException(message) from e

    @console.command(name="import_shifu")
    @click.argument("file_path")
    @click.option(
        "--shifu-id",
        default=None,
        help="Optional shifu business identifier. If provided and exists, will update existing shifu.",
    )
    @click.option(
        "--user-id", required=True, help="User ID for creating/updating the shifu"
    )
    def import_shifu_command(
        file_path: object, shifu_id: object, user_id: object
    ) -> None:
        """Import a shifu from a JSON file.

        Args:
            file_path: Path to the JSON file to import
            shifu_id: Optional shifu business identifier. If provided and exists, will update existing shifu.
            user_id: User ID for creating/updating the shifu

        """
        if not Path(file_path).exists():
            message = f"File not found: {file_path}"
            raise click.ClickException(message)

        try:
            click.echo(f"Importing shifu from {file_path}...")
            if shifu_id:
                click.echo(f"Target shifu ID: {shifu_id} (will update if exists)")
            else:
                click.echo("Creating new shifu (no shifu_id provided)")

            # Create FileStorage object from file path
            # Read file content first, then create FileStorage
            with Path(file_path).open("rb") as f:
                file_content = f.read()

            # Create FileStorage from bytes
            file_storage = FileStorage(
                stream=BytesIO(file_content),
                filename=Path(file_path).name,
                name="file",
            )

            result_shifu_id = import_shifu(app, shifu_id, file_storage, user_id)

            if shifu_id and result_shifu_id == shifu_id:
                click.echo(
                    click.style(
                        f"✅ Shifu {result_shifu_id} updated successfully", fg="green"
                    )
                )
            else:
                click.echo(
                    click.style(
                        f"✅ New shifu {result_shifu_id} created successfully",
                        fg="green",
                    )
                )

        except Exception as e:
            click.echo(click.style(f"❌ Import failed: {e}", fg="red"))
            message = f"Import failed: {e}"
            raise click.ClickException(message) from e

    @console.group(name="agent")
    def agent() -> None:
        """Commands for the 2.0 lesson engine."""

    @agent.command(name="check-model")
    @click.argument("model")
    def agent_check_model(model: str) -> None:
        """Check whether MODEL can run a 2.0 lesson, by asking it to call a tool.

        Run this before putting a course on the 2.0 allowlist. A model that cannot call tools
        writes the question as prose and the learner never sees the controls to answer it.
        """
        from flaskr.service.learn.agent.capability import probe_model

        result = probe_model(app, model)
        if result.can_teach:
            click.echo(click.style(f"OK  {result.model}: {result.detail}", fg="green"))
            return
        click.echo(click.style(f"NO  {result.model}: {result.detail}", fg="red"))
        message = f"{model} cannot run a 2.0 lesson: {result.detail}"
        raise click.ClickException(message)

    @console.command(name="update_demo_shifu")
    def update_demo_shifu_command() -> None:
        """Update demo shifu."""
        app.logger.info("Updating demo shifu...")
        update_demo_shifu(app)

    @console.command(name="bootstrap_admin")
    def bootstrap_admin_command() -> None:
        """Create the admin account when no operator exists and print its password.

        Until someone signs in with that password, each run prints a new one.
        """
        from flaskr.service.user.admin_bootstrap import (
            REASON_BUSY,
            REASON_CONFIG_REJECTED,
            REASON_LOCK_UNAVAILABLE,
            bootstrap_admin_account,
        )

        result = bootstrap_admin_account(
            app, announce=partial(_print_admin_credentials, app)
        )
        if result.reason == REASON_CONFIG_REJECTED:
            # Exit non-zero so the failure is visible, and repeat the rule
            # because Compose entrypoints continue past this command.
            click.echo(
                "bootstrap_admin: failed. BOOTSTRAP_ADMIN_PASSWORD was rejected: "
                "it needs 8 or more characters with at least one letter and one "
                "digit, and at most 72 bytes. No admin account was created or "
                "changed; fix the value or leave it empty to generate a password, "
                "then run this command again. On Docker, `docker compose up -d` "
                "does that; `docker restart` keeps the old value.",
                err=True,
            )
            raise click.exceptions.Exit(1)
        if result.reason == REASON_BUSY:
            click.echo(
                "bootstrap_admin: failed. Another run is still in progress, so this "
                "one did not check for an administrator. If no admin password "
                "appears in any API container log and no administrator can sign "
                "in, run this command again or restart the API container.",
                err=True,
            )
            raise click.exceptions.Exit(1)
        if result.reason == REASON_LOCK_UNAVAILABLE:
            click.echo(
                "bootstrap_admin: failed. Redis is configured but cannot be reached, "
                "so nothing was created or changed. Check REDIS_HOST and that Redis "
                "is running, then run this command again or restart the API "
                "container.",
                err=True,
            )
            raise click.exceptions.Exit(1)
        if not result.username:
            click.echo(f"bootstrap_admin: skipped ({result.reason}).")
