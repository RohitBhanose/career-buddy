"""The `buddy` command. Each command is a thin wrapper; the work happens in the other modules."""

from __future__ import annotations

import logging
import sys
from datetime import date
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from career_buddy import background, clock, config, fields, pipeline
from career_buddy.storage.rebuild import connect, rebuild
from career_buddy.storage.store import Store

app = typer.Typer(help="Career Buddy: jobs, companies, trends and a weekly plan.", no_args_is_help=True)
db_app = typer.Typer(help="Local database cache.", no_args_is_help=True)
apply_app = typer.Typer(
    help="Track your applications. These commands only keep records; they send nothing.", no_args_is_help=True
)
app.add_typer(db_app, name="db")
app.add_typer(apply_app, name="apply")
desktop_app = typer.Typer(help="Career Buddy as a Windows app.", no_args_is_help=True)
app.add_typer(desktop_app, name="app")
boards_app = typer.Typer(help="Company boards beyond the watchlist.", no_args_is_help=True)
app.add_typer(boards_app, name="boards")
console = Console()

STATUS_WORDS = {
    "ok": "[green]ok[/]",
    "partial": "[yellow]partial[/]",
    "failed": "[red]FAILED[/]",
    "skipped": "[dim]skipped[/]",
}


@app.callback()
def main(
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Show progress messages.")] = False,
) -> None:
    """Career Buddy."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to cp1252
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(message)s"
    )
    logging.getLogger("httpx").setLevel(
        logging.WARNING
    )  # its messages include full URLs, which may hold keys


def _print_steps(results: list[pipeline.StepResult]) -> None:
    table = Table(title="What worked and what failed")
    for heading in ("Step", "Result", "Detail", "Seconds"):
        table.add_column(heading, justify="right" if heading == "Seconds" else "left")
    for step in results:
        table.add_row(step.name, STATUS_WORDS[step.status], escape(step.detail), f"{step.seconds:.0f}")
    console.print(table)


def _exit_on_failure(results: list[pipeline.StepResult]) -> None:
    if any(step.status == "failed" for step in results):
        raise typer.Exit(1)


@app.command()
def collect() -> None:
    """Fetch every source and store what is new."""
    results = pipeline.collect()
    rebuild()
    _print_steps(results)
    _exit_on_failure(results)


@app.command()
def classify() -> None:
    """Label postings: role, skills, requirements and whether you can apply."""
    counts = pipeline.classify()
    rebuild()
    for name, count in counts.items():
        console.print(f"{name:16} {count:>8,}")


@app.command()
def digest() -> None:
    """Write today's digest from the stored data."""
    rebuild()
    console.print(f"Wrote {pipeline.write_digest()}")


@app.command()
def weekly() -> None:
    """Write this week's report from the stored data."""
    rebuild()
    console.print(f"Wrote {pipeline.write_weekly_report()}")


@app.command()
def daily() -> None:
    """Run the whole daily pipeline and end with a table of what worked and what failed."""
    with background.alone() as free:
        if not free:
            console.print("Career Buddy is already collecting. Try again when that is done.")
            raise typer.Exit(1)
        results = pipeline.daily()
    _print_steps(results)
    _exit_on_failure(results)


@app.command()
def company(name: Annotated[str, typer.Argument(help="Company name or id, for example TCS")]) -> None:
    """Show one company: label, evidence, openings, headcount and news."""
    from career_buddy.companies.show import company_text

    with connect() as connection:
        text = company_text(connection, name, clock.today_utc())
    if text is None:
        console.print(
            f"No company called {escape(name)} on the watchlist. Names are in {fields.path('companies')}."
        )
        raise typer.Exit(1)
    console.print(text, markup=False, highlight=False)


@app.command()
def radar(limit: Annotated[int, typer.Option(help="Rows per table")] = 25) -> None:
    """Show which roles and skills are rising, steady or fading, with sample sizes."""
    from career_buddy.radar.show import radar_tables

    with connect() as connection:
        for table in radar_tables(connection, clock.today_utc(), limit):
            console.print(table)


@app.command()
def gaps(limit: Annotated[int, typer.Option(help="Rows to show")] = 15) -> None:
    """Show the skills that jobs you could get ask for and you do not have yet."""
    from career_buddy.coach.gaps import skill_gaps
    from career_buddy.radar.trends import hackernews_trends, last_complete_month

    with connect() as connection:
        trends = hackernews_trends(connection, last_complete_month(clock.today_local()), "skill")
        found = skill_gaps(connection, config.profile(), trends)
    if not found:
        console.print(
            "Not enough data yet: fewer than 10 open jobs in your preferred roles that you could apply for."
        )
        return
    table = Table(title=f"Skill gaps, from {found[0].total} open postings you could apply for now or later")
    for heading in ("Skill", "Score", "Asked for in", "You", "Example"):
        table.add_column(heading)
    for gap in found[:limit]:
        level = "learning" if gap.distance < 1 else "missing"
        example = escape(gap.examples[0][2]) if gap.examples else ""
        table.add_row(gap.name, f"{gap.score:.2f}", f"{gap.postings} of {gap.total}", level, example)
    console.print(table)


