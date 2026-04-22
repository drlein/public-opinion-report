from __future__ import annotations

from datetime import datetime
import logging

import typer
from apscheduler.schedulers.blocking import BlockingScheduler

from app.db.session import init_db
from app.ingest.orchestrator import IngestOrchestrator
from app.jobs.weekly_job import previous_week_window
from app.logging_setup import setup_logging

app = typer.Typer(help="招商易舆情采集CLI")
logger = logging.getLogger(__name__)


@app.command("init-db")
def init_db_cmd(log_level: str = typer.Option("INFO", help="Log level")) -> None:
    setup_logging(log_level)
    logger.info("Initializing database tables")
    init_db()
    logger.info("Database tables initialized")
    typer.echo("Database tables initialized.")


@app.command("run-weekly")
def run_weekly(
    window_start: str = typer.Option("", help="YYYY-MM-DD"),
    window_end: str = typer.Option("", help="YYYY-MM-DD"),
    dry_run: bool = typer.Option(False, help="Only run crawl and count items without staging write"),
    channels: str = typer.Option("", help="Comma-separated source channels: news,sentiment,social,short_video"),
    departments: str = typer.Option("", help="Comma-separated department names to filter (e.g., 医药处,工业互联网处)"),
    log_level: str = typer.Option("INFO", help="Log level"),
) -> None:
    setup_logging(log_level)
    if window_start and window_end:
        start = datetime.fromisoformat(window_start)
        end = datetime.fromisoformat(window_end)
    else:
        start, end = previous_week_window()

    logger.info("Run weekly started | start=%s end=%s dry_run=%s", start.isoformat(), end.isoformat(), dry_run)

    channel_set = {item.strip().lower() for item in channels.split(",") if item.strip()} if channels else None
    department_set = {item.strip() for item in departments.split(",") if item.strip()} if departments else None

    worker = IngestOrchestrator()
    try:
        result = worker.run(
            start, 
            end, 
            dry_run=dry_run, 
            source_channels=channel_set,
            source_departments=department_set,
        )
    finally:
        worker.close()

    logger.info(
        "Run weekly finished | run_uuid=%s fetched=%s stored=%s duplicates=%s errors=%s",
        result.run_uuid,
        result.fetched,
        result.stored,
        result.duplicates,
        result.errors,
    )

    typer.echo(
        f"run_uuid={result.run_uuid} fetched={result.fetched} stored={result.stored} "
        f"duplicates={result.duplicates} errors={result.errors}"
    )


@app.command("schedule-weekly")
def schedule_weekly(
    cron_day_of_week: str = "mon",
    hour: int = 8,
    minute: int = 15,
    log_level: str = typer.Option("INFO", help="Log level"),
) -> None:
    setup_logging(log_level)
    scheduler = BlockingScheduler()

    def _job() -> None:
        start, end = previous_week_window()
        logger.info("Scheduled weekly job triggered | start=%s end=%s", start.isoformat(), end.isoformat())
        worker = IngestOrchestrator()
        try:
            result = worker.run(start, end, dry_run=False)
            logger.info(
                "Scheduled weekly job finished | run_uuid=%s fetched=%s stored=%s duplicates=%s errors=%s",
                result.run_uuid,
                result.fetched,
                result.stored,
                result.duplicates,
                result.errors,
            )
        finally:
            worker.close()

    scheduler.add_job(_job, "cron", day_of_week=cron_day_of_week, hour=hour, minute=minute)
    logger.info("Scheduler started | day=%s time=%02d:%02d", cron_day_of_week, hour, minute)
    typer.echo(f"Scheduler started: {cron_day_of_week} {hour:02d}:{minute:02d}")
    scheduler.start()


if __name__ == "__main__":
    app()
