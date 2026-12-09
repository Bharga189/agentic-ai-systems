"""Agent 3 - Development: architecture plus a runnable codebase in the workspace.

With the offline/mock backend the agent scaffolds a real, dependency-free demo
service so the rest of the pipeline (QA, deploy, live validation, docs) exercises
genuine code instead of simulated results. With a live model it writes the files
the model returns, path-sandboxed, and applies a bug-fix round on QA feedback.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from pipeline import prompts, templates
from pipeline.agents.base import PipelineContext, python_command
from pipeline.schemas import normalize_development, project_name
from pipeline.state import PipelineState
from pipeline.tools import run_command

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "template_app"

DEFAULT_COMMANDS = {
    "install": "",
    "build": "python -m compileall -q app",
    "start": "python -m app.server --host {host} --port {port}",
    "test": "python -m unittest discover -s tests -t . -v",
}


def run(state: PipelineState, ctx: PipelineContext) -> dict[str, Any]:
    project = state.feasibility_report.get("project_name") or project_name(state.idea)
    bugs = state.test_scenarios_and_results.get("bugs_found", [])
    offline = bool(getattr(ctx.llm, "offline", False)) or bool(ctx.options.get("offline_scaffold"))
    round_number = state.attempts["development"]
    ctx.log("development", f"round {round_number}: " + ("offline scaffold" if offline else "model-authored code"))

    if offline:
        slug = "".join(char.lower() if char.isalnum() else "-" for char in project).strip("-") or "app"
        files = ctx.workspace.copy_tree(
            TEMPLATE_DIR,
            {"__PROJECT_NAME__": project, "__PROJECT_SLUG__": slug[:40]},
        )
        data: dict[str, Any] = {
            "architecture_overview": (
                f"{project} is a single Python service (stdlib only). The HTTP layer serves an HTML index, "
                "a JSON API, and a health endpoint; a lock-guarded in-process store stands in for the database."
            ),
            "files_created_or_modified": files,
            "environment_variables_required": ["PORT", "HOST"],
            "build_and_run_commands": dict(DEFAULT_COMMANDS),
        }
        warnings: list[str] = []
    else:
        reply = ctx.llm.complete_json(
            agent="development",
            system=prompts.DEVELOPMENT,
            user=prompts.development_user(state, bugs),
            context={"idea": state.idea, "state": state.feasibility_report},
        )
        data, warnings = normalize_development(reply)
        files = [ctx.workspace.write(item["path"], item["content"]) for item in data.pop("files")]
        data["files_created_or_modified"] = files

    commands = {**DEFAULT_COMMANDS, **{key: value for key, value in data["build_and_run_commands"].items() if value}}
    state.architecture_spec = {
        "architecture_overview": data["architecture_overview"],
        "tech_stack": state.research_findings.get("recommended_tech_stack", {}),
        "build_and_run_commands": commands,
        "environment_variables_required": data["environment_variables_required"],
        "data_model": [
            {"entity": "Item", "fields": ["id (int, primary key)", "name (text, 1-200 chars)"], "notes": "MVP store"}
        ],
        "workspace": str(ctx.workspace.root),
        "rounds": round_number,
    }
    state.codebase_repo_or_files = ctx.workspace.list_files()

    # Containerisation/CI is authored here so deploy never has to invent it.
    deploy_files = templates.deploy_files(
        project,
        commands["start"],
        commands["test"],
        install_command=commands.get("install", ""),
        variables=data["environment_variables_required"],
    )
    created, kept = templates.existing_or_generated(ctx.workspace, deploy_files)
    state.architecture_spec["deploy_config"] = {
        "created": created,
        "existing": kept,
        "files": sorted(set(created) | set(kept)),
    }
    state.codebase_repo_or_files = ctx.workspace.list_files()

    # Real build check: compile the tree before handing it to QA.
    build = run_command(python_command(commands["build"]), ctx.workspace.root, timeout=180)
    state.architecture_spec["build_check"] = build.as_dict()
    for warning in warnings:
        state.record("development", f"schema repair: {warning}")
        ctx.log("development", f"schema repair: {warning}")
    state.record(
        "development",
        f"{len(state.codebase_repo_or_files)} files in workspace; build check {'ok' if build.ok else 'FAILED'} "
        f"({build.duration_s:.2f}s)",
    )
    if not build.ok:
        ctx.log("development", "build check failed (QA will reject)")
    else:
        ctx.log("development", f"codebase ready ({len(state.codebase_repo_or_files)} files)")

    return {
        "handoff_to": "Testing_Agent",
        "files": len(state.codebase_repo_or_files),
        "build_ok": build.ok,
        "warnings": warnings,
        "python": sys.version.split()[0],
    }