@app.command()
def doctor() -> None:
    """Warn about stale sources, falling row counts and changed formats."""
    from career_buddy.doctor import check

    found = check()
    if not found:
        console.print("All sources look healthy.")
    for item in found:
        console.print(f"{item.level.upper():8} {item.source}: {item.message}", markup=False)


@db_app.command("rebuild")
def db_rebuild() -> None:
    """Rebuild the DuckDB cache from the Parquet files."""
    for name, rows in rebuild().items():
        console.print(f"{name:22} {rows:>8,}")


@boards_app.command("scan")
def boards_scan(
    extra: Annotated[Path | None, typer.Option(help="A CSV file with the columns provider, id, name")] = None,
) -> None:
    """Look for more public job boards with postings in India. Takes about half an hour; Ctrl+C is safe."""
    from career_buddy import directory
    from career_buddy.http import PoliteClient

    with PoliteClient() as client:
        found = directory.scan(directory.candidates(client, extra), client)
    console.print(
        f"{found['asked']:,} boards asked this month. {found['boards']:,} boards kept, "
        f"with {found['in_india']:,} postings in India."
    )


@apply_app.command("add")
def apply_add(
    job: Annotated[str | None, typer.Argument(help="job_id from the digest or dashboard")] = None,
    company_name: Annotated[str | None, typer.Option("--company")] = None,
    title: Annotated[str | None, typer.Option()] = None,
    url: Annotated[str | None, typer.Option()] = None,
    status: Annotated[str, typer.Option(help="saved, applied, test, interview, offer or rejected")] = "saved",
    notes: Annotated[str, typer.Option()] = "",
) -> None:
    """Start tracking an application, by job_id or by company, title and link."""
    from career_buddy.coach import applications

    if job:
        with connect() as connection:
            row = connection.execute(
                "SELECT company_name, title, url FROM jobs WHERE job_id = ?", [job]
            ).fetchone()
        if row is None:
            console.print(f"No job with id {escape(job)}")
            raise typer.Exit(1)
        company_name, title, url = row
    if not (company_name and title):
        console.print("Give a job_id, or both --company and --title.")
        raise typer.Exit(1)
    app_id = applications.add(Store(), job_id=job, company=company_name, title=title, url=url, status=status,
                              notes=notes, today=clock.today_local())  # fmt: skip
    rebuild()
    console.print(f"Tracking {escape(title)} at {escape(company_name)} as {app_id}")


@apply_app.command("update")
def apply_update(
    app_id: str,
    status: Annotated[
        str | None, typer.Option(help="saved, applied, test, interview, offer or rejected")
    ] = None,
    notes: Annotated[str | None, typer.Option()] = None,
    follow_up: Annotated[str | None, typer.Option(help="Reminder date, YYYY-MM-DD")] = None,
) -> None:
    """Record a new status, note or reminder."""
    from career_buddy.coach import applications

    applications.update(Store(), app_id, status=status, notes=notes, today=clock.today_local(),
                        follow_up_on=date.fromisoformat(follow_up) if follow_up else None)  # fmt: skip
    rebuild()
    console.print("Updated.")


@apply_app.command("list")
def apply_list() -> None:
    """List applications and follow-ups that are due."""
    from career_buddy.coach import applications

    with connect() as connection:
        rows = applications.list_applications(connection)
        due = {row["app_id"] for row in applications.due_follow_ups(connection, clock.today_local())}
    if not rows:
        console.print("No applications yet. Add one with: buddy apply add <job_id> --status applied")
        return
    table = Table(title="Applications")
    for heading in ("Id", "Company", "Title", "Status", "Since", "Follow up"):
        table.add_column(heading)
    for row in rows:
        reminder = f"{row['follow_up_on'] or ''}{'  DUE' if row['app_id'] in due else ''}"
        table.add_row(row["app_id"], escape(row["company_name"]), escape(row["title"]), row["status"],
                      str(row["status_date"]), reminder)  # fmt: skip
    console.print(table)


@desktop_app.command("install")
def app_install() -> None:
    """Add Career Buddy to the Start menu, so that Windows search finds it."""
    from career_buddy import desktop

    try:
        typer.echo(f"Added {desktop.install()}. Press the Windows key and type Career Buddy.")
    except desktop.CannotOpen as exc:
        typer.echo(str(exc))
        raise typer.Exit(1) from exc


@desktop_app.command("open")
def app_open() -> None:
    """Open the app in its own window. It stops when you close the window."""
    from career_buddy import desktop

    desktop.run()


@desktop_app.command("remove")
def app_remove() -> None:
    """Take Career Buddy out of the Start menu. Your data stays."""
    from career_buddy import desktop

    typer.echo("Removed from the Start menu." if desktop.remove() else "It was not in the Start menu.")


if __name__ == "__main__":
    app()
