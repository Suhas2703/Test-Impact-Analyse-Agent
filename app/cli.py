import json
from typing import Annotated

import typer

from app.models import (
    AnalyzeCommitRequest,
    AnalyzePrRequest,
    CoverageGapRequest,
    GraphRebuildRequest,
    RepositoryScanRequest,
)
from app.reporting.markdown import impact_response_to_markdown
from app.services.impact_service import ImpactService

app = typer.Typer(help="Open Impact Agent CLI")


def _print_response(response, output_format: str) -> None:
    if output_format not in {"json", "markdown"}:
        raise typer.BadParameter("format must be json or markdown")
    if output_format == "markdown":
        typer.echo(impact_response_to_markdown(response))
        return
    typer.echo(response.model_dump_json(indent=2))


@app.command()
def analyze_pr(
    repository_url: Annotated[str, typer.Option(help="Repository URL or local path.")],
    pr_number: Annotated[int, typer.Option(help="Pull request number.")],
    base_branch: Annotated[
        str | None,
        typer.Option(help="Base branch for local PR analysis (default: $GITHUB_BASE_REF/main)."),
    ] = None,
    provider: Annotated[str, typer.Option(help="SCM provider name.")] = "local",
    repository_path: Annotated[
        str | None,
        typer.Option(help="Local checkout to scan for tests (required for remote providers)."),
    ] = None,
    output_format: Annotated[
        str,
        typer.Option("--format", help="Output format: json or markdown."),
    ] = "json",
) -> None:
    response = ImpactService().analyze_pr(
        AnalyzePrRequest(
            repository_url=repository_url,
            pr_number=pr_number,
            provider=provider,
            repository_path=repository_path,
            base_branch=base_branch,
        )
    )
    _print_response(response, output_format)


@app.command()
def analyze_commit(
    repository_url: Annotated[str, typer.Option(help="Repository URL or local path.")],
    commit_sha: Annotated[str, typer.Option(help="Commit SHA to analyze.")] = "HEAD",
    provider: Annotated[str, typer.Option(help="SCM provider name.")] = "local",
    repository_path: Annotated[
        str | None,
        typer.Option(help="Local checkout to scan for tests (required for remote providers)."),
    ] = None,
    output_format: Annotated[
        str,
        typer.Option("--format", help="Output format: json or markdown."),
    ] = "json",
) -> None:
    response = ImpactService().analyze_commit(
        AnalyzeCommitRequest(
            repository_url=repository_url,
            commit_sha=commit_sha,
            provider=provider,
            repository_path=repository_path,
        )
    )
    _print_response(response, output_format)


@app.command()
def scan(repository_path: str = ".") -> None:
    result = ImpactService().scan_repository(RepositoryScanRequest(repository_path=repository_path))
    typer.echo(json.dumps(result, default=str, indent=2))


@app.command()
def rebuild_graph(repository_path: str = ".") -> None:
    result = ImpactService().rebuild_graph(GraphRebuildRequest(repository_path=repository_path))
    typer.echo(json.dumps(result, default=str, indent=2))


@app.command()
def coverage_gap(repository_path: str = ".", changed_file: list[str] | None = None) -> None:
    result = ImpactService().coverage_gap(
        CoverageGapRequest(repository_path=repository_path, changed_files=changed_file or [])
    )
    typer.echo(json.dumps(result, default=str, indent=2))


if __name__ == "__main__":
    app()
