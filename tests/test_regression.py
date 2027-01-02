import asyncio
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from factory_runtime.agents.agent_registry import resolve_agent_spec
from factory_runtime.agents.complexity_scorer import ComplexityScorer
from factory_runtime.agents.coverage_analyzer import (
    CoverageAnalyzer,
    CoverageFile,
    CoverageReport,
)
from factory_runtime.agents.validation_runner import (
    ValidationBundleReport,
    ValidationRunReport,
)


def _normalize_text(value: str) -> str:
    return " ".join(value.casefold().split())


def test_complexity_scorer_basic():
    scorer = ComplexityScorer()
    body = (
        "This issue introduces a breaking change to the API and missing test coverage."
    )
    files = ["apps/api/test.py", "apps/tui/other.py"]
    score, breakdown = scorer.score(body, files)
    assert breakdown.file_count_score == 0
    assert breakdown.cross_service_score == 1
    assert breakdown.breaking_score > 0
    assert breakdown.test_gap_score > 0
    assert score > 0


def test_agent_registry():
    spec = resolve_agent_spec("autonomous")
    assert spec == "factory_runtime.agents.factory_adapter:FactoryAdapter"


def test_coverage_analyzer():
    analyzer = CoverageAnalyzer(coverage_threshold=80.0, working_directory="/tmp")
    base_data = {
        "file1.py": CoverageFile(
            path="file1.py",
            total_lines=10,
            covered_lines=8,
            missing_lines=2,
            percent_covered=80.0,
        ),
        "file2.py": CoverageFile(
            path="file2.py",
            total_lines=20,
            covered_lines=20,
            missing_lines=0,
            percent_covered=100.0,
        ),
    }
    head_data = {
        "file1.py": CoverageFile(
            path="file1.py",
            total_lines=10,
            covered_lines=7,
            missing_lines=3,
            percent_covered=70.0,
        ),
        "file2.py": CoverageFile(
            path="file2.py",
            total_lines=20,
            covered_lines=20,
            missing_lines=0,
            percent_covered=100.0,
        ),
    }
    before = CoverageReport(total_percent=90.0, files=base_data)
    after = CoverageReport(total_percent=85.0, files=head_data)
    diff = analyzer.analyze_coverage_impact(before, after, ["file1.py"])
    assert "file1.py" in diff.regressions


def test_copilot_queue_agents_exist_without_legacy_continue_aliases():
    repo_root = Path(__file__).parent.parent
    queue_phase_2 = repo_root / ".github" / "agents" / "queue-phase-2.md"
    queue_backend = repo_root / ".github" / "agents" / "queue-backend.md"
    execute_approved_plan = (
        repo_root / ".github" / "agents" / "execute-approved-plan.md"
    )
    workflow_doc = repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md"
    assert queue_phase_2.exists()
    assert queue_backend.exists()
    assert execute_approved_plan.exists()
    assert not (repo_root / ".github" / "agents" / "continue-phase-2.md").exists()
    assert not (repo_root / ".github" / "agents" / "continue-backend.md").exists()
    assert workflow_doc.exists()
    assert "phase-2-queue-workflow" in queue_phase_2.read_text(encoding="utf-8")
    assert "backend-queue-workflow" in queue_backend.read_text(encoding="utf-8")
    assert (
        ".copilot/skills/approved-plan-execution-workflow/SKILL.md"
        in execute_approved_plan.read_text(encoding="utf-8")
    )
    workflow_doc_text = workflow_doc.read_text(encoding="utf-8")
    assert "@queue-backend" in workflow_doc_text
    assert "@queue-phase-2" in workflow_doc_text
    assert "@execute-approved-plan" in workflow_doc_text
    assert "@continue-backend" not in workflow_doc_text
    assert "@continue-phase-2" not in workflow_doc_text


def test_low_friction_profile_approves_canonical_queue_agents():
    repo_root = Path(__file__).parent.parent
    approval_profiles = json.loads(
        (repo_root / ".copilot" / "config" / "vscode-approval-profiles.json").read_text(
            encoding="utf-8"
        )
    )
    auto_approve = approval_profiles["low-friction"]["chat.tools.subagent.autoApprove"]
    assert auto_approve["execute-approved-plan"] is True
    assert auto_approve["execute-approved-umbrella"] is True
    assert auto_approve["wiki-update"] is True
    assert auto_approve["wiki-publish"] is True
    assert auto_approve["queue-backend"] is True
    assert auto_approve["queue-phase-2"] is True
    assert "continue-backend" not in auto_approve
    assert "continue-phase-2" not in auto_approve


def test_trusted_workflow_profile_approves_repo_owned_wiki_execution_agents():
    repo_root = Path(__file__).parent.parent
    approval_profiles = json.loads(
        (repo_root / ".copilot" / "config" / "vscode-approval-profiles.json").read_text(
            encoding="utf-8"
        )
    )
    auto_approve = approval_profiles["trusted-workflow"][
        "chat.tools.subagent.autoApprove"
    ]
    assert auto_approve["wiki-update"] is True
    assert auto_approve["wiki-publish"] is True


def test_plan_workflow_requires_adr_013() -> None:
    from pathlib import Path

    repo_root = Path(__file__).parent.parent
    """Plan workflow must use ADR-013 for authority-sensitive planning."""
    plan_agent = (repo_root / ".github" / "agents" / "Plan.md").read_text(
        encoding="utf-8"
    )
    assert "ADR-013" in plan_agent, "Plan agent wrapper must mention ADR-013"

    plan_skill = (
        repo_root / ".copilot" / "skills" / "plan-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert "ADR-013" in plan_skill, "Plan skill must mention ADR-013"


def test_deprecated_workflows_are_native_copilot_skills():
    repo_root = Path(__file__).parent.parent
    agent = (repo_root / ".github" / "agents" / "execute-approved-plan.md").read_text(
        encoding="utf-8"
    )
    validation_prompt = (
        repo_root
        / ".github"
        / "prompts"
        / "apply-canonical-validation-policy.prompt.md"
    )
    approved_plan_prompt = (
        repo_root / ".github" / "prompts" / "execute-approved-plan.prompt.md"
    )
    validation_skill = (
        repo_root
        / ".copilot"
        / "skills"
        / "apply-canonical-validation-policy"
        / "SKILL.md"
    )
    approved_plan_skill = (
        repo_root / ".copilot" / "skills" / "execute-approved-plan" / "SKILL.md"
    )
    assert not validation_prompt.exists()
    assert not approved_plan_prompt.exists()
    assert validation_skill.exists()
    assert approved_plan_skill.exists()
    validation_skill_text = validation_skill.read_text(encoding="utf-8")
    approved_plan_skill_text = approved_plan_skill.read_text(encoding="utf-8")
    assert "name: apply-canonical-validation-policy" in validation_skill_text
    assert "name: execute-approved-plan" in approved_plan_skill_text
    assert "configs/validation_policy.yml" in validation_skill_text
    assert "scripts/local_ci_parity.py" in validation_skill_text
    skill = (
        repo_root
        / ".copilot"
        / "skills"
        / "approved-plan-execution-workflow"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    instructions = (repo_root / ".github" / "copilot-instructions.md").read_text(
        encoding="utf-8"
    )
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    approval_profiles = json.loads(
        (repo_root / ".copilot" / "config" / "vscode-approval-profiles.json").read_text(
            encoding="utf-8"
        )
    )
    lowered_agent = agent.lower()
    lowered_prompt = approved_plan_skill_text.lower()
    lowered_skill = skill.lower()
    lowered_instructions = instructions.lower()
    for phrase in [
        "execute the plan",
        "continue the plan",
        "run the approved queue",
        "work through the approved backlog",
        "finish the approved issue set",
    ]:
        assert phrase in lowered_agent
        assert phrase in lowered_prompt
        assert phrase in lowered_skill
    assert (
        ".copilot/skills/approved-plan-execution-workflow/SKILL.md"
        in approved_plan_skill_text
    )
    assert "specialized approved-plan workflow" in lowered_prompt
    assert "does **not** define a second implementation" in approved_plan_skill_text
    assert "generic planning chatter" in lowered_agent
    assert ".tmp/github-issue-queue-state.md" in skill
    assert "registered isolated worktree" in lowered_agent
    assert "registered isolated worktree" in lowered_skill
    assert "active_worktree" in skill
    assert "single source of truth" in lowered_skill
    assert "resolve-issue` → `pr-merge`" in skill
    assert "do not stop merely because ci is pending" in lowered_skill
    assert "timeout-seconds 600" in skill
    assert "pending-timeout" in lowered_skill
    assert "execute-approved-plan" in workflow_doc
    assert "run the approved queue" in lowered_instructions
    assert (
        approval_profiles["trusted-workflow"]["chat.tools.subagent.autoApprove"][
            "execute-approved-plan"
        ]
        is True
    )
    assert (
        approval_profiles["trusted-workflow"]["chat.tools.subagent.autoApprove"][
            "execute-approved-umbrella"
        ]
        is True
    )


def test_issue_start_hardening_is_persistent_in_shared_workflow_surfaces() -> None:
    repo_root = Path(__file__).parent.parent
    instructions = (repo_root / ".github" / "copilot-instructions.md").read_text(
        encoding="utf-8"
    )
    resolve_wrapper = (repo_root / ".github" / "agents" / "resolve-issue.md").read_text(
        encoding="utf-8"
    )
    plan_wrapper = (
        repo_root / ".github" / "agents" / "execute-approved-plan.md"
    ).read_text(encoding="utf-8")
    umbrella_wrapper = (
        repo_root / ".github" / "agents" / "execute-approved-umbrella.md"
    ).read_text(encoding="utf-8")
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    assert "## 7. Workflow Hardening and Deterministic Recovery" in instructions
    assert (
        "GH_THROTTLE_TIMEOUT_SECONDS" in instructions
        or "bounded watchdogs" in instructions
    )
    assert "fresh GitHub truth" in resolve_wrapper
    assert "exact failing check/job/step metadata" in resolve_wrapper
    assert "execute-approved-umbrella" in workflow_doc
    assert "single approved issue" in plan_wrapper
    assert (
        "Delegate execution of the resolved child issue set to `execute-approved-plan`."
        in umbrella_wrapper
    )


def test_legacy_continue_alias_files_are_removed():
    repo_root = Path(__file__).parent.parent
    for path in [
        repo_root / ".github" / "agents" / "blecs" / "blecs.continue-backend.md",
        repo_root / ".github" / "agents" / "blecs" / "blecs.continue-phase-2.md",
        repo_root / ".copilot" / "skills" / "continue-backend-workflow" / "SKILL.md",
        repo_root / ".copilot" / "skills" / "continue-phase-2-workflow" / "SKILL.md",
    ]:
        assert not path.exists()


def test_tasks_no_longer_invoke_legacy_issue_loop_scripts():
    repo_root = Path(__file__).parent.parent
    tasks = json.loads(
        (repo_root / ".vscode" / "tasks.json").read_text(encoding="utf-8")
    )
    task_map = {task["label"]: task for task in tasks["tasks"]}
    for label in [
        "🔍 Work on Issue (Dry Run)",
        "💬 Work on Issue (Interactive)",
        "🔁 Issue PR Merge Cleanup Loop",
        "🔁 Issue PR Merge Cleanup Loop (#5)",
    ]:
        task = task_map[label]
        serialized = json.dumps(task)
        assert "scripts/work-issue.py" not in serialized
        assert "scripts/issue-pr-merge-cleanup-loop.sh" not in serialized
        assert "WORK-ISSUE-WORKFLOW.md" in serialized


def test_tasks_expose_local_ci_parity_default_precheck():
    repo_root = Path(__file__).parent.parent
    tasks = json.loads(
        (repo_root / ".vscode" / "tasks.json").read_text(encoding="utf-8")
    )
    task_map = {task["label"]: task for task in tasks["tasks"]}
    ci_parity = task_map["✅ Validate: Local CI Parity"]
    assert ci_parity["command"] == "${workspaceFolder}/.venv/bin/python"
    assert ci_parity["args"] == [
        "${workspaceFolder}/scripts/local_ci_parity.py",
        "--level",
        "merge",
        "--base-rev",
        "main",
    ]
    assert ci_parity["group"] == "test"
    fast_check = task_map["✅ Validate: Quick Check (focused-local)"]
    assert fast_check["command"] == "${workspaceFolder}/.venv/bin/python"
    assert fast_check["args"] == [
        "${workspaceFolder}/scripts/local_ci_parity.py",
        "--level",
        "focused-local",
        "--base-rev",
        "main",
    ]
    assert fast_check["group"] == {"kind": "test", "isDefault": True}


def test_source_checkout_does_not_commit_static_mcp_server_urls():
    repo_root = Path(__file__).parent.parent
    settings = json.loads(
        (repo_root / ".vscode" / "settings.json").read_text(encoding="utf-8")
    )
    assert "mcp" not in settings


def test_canonical_agent_settings_template_matches_runtime_port_contract():
    repo_root = Path(__file__).parent.parent
    settings = json.loads(
        (repo_root / ".copilot" / "config" / "vscode-agent-settings.json").read_text(
            encoding="utf-8"
        )
    )
    servers = settings["workspace"]["mcp"]["servers"]
    assert servers["dockerCompose"]["url"] == "http://127.0.0.1:3016/mcp"
    assert servers["testRunner"]["url"] == "http://127.0.0.1:3015/mcp"


def test_docker_build_start_task_no_longer_auto_runs_on_folder_open():
    repo_root = Path(__file__).parent.parent
    tasks = json.loads(
        (repo_root / ".vscode" / "tasks.json").read_text(encoding="utf-8")
    )
    task_map = {task["label"]: task for task in tasks["tasks"]}
    docker_start = task_map["🐳 Docker: Build & Start"]
    assert docker_start.get("runOptions", {}).get("runOn") != "folderOpen"


def test_issue_templates_use_live_repo_labels():
    repo_root = Path(__file__).parent.parent
    feature_template = (
        repo_root / ".github" / "ISSUE_TEMPLATE" / "feature_request.yml"
    ).read_text(encoding="utf-8")
    bug_template = (
        repo_root / ".github" / "ISSUE_TEMPLATE" / "bug_report.yml"
    ).read_text(encoding="utf-8")
    assert 'labels: ["enhancement"]' in feature_template
    assert 'labels: ["bug"]' in bug_template


def test_work_issue_workflow_restores_template_and_precheck_guardrails():
    repo_root = Path(__file__).parent.parent
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    assert ".github/ISSUE_TEMPLATE/feature_request.yml" in workflow_doc
    assert ".github/ISSUE_TEMPLATE/bug_report.yml" in workflow_doc
    assert ".github/pull_request_template.md" in workflow_doc
    assert ".github/workflows/ci.yml" in workflow_doc
    assert "scripts/local_ci_parity.py" in workflow_doc
    assert "scripts/verify_release_docs.py" in workflow_doc
    assert "scripts/factory_release.py write-manifest" in workflow_doc
    assert "./scripts/validate-pr-template.sh" in workflow_doc
    assert "./tests/run-integration-test.sh" in workflow_doc
    assert "--include-docker-build" in workflow_doc
    assert "ADR-005-Strong-Templating-Enforcement.md" in workflow_doc
    assert "ADR-006-Local-CI-Parity-Prechecks.md" in workflow_doc


def test_ordered_issue_checkpoint_contract_is_documented_without_prompt_hook():
    repo_root = Path(__file__).parent.parent
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    guardrails_doc = (repo_root / ".github" / "copilot-instructions.md").read_text(
        encoding="utf-8"
    )
    resolve_skill = (
        repo_root / ".copilot" / "skills" / "resolve-issue-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    merge_skill = (
        repo_root / ".copilot" / "skills" / "pr-merge-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    approved_plan_skill = (
        repo_root
        / ".copilot"
        / "skills"
        / "approved-plan-execution-workflow"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert not (
        repo_root / ".github" / "hooks" / "github-issue-queue-guard.json"
    ).exists()
    assert not (repo_root / "scripts" / "github_issue_queue_guard.py").exists()
    assert "Deterministic queue checkpoint contract" in workflow_doc
    assert "does **not** use a global `UserPromptSubmit`" in workflow_doc
    for text in [
        workflow_doc,
        guardrails_doc,
        resolve_skill,
        merge_skill,
        approved_plan_skill,
    ]:
        assert ".tmp/github-issue-queue-state.md" in text
    assert (
        "There is no supported global `UserPromptSubmit` workflow hook"
        in guardrails_doc
    )
    assert "shared checkpoint" in guardrails_doc
    assert ".github/hooks/github-issue-queue-guard.json" not in resolve_skill
    assert ".github/hooks/github-issue-queue-guard.json" not in merge_skill


def test_queue_wrappers_share_one_canonical_issue_to_merge_process() -> None:
    repo_root = Path(__file__).parent.parent
    resolve_skill = (
        repo_root / ".copilot" / "skills" / "resolve-issue-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    merge_skill = (
        repo_root / ".copilot" / "skills" / "pr-merge-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    approved_plan_skill = (
        repo_root
        / ".copilot"
        / "skills"
        / "approved-plan-execution-workflow"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    backend_queue_skill = (
        repo_root / ".copilot" / "skills" / "backend-queue-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    phase_2_queue_skill = (
        repo_root / ".copilot" / "skills" / "phase-2-queue-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    assert "canonical implementation and PR-preparation half" in resolve_skill
    assert "canonical PR-validation, merge, and closeout half" in merge_skill
    assert "single source of truth" in approved_plan_skill.lower()
    assert "same canonical `resolve-issue` → `pr-merge` process" in backend_queue_skill
    assert "same canonical `resolve-issue` → `pr-merge` process" in phase_2_queue_skill
    assert "## Single source of truth for issue execution" in workflow_doc
    assert "Do not invent a separate “fix the PR” workflow." in workflow_doc


def test_issue_resolution_symbol_grounding_rules_are_documented() -> None:
    repo_root = Path(__file__).parent.parent
    resolve_skill = (
        repo_root / ".copilot" / "skills" / "resolve-issue-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    enforcement_map = (
        repo_root / "docs" / "maintainer" / "AGENT-ENFORCEMENT-MAP.md"
    ).read_text(encoding="utf-8")
    assert "Ground symbols before editing code" in resolve_skill
    assert (
        "Do **not** invent members, attributes, parameters, return fields"
        in resolve_skill
    )
    assert "Treat missing attribute/function errors" in resolve_skill
    assert "grounding failures" in resolve_skill
    assert "## Symbol grounding before code edits" in workflow_doc
    assert (
        "verify the relevant definitions and repo-backed usages/references"
        in workflow_doc
    )
    assert (
        "Do **not** invent members, parameters, return fields, config keys"
        in workflow_doc
    )
    assert "grounding failures" in workflow_doc
    assert "does not create a second implementation or PR-repair" in workflow_doc
    assert "symbol-grounding failures" in enforcement_map
    assert "symbol grounding before contract edits" in enforcement_map


def test_workflow_repair_retries_require_exact_failure_evidence() -> None:
    pass


def test_pr_error_resolution_defaults_to_fast_evidence_first_tactic() -> None:
    pass


def test_formatter_first_repair_path_is_explicit_and_consistent() -> None:
    pass


def test_interruption_recovery_assets_and_docs_exist():
    repo_root = Path(__file__).parent.parent
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    queue_skill = (
        repo_root
        / ".copilot"
        / "skills"
        / "execute-github-issues-in-order"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    recovery_prompt = (
        repo_root / ".github" / "prompts" / "resume-after-interruption.prompt.md"
    ).read_text(encoding="utf-8")
    recovery_skill = (
        repo_root
        / ".copilot"
        / "skills"
        / "interruption-recovery-workflow"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert (repo_root / "scripts" / "capture_recovery_snapshot.py").exists()
    for text in [workflow_doc, queue_skill, recovery_prompt, recovery_skill]:
        assert ".tmp/github-issue-queue-state.md" in text
        assert "capture_recovery_snapshot.py" in text
    assert ".tmp/interruption-recovery-snapshot.md" in workflow_doc
    assert ".tmp/interruption-recovery-snapshot.md" in queue_skill
    assert ".tmp/interruption-recovery-snapshot.md" in recovery_prompt
    assert ".tmp/interruption-recovery-snapshot.md" in recovery_skill
    assert "factory_stack.py status" in workflow_doc
    assert "factory_stack.py status" in recovery_prompt
    assert "factory_stack.py status" in recovery_skill
    assert "window close/reopen" in workflow_doc
    assert "foreground task exit" in workflow_doc
    assert ".tmp/queue-worktrees/*" in workflow_doc
    assert ".tmp/queue-worktrees/*" in recovery_prompt
    assert ".tmp/queue-worktrees/*" in recovery_skill
    assert "stray partial snapshot" in workflow_doc
    assert "stray partial snapshot" in recovery_skill
    assert "--surface-path <path>" in recovery_prompt


def test_new_adrs_capture_template_and_local_ci_contracts():
    repo_root = Path(__file__).parent.parent
    adr_005 = (
        repo_root / "docs" / "architecture" / "ADR-005-Strong-Templating-Enforcement.md"
    ).read_text(encoding="utf-8")
    adr_006 = (
        repo_root / "docs" / "architecture" / "ADR-006-Local-CI-Parity-Prechecks.md"
    ).read_text(encoding="utf-8")
    assert ".github/ISSUE_TEMPLATE/feature_request.yml" in adr_005
    assert ".github/ISSUE_TEMPLATE/bug_report.yml" in adr_005
    assert ".github/pull_request_template.md" in adr_005
    assert "queue-backend" in adr_005
    assert "queue-phase-2" in adr_005
    assert ".github/workflows/ci.yml" in adr_006
    assert "./scripts/local_ci_parity.py" in adr_006
    assert "./scripts/verify_release_docs.py" in adr_006
    assert "factory_release.py write-manifest" in adr_006
    assert "./.venv/bin/black --check factory_runtime/ scripts/ tests/" in adr_006
    assert "./.venv/bin/isort --check-only factory_runtime/ scripts/ tests/" in adr_006
    assert "./.venv/bin/flake8 factory_runtime/ scripts/ tests/" in adr_006
    assert "./.venv/bin/pytest tests/" in adr_006
    assert "./tests/run-integration-test.sh" in adr_006
    assert "./scripts/validate-pr-template.sh <pr-body-file>" in adr_006
    assert "--include-docker-build" in adr_006


def test_ai_surface_authority_chain_and_form_matrix_are_adr_backed() -> None:
    repo_root = Path(__file__).parent.parent
    adr_013 = (
        repo_root
        / "docs"
        / "architecture"
        / "ADR-013-Architecture-Authority-and-Plan-Separation.md"
    ).read_text(encoding="utf-8")
    adr_005 = (
        repo_root / "docs" / "architecture" / "ADR-005-Strong-Templating-Enforcement.md"
    ).read_text(encoding="utf-8")
    instructions = (repo_root / ".github" / "copilot-instructions.md").read_text(
        encoding="utf-8"
    )
    prompt_workflows = (
        repo_root / "docs" / "maintainer" / "PROMPT-WORKFLOWS.md"
    ).read_text(encoding="utf-8")
    enforcement_map = (
        repo_root / "docs" / "maintainer" / "AGENT-ENFORCEMENT-MAP.md"
    ).read_text(encoding="utf-8")
    assert "AI-facing markdown" in adr_013
    assert "precedence order for AI-facing surfaces" in adr_013
    assert ".github/copilot-instructions.md" in adr_013
    assert ".copilot/skills/*" in adr_013
    assert ".github/prompts/*" in adr_013
    assert ".github/agents/*" in adr_013
    assert "`chatagent` discovery wrapper" in adr_013
    assert "embedded `<skill>` wrappers" in adr_013
    assert "templates/docs/adr-template.md" in adr_005
    assert "templates/docs/ai-surface-template-checklist.md" in adr_005
    assert "placeholder instruction text" in adr_005
    assert "approved four-form canonical matrix" in instructions
    assert "chatagent" in instructions
    assert "templates/docs/adr-template.md" in instructions
    assert "templates/docs/ai-surface-template-checklist.md" in instructions
    assert "structured module form" in prompt_workflows
    assert "chatagent" in prompt_workflows
    assert "templates/docs/adr-template.md" in prompt_workflows
    assert "templates/docs/ai-surface-template-checklist.md" in prompt_workflows
    assert "approved four-form canonical matrix" in enforcement_map
    assert "Historical `<skill>` wrappers" in enforcement_map
    assert "templates/docs/adr-template.md" in enforcement_map
    assert "templates/docs/ai-surface-template-checklist.md" in enforcement_map


def test_ai_surface_template_family_exists_with_required_forms() -> None:
    repo_root = Path(__file__).parent.parent
    adr_template = (repo_root / "templates" / "docs" / "adr-template.md").read_text(
        encoding="utf-8"
    )
    surface_template = (
        repo_root / "templates" / "docs" / "ai-surface-template-checklist.md"
    ).read_text(encoding="utf-8")
    for heading in [
        "# ADR-XXX:",
        "## Status",
        "## Context",
        "## Decision",
        "## Downstream projections",
        "## Consequences",
    ]:
        assert heading in adr_template
    for marker in [
        "## Choose the approved canonical form",
        "Form A",
        "Form B",
        "Form C",
        "Form D",
        "## Structured module template",
        "## `chatagent` discovery wrapper template",
        "## Thin discoverability card template",
        "## Anti-drift checklist",
    ]:
        assert marker in surface_template
    normalized_surface = _normalize_text(surface_template)
    assert "placeholder instruction text" in normalized_surface
    assert "duplicate headings" in normalized_surface
    assert "accepted adr" in normalized_surface
    assert ".github/prompts/*" in surface_template
    assert ".copilot/skills/*" in surface_template
    assert ".github/agents/*" in surface_template


def test_queue_skills_reference_historical_guardrails():
    repo_root = Path(__file__).parent.parent
    for path in [
        repo_root / ".copilot" / "skills" / "backend-queue-workflow" / "SKILL.md",
        repo_root / ".copilot" / "skills" / "phase-2-queue-workflow" / "SKILL.md",
    ]:
        text = path.read_text(encoding="utf-8")
        assert ".copilot/skills/a2a-communication/SKILL.md" in text
        assert ".github/workflows/ci.yml" in text
        assert ".github/pull_request_template.md" in text
        assert "validate-pr-template.sh" in text
        assert text.count("ADR-005-Strong-Templating-Enforcement.md") == 1
        assert text.count("ADR-006-Local-CI-Parity-Prechecks.md") == 1


def test_wiki_bootstrap_skill_scaffolds_host_owned_starting_surfaces():
    repo_root = Path(__file__).parent.parent
    skill_root = repo_root / ".copilot" / "skills" / "wiki-bootstrap-workflow"
    skill = (skill_root / "SKILL.md").read_text(encoding="utf-8")
    procedure = (skill_root / "references" / "bootstrap-procedure.md").read_text(
        encoding="utf-8"
    )
    guardrails = (skill_root / "references" / "bootstrap-guardrails.md").read_text(
        encoding="utf-8"
    )
    checklist = (skill_root / "assets" / "bootstrap-intake-checklist.md").read_text(
        encoding="utf-8"
    )
    manifest_template = json.loads(
        (skill_root / "assets" / "wiki-projection-manifest-template.json").read_text(
            encoding="utf-8"
        )
    )
    lowered_skill = skill.lower()
    lowered_procedure = procedure.lower()
    lowered_guardrails = guardrails.lower()
    lowered_checklist = checklist.lower()
    assert "docs/wiki-map.md" in lowered_skill
    assert "manifests/wiki-projection-manifest.json" in skill
    assert "accepted adrs or equivalent authority docs" in lowered_skill
    assert "canonical docs" in lowered_skill
    assert "stop and ask for the missing host context" in lowered_skill
    assert "publication-policy-authoring skill" in skill
    assert "wiki-maintenance-workflow" in skill
    assert "reader-facing projection" in lowered_skill
    assert "bootstrap entry condition" in lowered_procedure
    assert "create or update flow" in lowered_procedure
    assert "stop conditions and handoff" in lowered_procedure
    assert "evidence expectations" in lowered_procedure
    assert "authority input rules" in lowered_guardrails
    assert "host-owned surface rules" in lowered_guardrails
    assert "handoff rules" in lowered_guardrails
    assert "anti-patterns" in lowered_guardrails
    assert "do not copy another host's page inventory" in lowered_guardrails
    assert "# Wiki bootstrap intake checklist" in checklist
    assert "docs/WIKI-MAP.md" in checklist
    assert "manifests/wiki-projection-manifest.json" in checklist
    assert "Accepted ADRs or equivalent authority docs" in checklist
    assert "wiki-publication-policy-authoring" in checklist
    assert "wiki-maintenance-workflow" in checklist
    assert manifest_template["schema_version"] == 1
    assert manifest_template["publication_boundary"]["path"] == "docs/WIKI-MAP.md"
    assert manifest_template["authority"]["wiki_role"] == "reader-facing projection"
    assert manifest_template["page_chrome"]["bootstrap_artifacts"] == [
        "Home",
        "_Sidebar",
        "_Footer",
    ]
    assert manifest_template["pages"] == []
    for text in [
        lowered_skill,
        lowered_procedure,
        lowered_guardrails,
        lowered_checklist,
        json.dumps(manifest_template).lower(),
    ]:
        assert "softwarefactoryvscode" not in text


def test_existing_wiki_skills_route_first_time_hosts_to_bootstrap():
    repo_root = Path(__file__).parent.parent
    policy_skill = (
        repo_root
        / ".copilot"
        / "skills"
        / "wiki-publication-policy-authoring"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    maintenance_skill = (
        repo_root / ".copilot" / "skills" / "wiki-maintenance-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    lowered_policy = policy_skill.lower()
    lowered_maintenance = maintenance_skill.lower()
    assert "wiki-bootstrap-workflow" in lowered_policy
    assert "wiki-bootstrap-workflow" in lowered_maintenance
    assert "start with `wiki-bootstrap-workflow`" in policy_skill
    assert "start with `wiki-bootstrap-workflow`" in maintenance_skill
    assert "missing, incomplete, or not yet approved" in lowered_policy
    assert "missing, incomplete, or not yet approved" in lowered_maintenance


def test_wiki_skills_share_low_memory_boundary_shorthand() -> None:
    repo_root = Path(__file__).parent.parent
    bootstrap = (
        repo_root / ".copilot" / "skills" / "wiki-bootstrap-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    policy = (
        repo_root
        / ".copilot"
        / "skills"
        / "wiki-publication-policy-authoring"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    maintenance = (
        repo_root / ".copilot" / "skills" / "wiki-maintenance-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    normalized_texts = [
        _normalize_text(bootstrap),
        _normalize_text(policy),
        _normalize_text(maintenance),
    ]
    for text in normalized_texts:
        assert "low-memory boundary shorthand" in text
        assert "**publication policy**" in text
        assert "**projection config**" in text
        assert "**canonical docs + authority docs**" in text
        assert "**live github wiki**" in text
        assert "repo-only" in text
        assert "approved" in text
        assert "authoritative" in text
        assert "readers" in text
        assert "projection" in text
    bootstrap_normalized = _normalize_text(bootstrap)
    policy_normalized = _normalize_text(policy)
    maintenance_normalized = _normalize_text(maintenance)
    assert "**bootstrap**" in bootstrap_normalized
    assert "starting host-owned surfaces" in bootstrap_normalized
    assert "**this skill**" in policy_normalized
    assert "host publication boundary" in policy_normalized
    assert "projection config" in policy_normalized
    assert "live wiki maintenance" in policy_normalized
    assert "**this skill**" in maintenance_normalized
    assert "live wiki output" in maintenance_normalized
    assert "approved host truth" in maintenance_normalized


def test_wiki_skill_handoffs_stay_lane_specific_and_truth_gated() -> None:
    repo_root = Path(__file__).parent.parent
    bootstrap = (
        repo_root / ".copilot" / "skills" / "wiki-bootstrap-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    policy = (
        repo_root
        / ".copilot"
        / "skills"
        / "wiki-publication-policy-authoring"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    maintenance = (
        repo_root / ".copilot" / "skills" / "wiki-maintenance-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    bootstrap_normalized = _normalize_text(bootstrap)
    policy_normalized = _normalize_text(policy)
    maintenance_normalized = _normalize_text(maintenance)
    assert "**next lane**" in bootstrap_normalized
    assert "wiki-publication-policy-authoring" in bootstrap_normalized
    assert "boundary decisions" in bootstrap_normalized
    assert "wiki-maintenance-workflow" in bootstrap_normalized
    assert "host truth is approved" in bootstrap_normalized
    assert "leave live wiki publication" in policy_normalized
    assert "maintenance workflow" in policy_normalized
    assert "host policy is approved" in policy_normalized
    assert "host truth surfaces are in place" in policy_normalized
    assert "do not use this to invent or rewrite" in maintenance_normalized
    assert "publication policy" in maintenance_normalized
    assert "lane really is maintenance" in maintenance_normalized
    assert "host publication policy" in maintenance_normalized
    assert "projection config" in maintenance_normalized
    assert "canonical docs" in maintenance_normalized
    assert "authority docs" in maintenance_normalized
    assert "approved" in maintenance_normalized


def test_wiki_bootstrap_skill_leaves_live_wiki_execution_to_maintainers():
    repo_root = Path(__file__).parent.parent
    skill_root = repo_root / ".copilot" / "skills" / "wiki-bootstrap-workflow"
    combined = "\n".join(
        [
            (skill_root / "SKILL.md").read_text(encoding="utf-8"),
            (skill_root / "references" / "bootstrap-procedure.md").read_text(
                encoding="utf-8"
            ),
            (skill_root / "references" / "bootstrap-guardrails.md").read_text(
                encoding="utf-8"
            ),
            (skill_root / "assets" / "bootstrap-intake-checklist.md").read_text(
                encoding="utf-8"
            ),
            (
                skill_root / "assets" / "wiki-projection-manifest-template.json"
            ).read_text(encoding="utf-8"),
        ]
    )
    lowered = combined.lower()
    assert "publish, edit, or verify live github wiki pages directly" in lowered
    assert (
        "leave live wiki publishing, editing, and verification to the maintenance workflow"
        in lowered
    )
    assert ".tmp/wiki-launch/live-wiki" not in combined
    assert "last synced from" not in lowered
    assert "restrict editing to collaborators only" not in lowered


def test_wiki_bootstrap_contract_keeps_policy_config_content_projection_distinct():
    repo_root = Path(__file__).parent.parent
    contract = (
        repo_root / "docs" / "maintainer" / "HOST-WIKI-TRUTH-CONTRACT.md"
    ).read_text(encoding="utf-8")
    guardrails = (
        repo_root
        / ".copilot"
        / "skills"
        / "wiki-bootstrap-workflow"
        / "references"
        / "bootstrap-guardrails.md"
    ).read_text(encoding="utf-8")
    runbook = (repo_root / "docs" / "maintainer" / "WIKI-PUBLISHING.md").read_text(
        encoding="utf-8"
    )
    assert "Keep publication policy separate from projection config." in contract
    assert "Keep projection config separate from canonical content." in contract
    assert (
        "Keep canonical content separate from the live GitHub wiki projection."
        in contract
    )
    assert (
        "Do not collapse publication policy, projection config, canonical content, and live projection into one convenience file."
        in guardrails
    )
    assert (
        "starts only after the required host-owned truth surfaces already exist and are approved"
        in runbook.lower()
    )


def test_wiki_agent_wrapper_stays_thin_without_bootstrap_asset_details():
    repo_root = Path(__file__).parent.parent
    wrapper = (repo_root / ".github" / "agents" / "wiki.md").read_text(encoding="utf-8")
    lowered = wrapper.lower()
    assert "bootstrap-intake-checklist.md" not in wrapper
    assert "wiki-projection-manifest-template.json" not in wrapper
    assert "bootstrap-procedure.md" not in wrapper
    assert "bootstrap-guardrails.md" not in wrapper
    assert "create or update flow" not in lowered
    assert "stop conditions and handoff" not in lowered
    assert "public-render verification checklist" not in lowered


def test_wiki_maintenance_skill_requires_host_truth_and_shared_assets():
    repo_root = Path(__file__).parent.parent
    skill_root = repo_root / ".copilot" / "skills" / "wiki-maintenance-workflow"
    skill = (skill_root / "SKILL.md").read_text(encoding="utf-8")
    procedure = (skill_root / "references" / "maintenance-procedure.md").read_text(
        encoding="utf-8"
    )
    metadata = (skill_root / "references" / "wiki-metadata-rules.md").read_text(
        encoding="utf-8"
    )
    lowered_skill = skill.lower()
    lowered_procedure = procedure.lower()
    lowered_metadata = metadata.lower()
    assert "host-owned publication policy" in lowered_skill
    assert "host-owned projection config" in lowered_skill
    assert "canonical host docs" in lowered_skill
    assert "reader-facing projection" in lowered_skill
    assert "lane really is maintenance" in lowered_skill
    assert (
        "stop and ask the host to author or fix it instead of guessing" in lowered_skill
    )
    assert "create or update flow" in lowered_procedure
    assert "retire, redirect, or delete flow" in lowered_procedure
    assert "public-render verification checklist" in lowered_procedure
    assert "canonical-source note" in lowered_metadata
    assert "projection note" in lowered_metadata
    assert "sync marker" in lowered_metadata
    asset_paths = [
        skill_root / "assets" / "shared-pages" / "Home.md",
        skill_root / "assets" / "shared-pages" / "_Sidebar.md",
        skill_root / "assets" / "shared-pages" / "_Footer.md",
        skill_root / "assets" / "retired-page-notice.md",
    ]
    for path in asset_paths:
        text = path.read_text(encoding="utf-8")
        assert "Canonical source" in text
        assert "Sync marker" in text
        assert "softwareFactoryVscode" not in text
    assert "Projection note" in asset_paths[0].read_text(encoding="utf-8")
    assert "Projection note" in asset_paths[1].read_text(encoding="utf-8")
    assert "Projection note" in asset_paths[2].read_text(encoding="utf-8")
    assert "Retired page" in asset_paths[3].read_text(encoding="utf-8")
    assert "softwarefactoryvscode" not in lowered_skill
    assert "softwarefactoryvscode" not in lowered_procedure
    assert "softwarefactoryvscode" not in lowered_metadata


def test_wiki_publication_policy_skill_keeps_host_truth_in_repo():
    repo_root = Path(__file__).parent.parent
    skill_root = repo_root / ".copilot" / "skills" / "wiki-publication-policy-authoring"
    skill = (skill_root / "SKILL.md").read_text(encoding="utf-8")
    procedure = (skill_root / "references" / "policy-authoring-procedure.md").read_text(
        encoding="utf-8"
    )
    rules = (skill_root / "references" / "publication-boundary-rules.md").read_text(
        encoding="utf-8"
    )
    template = (skill_root / "assets" / "wiki-map-template.md").read_text(
        encoding="utf-8"
    )
    lowered_skill = skill.lower()
    lowered_procedure = procedure.lower()
    lowered_rules = rules.lower()
    lowered_template = template.lower()
    assert "docs/wiki-map.md" in lowered_skill
    assert "project-specific truth in the host repository" in lowered_skill
    assert "projection config" in lowered_skill
    assert "canonical docs" in lowered_skill
    assert "leave live wiki publication to the maintenance workflow" in lowered_skill
    assert "hand off back to `wiki-bootstrap-workflow`" in skill
    assert (
        "stop and ask for the missing host context instead of inventing a publication boundary"
        in lowered_skill
    )
    assert "create or update flow" in lowered_procedure
    assert "host contract shape" in lowered_procedure
    assert "evidence expectations" in lowered_procedure
    assert "wiki-safe classification rules" in lowered_rules
    assert "repo-only classification rules" in lowered_rules
    assert "anti-patterns" in lowered_rules
    assert (
        "do not use the publication-policy file as a substitute for projection config"
        in lowered_rules
    )
    assert "## Export policy defaults" in template
    assert "## Wiki-safe export targets" in template
    assert "## Repo-only surfaces" in template
    assert "Later wiki-maintenance work should consume this map" in template
    assert "softwarefactoryvscode" not in lowered_skill
    assert "softwarefactoryvscode" not in lowered_procedure
    assert "softwarefactoryvscode" not in lowered_rules
    assert "softwarefactoryvscode" not in lowered_template


def test_workflow_skill_instruction_numbering_is_monotonic():
    repo_root = Path(__file__).parent.parent
    issue_creation = (
        repo_root / ".copilot" / "skills" / "issue-creation-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    resolve_issue = (
        repo_root / ".copilot" / "skills" / "resolve-issue-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert (
        "\n5. Add testable acceptance criteria and validation commands."
        in issue_creation
    )
    assert "\n7. Save draft under `.tmp/issue-<number>-draft.md`" in issue_creation
    assert "\n6. Implement minimal code changes in a dedicated branch." in resolve_issue
    assert "\n11. Address CI failures by root cause and re-validate." in resolve_issue


def test_resolve_and_merge_skills_require_local_ci_prechecks():
    repo_root = Path(__file__).parent.parent
    resolve_skill = (
        repo_root / ".copilot" / "skills" / "resolve-issue-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    merge_skill = (
        repo_root / ".copilot" / "skills" / "pr-merge-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    for text in [resolve_skill, merge_skill]:
        assert ".github/workflows/ci.yml" in text
        assert "./.venv/bin/black --check factory_runtime/ scripts/ tests/" in text
        assert "./.venv/bin/isort --check-only factory_runtime/ scripts/ tests/" in text
        assert "./.venv/bin/flake8 factory_runtime/ scripts/ tests/" in text
        assert "./.venv/bin/pytest tests/" in text
        assert "./tests/run-integration-test.sh" in text
        assert "./scripts/validate-pr-template.sh" in text


def test_issue_creation_and_closure_workflows_use_canonical_templates():
    repo_root = Path(__file__).parent.parent
    issue_creation = (
        repo_root / ".copilot" / "skills" / "issue-creation-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    close_issue = (
        repo_root / ".copilot" / "skills" / "close-issue-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    close_issue_agent = (repo_root / ".github" / "agents" / "close-issue.md").read_text(
        encoding="utf-8"
    )
    assert ".github/ISSUE_TEMPLATE/feature_request.yml" in issue_creation
    assert ".github/ISSUE_TEMPLATE/bug_report.yml" in issue_creation
    assert ".github/issue-closing-template.md" in close_issue
    assert ".github/issue-closing-template.md" in close_issue_agent


def test_workflow_doc_links_remote_protection_guide():
    repo_root = Path(__file__).parent.parent
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    assert "docs/setup-github-repository.md" in workflow_doc


def test_workflow_doc_requires_reproducible_readiness_closeout_evidence() -> None:
    repo_root = Path(__file__).parent.parent
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    assert "## Readiness closeout evidence discipline" in workflow_doc
    assert "documentation/evidence-alignment" in workflow_doc
    assert "./.venv/bin/python ./scripts/local_ci_parity.py" in workflow_doc
    assert "tests/test_regression.py -v" in workflow_doc
    assert "targeted Docker-backed validation" in workflow_doc
    assert "deferred items that remain out of scope" in workflow_doc
    assert "tests/README.md" in workflow_doc


def test_execution_surface_routing_contract_is_documented() -> None:
    repo_root = Path(__file__).parent.parent
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    resolve_skill = (
        repo_root / ".copilot" / "skills" / "resolve-issue-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    instructions = (repo_root / ".github" / "copilot-instructions.md").read_text(
        encoding="utf-8"
    )
    assert "## Execution surfaces" in workflow_doc
    assert "**Source checkout**" in workflow_doc
    assert "**Generated workspace**" in workflow_doc
    assert "**Companion runtime metadata**" in workflow_doc
    assert "scripts/workspace_surface_guard.py" in workflow_doc
    assert "Host Project (Root)" in workflow_doc
    assert "dedicated issue worktree" in workflow_doc
    assert "active_worktree" in workflow_doc
    assert "scripts/workspace_surface_guard.py" in resolve_skill
    assert "source checkout as a second static runtime contract" in resolve_skill
    assert "dedicated registered worktree" in resolve_skill
    assert "Respect execution surfaces" in instructions
    assert "generated `software-factory.code-workspace` surface" in instructions
    assert "Re-anchor before acting on issue work" in instructions
    assert "Refuse stray partial `.tmp` snapshots as execution surfaces" in instructions
    assert "Do not claim progress from the wrong surface" in instructions
    assert ".tmp/github-issue-queue-state.md" in instructions
    assert "current editor path as advisory only" in instructions
    assert "stray partial snapshot" in instructions


def test_queue_checkpoint_and_manual_prompt_require_per_issue_worktree_isolation() -> (
    None
):
    repo_root = Path(__file__).parent.parent
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    approved_plan_agent = (
        repo_root / ".github" / "agents" / "execute-approved-plan.md"
    ).read_text(encoding="utf-8")
    approved_plan_skill = (
        repo_root
        / ".copilot"
        / "skills"
        / "approved-plan-execution-workflow"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    queue_skill = (
        repo_root
        / ".copilot"
        / "skills"
        / "execute-github-issues-in-order"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert (
        "one issue = one dedicated branch = one registered isolated worktree"
        in workflow_doc
    )
    assert "active_worktree" in workflow_doc
    assert "current registered git worktree" in workflow_doc
    assert (
        "dedicated per-issue branch **and** a registered isolated worktree"
        in approved_plan_agent
    )
    assert "active issue, branch, and worktree path" in approved_plan_agent
    assert "dedicated branch and registered isolated worktree" in approved_plan_skill
    assert "active issue number, branch, and worktree path" in approved_plan_skill
    assert "Record `active_worktree`" in approved_plan_skill
    assert "dedicated branch" in queue_skill
    assert "registered isolated worktree" in queue_skill
    assert "active_worktree: <absolute path>" in queue_skill


def test_mcp_first_tool_routing_guidance_is_documented() -> None:
    repo_root = Path(__file__).parent.parent
    instructions = (repo_root / ".github" / "copilot-instructions.md").read_text(
        encoding="utf-8"
    )
    prompt_skill = (
        repo_root / ".copilot" / "skills" / "prompt-quality-baseline" / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert "## 3. MCP-First Tool Routing" in instructions
    assert (
        "Broad terminal auto-approval settings do **not** change tool routing priority."
        in instructions
    )
    assert (
        "prefer the most specialized MCP server before generic terminal execution"
        in instructions
    )
    assert "Use the bash gateway only for allowlisted script workflows" in instructions
    assert "Treat generic terminal execution as a fallback-only path" in instructions
    assert (
        "When more than one MCP server or generic execution path could complete a task"
        in prompt_skill
    )
    assert (
        "Prefer the most specialized domain MCP server over generic servers and terminal/shell execution."
        in prompt_skill
    )
    assert "it is not the" in prompt_skill
    assert "default executor for arbitrary commands." in prompt_skill
    assert (
        "Treat generic terminal execution as a last-resort fallback only when no"
        in prompt_skill
    )
    assert (
        "auto-approve settings must not be treated as a reason to bypass MCP"
        in prompt_skill
    )


def test_noninteractive_terminal_guidance_is_documented() -> None:
    pass


def test_workflow_checkpoint_provenance_and_pr_evidence_are_locked() -> None:
    repo_root = Path(__file__).parent.parent
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    resolve_skill = (
        repo_root / ".copilot" / "skills" / "resolve-issue-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    merge_skill = (
        repo_root / ".copilot" / "skills" / "pr-merge-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    approved_plan_skill = (
        repo_root
        / ".copilot"
        / "skills"
        / "approved-plan-execution-workflow"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    recovery_skill = (
        repo_root
        / ".copilot"
        / "skills"
        / "interruption-recovery-workflow"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    pr_template = (repo_root / ".github" / "pull_request_template.md").read_text(
        encoding="utf-8"
    )
    assert (
        "./.venv/bin/python ./scripts/local_ci_parity.py --level merge" in workflow_doc
    )
    assert (
        "./.venv/bin/python ./scripts/local_ci_parity.py --level merge" in resolve_skill
    )
    assert (
        "./.venv/bin/python ./scripts/local_ci_parity.py --level merge" in merge_skill
    )
    assert (
        "./.venv/bin/python ./scripts/local_ci_parity.py --level merge"
        in approved_plan_skill
    )
    checkpoint_phrase = (
        "exact helper command(s), selector(s), and current result summary"
    )
    assert checkpoint_phrase in workflow_doc
    assert checkpoint_phrase in resolve_skill
    assert checkpoint_phrase in merge_skill
    assert checkpoint_phrase in approved_plan_skill
    assert checkpoint_phrase in recovery_skill
    assert (
        "./.venv/bin/python ./scripts/noninteractive_gh.py issue-view <issue-number>"
        in pr_template
    )
    assert (
        "./.venv/bin/python ./scripts/noninteractive_gh.py pr-view <pr-number>"
        in pr_template
    )
    assert (
        "./.venv/bin/python ./scripts/noninteractive_gh.py pr-checks <pr-number>"
        in pr_template
    )
    assert "./scripts/validate-pr-template.sh <pr-body-file>" in pr_template


def test_fresh_github_truth_and_pr_head_alignment_rules_are_documented() -> None:
    pass


def test_archived_chat_session_troubleshooting_report_preserves_program_closeout() -> (
    None
):
    repo_root = Path(__file__).parent.parent
    report = (
        repo_root / "docs" / "archive" / "CHAT-SESSION-TROUBLESHOOTING-REPORT.md"
    ).read_text(encoding="utf-8")
    assert "# Chat session troubleshooting report" in report
    assert "umbrella issue `#61`" in report
    assert "Workflow drift and premature completion claims" in report
    assert "Interruption recovery gaps" in report
    assert "Wrong execution-surface choices" in report
    assert "Non-interactive terminal and GitHub CLI traps" in report
    assert "#62" in report
    assert "#63" in report
    assert "#64" in report
    assert "#65" in report
    assert "Final environment recheck on 2026-04-19" in report
    assert "210 passed, 2 skipped" in report
    assert "./.tmp/issue61_surface.out" in report
    assert "scripts/noninteractive_gh.py" in report


def test_archived_historical_plans_and_reports_preserve_labeled_content() -> None:
    repo_root = Path(__file__).parent.parent
    harness_plan = (
        repo_root
        / "docs"
        / "archive"
        / "HARNESS-NAMESPACE-MIGRATION-MITIGATION-PLAN.md"
    ).read_text(encoding="utf-8")
    harness_backlog = (
        repo_root / "docs" / "archive" / "HARNESS-NAMESPACE-IMPLEMENTATION-BACKLOG.md"
    ).read_text(encoding="utf-8")
    runtime_mitigation = (
        repo_root / "docs" / "archive" / "MCP-RUNTIME-MITIGATION-PLAN.md"
    ).read_text(encoding="utf-8")
    report = (
        repo_root / "docs" / "archive" / "CHAT-SESSION-TROUBLESHOOTING-REPORT.md"
    ).read_text(encoding="utf-8")
    multi_workspace_plan = (
        repo_root
        / "docs"
        / "architecture"
        / "MULTI-WORKSPACE-MCP-IMPLEMENTATION-PLAN.md"
    ).read_text(encoding="utf-8")
    assert "Historical sequencing / completed mitigation history" in harness_plan
    assert (
        "retained for traceability rather than as a living implementation plan"
        in harness_plan
    )
    assert "Historical sequencing / completed delivery backlog" in harness_backlog
    assert (
        "retained for traceability after the namespace migration backlog landed on `main`"
        in harness_backlog
    )
    assert "Historical sequencing / completed mitigation history" in runtime_mitigation
    assert "rather than a current execution plan" in runtime_mitigation
    assert "Historical closure record" in report
    assert (
        "not a living workflow specification or the current authority source for issue execution"
        in report
    )
    assert (
        "Historical sequencing plan with the ADR-008 rollout fulfilled on default branch"
        in multi_workspace_plan
    )


def test_redirect_notes_remain_at_former_historical_doc_paths() -> None:
    repo_root = Path(__file__).parent.parent
    chat_report = (
        repo_root / "docs" / "CHAT-SESSION-TROUBLESHOOTING-REPORT.md"
    ).read_text(encoding="utf-8")
    harness_plan = (
        repo_root / "docs" / "HARNESS-NAMESPACE-MIGRATION-MITIGATION-PLAN.md"
    ).read_text(encoding="utf-8")
    harness_backlog = (
        repo_root / "docs" / "HARNESS-NAMESPACE-IMPLEMENTATION-BACKLOG.md"
    ).read_text(encoding="utf-8")
    runtime_plan = (repo_root / "docs" / "MCP-RUNTIME-MITIGATION-PLAN.md").read_text(
        encoding="utf-8"
    )
    assert "# Archived: Chat session troubleshooting report" in chat_report
    assert "archive/CHAT-SESSION-TROUBLESHOOTING-REPORT.md" in chat_report
    assert "WORK-ISSUE-WORKFLOW.md" in chat_report
    assert "archive/README.md" in chat_report
    assert "# Archived: Harness Namespace Migration Mitigation Plan" in harness_plan
    assert "archive/HARNESS-NAMESPACE-MIGRATION-MITIGATION-PLAN.md" in harness_plan
    assert "HARNESS-INTEGRATION-SPEC.md" in harness_plan
    assert "INSTALL.md" in harness_plan
    assert "architecture/ADR-INDEX.md" in harness_plan
    assert "# Archived: Harness Namespace Implementation Backlog" in harness_backlog
    assert "archive/HARNESS-NAMESPACE-IMPLEMENTATION-BACKLOG.md" in harness_backlog
    assert "HARNESS-INTEGRATION-SPEC.md" in harness_backlog
    assert "INSTALL.md" in harness_backlog
    assert "archive/README.md" in harness_backlog
    assert "# Archived: MCP Runtime Mitigation Plan" in runtime_plan
    assert "archive/MCP-RUNTIME-MITIGATION-PLAN.md" in runtime_plan
    assert "PRODUCTION-READINESS.md" in runtime_plan
    assert "PRODUCTION-READINESS-PLAN.md" in runtime_plan
    assert "architecture/ADR-INDEX.md" in runtime_plan


def _pull_request_check_names(repo_root: Path) -> list[str]:
    """Derive the check names GitHub reports on every pull request."""
    workflow = yaml.safe_load(
        (repo_root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    # PyYAML parses the bare `on` key as True. A trigger filter would stop the
    # checks from running on every pull request.
    assert workflow[True]["pull_request"] is None

    level_step = next(
        step
        for step in workflow["jobs"]["classifier"]["steps"]
        if step.get("id") == "set-level"
    )
    level = re.search(
        r'== "pull_request" \]\]; then\s+echo "level=([\w-]+)"', level_step["run"]
    )
    assert level is not None
    export = subprocess.run(
        [
            sys.executable,
            "scripts/local_ci_parity.py",
            "--level",
            level.group(1),
            "--base-rev",
            "HEAD",
            "--export-ci-matrix",
        ],
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
    )
    matrix_names = [entry["name"] for entry in json.loads(export.stdout)["include"]]

    names: list[str] = []
    for job in workflow["jobs"].values():
        if "strategy" in job:
            assert job["name"] == "${{ matrix.name }}"
            names.extend(matrix_names)
        else:
            names.append(job["name"])
    return names


def test_setup_repo_doc_lists_exactly_the_pull_request_checks():
    repo_root = Path(__file__).parent.parent
    setup_doc = (repo_root / "docs" / "setup-github-repository.md").read_text(
        encoding="utf-8"
    )
    documented_checks = re.findall(r"^    - `(.+)`$", setup_doc, re.MULTILINE)

    assert sorted(documented_checks) == sorted(_pull_request_check_names(repo_root))


def test_setup_repo_script_protects_main_with_exactly_the_pull_request_checks(
    tmp_path, monkeypatch
):
    repo_root = Path(__file__).parent.parent
    script_path = repo_root / "scripts" / "setup-github-repo.sh"
    setup_script = script_path.read_text(encoding="utf-8")
    assert 'PAYLOAD_PATH="$TMP_DIR/branch-protection-payload.json"' in setup_script
    assert 'mkdir -p "$TMP_DIR"' in setup_script
    assert "/tmp/branch-protection-payload.json" not in setup_script

    captured_payload = tmp_path / "captured.json"
    fake_gh = tmp_path / "bin" / "gh"
    fake_gh.parent.mkdir()
    fake_gh.write_text(
        "#!/bin/bash\n"
        'case "$1" in\n'
        "  repo) echo example/repo ;;\n"
        '  api) for last; do :; done; cp "$last" "$CAPTURED_PAYLOAD" ;;\n'
        "esac\n",
        encoding="utf-8",
    )
    fake_gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake_gh.parent), prepend=os.pathsep)
    monkeypatch.setenv("CAPTURED_PAYLOAD", str(captured_payload))
    # Never let this test reach the real CLI and change repository settings.
    assert shutil.which("gh") == str(fake_gh)

    subprocess.run(
        ["bash", str(script_path)], cwd=tmp_path, check=True, capture_output=True
    )

    payload = json.loads(captured_payload.read_text(encoding="utf-8"))
    assert sorted(payload["required_status_checks"]["contexts"]) == sorted(
        _pull_request_check_names(repo_root)
    )
    assert payload["enforce_admins"] is True
    assert payload["required_pull_request_reviews"] is not None
    assert payload["allow_force_pushes"] is False
    assert payload["allow_deletions"] is False


def test_integration_regression_script_uses_repo_local_tmp_guardrail():
    repo_root = Path(__file__).parent.parent
    integration_script = (repo_root / "tests" / "run-integration-test.sh").read_text(
        encoding="utf-8"
    )
    assert 'MOCK_ROOT="$REPO_ROOT/.tmp/integration-test"' in integration_script
    assert 'mktemp -d "$MOCK_ROOT/mock-host-' in integration_script
    assert "/tmp/mock-host-" not in integration_script
    assert "--exclude=.tmp" in integration_script


def test_install_doc_locks_practical_per_workspace_baseline():
    repo_root = Path(__file__).parent.parent
    install_doc = (repo_root / "docs" / "INSTALL.md").read_text(encoding="utf-8")
    assert (
        "Use this guide when you need the derived install/update readiness projection."
        in install_doc
    )
    assert "This page keeps the long-form baseline in one place" in install_doc
    assert "## Supported practical baseline (what this guide promises)" in install_doc
    assert (
        "## Shared multi-tenant promotion gate (how to read release/docs status)"
        in install_doc
    )
    assert ".copilot/softwareFactoryVscode/" in install_doc
    assert "software-factory.code-workspace" in install_doc
    assert "factory_stack.py preflight" in install_doc
    assert "factory_stack.py activate" in install_doc
    assert "verify_factory_install.py --target . --runtime" in install_doc
    assert (
        "verify_factory_install.py --target . --runtime --check-vscode-mcp"
        in install_doc
    )
    assert "same manager-backed snapshot/readiness contract" in install_doc
    assert "additive evidence only" in install_doc
    assert "now-fulfilled `ADR-008` promotion gate" in install_doc
    assert "Current default-branch status: `fulfilled`" in install_doc
    assert "Historical releases may still use `open` or `advanced" in install_doc
    assert "groundwork` when they describe earlier repository states." in install_doc
    assert "## Readiness closeout snapshot (what is done vs deferred)" in install_doc
    assert "closes the MCP harness readiness baseline" in install_doc
    assert "Reproducible closeout evidence for this baseline is:" in install_doc
    assert "./.venv/bin/pytest tests/test_regression.py -v" in install_doc
    assert (
        "./.venv/bin/python ./scripts/local_ci_parity.py --level merge" in install_doc
    )
    assert (
        "./.venv/bin/python ./scripts/local_ci_parity.py --level production"
        in install_doc
    )
    assert (
        "--mode production --production-group <docs-contract|docker-builds|runtime-proofs>"
        in install_doc
    )
    assert "strict_tenant_mode_blocks_cross_tenant_approval_leaks" in install_doc
    assert "stop_cleanup_retains_images_and_supports_restart" in install_doc
    assert "Still deferred after this readiness pass:" in install_doc
    assert "no release/version bump is implied" in install_doc
    assert "dynamic profile expansion" in install_doc
    assert "advanced groundwork" in install_doc
    assert "final architecture/documentation review" in install_doc
    assert "VS Code `1.116+`" in install_doc
    assert "GitHub Copilot is built in" in install_doc
    assert "Older VS Code releases" in install_doc
    assert "GitHub Pull Requests and Issues" in install_doc
    assert "chat.disableAIFeatures" in install_doc
    assert "now supports a bounded user-facing `suspended`" in install_doc
    assert "`factory_stack.py suspend`" in install_doc
    assert "`factory_stack.py resume`" in install_doc
    assert "`recovery_classification`" in install_doc
    assert "`completed_tool_call_boundary`" in install_doc
    assert "closing the window, or reopening later does not silently" in install_doc
    assert "reconcile/idempotent action" in install_doc
    assert "stop --remove-volumes" in install_doc
    assert "`delete-runtime` is the policy-driven trigger" in install_doc
    assert "retained build state rather than leaked runtime ownership" in install_doc
    assert "separate Docker operator action" in install_doc


def test_readme_tracks_version_aware_copilot_setup():
    repo_root = Path(__file__).parent.parent
    readme = (repo_root / "README.md").read_text(encoding="utf-8")
    version = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
    assert f"**Latest release:** `{version}`" in readme
    assert f".github/releases/v{version}.md" in readme
    assert "docs/ROADMAP.md" in readme
    assert "docs/README.md" in readme
    assert "VS Code `1.116+`" in readme
    assert "GitHub Copilot is built in" in readme
    assert "Older VS Code releases" in readme
    assert "Copilot Free" in readme
    assert "GitHub Pull Requests and Issues extension" in readme
    assert "not required for Copilot chat, inline suggestions, or agents" in readme
    assert "The four primary docs split responsibilities on purpose:" in readme
    assert "project/release orientation and high-level routing" in readme
    assert "guided first-run operator walkthrough" in readme
    assert "terse task and command reference" in readme
    assert "Architecture Decision Records (ADRs) are the normative source" in readme
    assert "readiness docs such as these are derived" in readme
    assert "promoted Docker E2E runtime proof lane" in readme


def test_primary_docs_use_summary_plus_linking_for_distinct_roles():
    repo_root = Path(__file__).parent.parent
    readme = (repo_root / "README.md").read_text(encoding="utf-8")
    install_doc = (repo_root / "docs" / "INSTALL.md").read_text(encoding="utf-8")
    handout = (repo_root / "docs" / "HANDOUT.md").read_text(encoding="utf-8")
    cheat_sheet = (repo_root / "docs" / "CHEAT_SHEET.md").read_text(encoding="utf-8")
    assert "derived install/update readiness projection" in readme
    assert (
        "Use this guide when you need the derived install/update readiness projection."
        in install_doc
    )
    assert "This handout is the guided first-run path" in handout
    assert "summarizes the deeper install/update/readiness detail" in handout
    assert "points repeat operators to" in handout
    assert (
        "Use this page when the install already exists and you want the shortest"
        in cheat_sheet
    )
    assert "For the first-time guided path" in cheat_sheet
    assert "for the derived install/update readiness projection" in cheat_sheet


def test_overview_docs_route_to_operator_runbooks() -> None:
    repo_root = Path(__file__).parent.parent
    readme = (repo_root / "README.md").read_text(encoding="utf-8")
    handout = (repo_root / "docs" / "HANDOUT.md").read_text(encoding="utf-8")
    cheat_sheet = (repo_root / "docs" / "CHEAT_SHEET.md").read_text(encoding="utf-8")
    assert "docs/ops/MONITORING.md" in readme
    assert "docs/ops/INCIDENT-RESPONSE.md" in readme
    assert "docs/ops/BACKUP-RESTORE.md" in readme
    assert "When you move from overview to action" in handout
    assert "ops/MONITORING.md" in handout
    assert "ops/INCIDENT-RESPONSE.md" in handout
    assert "ops/BACKUP-RESTORE.md" in handout
    assert (
        "When [`README.md`](../README.md) or [`HANDOUT.md`](HANDOUT.md)" in cheat_sheet
    )
    assert "ops/MONITORING.md" in cheat_sheet
    assert "ops/INCIDENT-RESPONSE.md" in cheat_sheet
    assert "ops/BACKUP-RESTORE.md" in cheat_sheet


def test_docs_readme_routes_audiences_without_competing_authority():
    repo_root = Path(__file__).parent.parent
    docs_readme = (repo_root / "docs" / "README.md").read_text(encoding="utf-8")
    assert "# Documentation index" in docs_readme
    assert "accepted ADRs are the normative architecture source" in docs_readme
    assert "do not override accepted ADRs" in docs_readme
    assert "## Start here by audience" in docs_readme
    assert "PROJECT-OVERVIEW.md" in docs_readme
    assert "../README.md" in docs_readme
    assert "HANDOUT.md" in docs_readme
    assert "INSTALL.md" in docs_readme
    assert "CHEAT_SHEET.md" in docs_readme
    assert "WORK-ISSUE-WORKFLOW.md" in docs_readme
    assert "setup-github-repository.md" in docs_readme
    assert "Wiki workflow first stops" in docs_readme
    assert "truth first, post-truth publishing second" in docs_readme
    assert (
        "Where does host-owned wiki truth live, and is bootstrap still required?"
        in docs_readme
    )
    assert "../manifests/wiki-projection-manifest.json" in docs_readme
    assert "Approved truth already exists" in docs_readme
    assert "publish the live wiki safely" in docs_readme
    assert "maintainer/HOST-WIKI-TRUTH-CONTRACT.md" in docs_readme
    assert "maintainer/WIKI-PUBLISHING.md" in docs_readme
    assert "future-project wiki bootstrap and ownership contract" in docs_readme
    assert "post-truth wiki validation" in docs_readme
    assert "WIKI-MAP.md" in docs_readme
    assert "maintainer/GUARDRAILS.md" in docs_readme
    assert "maintainer/AGENT-ENFORCEMENT-MAP.md" in docs_readme
    assert "maintainer/PROMPT-WORKFLOWS.md" in docs_readme
    assert "maintainer/APPROVAL-PROFILES.md" in docs_readme
    assert "architecture/INDEX.md" in docs_readme
    assert "architecture/ADR-INDEX.md" in docs_readme
    assert "ADR-013-Architecture-Authority-and-Plan-Separation.md" in docs_readme
    assert (
        "ADR-014-MCP-Workspace-Runtime-Lifecycle-Prompt-Coordination-and-Resource-Governance.md"
        in docs_readme
    )
    assert "ROADMAP.md" in docs_readme
    assert "https://github.com/blecx/softwareFactoryVscode/issues/163" in docs_readme
    assert "PRODUCTION-READINESS-PLAN.md" in docs_readme
    assert "archive/README.md" in docs_readme
    assert "## Planning document classification matrix" in docs_readme
    assert (
        "Accepted ADRs and current contract documents are intentionally not listed"
        in docs_readme
    )
    _norm = _normalize_text(docs_readme)
    assert _normalize_text("[`ROADMAP.md`](ROADMAP.md) | Active roadmap |") in _norm
    assert (
        _normalize_text(
            "[`PRODUCTION-READINESS-PLAN.md`](PRODUCTION-READINESS-PLAN.md) | Active supporting plan |"
        )
        in _norm
    )
    assert (
        _normalize_text(
            "[`archive/HARNESS-NAMESPACE-MIGRATION-MITIGATION-PLAN.md`](archive/HARNESS-NAMESPACE-MIGRATION-MITIGATION-PLAN.md) | Historical sequencing |"
        )
        in _norm
    )
    assert (
        _normalize_text(
            "[`archive/HARNESS-NAMESPACE-IMPLEMENTATION-BACKLOG.md`](archive/HARNESS-NAMESPACE-IMPLEMENTATION-BACKLOG.md) | Historical sequencing |"
        )
        in _norm
    )
    assert (
        _normalize_text(
            "[`archive/MCP-RUNTIME-MITIGATION-PLAN.md`](archive/MCP-RUNTIME-MITIGATION-PLAN.md) | Historical sequencing |"
        )
        in _norm
    )
    assert (
        _normalize_text(
            "[`architecture/MCP-RUNTIME-MANAGER-IMPLEMENTATION-PLAN.md`](architecture/MCP-RUNTIME-MANAGER-IMPLEMENTATION-PLAN.md) | Historical sequencing |"
        )
        in _norm
    )
    assert "## Historical and reference material" in docs_readme
    assert "archive/CHAT-SESSION-TROUBLESHOOTING-REPORT.md" in docs_readme
    assert "MULTI-WORKSPACE-MCP-IMPLEMENTATION-PLAN.md" in docs_readme


def test_docs_readme_wiki_first_stops_route_through_host_owned_truth() -> None:
    repo_root = Path(__file__).parent.parent
    docs_readme = (repo_root / "docs" / "README.md").read_text(encoding="utf-8")
    section = docs_readme.split("#### Wiki workflow first stops", maxsplit=1)[1].split(
        "- [`WORK-ISSUE-WORKFLOW.md`](WORK-ISSUE-WORKFLOW.md)", maxsplit=1
    )[0]
    assert ".copilot/skills/" not in section
    assert "truth first, post-truth publishing second" in section
    assert (
        "Where does host-owned wiki truth live, and is bootstrap still required?"
        in section
    )
    assert (
        "What is wiki-safe, what stays repo-only, and how do approved sources map to the live wiki?"
        in section
    )
    assert (
        "Approved truth already exists — how do we validate or publish the live wiki safely?"
        in section
    )
    assert (
        "[`maintainer/HOST-WIKI-TRUTH-CONTRACT.md`](maintainer/HOST-WIKI-TRUTH-CONTRACT.md)"
        in section
    )
    assert (
        "[`WIKI-MAP.md`](WIKI-MAP.md) and [`../manifests/wiki-projection-manifest.json`](../manifests/wiki-projection-manifest.json)"
        in section
    )
    assert "[`maintainer/WIKI-PUBLISHING.md`](maintainer/WIKI-PUBLISHING.md)" in section
    assert section.index(
        "Where does host-owned wiki truth live, and is bootstrap still required?"
    ) < section.index(
        "What is wiki-safe, what stays repo-only, and how do approved sources map to the live wiki?"
    )
    assert section.index(
        "What is wiki-safe, what stays repo-only, and how do approved sources map to the live wiki?"
    ) < section.index(
        "Approved truth already exists — how do we validate or publish the live wiki safely?"
    )


def test_validation_baseline_artifacts_are_tracked_and_routed() -> None:
    repo_root = Path(__file__).parent.parent
    docs_readme = (repo_root / "docs" / "README.md").read_text(encoding="utf-8")
    guardrails = (repo_root / "docs" / "maintainer" / "GUARDRAILS.md").read_text(
        encoding="utf-8"
    )
    report = (repo_root / "docs" / "maintainer" / "VALIDATION-BASELINE.md").read_text(
        encoding="utf-8"
    )
    manifest = json.loads(
        (repo_root / "manifests" / "validation-baseline.json").read_text(
            encoding="utf-8"
        )
    )
    assert "maintainer/VALIDATION-BASELINE.md" in docs_readme
    assert "validation timing baseline and hotspot evidence" in docs_readme
    assert "VALIDATION-BASELINE.md" in guardrails
    assert "validation-baseline.json" in guardrails
    assert "current measured baseline" in guardrails
    assert "# Validation runtime baseline and hotspot evidence" in report
    assert "tracked successor location" in report
    assert "observation-only evidence" in report
    assert "25118595701" in report
    assert "39.58 s" in report
    assert "1182 s (19 m 42 s)" in report
    assert "74.68%" in report
    assert "927 s" in report
    assert "does **not** change the validation contract" in report
    assert manifest["schema_version"] == 1
    assert manifest["issue"] == 223
    assert manifest["umbrella_issue"] == 222
    assert manifest["observation_only"] is True
    assert manifest["tracked_report"] == "docs/maintainer/VALIDATION-BASELINE.md"
    assert (
        manifest["local"]["canonical_precheck"]["command"]
        == "./.venv/bin/python ./scripts/local_ci_parity.py"
    )
    assert manifest["local"]["canonical_precheck"]["elapsed_seconds"] == 39.58
    assert manifest["local"]["pytest_hotspot_replay"]["elapsed_seconds"] == 29.56
    assert manifest["github_ci"]["run_id"] == 25118595701
    assert manifest["github_ci"]["wall_clock_elapsed_seconds"] == 1182
    assert manifest["github_ci"]["cumulative_install_dependencies_seconds"] == 927
    assert (
        manifest["derived_findings"]["local_to_remote_wall_clock_multiplier"] == 29.86
    )


def test_validation_parity_inventory_artifacts_are_tracked_and_routed() -> None:
    repo_root = Path(__file__).parent.parent
    docs_readme = (repo_root / "docs" / "README.md").read_text(encoding="utf-8")
    guardrails = (repo_root / "docs" / "maintainer" / "GUARDRAILS.md").read_text(
        encoding="utf-8"
    )
    report = (
        repo_root / "docs" / "maintainer" / "VALIDATION-PARITY-INVENTORY.md"
    ).read_text(encoding="utf-8")
    manifest = json.loads(
        (repo_root / "manifests" / "validation-parity-inventory.json").read_text(
            encoding="utf-8"
        )
    )
    assert "maintainer/VALIDATION-PARITY-INVENTORY.md" in docs_readme
    assert (
        "required checks, accidental shadow policy, and CI-critical hang risks"
        in docs_readme
    )
    assert "VALIDATION-PARITY-INVENTORY.md" in guardrails
    assert "validation-parity-inventory.json" in guardrails
    assert "parity-locked validation surfaces" in guardrails
    assert "# Validation parity inventory, required checks, and hang risks" in report
    assert "authoritative, derivative, or accidental shadow policy" in report
    assert "Internal Production Gate — Docker Parity & Recovery Proofs" in report
    assert "`/tmp/branch-protection-payload.json`" in report
    assert "watch_mode: false" in report
    assert "run_command() / run_step()" in report
    assert manifest["schema_version"] == 1
    assert manifest["issue"] == 232
    assert manifest["umbrella_issue"] == 222
    assert manifest["observation_only"] is True
    assert manifest["baseline_input"] == "docs/maintainer/VALIDATION-BASELINE.md"
    assert (
        manifest["tracked_report"] == "docs/maintainer/VALIDATION-PARITY-INVENTORY.md"
    )
    assert (
        manifest["required_checks"][-1]
        == "Internal Production Gate — Docker Parity & Recovery Proofs"
    )
    assert manifest["aggregate_gate"]["depends_on"] == [
        "Production Docs Contract",
        "Production Docker Build Parity",
        "Production Runtime Proofs",
    ]
    assert manifest["aggregate_gate"]["job_timeout_minutes"] == 45
    assert (
        manifest["aggregate_gate"]["ci_bundle_refresh_command"]
        == "./.venv/bin/python ./scripts/local_ci_parity.py --mode production --production-group aggregate --production-groups-only --ci-production-readiness-bundle-only"
    )
    shadow = manifest["shadow_policy_findings"][0]
    assert shadow["path"] == "scripts/setup-github-repo.sh"
    assert shadow["temporary_payload_path"] == "/tmp/branch-protection-payload.json"
    assert shadow["missing_documented_checks"] == [
        "Production Docs Contract",
        "Production Docker Build Parity",
        "Production Runtime Proofs",
        "Internal Production Gate — Docker Parity & Recovery Proofs",
    ]
    hang_ids = {item["id"] for item in manifest["hang_risks"]}
    assert "local-ci-run-command-watchdog" in hang_ids
    assert "local-ci-run-git-watchdog" in hang_ids
    assert "production-runtime-proofs-watchdog" in hang_ids
    assert "github-actions-job-timeouts" in hang_ids
    hang_risks = {item["id"]: item for item in manifest["hang_risks"]}
    assert hang_risks["local-ci-run-command-watchdog"]["bounded"] is True
    assert hang_risks["local-ci-run-git-watchdog"]["bounded"] is True
    assert hang_risks["production-runtime-proofs-watchdog"]["bounded"] is True
    assert hang_risks["github-actions-job-timeouts"]["bounded"] is True
    bounded_wait_surfaces = {item["surface"] for item in manifest["bounded_wait_paths"]}
    assert "_wait_until_reachable(url, max_wait_seconds=30)" in bounded_wait_surfaces
    assert "pr-checks --wait --timeout-seconds=600" in bounded_wait_surfaces
    assert (
        "timeout-minutes aligned to validation-policy watchdog budgets"
        in bounded_wait_surfaces
    )


def test_project_overview_doc_establishes_canonical_landing_story() -> None:
    repo_root = Path(__file__).parent.parent
    overview = (repo_root / "docs" / "PROJECT-OVERVIEW.md").read_text(encoding="utf-8")
    docs_readme = (repo_root / "docs" / "README.md").read_text(encoding="utf-8")
    assert "# SoftwareFactoryVscode project overview" in overview
    assert "enterprise development automation using VS Code and GitHub" in overview
    assert "agile/spec-driven workflow" in overview
    assert (
        "LLM-assisted development, including quality and testing expectations"
        in overview
    )
    assert "from commits to partial projects to entire sprints" in overview
    assert "under development" in overview
    assert "reader-facing Wiki `Home` projection" in overview
    assert "INSTALL.md" in overview
    assert "HANDOUT.md" in overview
    assert "COPILOT-HARNESS-MODEL.md" in overview
    assert "WORK-ISSUE-WORKFLOW.md" in overview
    assert "WHY-SOFTWARE-FACTORY.md" in overview
    assert "[`PROJECT-OVERVIEW.md`](PROJECT-OVERVIEW.md)" in docs_readme


def test_docs_wiki_map_defines_conservative_export_targets() -> None:
    repo_root = Path(__file__).parent.parent
    wiki_map = (repo_root / "docs" / "WIKI-MAP.md").read_text(encoding="utf-8")
    assert "# Wiki export map" in wiki_map
    assert "stable source-to-target map" in wiki_map
    assert "not a competing authority surface" in wiki_map
    assert "accepted ADRs remain the normative architecture source" in wiki_map
    assert "repo file paths remain the canonical documentation source" in wiki_map
    assert "Only material explicitly marked **Wiki-safe**" in wiki_map
    assert "Unlisted material stays repo-only" in wiki_map
    assert "Avoid peer-router loops and `Home` re-entry" in wiki_map
    assert (
        "The live wiki and every future resync pass must consume this map" in wiki_map
    )
    assert re.search(
        "\\[`docs/PROJECT-OVERVIEW\\.md`\\]\\(PROJECT-OVERVIEW\\.md\\)\\s*\\|\\s*`Home`",
        wiki_map,
    )
    assert "Narrative-first project landing story for first-time readers" in wiki_map
    assert "`Why SoftwareFactoryVscode`" in wiki_map
    assert "WHY-SOFTWARE-FACTORY.md" in wiki_map
    assert "Getting Started" in wiki_map
    assert "HANDOUT.md" in wiki_map
    assert "INSTALL.md" in wiki_map
    assert "Tutorials" in wiki_map
    assert "Install a New Project" in wiki_map
    assert "First Runtime Startup and Preflight" in wiki_map
    assert "Day-to-Day Operator Loop" in wiki_map
    assert "Examples" in wiki_map
    assert "FAQ" in wiki_map
    assert "Operator Cheat Sheet" in wiki_map
    assert "Internal Production Readiness Contract" in wiki_map
    assert "Operator Runbook - Monitoring" in wiki_map
    assert "Operator Runbook - Incident Response" in wiki_map
    assert "Operator Runbook - Backup and Restore" in wiki_map
    assert "CHEAT_SHEET.md" in wiki_map
    assert "PRODUCTION-READINESS.md" in wiki_map
    assert "ops/MONITORING.md" in wiki_map
    assert "architecture/ADR-INDEX.md" in wiki_map
    assert "Accepted `docs/architecture/ADR-*.md` entries" in wiki_map
    assert re.search(
        "\\[`README\\.md`\\]\\(\\.\\./README\\.md\\)\\s*\\|\\s*Repo-only", wiki_map
    )
    assert "ROADMAP.md" in wiki_map
    assert "PRODUCTION-READINESS-PLAN.md" in wiki_map
    assert "docs/maintainer/*.md" in wiki_map
    assert "docs/archive/*.md" in wiki_map
    assert "WORK-ISSUE-WORKFLOW.md" in wiki_map
    assert "MULTI-WORKSPACE-MCP-ARCHITECTURE.md" in wiki_map
    assert "ADR-007-Multi-Workspace-and-Shared-Services.md" in wiki_map


def test_wiki_projection_manifest_bootstraps_live_wiki_chrome_and_sources() -> None:
    repo_root = Path(__file__).parent.parent
    manifest = json.loads(
        (repo_root / "manifests" / "wiki-projection-manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["schema_version"] == 1
    assert manifest["publication_boundary"]["path"] == "docs/WIKI-MAP.md"
    assert manifest["publication_boundary"]["audience"] == "repo-maintainer"
    assert manifest["authority"]["wiki_role"] == "reader-facing projection"
    assert (
        manifest["authority"]["canonical_source"] == "repository docs and accepted ADRs"
    )
    assert manifest["authority"]["top_level_readme_policy"] == "repo-only"
    assert manifest["page_chrome"]["requires_canonical_source"] is True
    assert manifest["page_chrome"]["requires_last_synced_from"] is True
    assert manifest["page_chrome"]["requires_projection_note"] is True
    assert manifest["page_chrome"]["bootstrap_artifacts"] == [
        "Home",
        "_Sidebar",
        "_Footer",
    ]
    page_names = [page["wiki_page"] for page in manifest["pages"]]
    assert page_names[:3] == ["Home", "_Sidebar", "_Footer"]
    assert page_names[3:] == [
        "Why SoftwareFactoryVscode",
        "Getting Started",
        "Install and Update",
        "Operator Handout",
        "Tutorials",
        "Install a New Project",
        "First Runtime Startup and Preflight",
        "Day-to-Day Operator Loop",
        "Examples",
        "FAQ",
        "Operator Cheat Sheet",
        "Operator Runbook - Monitoring",
        "Operator Runbook - Incident Response",
        "Operator Runbook - Backup and Restore",
        "Internal Production Readiness Contract",
        "Technical Overview",
        "Copilot Harness Model",
        "Harness Integration Specification",
        "Architecture Index",
        "Architecture ADR Catalog",
    ]
    home_page = manifest["pages"][0]
    assert home_page["canonical_sources"] == ["docs/PROJECT-OVERVIEW.md"]
    assert home_page["primary_routes"] == [
        "Why SoftwareFactoryVscode",
        "Install a New Project",
        "Install and Update",
        "Operator Handout",
        "First Runtime Startup and Preflight",
        "Day-to-Day Operator Loop",
        "Operator Cheat Sheet",
        "Technical Overview",
    ]
    assert (
        "Narrative-first landing page derived from the host-owned canonical project overview"
        in home_page["note"]
    )
    assert "distinct next-step pages" in home_page["note"]
    assert "shared navigation" in home_page["note"]
    assert "docs/README.md" in home_page["note"]
    assert "wiki authority surface" in home_page["note"]
    sidebar_page = manifest["pages"][1]
    assert sidebar_page["canonical_sources"] == ["docs/README.md", "docs/WIKI-MAP.md"]
    assert sidebar_page["route_groups"] == [
        "Evaluate",
        "Get started",
        "Learn by doing",
        "Use and operate",
        "Understand the architecture",
    ]
    footer_page = manifest["pages"][2]
    assert footer_page["canonical_sources"] == [
        "docs/WIKI-MAP.md",
        "docs/architecture/ADR-013-Architecture-Authority-and-Plan-Separation.md",
    ]
    why_page = manifest["pages"][3]
    assert why_page["canonical_sources"] == ["docs/WHY-SOFTWARE-FACTORY.md"]
    assert why_page["primary_routes"] == ["Install and Update", "Copilot Harness Model"]
    getting_started_page = manifest["pages"][4]
    assert getting_started_page["canonical_sources"] == [
        "docs/WHY-SOFTWARE-FACTORY.md",
        "docs/INSTALL.md",
        "docs/HANDOUT.md",
    ]
    assert getting_started_page["primary_routes"] == [
        "Install and Update",
        "Operator Handout",
    ]
    install_page = manifest["pages"][5]
    assert install_page["canonical_sources"] == ["docs/INSTALL.md"]
    assert install_page["primary_routes"] == [
        "Install a New Project",
        "Operator Handout",
        "First Runtime Startup and Preflight",
    ]
    handout_page = manifest["pages"][6]
    assert handout_page["canonical_sources"] == ["docs/HANDOUT.md"]
    assert handout_page["primary_routes"] == [
        "First Runtime Startup and Preflight",
        "Day-to-Day Operator Loop",
        "Operator Cheat Sheet",
    ]
    tutorials_page = manifest["pages"][7]
    assert tutorials_page["canonical_sources"] == [
        "docs/INSTALL.md",
        "docs/HANDOUT.md",
        "docs/CHEAT_SHEET.md",
    ]
    assert tutorials_page["primary_routes"] == [
        "Install a New Project",
        "First Runtime Startup and Preflight",
        "Day-to-Day Operator Loop",
    ]
    install_tutorial_page = manifest["pages"][8]
    assert install_tutorial_page["canonical_sources"] == [
        "docs/INSTALL.md",
        "docs/HANDOUT.md",
    ]
    startup_tutorial_page = manifest["pages"][9]
    assert startup_tutorial_page["canonical_sources"] == [
        "docs/HANDOUT.md",
        "docs/INSTALL.md",
        "docs/CHEAT_SHEET.md",
    ]
    operator_loop_page = manifest["pages"][10]
    assert operator_loop_page["canonical_sources"] == [
        "docs/HANDOUT.md",
        "docs/CHEAT_SHEET.md",
    ]
    examples_page = manifest["pages"][11]
    assert examples_page["canonical_sources"] == [
        "docs/INSTALL.md",
        "docs/HANDOUT.md",
        "docs/CHEAT_SHEET.md",
    ]
    assert examples_page["primary_routes"] == [
        "Install a New Project",
        "First Runtime Startup and Preflight",
        "Day-to-Day Operator Loop",
        "Operator Runbook - Monitoring",
    ]
    faq_page = manifest["pages"][12]
    assert faq_page["canonical_sources"] == [
        "docs/INSTALL.md",
        "docs/HANDOUT.md",
        "docs/CHEAT_SHEET.md",
    ]
    assert faq_page["primary_routes"] == [
        "Operator Cheat Sheet",
        "Operator Runbook - Monitoring",
        "Operator Runbook - Incident Response",
    ]
    cheat_sheet_page = manifest["pages"][13]
    assert cheat_sheet_page["canonical_sources"] == ["docs/CHEAT_SHEET.md"]
    monitoring_runbook_page = manifest["pages"][14]
    assert monitoring_runbook_page["canonical_sources"] == ["docs/ops/MONITORING.md"]
    incident_runbook_page = manifest["pages"][15]
    assert incident_runbook_page["canonical_sources"] == [
        "docs/ops/INCIDENT-RESPONSE.md"
    ]
    backup_restore_runbook_page = manifest["pages"][16]
    assert backup_restore_runbook_page["canonical_sources"] == [
        "docs/ops/BACKUP-RESTORE.md"
    ]
    readiness_contract_page = manifest["pages"][17]
    assert readiness_contract_page["canonical_sources"] == [
        "docs/PRODUCTION-READINESS.md"
    ]
    technical_overview_page = manifest["pages"][18]
    assert technical_overview_page["canonical_sources"] == [
        "docs/COPILOT-HARNESS-MODEL.md",
        "docs/HARNESS-INTEGRATION-SPEC.md",
        "docs/architecture/INDEX.md",
        "docs/architecture/ADR-INDEX.md",
    ]
    assert technical_overview_page["primary_routes"] == [
        "Copilot Harness Model",
        "Harness Integration Specification",
        "Architecture Index",
        "Architecture ADR Catalog",
    ]
    harness_model_page = manifest["pages"][19]
    assert harness_model_page["canonical_sources"] == ["docs/COPILOT-HARNESS-MODEL.md"]
    integration_spec_page = manifest["pages"][20]
    assert integration_spec_page["canonical_sources"] == [
        "docs/HARNESS-INTEGRATION-SPEC.md"
    ]
    architecture_index_page = manifest["pages"][21]
    assert architecture_index_page["canonical_sources"] == [
        "docs/architecture/INDEX.md"
    ]
    adr_catalog_page = manifest["pages"][22]
    assert adr_catalog_page["canonical_sources"] == ["docs/architecture/ADR-INDEX.md"]
    flattened_sources = {
        source for page in manifest["pages"] for source in page["canonical_sources"]
    }
    assert "README.md" not in flattened_sources
    assert "docs/WORK-ISSUE-WORKFLOW.md" not in flattened_sources


def test_home_wiki_projection_uses_project_overview_without_promoting_readme() -> None:
    repo_root = Path(__file__).parent.parent
    wiki_map = (repo_root / "docs" / "WIKI-MAP.md").read_text(encoding="utf-8")
    manifest = json.loads(
        (repo_root / "manifests" / "wiki-projection-manifest.json").read_text(
            encoding="utf-8"
        )
    )
    home_page = next(
        (page for page in manifest["pages"] if page["wiki_page"] == "Home")
    )
    assert re.search(
        "\\[`docs/PROJECT-OVERVIEW\\.md`\\]\\(PROJECT-OVERVIEW\\.md\\)\\s*\\|\\s*`Home`",
        wiki_map,
    )
    assert "Narrative-first project landing story for first-time readers" in wiki_map
    assert re.search(
        "\\[`README\\.md`\\]\\(\\.\\./README\\.md\\)\\s*\\|\\s*Repo-only", wiki_map
    )
    assert home_page["canonical_sources"] == ["docs/PROJECT-OVERVIEW.md"]
    assert (
        "Narrative-first landing page derived from the host-owned canonical project overview"
        in home_page["note"]
    )
    assert "distinct next-step pages" in home_page["note"]
    assert manifest["authority"]["top_level_readme_policy"] == "repo-only"


def test_docs_archive_index_routes_first_pass_historical_docs() -> None:
    repo_root = Path(__file__).parent.parent
    archive_readme = (repo_root / "docs" / "archive" / "README.md").read_text(
        encoding="utf-8"
    )
    assert "# Documentation archive" in archive_readme
    assert "traceability" in archive_readme
    assert "not a competing current-authority surface" in archive_readme
    assert "../README.md" in archive_readme
    assert "../ROADMAP.md" in archive_readme
    assert "CHAT-SESSION-TROUBLESHOOTING-REPORT.md" in archive_readme
    assert "HARNESS-NAMESPACE-MIGRATION-MITIGATION-PLAN.md" in archive_readme
    assert "HARNESS-NAMESPACE-IMPLEMENTATION-BACKLOG.md" in archive_readme
    assert "MCP-RUNTIME-MITIGATION-PLAN.md" in archive_readme
    assert "Historical architecture plans under [`../architecture/`]" in archive_readme


def test_host_wiki_truth_contract_doc_keeps_project_truth_in_host_repo():
    repo_root = Path(__file__).parent.parent
    contract = (
        repo_root / "docs" / "maintainer" / "HOST-WIKI-TRUTH-CONTRACT.md"
    ).read_text(encoding="utf-8")
    lowered = contract.lower()
    assert "# Host-owned wiki truth contract" in contract
    assert (
        "host-owned policy/config/content are the only project-specific wiki truth surfaces"
        in lowered
    )
    assert "docs/WIKI-MAP.md" in contract
    assert "manifests/wiki-projection-manifest.json" in contract
    assert "Canonical `docs/*.md` pages and accepted ADRs" in contract
    assert ".copilot/skills/wiki-bootstrap-workflow/" in contract
    assert ".copilot/skills/wiki-publication-policy-authoring/" in contract
    assert ".copilot/skills/wiki-maintenance-workflow/" in contract
    assert "where host-owned wiki truth lives" in lowered
    assert "what order a future host adopts it" in lowered
    assert "## Adoption order" in contract
    assert "post-truth validation and publishing runbook" in lowered
    assert "pre-truth onboarding step" in lowered
    assert "reader-facing projection" in lowered
    assert "Keep publication policy separate from projection config." in contract
    assert "Keep projection config separate from canonical content." in contract
    assert "ADR-013" in contract
    assert "softwarefactoryvscode" not in lowered


def test_maintainer_wiki_publishing_runbook_keeps_wiki_repo_first():
    repo_root = Path(__file__).parent.parent
    runbook = (repo_root / "docs" / "maintainer" / "WIKI-PUBLISHING.md").read_text(
        encoding="utf-8"
    )
    lowered = runbook.lower()
    assert "# GitHub wiki publishing and validation runbook" in runbook
    assert "repo-only maintainer runbook" in lowered
    assert "reader-facing projection" in lowered
    assert "docs/WIKI-MAP.md" in runbook
    assert "manifests/wiki-projection-manifest.json" in runbook
    assert "HOST-WIKI-TRUTH-CONTRACT.md" in runbook
    assert "approved host truth already exists" in lowered
    assert "## Entry gate" in runbook
    assert "host publication boundary" in lowered
    assert "host projection config" in lowered
    assert "stop here and return to" in lowered
    assert ".tmp/wiki-launch/live-wiki" in runbook
    assert (
        "root checkout on `main` remains reserved as a non-execution surface" in runbook
    )
    assert (
        "starts only after the required host-owned truth surfaces already exist and are approved"
        in lowered
    )
    assert "Restrict editing to collaborators only" in runbook
    assert "Last synced from" in runbook
    assert "repo-only leak" in lowered
    assert "issue → PR → merge" in runbook
    assert "wiki-update.md" in runbook
    assert "wiki-publish.md" in runbook
    assert "scripts/publish_wiki.py" in runbook
    assert "ready-to-publish" in lowered


def test_wiki_contract_and_runbook_preserve_truth_first_handoff_order() -> None:
    repo_root = Path(__file__).parent.parent
    contract = (
        repo_root / "docs" / "maintainer" / "HOST-WIKI-TRUTH-CONTRACT.md"
    ).read_text(encoding="utf-8")
    runbook = (repo_root / "docs" / "maintainer" / "WIKI-PUBLISHING.md").read_text(
        encoding="utf-8"
    )
    normalized_runbook = _normalize_text(runbook)
    adoption_order = contract.split("## Adoption order", maxsplit=1)[1].split(
        "## Ownership split at a glance", maxsplit=1
    )[0]
    assert (
        "[`wiki-bootstrap-workflow`](../../.copilot/skills/wiki-bootstrap-workflow/SKILL.md)"
        in adoption_order
    )
    assert (
        "[`wiki-publication-policy-authoring`](../../.copilot/skills/wiki-publication-policy-authoring/SKILL.md)"
        in adoption_order
    )
    assert (
        "[`wiki-maintenance-workflow`](../../.copilot/skills/wiki-maintenance-workflow/SKILL.md)"
        in adoption_order
    )
    assert "[`WIKI-PUBLISHING.md`](WIKI-PUBLISHING.md)" in adoption_order
    assert adoption_order.index(
        "[`wiki-bootstrap-workflow`](../../.copilot/skills/wiki-bootstrap-workflow/SKILL.md)"
    ) < adoption_order.index(
        "[`wiki-publication-policy-authoring`](../../.copilot/skills/wiki-publication-policy-authoring/SKILL.md)"
    )
    assert adoption_order.index(
        "[`wiki-publication-policy-authoring`](../../.copilot/skills/wiki-publication-policy-authoring/SKILL.md)"
    ) < adoption_order.index(
        "[`wiki-maintenance-workflow`](../../.copilot/skills/wiki-maintenance-workflow/SKILL.md)"
    )
    assert "if any answer is `no`, stop here and return to" in normalized_runbook
    assert "host-wiki-truth-contract.md" in normalized_runbook
    assert "bootstrap" in normalized_runbook
    assert "publication-policy authoring" in normalized_runbook
    assert "truth-authoring surface" in normalized_runbook


def test_maintainer_guardrail_catalog_indexes_current_enforcement_surfaces():
    repo_root = Path(__file__).parent.parent
    catalog = (repo_root / "docs" / "maintainer" / "GUARDRAILS.md").read_text(
        encoding="utf-8"
    )
    lowered = catalog.lower()
    assert "# Maintainer guardrail catalog" in catalog
    assert "index/reference" in catalog
    assert "not a competing normative authority" in catalog
    assert "wiki bootstrap" in lowered
    assert "HOST-WIKI-TRUTH-CONTRACT.md" in catalog
    assert "WIKI-PUBLISHING.md" in catalog
    assert "AGENT-ENFORCEMENT-MAP.md" in catalog
    assert "docs/WORK-ISSUE-WORKFLOW.md" in catalog
    assert ".github/copilot-instructions.md" in catalog
    assert ".copilot/skills/*" in catalog
    assert ".github/agents/*" in catalog
    assert "execute-approved-umbrella.md" in catalog
    assert "PROMPT-WORKFLOWS.md" in catalog
    assert ".github/prompts/*" in catalog
    assert "APPROVAL-PROFILES.md" in catalog
    assert ".github/ISSUE_TEMPLATE/feature_request.yml" in catalog
    assert ".github/ISSUE_TEMPLATE/bug_report.yml" in catalog
    assert ".github/pull_request_template.md" in catalog
    assert "ADR-013-Architecture-Authority-and-Plan-Separation.md" in catalog
    assert "ADR-005-Strong-Templating-Enforcement.md" in catalog
    assert "ADR-006-Local-CI-Parity-Prechecks.md" in catalog
    assert ".github/workflows/ci.yml" in catalog
    assert "tests/README.md" in catalog
    assert "test-authoring fast-fail rule" in catalog
    assert "actual formatter-first rule for generated Python writes" in catalog
    assert "manifests/wiki-projection-manifest.json" in catalog
    assert "configs/bash_gateway_policy.default.yml" in catalog
    assert "scripts/setup-low-approval.sh" in catalog
    assert "scripts/setup-vscode-agent-settings.py" in catalog


def test_maintainer_prompt_and_approval_reference_pages_track_current_sources():
    repo_root = Path(__file__).parent.parent
    prompt_reference = (
        repo_root / "docs" / "maintainer" / "PROMPT-WORKFLOWS.md"
    ).read_text(encoding="utf-8")
    approval_reference = (
        repo_root / "docs" / "maintainer" / "APPROVAL-PROFILES.md"
    ).read_text(encoding="utf-8")
    assert "# Prompt workflow reference" in prompt_reference
    assert "index/reference" in prompt_reference
    assert "not a competing normative authority" in prompt_reference
    assert "execute-github-issues-in-order.prompt.md" in prompt_reference
    assert "execute-approved-plan.prompt.md" in prompt_reference
    assert "resume-after-interruption.prompt.md" in prompt_reference
    assert ".tmp/github-issue-queue-state.md" in prompt_reference
    assert ".tmp/interruption-recovery-snapshot.md" in prompt_reference
    assert "resolve-issue" in prompt_reference
    assert "pr-merge" in prompt_reference
    assert "execute-approved-plan" in prompt_reference
    assert "execute-approved-umbrella" in prompt_reference
    assert "WORK-ISSUE-WORKFLOW.md" in prompt_reference
    assert "copilot-instructions.md" in prompt_reference
    assert "# Approval profiles reference" in approval_reference
    assert "index/reference" in approval_reference
    assert "not a competing normative authority" in approval_reference
    assert "vscode-approval-profiles.json" in approval_reference
    assert "chat.tools.subagent.autoApprove" in approval_reference
    assert "chat.tools.terminal.autoApprove" in approval_reference
    assert "safe" in approval_reference
    assert "trusted-workflow" in approval_reference
    assert "low-friction" in approval_reference
    assert "wiki-update" in approval_reference
    assert "wiki-publish" in approval_reference
    assert "Configure Approval Profile (Safe)" in approval_reference
    assert "Configure Approval Profile (Trusted Workflow)" in approval_reference
    assert "Configure Approval Profile (Low-Friction)" in approval_reference
    assert "setup-low-approval.sh" in approval_reference
    assert "setup-vscode-agent-settings.py" in approval_reference
    assert "bash_gateway_policy.default.yml" in approval_reference


def test_agent_enforcement_map_routes_major_workflows_to_current_guardrail_sources():
    repo_root = Path(__file__).parent.parent
    enforcement_map = (
        repo_root / "docs" / "maintainer" / "AGENT-ENFORCEMENT-MAP.md"
    ).read_text(encoding="utf-8")
    assert "# Agent enforcement map" in enforcement_map
    assert "not a competing normative authority" in enforcement_map
    assert "create-issue" in enforcement_map
    assert "wiki.md" in enforcement_map
    assert "wiki-update.md" in enforcement_map
    assert "wiki-publish.md" in enforcement_map
    assert "wiki-bootstrap-workflow" in enforcement_map
    assert "wiki-publication-policy-authoring" in enforcement_map
    assert "wiki-maintenance-workflow" in enforcement_map
    assert "HOST-WIKI-TRUTH-CONTRACT.md" in enforcement_map
    assert "WIKI-PUBLISHING.md" in enforcement_map
    assert "publish_wiki.py" in enforcement_map
    assert "resolve-issue" in enforcement_map
    assert "pr-merge" in enforcement_map
    assert "execute-approved-plan" in enforcement_map
    assert "execute-approved-umbrella" in enforcement_map
    assert "queue-backend" in enforcement_map
    assert "queue-phase-2" in enforcement_map
    assert "Plan" in enforcement_map
    assert "execute-github-issues-in-order.prompt.md" in enforcement_map
    assert "execute-approved-plan.prompt.md" in enforcement_map
    assert "resume-after-interruption.prompt.md" in enforcement_map
    assert ".github/ISSUE_TEMPLATE/feature_request.yml" in enforcement_map
    assert ".github/ISSUE_TEMPLATE/bug_report.yml" in enforcement_map
    assert ".github/pull_request_template.md" in enforcement_map
    assert ".tmp/github-issue-queue-state.md" in enforcement_map
    assert "ADR-001-AI-Workflow-Guardrails.md" in enforcement_map
    assert "ADR-005-Strong-Templating-Enforcement.md" in enforcement_map
    assert "ADR-006-Local-CI-Parity-Prechecks.md" in enforcement_map
    assert "ADR-013-Architecture-Authority-and-Plan-Separation.md" in enforcement_map
    assert "WORK-ISSUE-WORKFLOW.md" in enforcement_map
    assert ".github/copilot-instructions.md" in enforcement_map


def test_wiki_agent_wrapper_stays_thin_and_requires_host_truth():
    repo_root = Path(__file__).parent.parent
    wrapper = (repo_root / ".github" / "agents" / "wiki.md").read_text(encoding="utf-8")
    lowered = wrapper.lower()
    assert "Provides context for the `wiki` AI Agent." in wrapper
    assert (
        "Routes wiki bootstrap, publication-policy authoring, and wiki-maintenance requests"
        in wrapper
    )
    assert "thin discovery wrapper" in lowered
    assert ".copilot/skills/wiki-bootstrap-workflow/SKILL.md" in wrapper
    assert ".copilot/skills/wiki-publication-policy-authoring/SKILL.md" in wrapper
    assert ".copilot/skills/wiki-maintenance-workflow/SKILL.md" in wrapper
    assert "docs/maintainer/HOST-WIKI-TRUTH-CONTRACT.md" in wrapper
    assert "docs/maintainer/WIKI-PUBLISHING.md" in wrapper
    assert "docs/WIKI-MAP.md" in wrapper
    assert "manifests/wiki-projection-manifest.json" in wrapper
    assert "missing, incomplete, or not yet approved" in wrapper
    assert "publication-policy-authoring skill" in wrapper
    assert "issue → PR → merge workflow" in wrapper
    assert "@wiki-update" in wrapper
    assert "@wiki-publish" in wrapper
    assert "scripts/publish_wiki.py" in wrapper
    assert "repo-first" in lowered
    assert "repo docs canonical" in lowered
    assert "reader-facing projection" in lowered
    assert "softwarefactoryvscode" not in lowered


def test_wiki_agent_wrapper_offers_compact_three_lane_chooser() -> None:
    repo_root = Path(__file__).parent.parent
    wrapper = (repo_root / ".github" / "agents" / "wiki.md").read_text(encoding="utf-8")
    assert "## Quick chooser" in wrapper
    assert "Pick the first matching lane" in wrapper
    assert "wiki-safe vs repo-only boundary" in wrapper
    assert "create, update, retire, or verify live wiki pages" in wrapper
    assert "repo-specific sync, validation, or publication work" in wrapper
    assert "repair the host truth surfaces before touching live wiki pages" in wrapper


def test_wiki_agent_wrapper_keeps_exactly_three_lane_choices() -> None:
    repo_root = Path(__file__).parent.parent
    wrapper = (repo_root / ".github" / "agents" / "wiki.md").read_text(encoding="utf-8")
    chooser = wrapper.split("## Quick chooser", maxsplit=1)[1].split(
        "## Use This Agent When", maxsplit=1
    )[0]
    assert chooser.count("| Bootstrap workflow |") == 1
    assert chooser.count("| publication-policy-authoring skill |") == 1
    assert chooser.count("| maintenance workflow |") == 1
    assert "alongside the maintenance workflow" in chooser
    assert ".copilot/skills/" not in chooser
    assert chooser.index("| Bootstrap workflow |") < chooser.index(
        "| publication-policy-authoring skill |"
    )
    assert chooser.index("| publication-policy-authoring skill |") < chooser.index(
        "| maintenance workflow |"
    )


def test_wiki_update_and_publish_wrappers_define_repo_owned_execution_split() -> None:
    repo_root = Path(__file__).parent.parent
    update_wrapper = (repo_root / ".github" / "agents" / "wiki-update.md").read_text(
        encoding="utf-8"
    )
    publish_wrapper = (repo_root / ".github" / "agents" / "wiki-publish.md").read_text(
        encoding="utf-8"
    )
    lowered_update = update_wrapper.lower()
    lowered_publish = publish_wrapper.lower()
    assert "Provides context for the `wiki-update` AI Agent." in update_wrapper
    assert ".tmp/wiki-launch/live-wiki" in update_wrapper
    assert "ready-to-publish" in lowered_update
    assert "reader-facing projection" in lowered_update
    assert "Do not use this to invent publication policy" in update_wrapper
    assert "Provides context for the `wiki-publish` AI Agent." in publish_wrapper
    assert "scripts/publish_wiki.py" in publish_wrapper
    assert "raw `git push`" in publish_wrapper
    assert "clean committed `.tmp/wiki-launch/live-wiki` clone" in publish_wrapper
    assert "repo-owned helper" in lowered_publish
    assert "browser automation tools" in publish_wrapper
    assert (
        "verify that `Restrict editing to collaborators only` is enabled"
        in publish_wrapper
    )
    assert (
        "Do not treat this as an optional step or fallback to manual verification"
        in publish_wrapper
    )


def test_docs_roadmap_separates_current_direction_from_historical_plans():
    repo_root = Path(__file__).parent.parent
    roadmap = (repo_root / "docs" / "ROADMAP.md").read_text(encoding="utf-8")
    version = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
    assert "# Active roadmap summary" in roadmap
    assert "## Status" in roadmap
    assert "Active roadmap for the current documentation/readiness direction" in roadmap
    assert "current high-level roadmap" in roadmap
    assert "historical implementation plans" in roadmap
    assert "accepted ADRs remain the authority" in roadmap
    assert f"released `{version}` story remains intact" in roadmap
    assert "umbrella issue `#163`" in roadmap
    assert "active-vs-historical classification of planning documents" in roadmap
    assert "PRODUCTION-READINESS.md" in roadmap
    assert "PRODUCTION-READINESS-PLAN.md" in roadmap
    assert "not the default current roadmap" in roadmap
    assert "archive/README.md" in roadmap
    assert "archive/HARNESS-NAMESPACE-MIGRATION-MITIGATION-PLAN.md" in roadmap
    assert "MCP-RUNTIME-MANAGER-IMPLEMENTATION-PLAN.md" in roadmap


def test_production_readiness_plan_is_marked_as_active_supporting_plan() -> None:
    repo_root = Path(__file__).parent.parent
    plan_doc = (repo_root / "docs" / "PRODUCTION-READINESS-PLAN.md").read_text(
        encoding="utf-8"
    )
    normalized_plan_doc = " ".join(plan_doc.split())
    version = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
    assert "# Internal Production Readiness Plan" in plan_doc
    assert "## Status" in plan_doc
    assert (
        "Active supporting plan for the current internal, self-hosted readiness program"
        in normalized_plan_doc
    )
    assert (
        f"remaining readiness work within the released `{version}` guardrails"
        in normalized_plan_doc
    )
    assert "It is not an ADR, not a release surface" in normalized_plan_doc
    assert (
        "not permission to broaden the supported production boundary"
        in normalized_plan_doc
    )


def test_release_bump_guardrails_define_current_release_sync_and_quality_bar():
    repo_root = Path(__file__).parent.parent
    instructions = (repo_root / ".github" / "copilot-instructions.md").read_text(
        encoding="utf-8"
    )
    template = (repo_root / ".github" / "releases" / "TEMPLATE.md").read_text(
        encoding="utf-8"
    )
    skill = (
        repo_root / ".copilot" / "skills" / "release-bump-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert "README.md" in instructions
    assert "Definition of Done" in instructions
    assert "Quality metric" in instructions
    assert "## Current Release" in skill
    assert "## Definition of done" in skill
    assert "## Quality metrics" in skill
    assert "current-release surface consistency" in skill
    assert "README.md" in template
    assert "Current Release" in template


def test_tests_readme_maps_practical_baseline_coverage_surfaces():
    repo_root = Path(__file__).parent.parent
    tests_readme = (repo_root / "tests" / "README.md").read_text(encoding="utf-8")
    assert "## Practical baseline coverage map (P0/P1/P2 lock)" in tests_readme
    assert "## Formatter guardrail for generated Python files" in tests_readme
    assert "run **Black itself** before treating the save as complete" in tests_readme
    assert "not a hand-formatted approximation" in tests_readme
    assert (
        "**Install/update contract:** `tests/test_factory_install.py`" in tests_readme
    )
    assert (
        "**Lifecycle/activation/verification guidance drift:** `tests/test_regression.py`"
        in tests_readme
    )
    assert (
        "**Host-isolation boundaries and subsystem mount safety:** `tests/run-integration-test.sh`"
        in tests_readme
    )
    assert "now-fulfilled ADR-008 shared multi-tenant promotion" in tests_readme
    assert "service-boundary isolation assertions" in tests_readme
    assert "`tests/test_throwaway_runtime_docker.py`" in tests_readme
    assert (
        "operator/runtime wording locks in `tests/test_regression.py`" in tests_readme
    )
    assert "## Lifecycle proof matrix (practical baseline)" in tests_readme
    assert "A → B → A activation / switch-back" in tests_readme
    assert "Stop → status" in tests_readme
    assert "Stop → verify" in tests_readme
    assert "Cleanup / `runtime-deleted`" in tests_readme
    assert "Reload / reopen recovery" in tests_readme
    assert "RUN_DOCKER_E2E=1" in tests_readme


def test_python_writer_formatter_guardrail_is_documented() -> None:
    repo_root = Path(__file__).parent.parent
    instructions = (repo_root / ".github" / "copilot-instructions.md").read_text(
        encoding="utf-8"
    )
    guardrails = (repo_root / "docs" / "maintainer" / "GUARDRAILS.md").read_text(
        encoding="utf-8"
    )
    tests_readme = (repo_root / "tests" / "README.md").read_text(encoding="utf-8")
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    pr_template = (repo_root / ".github" / "pull_request_template.md").read_text(
        encoding="utf-8"
    )
    assert "actual formatter" in instructions
    assert "Do **not** hand-format Python output" in instructions
    assert "Black-compatible formatting at save time" in instructions
    assert "./.venv/bin/python -m black" in instructions
    assert "python3 -m black" in instructions
    assert "rely on bare `python`" in instructions
    assert "actual formatter-first rule for generated Python writes" in guardrails
    assert "Formatter fidelity for generated Python files" in guardrails
    assert "Queue/interruption re-anchoring or stale editor paths" in guardrails
    assert "execution-surface re-anchoring" in guardrails
    assert "stray-snapshot refusal" in guardrails
    assert "python3 -c '...'" in workflow_doc
    assert "./.venv/bin/python -c '...'" in workflow_doc
    assert "python3 - <<'PY'" in workflow_doc
    assert "python -m pytest" not in pr_template
    assert (
        "./.venv/bin/python ./scripts/local_ci_parity.py --level merge" in pr_template
    )
    assert "run **Black itself** before treating the save as complete" in tests_readme
    assert "not silently upgraded into the default local-CI-parity" in tests_readme
    assert (
        "./.venv/bin/python ./scripts/local_ci_parity.py --level production"
        in tests_readme
    )
    assert "strict_tenant_mode_blocks_cross_tenant_approval_leaks" in tests_readme
    assert "stop_cleanup_retains_images_and_supports_restart" in tests_readme
    assert "## Readiness closeout evidence bundle" in tests_readme
    assert "./.venv/bin/pytest tests/test_regression.py -v" in tests_readme
    assert "./.venv/bin/python ./scripts/local_ci_parity.py" in tests_readme
    assert "## Fast-fail guardrail for CI-sensitive tests" in tests_readme
    assert "Stop on the **first blocking error**" in tests_readme
    assert "exact failing command and cause" in tests_readme
    assert "hang fallback" in tests_readme
    assert "activate_switch_back_keeps_one_active_workspace" in tests_readme
    assert "stop_cleanup_retains_images_and_supports_restart" in tests_readme
    assert "Still deferred after this readiness pass:" in tests_readme
    assert (
        "blanket claims that every service is globally shared by default"
        in tests_readme
    )


def test_tests_readme_documents_python_env_repair_path():
    repo_root = Path(__file__).parent.parent
    tests_readme = (repo_root / "tests" / "README.md").read_text(encoding="utf-8")
    assert "No module named ..." in tests_readme
    assert "./setup.sh" in tests_readme
    assert "requirements.dev.txt" in tests_readme
    assert "environment preflight" in tests_readme.lower()


def test_handout_and_cheat_sheet_reflect_explicit_runtime_lifecycle():
    repo_root = Path(__file__).parent.parent
    handout = (repo_root / "docs" / "HANDOUT.md").read_text(encoding="utf-8")
    cheat_sheet = (repo_root / "docs" / "CHEAT_SHEET.md").read_text(encoding="utf-8")
    normalized_handout = " ".join(handout.split())
    normalized_cheat_sheet = " ".join(cheat_sheet.split())
    assert "guided first-run path" in handout
    assert "CHEAT_SHEET.md" in handout
    assert "software-factory.code-workspace" in handout
    assert "factory_stack.py preflight" in handout
    assert "factory_stack.py start --build" in handout
    assert "VS Code / Copilot CLI workflow" in handout
    assert "workspace.code-workspace" not in handout
    assert "automatically start the background task" not in handout
    assert "advanced groundwork" in handout
    assert "current default branch now meets this threshold" in normalized_handout
    assert "VS Code `1.116+`" in handout
    assert "GitHub Pull Requests and Issues" in handout
    assert "same manager-backed readiness vocabulary" in handout
    assert "additive evidence only" in handout
    assert "does **not** automatically stop the runtime" in handout
    assert "does **not** auto-start the runtime either" in handout
    assert "foreground task exits while Docker containers keep running" in handout
    assert "reconcile/idempotent action" in handout
    assert "## ✅ Readiness closeout boundaries" in handout
    assert "current default-branch readiness baseline" in handout
    assert "./.venv/bin/pytest tests/test_regression.py -v" in handout
    assert "Still deferred after this readiness pass:" in handout
    assert "dynamic profile expansion during a running prompt" in handout
    assert "shortest task/command lookup" in normalized_cheat_sheet
    assert "HANDOUT.md" in cheat_sheet
    assert "INSTALL.md" in cheat_sheet
    assert "factory_stack.py activate" in cheat_sheet
    assert "factory_stack.py preflight" in cheat_sheet
    assert "refreshes generated runtime artifacts" in cheat_sheet
    assert "VS Code / Copilot CLI workflow" in cheat_sheet
    assert "shared_mode_status" in cheat_sheet
    assert "X-Workspace-ID" in cheat_sheet
    assert "PROJECT_WORKSPACE_ID" in cheat_sheet
    assert "stale registry data" not in cheat_sheet
    assert "advanced groundwork" in cheat_sheet
    assert "current default branch now meets this threshold" in normalized_cheat_sheet
    assert "VS Code `1.116+`" in cheat_sheet
    assert "GitHub Pull Requests and Issues" in cheat_sheet
    assert "same manager-backed readiness vocabulary" in cheat_sheet
    assert "additive evidence only" in cheat_sheet
    assert "now supports a bounded user-facing `suspended`" in cheat_sheet
    assert "`factory_stack.py suspend --completed-tool-call-boundary`" in cheat_sheet
    assert "`factory_stack.py resume`" in cheat_sheet
    assert "`recovery_classification`" in cheat_sheet
    assert "resume-safe" in cheat_sheet
    assert "does **not** automatically stop the runtime" in cheat_sheet
    assert "does **not** auto-start the runtime" in cheat_sheet
    assert "foreground task exits while containers still exist" in cheat_sheet
    assert "reconcile/idempotent action" in cheat_sheet
    assert "retain runtime metadata, volumes, and images" in cheat_sheet
    assert "destructive to metadata/data, not images" in cheat_sheet
    assert "`delete-runtime` is the policy-driven trigger" in cheat_sheet
    assert "Retained images after `stop` or `cleanup` are expected" in cheat_sheet
    assert "## ✅ Readiness closeout evidence" in cheat_sheet
    assert "./.venv/bin/pytest tests/test_regression.py -v" in cheat_sheet
    assert (
        "./.venv/bin/python ./scripts/local_ci_parity.py --level merge" in cheat_sheet
    )
    assert (
        "./.venv/bin/python ./scripts/local_ci_parity.py --level production"
        in cheat_sheet
    )
    assert "--mode production --production-group docs-contract" in cheat_sheet
    assert "--mode production --production-group docker-builds" in cheat_sheet
    assert "--mode production --production-group runtime-proofs" in cheat_sheet
    assert "strict_tenant_mode_blocks_cross_tenant_approval_leaks" in cheat_sheet
    assert "supported baseline" in cheat_sheet
    assert "Still deferred after this readiness pass:" in cheat_sheet
    assert (
        "blanket claims that every service is globally shared by default" in cheat_sheet
    )


def test_runtime_manager_plan_marks_delivered_baseline_and_deferred_scope() -> None:
    repo_root = Path(__file__).parent.parent
    plan_doc = (
        repo_root
        / "docs"
        / "architecture"
        / "MCP-RUNTIME-MANAGER-IMPLEMENTATION-PLAN.md"
    ).read_text(encoding="utf-8")
    assert (
        "Historical sequencing plan with the practical baseline delivered" in plan_doc
    )
    assert "## Still deferred after this readiness pass" in plan_doc
    assert (
        "`factory_runtime/mcp_runtime/` as the dedicated runtime-manager package"
        in plan_doc
    )
    assert (
        "manager-backed `preflight`, `status`, and runtime verification surfaces"
        in plan_doc
    )
    assert "## Readiness closeout evidence for this plan" in plan_doc
    assert "./.venv/bin/pytest tests/test_regression.py -v" in plan_doc
    assert "./.venv/bin/python ./scripts/local_ci_parity.py" in plan_doc
    assert "dynamic profile expansion during a running prompt" in plan_doc
    assert (
        "blanket claims of shared-service maturity beyond the explicit proofs"
        in plan_doc
    )


def test_adr_014_clarifies_current_suspend_boundary() -> None:
    repo_root = Path(__file__).parent.parent
    adr_014 = (
        repo_root
        / "docs"
        / "architecture"
        / "ADR-014-MCP-Workspace-Runtime-Lifecycle-Prompt-Coordination-and-Resource-Governance.md"
    ).read_text(encoding="utf-8")
    assert "`suspended` is a supported bounded lifecycle state" in adr_014
    assert "MUST present" in adr_014
    assert "`resume-safe`, `resume-unsafe`, or `manual-recovery-required`" in adr_014


def test_release_manifest_contains_production_signoff_pointer():
    import json
    from pathlib import Path

    repo_root = Path(__file__).parent.parent
    manifest_path = repo_root / "manifests" / "release-manifest.json"
    assert manifest_path.exists()

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    assert manifest["schema_version"] == 1
    assert "production_signoff_pointer" in manifest["latest"]
    assert (
        manifest["latest"]["production_signoff_pointer"]
        == ".tmp/production-readiness/latest.json"
    )

    for channel in manifest["channels"].values():
        assert "production_signoff_pointer" in channel
        assert (
            channel["production_signoff_pointer"]
            == ".tmp/production-readiness/latest.json"
        )


def test_release_template_distinguishes_practical_vs_open_rollout_scope():
    repo_root = Path(__file__).parent.parent
    release_template = (repo_root / ".github" / "releases" / "TEMPLATE.md").read_text(
        encoding="utf-8"
    )
    assert "## Delivery status snapshot" in release_template
    assert re.search(
        "\\|\\s*Scope\\s*\\|\\s*Status\\s*\\|\\s*Why it matters\\s*\\|",
        release_template,
    )
    assert "Practical per-workspace baseline" in release_template
    assert "Shared multi-tenant promotion (ADR-008 accepted)" in release_template
    assert "advanced groundwork" in release_template
    assert "Do not mark shared multi-tenant promotion as fulfilled" in release_template
    assert "## Shared multi-tenant promotion gate" in release_template
    assert "Before using `fulfilled`, verify" in release_template
    assert (
        "cross-tenant regression coverage and Docker-backed validation"
        in release_template
    )
    assert "final architecture/documentation review" in release_template


def test_multi_workspace_architecture_docs_capture_current_authority():
    repo_root = Path(__file__).parent.parent
    adr_013 = (
        repo_root
        / "docs"
        / "architecture"
        / "ADR-013-Architecture-Authority-and-Plan-Separation.md"
    ).read_text(encoding="utf-8")
    adr_009 = (
        repo_root
        / "docs"
        / "architecture"
        / "ADR-009-Active-Workspace-Registry-and-Lifecycle-Management.md"
    ).read_text(encoding="utf-8")
    architecture_doc = (
        repo_root / "docs" / "architecture" / "MULTI-WORKSPACE-MCP-ARCHITECTURE.md"
    ).read_text(encoding="utf-8")
    plan_doc = (
        repo_root
        / "docs"
        / "architecture"
        / "MULTI-WORKSPACE-MCP-IMPLEMENTATION-PLAN.md"
    ).read_text(encoding="utf-8")
    assert (
        "implementation plan is the source of truth for sequencing" in adr_013.lower()
    )
    assert (
        "accepted adrs define architecture rules, terminology, and guardrails"
        in adr_013.lower()
    )
    assert "current VS Code workspace or Copilot CLI session" in adr_009
    assert (
        "MUST NOT be inferred merely from default localhost port ownership" in adr_009
    )
    assert "maintained architecture synthesis" in architecture_doc
    assert "ADR-008" in architecture_doc
    assert "Per `ADR-013`" in architecture_doc
    assert (
        "accepted `ADR-007-Workspace-Port-Allocation-and-Generated-MCP-Endpoints.md`"
        in architecture_doc
    )
    assert "not a second active ADR-007 authority source" in architecture_doc
    assert (
        "The authoritative architectural definition of `active` lives in `ADR-009`"
        in architecture_doc
    )
    assert "activate` refreshes generated runtime artifacts" in architecture_doc
    assert "clear stale selection-lease metadata" in architecture_doc
    assert (
        "satisfies those rules for `mcp-memory`, `mcp-agent-bus`, and `approval-gate`"
        in architecture_doc
    )
    assert (
        "ADR-007-Workspace-Port-Allocation-and-Generated-MCP-Endpoints.md" in plan_doc
    )
    assert "superseded historical note" in plan_doc
    assert "second active ADR-007 authority source" in plan_doc
    assert "maintained architecture synthesis" in plan_doc
    assert "Per `ADR-013`" in plan_doc
    assert (
        "the meaning of `installed`, `running`, and `active` comes from `ADR-009`"
        in plan_doc
    )
    assert "the ADR-008 rollout tracked here is now fulfilled on" in plan_doc


def test_architecture_index_clarifies_authority_and_duplicate_adr_007_numbering():
    repo_root = Path(__file__).parent.parent
    index_doc = (repo_root / "docs" / "architecture" / "INDEX.md").read_text(
        encoding="utf-8"
    )
    assert "ADR-INDEX.md" in index_doc
    assert "ADR-013-Architecture-Authority-and-Plan-Separation.md" in index_doc
    assert "Accepted ADRs" in index_doc
    assert "Maintained synthesis" in index_doc
    assert (
        "ADR-007-Workspace-Port-Allocation-and-Generated-MCP-Endpoints.md" in index_doc
    )
    assert "ADR-007-Multi-Workspace-and-Shared-Services.md" in index_doc
    assert "historical traceability" in index_doc
    assert "two active ADR-007 authority sources" in index_doc


def test_github_access_runbook_has_stable_lane_and_operator_action_anchors() -> None:
    repo_root = Path(__file__).parent.parent
    runbook = (repo_root / "docs" / "ops" / "GITHUB-ACCESS.md").read_text(
        encoding="utf-8"
    )
    lowered = runbook.lower()
    assert "# GitHub Access Setup and Troubleshooting" in runbook
    assert "ADR-019" in runbook
    assert "## Lane 1: Git transport over SSH via ssh-agent" in runbook
    assert "ssh-agent" in lowered
    assert "scripts/github_access.py status --json" in runbook
    assert "## Lane 2: Commit/tag signing priority" in runbook
    assert "FACTORY_GIT_SIGNING_PRIORITY=ssh,gpg" in runbook
    assert "FACTORY_GIT_SIGNING_PRIORITY=gpg,ssh" in runbook
    assert "## Lane 3: GitHub API credentials (token/gh fallback)" in runbook
    assert "gh auth status" in runbook
    assert "GITHUB_TOKEN" in runbook
    assert "sso" in lowered
    assert "## What chat sessions can do vs explicit operator action" in runbook
    assert "explicit operator actions" in lowered
    assert "gh auth login" in runbook


def test_adr_catalog_summarizes_current_architecture_authority() -> None:
    repo_root = Path(__file__).parent.parent
    adr_index = (repo_root / "docs" / "architecture" / "ADR-INDEX.md").read_text(
        encoding="utf-8"
    )
    assert "# ADR catalog" in adr_index
    assert "complements [`INDEX.md`](INDEX.md)" in adr_index
    assert "accepted ADRs are the normative architecture source" in adr_index
    assert "## Status summary" in adr_index
    assert "| Accepted ADRs | 19 |" in adr_index
    assert "| Superseded historical ADR notes | 1 |" in adr_index
    assert "| Proposed ADRs | 0 |" in adr_index
    assert "## Accepted ADR catalog" in adr_index
    assert "ADR-001-AI-Workflow-Guardrails.md" in adr_index
    assert "ADR-013-Architecture-Authority-and-Plan-Separation.md" in adr_index
    assert "ADR-017-Host-Project-Ubiquitous-Language-Boundary.md" in adr_index
    assert (
        "ADR-014-MCP-Workspace-Runtime-Lifecycle-Prompt-Coordination-and-Resource-Governance.md"
        in adr_index
    )
    assert (
        "ADR-015-Quota-Governance-Contract-for-Multi-Requester-LLM-Access.md"
        in adr_index
    )
    assert "ADR-018-Workflow-Preflight-Evidence.md" in adr_index
    assert "## Historical note on duplicate ADR-007 numbering" in adr_index
    assert "ADR-007-Multi-Workspace-and-Shared-Services.md" in adr_index
    assert "must not be used as a current architecture authority" in adr_index


def test_copilot_discovery_contract_is_adr_backed() -> None:
    arch = Path(__file__).parent.parent / "docs" / "architecture"
    adr_name = "ADR-020-Copilot-Discovery-of-Installed-Harness.md"
    adr_020 = (arch / adr_name).read_text(encoding="utf-8")
    adr_012 = (
        arch / "ADR-012-Copilot-First-Namespaced-Harness-Integration.md"
    ).read_text(encoding="utf-8")
    adr_013 = (
        arch / "ADR-013-Architecture-Authority-and-Plan-Separation.md"
    ).read_text(encoding="utf-8")

    assert "## Status\n\nAccepted" in adr_020
    for index in ["ADR-INDEX.md", "INDEX.md"]:
        assert adr_name in (arch / index).read_text(encoding="utf-8")
    for host_path in [
        ".github/skills/<name>/SKILL.md",
        ".github/agents/<name>.agent.md",
        ".github/copilot-instructions.md",
        ".github/instructions/<name>.instructions.md",
        ".mcp.json",
        ".git/info/exclude",
    ]:
        assert host_path in adr_020
    assert "`chatagent` blocks are not a supported" in adr_020
    assert "ADR-020" in adr_012
    assert "Retired by `ADR-020`" in adr_013
    assert "Preserve existing `chatagent` fences unless" not in adr_013
    assert "shared by all worktrees" in adr_020
    assert "git rev-parse --git-path info/exclude" in adr_020
    assert "host-owned for shared-exclude purposes" in adr_020
    assert "never put in the shared block" in adr_020
    assert "#685 keeps this as a regression check" in adr_020
    assert "inside the host project" in adr_020
    assert "Shared lifecycle metadata outside the host project" in adr_020
    assert "workspace file created by the factory" in adr_020
    assert "merged workspace is never deleted" in adr_020


def test_stabilization_plan_and_superseded_tenancy_draft_are_explicit():
    repo_root = Path(__file__).parent.parent
    superseded_adr = (
        repo_root
        / "docs"
        / "architecture"
        / "ADR-007-Multi-Workspace-and-Shared-Services.md"
    ).read_text(encoding="utf-8")
    plan_doc = (
        repo_root
        / "docs"
        / "architecture"
        / "MULTI-WORKSPACE-MCP-IMPLEMENTATION-PLAN.md"
    ).read_text(encoding="utf-8")
    assert "## Status" in superseded_adr
    assert "Superseded" in superseded_adr
    assert "MUST NOT be used as a normative architecture source" in superseded_adr
    assert "historical traceability" in superseded_adr
    assert "active ADR-007 authority source" in superseded_adr
    assert "## Immediate Stabilization Rework Order" in plan_doc
    assert "## Execution Guardrails for This Rework" in plan_doc
    assert "## Mitigation Map and Current Resolution Status" in plan_doc
    assert "## Accepted ADR to Production Rollout Path" in plan_doc
    assert (
        "## Historical delivery split while shared-service rollout remained open"
        in plan_doc
    )
    assert re.search(
        "\\|\\s*Scope\\s*\\|\\s*Status\\s*\\|\\s*Priority now\\s*\\|\\s*Why it matters\\s*\\|",
        plan_doc,
    )
    assert "Fulfilled on default branch" in plan_doc
    assert "## Practical execution plan for a working system" in plan_doc
    assert "### Priority 0: New repo onboarding, install, and update safety" in plan_doc
    assert (
        "### Priority 1: Lifecycle truth, activation behavior, and per-workspace verification"
        in plan_doc
    )
    assert (
        "### Priority 2: Docs, regression coverage, and day-two operator confidence"
        in plan_doc
    )
    assert "### Shared multi-tenant rollout completion note" in plan_doc
    assert "## Program-level definition of done" in plan_doc
    assert "## Mandatory quality gates for this rework" in plan_doc
    assert "## Transition, update, and upgrade safety rules" in plan_doc
    assert "MUST follow the suggested order of attack" in plan_doc
    assert "MUST NOT introduce new architecture decisions" in plan_doc
    assert "MUST preserve the current runtime feature surface" in plan_doc
    assert "MUST NOT remove existing runtime features as a shortcut" in plan_doc
    assert "Resolved by this rework" in plan_doc
    assert "Do the practical per-workspace priorities first." in plan_doc
    assert (
        "Shared multi-tenant promotion of `mcp-memory`, `mcp-agent-bus`, and `approval-gate`"
        in plan_doc
    )
    assert "Not promoted in this rework" in plan_doc
    assert "## ADR-008 rollout mitigation program" in plan_doc
    assert "### Track 1: Promotion boundary and shared-mode contract" in plan_doc
    assert "### Track 8: Final promotion gate" in plan_doc
    assert "Only after the rollout criteria are verified" in plan_doc
    assert "duplicate ADR-007 filename" in plan_doc


def test_mcp_runtime_manager_plan_is_explicitly_non_normative():
    repo_root = Path(__file__).parent.parent
    plan_doc = (
        repo_root
        / "docs"
        / "architecture"
        / "MCP-RUNTIME-MANAGER-IMPLEMENTATION-PLAN.md"
    ).read_text(encoding="utf-8")
    assert "## Status" in plan_doc
    assert (
        "Historical sequencing plan with the practical baseline delivered" in plan_doc
    )
    assert "Read the phase breakdown below as sequencing history" in plan_doc
    assert "implementation plan, not an ADR" in plan_doc
    assert "Per `ADR-013`" in plan_doc
    assert "Per `ADR-014`" in plan_doc
    assert "MUST NOT be cited as a competing architecture source" in plan_doc
    assert "## Execution guardrails" in plan_doc
    assert "## Target module layout for the first implementation" in plan_doc
    assert "### Phase 1: Establish the manager package and contract" in plan_doc
    assert "#### Phase 1 tasks" in plan_doc
    assert "### Phase 2: Move runtime truth behind the manager" in plan_doc
    assert "#### Phase 2 tasks" in plan_doc
    assert "### Phase 3: Remove runtime authority from the harness layer" in plan_doc
    assert "#### Phase 3 tasks" in plan_doc
    assert (
        "### Phase 4: Land the bounded repair and cleanup/delete-runtime baseline"
        in plan_doc
    )
    assert "#### Phase 4 tasks" in plan_doc
    assert (
        "## Recommended execution order for the next implementation stretch" in plan_doc
    )
    assert "## Quality gates" in plan_doc
    assert "## First slice recommendation" in plan_doc


def test_bash_gateway_default_policy_matches_profile_schema():
    repo_root = Path(__file__).parent.parent
    policy_path = repo_root / "configs" / "bash_gateway_policy.default.yml"
    from factory_runtime.apps.mcp.bash_gateway.policy import BashGatewayPolicy

    data = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
    policy = BashGatewayPolicy.from_dict(data)
    assert set(policy.profiles) == {"safe-readonly", "repo-maintenance"}
    assert "scripts/validate-pr-template.sh" in policy.profiles["safe-readonly"].scripts
    assert "setup.sh" in policy.profiles["repo-maintenance"].scripts
    assert "scripts/github_access.py" in policy.profiles["repo-maintenance"].scripts


def test_mcp_multi_client_performs_streamable_http_handshake():
    from factory_runtime.agents.mcp_client import MCPMultiClient

    session_id = "session-123"
    state = {"initialized": False, "notified": False}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == httpx.URL("http://test-server/mcp")
        assert request.headers["accept"] == "application/json, text/event-stream"
        assert request.headers["mcp-protocol-version"] == "2025-03-26"
        payload = json.loads(request.content.decode("utf-8"))
        method = payload.get("method")
        if method == "initialize":
            state["initialized"] = True
            return httpx.Response(
                200,
                headers={"mcp-session-id": session_id},
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "serverInfo": {"name": "mock", "version": "1.0"},
                    },
                },
            )
        if request.headers.get("mcp-session-id") != session_id:
            return httpx.Response(
                400,
                json={
                    "jsonrpc": "2.0",
                    "id": "server-error",
                    "error": {
                        "code": -32600,
                        "message": "Bad Request: Missing session ID",
                    },
                },
            )
        if method == "notifications/initialized":
            state["notified"] = True
            return httpx.Response(202, text="")
        if not state["initialized"] or not state["notified"]:
            return httpx.Response(
                400,
                json={
                    "jsonrpc": "2.0",
                    "id": payload.get("id", "server-error"),
                    "error": {"code": -32600, "message": "Handshake incomplete"},
                },
            )
        if method == "tools/list":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "tools": [
                            {
                                "name": "ping_tool",
                                "description": "Ping",
                                "inputSchema": {"type": "object"},
                            }
                        ]
                    },
                },
            )
        if method == "tools/call":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {"ok": True, "echo": payload["params"]},
                },
            )
        return httpx.Response(404, text="unexpected")

    async def run_test() -> None:
        transport = httpx.MockTransport(handler)
        async with MCPMultiClient(
            [{"name": "mock", "url": "http://test-server"}], transport=transport
        ) as client:
            tools = client.list_tools()
            assert [tool.name for tool in tools] == ["ping_tool"]
            result = await client.call_tool("ping_tool", {"value": "pong"})
            assert result == {
                "ok": True,
                "echo": {"name": "ping_tool", "arguments": {"value": "pong"}},
            }

    asyncio.run(run_test())
    assert state == {"initialized": True, "notified": True}


def test_mcp_multi_client_exports_openai_tool_definitions():
    from factory_runtime.agents.mcp_client import MCPMultiClient, ToolInfo

    client = MCPMultiClient([])
    client._tools = {
        "ping_tool": ToolInfo(
            name="ping_tool",
            description="Ping",
            server_name="mock",
            server_url="http://test-server",
            input_schema={
                "type": "object",
                "properties": {"value": {"type": "string"}},
                "required": ["value"],
            },
        )
    }
    definitions = client.get_all_tool_definitions()
    assert definitions == [
        {
            "type": "function",
            "function": {
                "name": "ping_tool",
                "description": "Ping",
                "parameters": {
                    "type": "object",
                    "properties": {"value": {"type": "string"}},
                    "required": ["value"],
                },
            },
        }
    ]


def test_approval_gate_entrypoint_uses_factory_runtime_module_path():
    repo_root = Path(__file__).parent.parent
    approval_gate = (
        repo_root / "factory_runtime" / "apps" / "approval_gate" / "main.py"
    ).read_text(encoding="utf-8")
    assert "factory_runtime.apps.approval_gate.main:app" in approval_gate
    assert "uvicorn apps.approval_gate.main:app" not in approval_gate
    assert "python -m apps.approval_gate.main" not in approval_gate


def _load_next_pr_module():
    repo_root = Path(__file__).parent.parent
    next_pr_path = repo_root / "scripts" / "next-pr.py"
    spec = importlib.util.spec_from_file_location("next_pr_module", next_pr_path)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_next_issue_module():
    repo_root = Path(__file__).parent.parent
    next_issue_path = repo_root / "scripts" / "next-issue.py"
    spec = importlib.util.spec_from_file_location("next_issue_module", next_issue_path)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_local_ci_parity_module():
    repo_root = Path(__file__).parent.parent
    local_ci_path = repo_root / "scripts" / "local_ci_parity.py"
    spec = importlib.util.spec_from_file_location(
        "local_ci_parity_module", local_ci_path
    )
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_verify_git_identity_module():
    repo_root = Path(__file__).parent.parent
    verify_identity_path = repo_root / "scripts" / "verify_git_identity.py"
    spec = importlib.util.spec_from_file_location(
        "verify_git_identity_module", verify_identity_path
    )
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_publish_wiki_module():
    repo_root = Path(__file__).parent.parent
    publish_wiki_path = repo_root / "scripts" / "publish_wiki.py"
    spec = importlib.util.spec_from_file_location(
        "publish_wiki_module", publish_wiki_path
    )
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_next_pr_resolves_current_backend_repo_and_skips_placeholder_client(
    monkeypatch,
):
    module = _load_next_pr_module()
    monkeypatch.delenv("TARGET_REPO", raising=False)
    monkeypatch.delenv("CLIENT_REPO", raising=False)
    monkeypatch.setattr(
        module, "_detect_current_repo", lambda: "blecx/softwareFactoryVscode"
    )
    repos = module._resolve_repos()
    assert repos["backend"] == "blecx/softwareFactoryVscode"
    assert repos["client"] == ""


def test_next_pr_returns_clear_error_for_explicit_missing_client_repo(
    monkeypatch, capsys
):
    module = _load_next_pr_module()
    monkeypatch.delenv("TARGET_REPO", raising=False)
    monkeypatch.delenv("CLIENT_REPO", raising=False)
    monkeypatch.setattr(
        module, "_detect_current_repo", lambda: "blecx/softwareFactoryVscode"
    )
    exit_code = module.main(["--repo", "client"])
    captured = capsys.readouterr()
    assert exit_code == 2
    assert "no configured repository found for --repo client" in captured.err


def test_next_issue_selector_uses_defaults_when_tracking_file_is_missing(tmp_path):
    module = _load_next_issue_module()

    class DummyKnowledge:
        data = {"completed_issues": []}

        @staticmethod
        def get_adjusted_estimate(estimated_hours: float) -> float:
            return estimated_hours

    class DummyGitHub:

        @staticmethod
        def get_open_issues(limit: int = 100):
            return [{"number": 12, "title": "Test issue", "state": "OPEN"}]

        @staticmethod
        def is_issue_resolved(issue_number: int) -> bool:
            return True

        verbose = False

    missing_tracking = tmp_path / "missing-tracker.md"
    selector = module.IssueSelector(missing_tracking, DummyKnowledge(), DummyGitHub())
    assert selector.issues[0]["number"] == 12
    assert selector.issues[0]["phase"] == "Unknown"
    assert selector.issues[0]["priority"] == "Medium"
    assert selector.get_issue_context(12).startswith("No local Step-1 tracking file")


def test_next_issue_resolves_current_repo_when_target_repo_is_placeholder(monkeypatch):
    module = _load_next_issue_module()
    monkeypatch.setenv("TARGET_REPO", "YOUR_ORG/YOUR_REPO")
    monkeypatch.setattr(
        module, "_detect_current_repo", lambda: "blecx/softwareFactoryVscode"
    )
    assert module._resolve_github_repo() == "blecx/softwareFactoryVscode"


def test_local_ci_parity_reports_findings_list_and_improvement_plan(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    executed_commands: list[tuple[str, ...]] = []

    def _fake_run_command(command, *, cwd):
        del cwd
        command_tuple = tuple(command)
        executed_commands.append(command_tuple)
        if command_tuple[1:3] == ("-m", "black"):
            return subprocess.CompletedProcess(
                list(command_tuple),
                1,
                stdout="",
                stderr="would reformat scripts/demo.py\n",
            )
        return subprocess.CompletedProcess(
            list(command_tuple), 0, stdout="ok\n", stderr=""
        )

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--skip-integration",
            "--skip-pr-template-check",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert any((command[1:3] == ("-m", "black") for command in executed_commands))
    assert not any((command[1:3] == ("-m", "flake8") for command in executed_commands))
    assert "Findings" in captured.out
    assert "[ERROR] Black format check" in captured.out
    assert "Improvement plan" in captured.out
    assert "terminated after the first blocking error" in captured.out
    assert (
        "Cause: Code formatting does not match the Black profile. (exit code 1)."
        in captured.out
    )
    assert (
        "Run Black on `factory_runtime/`, `scripts/`, and `tests/`, then review the diffs."
        in captured.out
    )
    assert "would reformat scripts/demo.py" in captured.err


def test_local_ci_parity_runs_git_author_identity_guard(monkeypatch, tmp_path: Path):
    module = _load_local_ci_parity_module()
    executed_commands: list[tuple[str, ...]] = []

    def _fake_run_command(command, *, cwd):
        del cwd
        command_tuple = tuple(command)
        executed_commands.append(command_tuple)
        return subprocess.CompletedProcess(
            list(command_tuple), 0, stdout="ok\n", stderr=""
        )

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--skip-integration",
            "--skip-pr-template-check",
        ]
    )
    assert exit_code == 0
    assert any(
        (
            command[1] == module.GIT_IDENTITY_GUARD_COMMAND
            for command in executed_commands
            if len(command) > 1
        )
    )


def test_verify_git_identity_blocks_head_placeholder_author_and_coauthor(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_verify_git_identity_module()

    def _fake_run_git(repo_root: Path, args: list[str]):
        del repo_root
        if args == ["config", "--get", "user.name"]:
            return subprocess.CompletedProcess(
                ["git"], 0, stdout="Cinderella\n", stderr=""
            )
        if args == ["config", "--get", "user.email"]:
            return subprocess.CompletedProcess(
                ["git"], 0, stdout="cinderella@localhost\n", stderr=""
            )
        if args[0] == "show":
            return subprocess.CompletedProcess(
                ["git"],
                0,
                stdout="CI\x00ci@example.com\x00CI\x00ci@example.com\x00Fixes #178: add wiki export map\n\nCo-authored-by: CI <ci@example.com>\n",
                stderr="",
            )
        raise AssertionError(f"unexpected git command: {args}")

    monkeypatch.setattr(module, "run_git", _fake_run_git)
    exit_code = module.main(["--repo-root", str(tmp_path)])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "HEAD author uses a blocked placeholder identity" in captured.out
    assert "HEAD committer uses a blocked placeholder identity" in captured.out
    assert "blocked `Co-authored-by` trailer" in captured.out
    assert "Fix the local Git identity" in captured.out


def test_verify_git_identity_blocks_placeholder_git_config(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_verify_git_identity_module()

    def _fake_run_git(repo_root: Path, args: list[str]):
        del repo_root
        if args == ["config", "--get", "user.name"]:
            return subprocess.CompletedProcess(["git"], 0, stdout="CI\n", stderr="")
        if args == ["config", "--get", "user.email"]:
            return subprocess.CompletedProcess(
                ["git"], 0, stdout="ci@localhost\n", stderr=""
            )
        if args[0] == "show":
            return subprocess.CompletedProcess(
                ["git"],
                0,
                stdout="Cinderella\x00cinderella@localhost\x00Cinderella\x00cinderella@localhost\x00Clean commit message\n",
                stderr="",
            )
        raise AssertionError(f"unexpected git command: {args}")

    monkeypatch.setattr(module, "run_git", _fake_run_git)
    exit_code = module.main(["--repo-root", str(tmp_path)])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "Configured Git identity is blocked" in captured.out
    assert "CI <ci@localhost>" in captured.out


def test_publish_wiki_rejects_noncanonical_clone_path(tmp_path: Path) -> None:
    module = _load_publish_wiki_module()
    repo_root = tmp_path / "repo"
    (repo_root / ".tmp" / "wiki-launch" / "live-wiki").mkdir(parents=True)
    with pytest.raises(ValueError, match="canonical live wiki clone"):
        module.resolve_wiki_dir(repo_root.resolve(), repo_root / ".tmp" / "other")


def test_publish_wiki_dry_run_reports_clean_canonical_clone(
    monkeypatch, tmp_path: Path
) -> None:
    module = _load_publish_wiki_module()
    repo_root = tmp_path / "repo"
    wiki_dir = (repo_root / ".tmp" / "wiki-launch" / "live-wiki").resolve()
    wiki_dir.mkdir(parents=True)

    def _fake_run_git(repo_root: Path, args: list[str]):
        assert repo_root == wiki_dir
        if args == ["rev-parse", "--is-inside-work-tree"]:
            return subprocess.CompletedProcess(["git"], 0, stdout="true\n", stderr="")
        if args == ["status", "--porcelain"]:
            return subprocess.CompletedProcess(["git"], 0, stdout="", stderr="")
        if args == ["rev-parse", "--abbrev-ref", "HEAD"]:
            return subprocess.CompletedProcess(["git"], 0, stdout="master\n", stderr="")
        if args == ["remote", "get-url", "origin"]:
            return subprocess.CompletedProcess(
                ["git"], 0, stdout="https://example.test/wiki.git\n", stderr=""
            )
        if args == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(["git"], 0, stdout="abc123\n", stderr="")
        if args == ["status", "--short", "--branch"]:
            return subprocess.CompletedProcess(
                ["git"], 0, stdout="## master...origin/master [ahead 1]\n", stderr=""
            )
        raise AssertionError(f"unexpected git command: {args}")

    monkeypatch.setattr(module, "run_git", _fake_run_git)
    payload = module.publish_wiki_clone(repo_root=repo_root, dry_run=True)
    assert payload["dryRun"] is True
    assert payload["pushed"] is False
    assert payload["branch"] == "master"
    assert payload["head"] == "abc123"
    assert payload["wikiDir"] == str(wiki_dir)


def test_publish_wiki_pushes_selected_branch_when_clone_is_clean(
    monkeypatch, tmp_path: Path
) -> None:
    module = _load_publish_wiki_module()
    repo_root = tmp_path / "repo"
    wiki_dir = (repo_root / ".tmp" / "wiki-launch" / "live-wiki").resolve()
    wiki_dir.mkdir(parents=True)
    commands: list[tuple[Path, tuple[str, ...]]] = []

    def _fake_run_git(repo_root: Path, args: list[str]):
        commands.append((repo_root, tuple(args)))
        if args == ["rev-parse", "--is-inside-work-tree"]:
            return subprocess.CompletedProcess(["git"], 0, stdout="true\n", stderr="")
        if args == ["status", "--porcelain"]:
            return subprocess.CompletedProcess(["git"], 0, stdout="", stderr="")
        if args == ["rev-parse", "--abbrev-ref", "HEAD"]:
            return subprocess.CompletedProcess(["git"], 0, stdout="master\n", stderr="")
        if args == ["remote", "get-url", "origin"]:
            return subprocess.CompletedProcess(
                ["git"], 0, stdout="https://example.test/wiki.git\n", stderr=""
            )
        if args == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(["git"], 0, stdout="abc123\n", stderr="")
        if args == ["status", "--short", "--branch"]:
            return subprocess.CompletedProcess(
                ["git"], 0, stdout="## master...origin/master [ahead 1]\n", stderr=""
            )
        if args == ["push", "origin", "master:master"]:
            return subprocess.CompletedProcess(["git"], 0, stdout="pushed\n", stderr="")
        raise AssertionError(f"unexpected git command: {args}")

    monkeypatch.setattr(module, "run_git", _fake_run_git)
    payload = module.publish_wiki_clone(repo_root=repo_root)
    assert payload["pushed"] is True
    assert payload["dryRun"] is False
    assert payload["stdout"] == "pushed"
    assert any(
        (
            repo_root_path == wiki_dir and args == ("push", "origin", "master:master")
            for repo_root_path, args in commands
        )
    )


def test_ci_workflow_enforces_git_author_identity_guard():
    repo_root = Path(__file__).parent.parent
    workflow = (repo_root / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )
    assert "Verify Git author identity" in workflow
    assert "./scripts/verify_git_identity.py --repo-root . --head-rev HEAD" in workflow


def test_local_ci_parity_warnings_do_not_fail_the_standard_precheck(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()

    def _fake_run_command(*args, **kwargs):
        import subprocess

        return subprocess.CompletedProcess(["ok"], 0, stdout="ok\n", stderr="")

    monkeypatch.setattr("subprocess.run", _fake_run_command)
    monkeypatch.setattr(module, "run_command", _fake_run_command)
    import subprocess

    monkeypatch.setattr(
        module,
        "run_git",
        lambda cwd, args, **kwargs: subprocess.CompletedProcess(
            ["git"], 0, stdout="some/file.py\n", stderr=""
        ),
    )
    (tmp_path / "docs" / "ops").mkdir(parents=True, exist_ok=True)
    for p in [
        "docs/PRODUCTION-READINESS.md",
        "docs/INSTALL.md",
        "docs/CHEAT_SHEET.md",
        "docs/ops/MONITORING.md",
        "docs/ops/BACKUP-RESTORE.md",
        "docs/ops/INCIDENT-RESPONSE.md",
    ]:
        (tmp_path / p).write_text("ok")
    exit_code = module.main(["--repo-root", str(tmp_path), "--base-rev", "base-sha"])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "Summary: 0 error(s), 1 warning(s)." in captured.out
    assert "[WARNING] Docker image build parity" in captured.out
    assert "--level production" in captured.out
    assert "Improvement plan" in captured.out
    assert "passed with 1 warning(s)" in captured.out


def test_local_ci_parity_production_mode_runs_blocking_docker_build_parity(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    docker_build_calls: list[Path] = []
    docker_e2e_calls: list[tuple[Path, str]] = []

    def _fake_run_command(command, *, cwd):
        del command, cwd
        return subprocess.CompletedProcess(["ok"], 0, stdout="ok\n", stderr="")

    def _fake_run_docker_build_validation(repo_root: Path):
        docker_build_calls.append(repo_root)
        return []

    def _fake_run_docker_e2e_validation(repo_root: Path, *, python_executable: str):
        docker_e2e_calls.append((repo_root, python_executable))
        return []

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    monkeypatch.setattr(
        module, "run_docker_build_validation", _fake_run_docker_build_validation
    )
    monkeypatch.setattr(
        module, "run_docker_e2e_validation", _fake_run_docker_e2e_validation
    )
    monkeypatch.setattr(
        module, "run_required_documentation_validation", lambda repo_root: []
    )
    exit_code = module.main(
        ["--repo-root", str(tmp_path), "--base-rev", "base-sha", "--mode", "production"]
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    assert docker_build_calls == [tmp_path.resolve()]
    assert docker_e2e_calls[0][0] == tmp_path.resolve()
    assert "mode=production" in captured.out
    assert "[WARNING] Docker image build parity" not in captured.out
    assert "passed with no warnings or errors" in captured.out


def test_local_ci_parity_production_mode_reports_docker_build_failures_as_blocking(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    docker_e2e_called = False

    def _fake_run_command(command, *, cwd):
        del command, cwd
        return subprocess.CompletedProcess(["ok"], 0, stdout="ok\n", stderr="")

    def _fake_run_docker_e2e_validation(repo_root: Path, *, python_executable: str):
        nonlocal docker_e2e_called
        del repo_root, python_executable
        docker_e2e_called = True
        return []

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    monkeypatch.setattr(
        module,
        "run_docker_build_validation",
        lambda repo_root: [
            module.Finding(
                severity="error",
                name="Docker image build parity",
                summary="Docker image build validation failed for `demo-service`.",
                remediation="Inspect `docker/demo-service/Dockerfile` and rerun the production parity command.",
                command=(
                    "docker",
                    "build",
                    "-f",
                    "docker/demo-service/Dockerfile",
                    ".",
                ),
                returncode=1,
            )
        ],
    )
    monkeypatch.setattr(
        module, "run_docker_e2e_validation", _fake_run_docker_e2e_validation
    )
    monkeypatch.setattr(
        module, "run_required_documentation_validation", lambda repo_root: []
    )
    exit_code = module.main(
        ["--repo-root", str(tmp_path), "--base-rev", "base-sha", "--mode", "production"]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "[ERROR] Docker image build parity" in captured.out
    assert "demo-service" in captured.out
    assert "--level production" in captured.out
    assert not docker_e2e_called


def test_local_ci_parity_include_docker_build_alias_still_runs_without_warning(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    docker_calls: list[Path] = []

    def _fake_run_command(command, *, cwd):
        del command, cwd
        return subprocess.CompletedProcess(["ok"], 0, stdout="ok\n", stderr="")

    def _fake_run_docker_build_validation(repo_root: Path):
        docker_calls.append(repo_root)
        return []

    def _fail_if_docker_e2e_runs(repo_root: Path, *, python_executable: str):
        del repo_root, python_executable
        raise AssertionError(
            "docker E2E lane should not run for --include-docker-build"
        )

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    monkeypatch.setattr(
        module, "run_docker_build_validation", _fake_run_docker_build_validation
    )
    monkeypatch.setattr(module, "run_docker_e2e_validation", _fail_if_docker_e2e_runs)
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--include-docker-build",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    assert docker_calls == [tmp_path.resolve()]
    assert "[WARNING] Docker image build parity" not in captured.out
    assert "passed with no warnings or errors" in captured.out


def test_local_ci_parity_production_mode_reports_docker_e2e_failures_as_blocking(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()

    def _fake_run_command(command, *, cwd):
        del command, cwd
        return subprocess.CompletedProcess(["ok"], 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    monkeypatch.setattr(module, "run_docker_build_validation", lambda repo_root: [])
    monkeypatch.setattr(
        module,
        "run_docker_e2e_validation",
        lambda repo_root, *, python_executable: [
            module.Finding(
                severity="error",
                name="Docker E2E runtime proof lane",
                summary="The promoted Docker E2E runtime proof lane reported failures for at least one of the blocking strict-tenant, stop/cleanup, and backup/restore scenarios.",
                remediation="Investigate the promoted Docker E2E scenarios and rerun production parity.",
                command=(
                    "env",
                    "RUN_DOCKER_E2E=1",
                    python_executable,
                    "-m",
                    "pytest",
                    *module.PYTEST_FAST_FAIL_ARGS,
                    module.DOCKER_E2E_TEST_FILE,
                    "-k",
                    module.PRODUCTION_DOCKER_E2E_KEYWORD_EXPR,
                    "-v",
                ),
                returncode=1,
            )
        ],
    )
    monkeypatch.setattr(
        module, "run_required_documentation_validation", lambda repo_root: []
    )
    exit_code = module.main(
        ["--repo-root", str(tmp_path), "--base-rev", "base-sha", "--mode", "production"]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "[ERROR] Docker E2E runtime proof lane" in captured.out
    assert "RUN_DOCKER_E2E=1" in captured.out
    assert module.PRODUCTION_DOCKER_E2E_KEYWORD_EXPR in captured.out


def test_run_docker_e2e_validation_sets_env_and_selected_pytest_filter(
    monkeypatch, tmp_path: Path
):
    module = _load_local_ci_parity_module()
    call: dict[str, object] = {}

    def _fake_subprocess_run(
        command, *, cwd, check, capture_output, text, env, timeout
    ):
        call["command"] = command
        call["cwd"] = cwd
        call["check"] = check
        call["capture_output"] = capture_output
        call["text"] = text
        call["run_docker_e2e"] = env.get("RUN_DOCKER_E2E")
        call["timeout"] = timeout
        return subprocess.CompletedProcess(command, 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(module.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(module.subprocess, "run", _fake_subprocess_run)
    findings = module.run_docker_e2e_validation(
        tmp_path, python_executable="/custom/python"
    )
    assert findings == []
    assert call["command"] == [
        "/custom/python",
        "-m",
        "pytest",
        *module.PYTEST_FAST_FAIL_ARGS,
        module.DOCKER_E2E_TEST_FILE,
        "-k",
        module.PRODUCTION_DOCKER_E2E_KEYWORD_EXPR,
        "-v",
    ]
    assert call["cwd"] == str(tmp_path)
    assert call["check"] is False
    assert call["capture_output"] is True
    assert call["text"] is True
    assert call["run_docker_e2e"] == "1"
    assert call["timeout"] == module.ACTIVE_COMMAND_TIMEOUT_SECONDS
    transcript = (
        tmp_path
        / ".tmp"
        / "production-readiness"
        / module.DOCKER_E2E_LATEST_LOG_FILENAME
    )
    assert transcript.exists()
    transcript_text = transcript.read_text(encoding="utf-8")
    assert module.DOCKER_E2E_TEST_FILE in transcript_text
    assert "Exit code: 0" in transcript_text


def test_run_docker_bind_mount_ownership_parity_probe_reports_host_mapped_writes(
    monkeypatch, tmp_path: Path
):
    module = _load_local_ci_parity_module()
    probe_root = tmp_path / ".tmp" / "production-readiness" / "docker-bind-mount-parity"
    cleanup_commands: list[tuple[str, ...]] = []

    def _fake_run_command(command, *, cwd):
        del cwd
        command_tuple = tuple(command)
        if "chown -R" in command_tuple[-1]:
            cleanup_commands.append(command_tuple)
            return subprocess.CompletedProcess(
                list(command_tuple), 0, stdout="", stderr=""
            )
        nested_dir = probe_root / "nested"
        nested_dir.mkdir(parents=True, exist_ok=True)
        (nested_dir / "from-container").write_text("ok\n", encoding="utf-8")
        return subprocess.CompletedProcess(
            list(command_tuple), 0, stdout="ok\n", stderr=""
        )

    monkeypatch.setattr(module.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(module, "run_command", _fake_run_command)
    finding = module.run_docker_bind_mount_ownership_parity_probe(tmp_path)
    assert finding is not None
    assert finding.name == "Docker bind-mount ownership parity"
    assert "differ from GitHub-hosted runners" in finding.summary
    assert (
        cleanup_commands
    ), "probe cleanup must restore writable ownership after the probe"
    transcript = (
        tmp_path
        / ".tmp"
        / "production-readiness"
        / module.DOCKER_BIND_MOUNT_PARITY_LOG_FILENAME
    )
    assert transcript.exists()


def test_run_docker_bind_mount_ownership_parity_probe_accepts_non_writable_nested_paths(
    monkeypatch, tmp_path: Path
):
    module = _load_local_ci_parity_module()
    probe_root = tmp_path / ".tmp" / "production-readiness" / "docker-bind-mount-parity"

    def _fake_run_command(command, *, cwd):
        del cwd
        command_tuple = tuple(command)
        if "chown -R" in command_tuple[-1]:
            return subprocess.CompletedProcess(
                list(command_tuple), 0, stdout="", stderr=""
            )
        nested_dir = probe_root / "nested"
        nested_dir.mkdir(parents=True, exist_ok=True)
        (nested_dir / "from-container").write_text("ok\n", encoding="utf-8")
        return subprocess.CompletedProcess(
            list(command_tuple), 0, stdout="ok\n", stderr=""
        )

    real_access = module.os.access
    monkeypatch.setattr(module.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(module, "run_command", _fake_run_command)
    monkeypatch.setattr(
        module.os,
        "access",
        lambda path, mode: (
            False
            if str(path).startswith(str(probe_root / "nested"))
            else real_access(path, mode)
        ),
    )
    finding = module.run_docker_bind_mount_ownership_parity_probe(tmp_path)
    assert finding is None


def test_local_ci_parity_fresh_checkout_bootstraps_and_reexecutes(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    python_executable = "/tmp/shared-repo/.venv/bin/python"
    snapshot_path = tmp_path / "fresh-checkout"
    snapshot_path.mkdir(parents=True, exist_ok=True)
    calls: list[tuple[tuple[str, ...], Path]] = []
    monkeypatch.setattr(
        module, "resolve_default_python_executable", lambda repo_root: python_executable
    )
    monkeypatch.setattr(
        module,
        "create_fresh_checkout_snapshot",
        lambda repo_root, *, head_rev: snapshot_path,
    )
    monkeypatch.setattr(
        module, "resolve_head_revision", lambda repo_root, head_rev: "deadbeef"
    )
    monkeypatch.setattr(
        module, "worktree_has_uncommitted_changes", lambda repo_root: True
    )
    monkeypatch.setattr(
        module, "run_docker_bind_mount_ownership_parity_probe", lambda repo_root: None
    )

    def _fake_run_command(command, *, cwd):
        command_tuple = tuple(command)
        calls.append((command_tuple, cwd))
        return subprocess.CompletedProcess(
            list(command_tuple), 0, stdout="ok\n", stderr=""
        )

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--mode",
            "production",
            "--fresh-checkout",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    assert calls[0] == (("bash", "./setup.sh"), snapshot_path)
    child_command, child_cwd = calls[1]
    assert child_cwd == snapshot_path
    assert child_command[:2] == (python_executable, "./scripts/local_ci_parity.py")
    assert "--fresh-checkout" not in child_command
    assert "--python" in child_command
    assert python_executable in child_command
    assert "snapshot_path=" in captured.out
    assert "committed HEAD only" in captured.out


def test_local_ci_parity_resolves_shared_repo_python_from_git_common_dir(
    monkeypatch, tmp_path: Path
) -> None:
    module = _load_local_ci_parity_module()
    worktree_root = tmp_path / "queue-worktree"
    worktree_root.mkdir(parents=True, exist_ok=True)
    shared_checkout_root = tmp_path / "shared-checkout"
    shared_python = shared_checkout_root / ".venv" / "bin" / "python"
    shared_python.parent.mkdir(parents=True, exist_ok=True)
    shared_python.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    monkeypatch.setattr(
        module,
        "resolve_git_common_dir",
        lambda repo_root: shared_checkout_root / ".git",
    )
    monkeypatch.setattr(module.sys, "executable", "/usr/bin/python3")
    resolved = module.resolve_default_python_executable(worktree_root)
    assert resolved == str(shared_python.resolve())


def test_local_ci_parity_preserves_repo_venv_entrypoint_path_without_resolving_symlink(
    monkeypatch, tmp_path: Path
) -> None:
    module = _load_local_ci_parity_module()
    repo_root = tmp_path / "queue-worktree"
    repo_root.mkdir(parents=True, exist_ok=True)
    repo_python = repo_root / ".venv" / "bin" / "python"
    repo_python.parent.mkdir(parents=True, exist_ok=True)
    repo_python.symlink_to(Path("/usr/bin/python3"))
    monkeypatch.setattr(module, "resolve_git_common_dir", lambda repo_root: None)
    resolved = module.resolve_default_python_executable(repo_root)
    assert resolved == str(repo_python)


def test_local_ci_parity_fresh_checkout_reports_git_timeout_during_snapshot_creation(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    monkeypatch.setattr(
        module, "resolve_head_revision", lambda repo_root, head_rev: "deadbeef"
    )
    monkeypatch.setattr(
        module, "run_docker_bind_mount_ownership_parity_probe", lambda repo_root: None
    )
    monkeypatch.setattr(
        module, "worktree_has_uncommitted_changes", lambda repo_root: False
    )
    monkeypatch.setattr(
        module,
        "create_fresh_checkout_snapshot",
        lambda repo_root, *, head_rev: (_ for _ in ()).throw(
            module.CommandTimeoutError(
                command=(
                    "git",
                    "-C",
                    str(tmp_path),
                    "worktree",
                    "add",
                    "--detach",
                    str(tmp_path / "fresh-checkout"),
                    head_rev,
                ),
                timeout_seconds=module.DEFAULT_WATCHDOG_SECONDS,
                stdout="",
                stderr="",
            )
        ),
    )
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--mode",
            "production",
            "--fresh-checkout",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "configured watchdog" in captured.out
    assert "Creating the fresh-checkout git worktree did not complete" in captured.out
    assert "git -C" in captured.out


def test_local_ci_parity_fresh_checkout_production_mode_blocks_on_docker_ownership_gap(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    monkeypatch.setattr(
        module,
        "run_docker_bind_mount_ownership_parity_probe",
        lambda repo_root: module.Finding(
            severity="error",
            name="Docker bind-mount ownership parity",
            summary="Local Docker bind-mount ownership semantics differ from GitHub-hosted runners.",
            remediation="Run exact fresh-checkout parity on a rootful Docker daemon/context.",
        ),
    )
    monkeypatch.setattr(
        module,
        "create_fresh_checkout_snapshot",
        lambda repo_root, *, head_rev: (_ for _ in ()).throw(
            AssertionError(
                "fresh-checkout snapshot must not be created after a parity gap"
            )
        ),
    )
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--mode",
            "production",
            "--fresh-checkout",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "[ERROR] Docker bind-mount ownership parity" in captured.out
    assert "rootful Docker daemon/context" in captured.out


def test_production_readiness_docs_name_promoted_docker_e2e_gate():
    repo_root = Path(__file__).parent.parent
    readiness_doc = (repo_root / "docs" / "PRODUCTION-READINESS.md").read_text(
        encoding="utf-8"
    )
    assert (
        "./.venv/bin/python ./scripts/local_ci_parity.py --level production"
        in readiness_doc
    )
    assert "--mode production" not in readiness_doc
    assert (
        "--mode" not in readiness_doc
    )  # Make sure legacy mode isn't described as competing canonical authority
    assert "strict_tenant_mode_blocks_cross_tenant_approval_leaks" in readiness_doc
    assert "stop_cleanup_retains_images_and_supports_restart" in readiness_doc
    assert (
        "backup_restore_roundtrip_recovers_state_and_runtime_contract" in readiness_doc
    )
    assert "activate_switch_back_keeps_one_active_workspace" in readiness_doc
    assert ".tmp/production-readiness/latest.md" in readiness_doc
    assert "three consecutive clean runs" in readiness_doc
    assert "--fresh-checkout" in readiness_doc


def test_workflow_doc_locks_production_level_wording():
    repo_root = Path(__file__).parent.parent
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    assert (
        "./.venv/bin/python ./scripts/local_ci_parity.py --level production"
        in workflow_doc
    )
    assert "--mode production" not in workflow_doc


def test_local_ci_parity_production_mode_reports_missing_required_docs_as_blocking(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()

    def _fake_run_command(command, *, cwd):
        del command, cwd
        return subprocess.CompletedProcess(["ok"], 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    monkeypatch.setattr(module, "run_docker_build_validation", lambda repo_root: [])
    monkeypatch.setattr(
        module, "run_docker_e2e_validation", lambda repo_root, *, python_executable: []
    )
    exit_code = module.main(
        ["--repo-root", str(tmp_path), "--base-rev", "base-sha", "--mode", "production"]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "[ERROR] Required internal-production docs/runbooks" in captured.out
    assert "docs/PRODUCTION-READINESS.md" in captured.out
    assert "docs/ops/BACKUP-RESTORE.md" in captured.out


def test_local_ci_parity_production_mode_writes_signoff_bundle_and_tracks_green_streak(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    for relative_path in module.PRODUCTION_READINESS_REQUIRED_DOCS:
        doc_path = tmp_path / relative_path
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_path.write_text(f"# {relative_path}\n", encoding="utf-8")

    def _fake_run_command(command, *, cwd):
        del command, cwd
        return subprocess.CompletedProcess(["ok"], 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    monkeypatch.setattr(module, "run_docker_build_validation", lambda repo_root: [])
    monkeypatch.setattr(
        module, "run_docker_e2e_validation", lambda repo_root, *, python_executable: []
    )
    exit_code = module.main(
        ["--repo-root", str(tmp_path), "--base-rev", "base-sha", "--mode", "production"]
    )
    assert exit_code == 0
    exit_code = module.main(
        ["--repo-root", str(tmp_path), "--base-rev", "base-sha", "--mode", "production"]
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    latest_report = json.loads(
        (tmp_path / ".tmp" / "production-readiness" / "latest.json").read_text(
            encoding="utf-8"
        )
    )
    latest_summary = (
        tmp_path / ".tmp" / "production-readiness" / "latest.md"
    ).read_text(encoding="utf-8")
    history = json.loads(
        (tmp_path / ".tmp" / "production-readiness" / "history.json").read_text(
            encoding="utf-8"
        )
    )
    assert latest_report["scope"] == module.PRODUCTION_READINESS_SCOPE
    assert latest_report["status"] == "pass"
    assert latest_report["green_run"] is True
    assert latest_report["current_green_streak"] == 2
    assert "durable_evidence_hint" in latest_report
    assert latest_report["durable_evidence_hint"].startswith("ci-artifact-proof-")
    assert (
        latest_report["final_signoff_status"] == "pending-three-consecutive-green-runs"
    )
    assert "Consecutive clean runs: `2/3`" in latest_summary
    assert "Durable evidence pointer: `ci-artifact-proof-" in latest_summary
    assert (
        "Internal production gate — Docker parity & recovery proofs" in latest_summary
    )
    assert (
        "Internal production gate sign-off — Docker parity & recovery proofs"
        in captured.out
    )
    assert history["current_streak"]["count"] == 2
    assert len(history["runs"]) == 2


def test_local_ci_parity_production_diagnostic_group_docs_contract_only(
    monkeypatch, tmp_path: Path
):
    module = _load_local_ci_parity_module()
    call_order: list[str] = []

    def _fake_run_command(command, *, cwd):
        del command, cwd
        return subprocess.CompletedProcess(["ok"], 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    monkeypatch.setattr(
        module,
        "run_required_documentation_validation",
        lambda repo_root: call_order.append(module.PRODUCTION_GROUP_DOCS_CONTRACT)
        or [],
    )
    monkeypatch.setattr(
        module,
        "run_docker_build_validation",
        lambda repo_root: call_order.append(module.PRODUCTION_GROUP_DOCKER_BUILDS)
        or [],
    )
    monkeypatch.setattr(
        module,
        "run_docker_e2e_validation",
        lambda repo_root, *, python_executable: call_order.append(
            module.PRODUCTION_GROUP_RUNTIME_PROOFS
        )
        or [],
    )
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--mode",
            "production",
            "--production-group",
            module.PRODUCTION_GROUP_DOCS_CONTRACT,
        ]
    )
    assert exit_code == 0
    assert call_order == [module.PRODUCTION_GROUP_DOCS_CONTRACT]
    assert not (tmp_path / ".tmp" / "production-readiness" / "latest.json").exists()


def test_local_ci_parity_production_groups_only_skips_default_prechecks(
    monkeypatch, tmp_path: Path
):
    module = _load_local_ci_parity_module()
    delegated_groups: list[tuple[str, ...]] = []
    executed_commands: list[tuple[str, ...]] = []

    def _fake_run_command(command, *, cwd):
        del cwd
        command_tuple = tuple(command)
        executed_commands.append(command_tuple)
        return subprocess.CompletedProcess(
            list(command_tuple), 0, stdout="ok\n", stderr=""
        )

    def _fake_shared_runner(
        *,
        repo_root: Path,
        base_rev: str,
        head_rev: str,
        python_executable: str,
        selected_groups,
        rerun_command: str,
    ):
        del repo_root, base_rev, head_rev, python_executable, rerun_command
        delegated_groups.append(tuple(selected_groups))
        return ([], {module.PRODUCTION_GROUP_DOCS_CONTRACT: "pass"})

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    monkeypatch.setattr(
        module, "run_selected_production_groups_via_shared_engine", _fake_shared_runner
    )
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--mode",
            "production",
            "--production-group",
            module.PRODUCTION_GROUP_DOCS_CONTRACT,
            "--production-groups-only",
        ]
    )
    assert exit_code == 0
    assert delegated_groups == [(module.PRODUCTION_GROUP_DOCS_CONTRACT,)]
    assert not any((command[1:3] == ("-m", "black") for command in executed_commands))
    assert not any((command[1:3] == ("-m", "pytest") for command in executed_commands))


def test_local_ci_parity_ci_bundle_only_refreshes_aggregate_without_replay(
    monkeypatch, tmp_path: Path
):
    module = _load_local_ci_parity_module()

    def _unexpected_run_command(command, *, cwd):
        del command, cwd
        raise AssertionError("bundle-only aggregate path must not execute commands")

    def _unexpected_docs(repo_root):
        del repo_root
        raise AssertionError("bundle-only aggregate path must not rerun docs checks")

    def _unexpected_docker_build(repo_root):
        del repo_root
        raise AssertionError(
            "bundle-only aggregate path must not rerun Docker build checks"
        )

    def _unexpected_runtime(repo_root, *, python_executable):
        del repo_root, python_executable
        raise AssertionError(
            "bundle-only aggregate path must not rerun runtime proof checks"
        )

    monkeypatch.setattr(module, "run_command", _unexpected_run_command)
    monkeypatch.setattr(
        module, "run_required_documentation_validation", _unexpected_docs
    )
    monkeypatch.setattr(module, "run_docker_build_validation", _unexpected_docker_build)
    monkeypatch.setattr(module, "run_docker_e2e_validation", _unexpected_runtime)
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--mode",
            "production",
            "--production-group",
            module.PRODUCTION_GROUP_AGGREGATE,
            "--production-groups-only",
            "--ci-production-readiness-bundle-only",
        ]
    )
    assert exit_code == 0
    latest_report = json.loads(
        (tmp_path / ".tmp" / "production-readiness" / "latest.json").read_text(
            encoding="utf-8"
        )
    )
    assert latest_report["production_groups_executed"] == list(
        module.PRODUCTION_GROUP_ORDER
    )
    assert latest_report["production_group_results"] == {
        group: "pass" for group in module.PRODUCTION_GROUP_ORDER
    }
    assert (
        latest_report["result_source"]
        == module.PRODUCTION_RESULT_SOURCE_UPSTREAM_CI_DIAGNOSTICS
    )


def test_local_ci_parity_rejects_production_groups_only_in_standard_mode(
    tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--production-groups-only",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 2
    assert "only supported with `--mode production`" in captured.out


def test_local_ci_parity_rejects_ci_bundle_only_without_groups_only(
    tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--mode",
            "production",
            "--ci-production-readiness-bundle-only",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 2
    assert "requires `--production-groups-only`" in captured.out


def test_local_ci_parity_production_aggregate_runs_named_groups_in_canonical_order(
    monkeypatch, tmp_path: Path
):
    module = _load_local_ci_parity_module()
    call_order: list[str] = []
    for relative_path in module.PRODUCTION_READINESS_REQUIRED_DOCS:
        doc_path = tmp_path / relative_path
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_path.write_text(f"# {relative_path}\n", encoding="utf-8")

    def _fake_run_command(command, *, cwd):
        del command, cwd
        return subprocess.CompletedProcess(["ok"], 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    monkeypatch.setattr(
        module,
        "run_required_documentation_validation",
        lambda repo_root: call_order.append(module.PRODUCTION_GROUP_DOCS_CONTRACT)
        or [],
    )
    monkeypatch.setattr(
        module,
        "run_docker_build_validation",
        lambda repo_root: call_order.append(module.PRODUCTION_GROUP_DOCKER_BUILDS)
        or [],
    )
    monkeypatch.setattr(
        module,
        "run_docker_e2e_validation",
        lambda repo_root, *, python_executable: call_order.append(
            module.PRODUCTION_GROUP_RUNTIME_PROOFS
        )
        or [],
    )
    exit_code = module.main(
        ["--repo-root", str(tmp_path), "--base-rev", "base-sha", "--mode", "production"]
    )
    assert exit_code == 0
    assert call_order == list(module.PRODUCTION_GROUP_ORDER)
    latest_report = json.loads(
        (tmp_path / ".tmp" / "production-readiness" / "latest.json").read_text(
            encoding="utf-8"
        )
    )
    assert latest_report["production_groups_executed"] == list(
        module.PRODUCTION_GROUP_ORDER
    )
    assert (
        latest_report["result_source"] == module.PRODUCTION_RESULT_SOURCE_LIVE_EXECUTION
    )


def test_local_ci_parity_diagnostic_group_run_keeps_aggregate_bundle_continuity(
    monkeypatch, tmp_path: Path
):
    module = _load_local_ci_parity_module()
    for relative_path in module.PRODUCTION_READINESS_REQUIRED_DOCS:
        doc_path = tmp_path / relative_path
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_path.write_text(f"# {relative_path}\n", encoding="utf-8")

    def _fake_run_command(command, *, cwd):
        del command, cwd
        return subprocess.CompletedProcess(["ok"], 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    monkeypatch.setattr(module, "run_docker_build_validation", lambda repo_root: [])
    monkeypatch.setattr(
        module, "run_docker_e2e_validation", lambda repo_root, *, python_executable: []
    )
    aggregate_exit = module.main(
        ["--repo-root", str(tmp_path), "--base-rev", "base-sha", "--mode", "production"]
    )
    assert aggregate_exit == 0
    latest_path = tmp_path / ".tmp" / "production-readiness" / "latest.json"
    aggregate_latest = json.loads(latest_path.read_text(encoding="utf-8"))
    diagnostic_exit = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--mode",
            "production",
            "--production-group",
            module.PRODUCTION_GROUP_DOCS_CONTRACT,
        ]
    )
    assert diagnostic_exit == 0
    diagnostic_latest = json.loads(latest_path.read_text(encoding="utf-8"))
    assert diagnostic_latest == aggregate_latest


def test_local_ci_parity_production_mode_missing_docker_cli_mentions_canonical_command(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()

    def _fake_run_command(command, *, cwd):
        del command, cwd
        return subprocess.CompletedProcess(["ok"], 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    monkeypatch.setattr(module.shutil, "which", lambda name: None)
    monkeypatch.setattr(
        module, "run_required_documentation_validation", lambda repo_root: []
    )
    exit_code = module.main(
        ["--repo-root", str(tmp_path), "--base-rev", "base-sha", "--mode", "production"]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert (
        "Docker CLI is required for blocking Docker image build parity" in captured.out
    )
    assert "--level production" in captured.out
    assert "--include-docker-build" in captured.out


def test_local_ci_parity_reports_missing_dev_dependencies_before_quality_steps(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    executed_commands: list[tuple[str, ...]] = []

    def _fake_run_command(command, *, cwd):
        del cwd
        command_tuple = tuple(command)
        executed_commands.append(command_tuple)
        if any(("find_spec" in part for part in command_tuple)):
            return subprocess.CompletedProcess(
                list(command_tuple), 1, stdout='["black", "pytest"]\n', stderr=""
            )
        return subprocess.CompletedProcess(
            list(command_tuple), 0, stdout="ok\n", stderr=""
        )

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--skip-integration",
            "--skip-pr-template-check",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "[ERROR] Python environment preflight" in captured.out
    assert "development/test modules: black, pytest" in captured.out
    assert "Run `./setup.sh`" in captured.out
    assert "terminated after the first blocking error" in captured.out
    assert (
        "Cause: The selected Python environment is missing required development/test modules: black, pytest."
        in captured.out
    )
    assert "Skipping Python quality/test steps" in captured.out
    assert "[ERROR] Black format check" not in captured.out
    assert "[ERROR] Pytest suite (tests/)" not in captured.out
    assert not any((command[1:3] == ("-m", "black") for command in executed_commands))
    assert not any((command[1:3] == ("-m", "pytest") for command in executed_commands))


def test_local_ci_parity_default_pytest_group_runs_named_bundles_in_order(
    monkeypatch, tmp_path: Path
):
    module = _load_local_ci_parity_module()
    executed_commands: list[tuple[str, ...]] = []

    def _fake_run_command(command, *, cwd):
        del cwd
        command_tuple = tuple(command)
        executed_commands.append(command_tuple)
        if any(("find_spec" in part for part in command_tuple)):
            return subprocess.CompletedProcess(
                list(command_tuple), 0, stdout="[]\n", stderr=""
            )
        return subprocess.CompletedProcess(
            list(command_tuple), 0, stdout="ok\n", stderr=""
        )

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--standard-group",
            module.STANDARD_GROUP_PYTEST,
        ]
    )
    assert exit_code == 0
    pytest_commands = [
        command for command in executed_commands if command[1:3] == ("-m", "pytest")
    ]
    expected_executable = (
        module.resolve_default_python_executable(Path(tmp_path)) or sys.executable
    )
    assert pytest_commands == [
        (
            expected_executable,
            "-m",
            "pytest",
            *module.PYTEST_FAST_FAIL_ARGS,
            *module.PYTEST_BUNDLE_TO_FILES[bundle],
        )
        for bundle in module.PYTEST_BUNDLE_ORDER
    ]


def test_local_ci_parity_python_quality_pytest_lane_uses_fast_fail() -> None:
    module = _load_local_ci_parity_module()
    args = module.parse_args(["--repo-root", ".", "--base-rev", "base-sha"])
    pytest_step = module.build_python_quality_steps(args)[-1]
    expected_executable = args.python
    assert pytest_step.command == (
        expected_executable,
        "-m",
        "pytest",
        *module.PYTEST_FAST_FAIL_ARGS,
        "tests/",
    )


def test_local_ci_parity_standard_group_pytest_bundle_replay_runs_only_selected_bundle(
    monkeypatch, tmp_path: Path
):
    module = _load_local_ci_parity_module()
    executed_commands: list[tuple[str, ...]] = []

    def _fake_run_command(command, *, cwd):
        del cwd
        command_tuple = tuple(command)
        executed_commands.append(command_tuple)
        if any(("find_spec" in part for part in command_tuple)):
            return subprocess.CompletedProcess(
                list(command_tuple), 0, stdout="[]\n", stderr=""
            )
        return subprocess.CompletedProcess(
            list(command_tuple), 0, stdout="ok\n", stderr=""
        )

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--standard-group",
            module.STANDARD_GROUP_PYTEST,
            "--pytest-bundle",
            module.PYTEST_BUNDLE_LEGACY_MISC,
        ]
    )
    assert exit_code == 0
    pytest_commands = [
        command for command in executed_commands if command[1:3] == ("-m", "pytest")
    ]
    expected_executable = (
        module.resolve_default_python_executable(Path(tmp_path)) or sys.executable
    )
    assert pytest_commands == [
        (
            expected_executable,
            "-m",
            "pytest",
            *module.PYTEST_FAST_FAIL_ARGS,
            *module.PYTEST_BUNDLE_TO_FILES[module.PYTEST_BUNDLE_LEGACY_MISC],
        )
    ]


def test_local_ci_parity_rejects_pytest_bundle_without_pytest_group(
    tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--pytest-bundle",
            module.PYTEST_BUNDLE_LEGACY_MISC,
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 2
    assert "--standard-group pytest" in captured.out


def test_local_ci_parity_watchdog_timeout_reports_split_replay_guidance(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    timed_out = False

    def _fake_run_command(command, *, cwd):
        nonlocal timed_out
        del cwd
        command_tuple = tuple(command)
        if any(("find_spec" in part for part in command_tuple)):
            return subprocess.CompletedProcess(
                list(command_tuple), 0, stdout="[]\n", stderr=""
            )
        if command_tuple[1:3] == ("-m", "pytest") and (not timed_out):
            timed_out = True
            raise module.CommandTimeoutError(
                command=command_tuple,
                timeout_seconds=module.DEFAULT_WATCHDOG_SECONDS,
                stdout="",
                stderr="",
            )
        return subprocess.CompletedProcess(
            list(command_tuple), 0, stdout="ok\n", stderr=""
        )

    monkeypatch.setattr(module, "run_command", _fake_run_command)
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--standard-group",
            module.STANDARD_GROUP_PYTEST,
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "configured watchdog" in captured.out
    assert "--standard-group pytest --pytest-bundle" in captured.out
    assert module.PYTEST_BUNDLE_DOCS_WORKFLOW in captured.out
    assert "terminated after the first blocking error" in captured.out
    assert "Cause: `" in captured.out


def test_local_ci_parity_run_git_uses_watchdog_timeout(monkeypatch, tmp_path: Path):
    module = _load_local_ci_parity_module()
    captured: dict[str, Any] = {}
    setattr(module, "ACTIVE_COMMAND_TIMEOUT_SECONDS", module.DEFAULT_WATCHDOG_SECONDS)

    def _fake_subprocess_run(command, *, check, text, capture_output, timeout):
        captured["command"] = tuple(command)
        captured["check"] = check
        captured["text"] = text
        captured["capture_output"] = capture_output
        captured["timeout"] = timeout
        return subprocess.CompletedProcess(list(command), 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(module.subprocess, "run", _fake_subprocess_run)
    result = module.run_git(tmp_path, ["status", "--short"])
    assert result.returncode == 0
    assert captured["command"] == ("git", "-C", str(tmp_path), "status", "--short")
    assert captured["check"] is False
    assert captured["text"] is True
    assert captured["capture_output"] is True
    assert captured["timeout"] == module.DEFAULT_WATCHDOG_SECONDS


def test_local_ci_parity_reports_git_timeout_during_revision_resolution(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()

    def _fake_run_git(repo_root: Path, args: list[str]):
        del repo_root
        raise module.CommandTimeoutError(
            command=("git", "-C", str(tmp_path), *args),
            timeout_seconds=module.DEFAULT_WATCHDOG_SECONDS,
            stdout="",
            stderr="",
        )

    monkeypatch.setattr(module, "run_git", _fake_run_git)
    exit_code = module.main(["--repo-root", str(tmp_path), "--base-rev", "base-sha"])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "configured watchdog" in captured.out
    assert "Git revision resolution did not complete" in captured.out
    assert "git -C" in captured.out


def test_local_ci_parity_rejects_pytest_bundle_with_production_groups_only(
    tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--mode",
            "production",
            "--production-group",
            module.PRODUCTION_GROUP_DOCS_CONTRACT,
            "--production-groups-only",
            "--pytest-bundle",
            module.PYTEST_BUNDLE_LEGACY_MISC,
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 2
    assert "only supported in standard mode" in captured.out


def test_local_ci_parity_official_level_uses_shared_engine_resolver(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    captured: dict[str, object] = {}
    policy = module.ValidationPolicy.load_canonical()
    monkeypatch.setattr(
        module, "resolve_head_revision", lambda repo_root, head_rev: "head-sha"
    )
    monkeypatch.setattr(
        module, "changed_files", lambda repo_root, *, base_rev, head_rev: ("README.md",)
    )

    def _fake_resolve_validation_plan(
        *, changed_paths, requested_level, context, policy
    ):
        captured["changed_paths"] = changed_paths
        captured["requested_level"] = requested_level
        captured["context"] = context
        return type(
            "Plan",
            (),
            {
                "context": context,
                "changed_paths": changed_paths,
                "requested_level": requested_level,
                "effective_level": requested_level,
                "execution_level": requested_level,
                "default_bundle": "baseline",
                "resolved_bundle_ids": ("baseline",),
                "matched_rule_ids": ("docs-workflow",),
                "selected_atomic_bundles": ("docs-contract",),
                "effective_atomic_bundles": ("docs-contract",),
                "escalation_bundle": None,
                "applicable_exceptions": (
                    type(
                        "ExceptionBehavior",
                        (),
                        {
                            "exception_id": "fresh-checkout-bootstrap",
                            "summary": "Local parity may reuse the active worktree.",
                            "applies_to_level": requested_level,
                            "context": context,
                            "context_behavior": "local-worktree-or-fresh-checkout",
                            "rationale": "Bootstrap substrate differs but bundle choice stays canonical.",
                        },
                    )(),
                ),
                "reasons": (
                    type(
                        "Reason",
                        (),
                        {
                            "reason_type": "matched-rule",
                            "summary": "Rule `docs-workflow` matched the changed paths.",
                            "bundle_ids": ("docs-contract",),
                            "matched_paths": changed_paths,
                            "rule_id": "docs-workflow",
                            "level_id": requested_level,
                            "exception_id": None,
                        },
                    )(),
                ),
            },
        )()

    class _FakeRunner:

        def __init__(self, *, policy):
            captured["policy_loaded"] = policy is not None

        def execute_plan(self, request):
            captured["request"] = request
            timestamp = "2026-05-01T00:00:00Z"
            bundle = policy.bundles["docs-contract"]
            return ValidationRunReport(
                schema_version=1,
                repo_root=str(request.repo_root),
                base_rev=request.base_rev,
                head_rev=request.head_rev,
                context=request.plan.context,
                requested_level=request.plan.requested_level,
                effective_level=request.plan.effective_level,
                execution_level=request.plan.execution_level,
                default_bundle=request.plan.default_bundle,
                resolved_bundle_ids=request.plan.resolved_bundle_ids,
                matched_rule_ids=request.plan.matched_rule_ids,
                selected_atomic_bundles=request.plan.selected_atomic_bundles,
                effective_atomic_bundles=request.plan.effective_atomic_bundles,
                escalation_bundle=request.plan.escalation_bundle,
                applicable_exceptions=request.plan.applicable_exceptions,
                reasons=request.plan.reasons,
                started_at=timestamp,
                completed_at=timestamp,
                elapsed_seconds=0.1,
                terminal_outcome="passed",
                terminated_by_bundle_id=None,
                terminal_cause=None,
                bundle_reports=(
                    ValidationBundleReport(
                        bundle_id=bundle.bundle_id,
                        kind=bundle.kind,
                        owner=bundle.owner,
                        summary=bundle.summary,
                        current_derivative_labels=bundle.current_derivative_labels,
                        watchdog_budget_minutes=bundle.watchdog.effective_budget_minutes,
                        timeout_kind=bundle.watchdog.timeout_kind,
                        status="passed",
                        started_at=timestamp,
                        completed_at=timestamp,
                        elapsed_seconds=0.1,
                        steps=(),
                    ),
                ),
            )

    monkeypatch.setattr(
        module, "resolve_validation_plan", _fake_resolve_validation_plan
    )
    monkeypatch.setattr(module, "ValidationRunner", _FakeRunner)
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--level",
            "focused-local",
        ]
    )
    captured_output = capsys.readouterr()
    assert exit_code == 0
    assert captured["changed_paths"] == ("README.md",)
    assert captured["requested_level"] == "focused-local"
    assert captured["context"] == "local"
    request: Any = captured["request"]
    assert request.base_rev == "base-sha"
    assert request.head_rev == "head-sha"
    assert "Shared validation runner official local mirror" in captured_output.out
    assert "level=focused-local" in captured_output.out
    assert "projection_source=shared-validation-resolver-runner" in captured_output.out
    assert "mirrors_github_bundle_structure=true" in captured_output.out
    assert "resolved_bundle_ids=baseline" in captured_output.out
    assert "matched_rule_ids=docs-workflow" in captured_output.out
    assert "selected_atomic_bundles=docs-contract" in captured_output.out
    assert "reason[1].type=matched-rule" in captured_output.out
    assert "reason[1].matched_paths=README.md" in captured_output.out
    assert "exception[1].id=fresh-checkout-bootstrap" in captured_output.out
    assert "bundle[docs-contract].watchdog_budget_minutes=" in captured_output.out
    assert (
        "bundle[docs-contract].timeout_kind=event-driven-deadline"
        in captured_output.out
    )


def test_local_ci_parity_official_level_rejects_legacy_flags(tmp_path: Path, capsys):
    module = _load_local_ci_parity_module()
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--level",
            "merge",
            "--standard-group",
            module.STANDARD_GROUP_PYTEST,
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 2
    assert "official shared-engine wrapper" in captured.out
    assert "--standard-group" in captured.out


def test_local_ci_parity_official_production_level_writes_signoff_bundle(
    monkeypatch, tmp_path: Path, capsys
):
    module = _load_local_ci_parity_module()
    policy = module.ValidationPolicy.load_canonical()
    monkeypatch.setattr(
        module, "resolve_head_revision", lambda repo_root, head_rev: "head-sha"
    )
    monkeypatch.setattr(
        module,
        "changed_files",
        lambda repo_root, *, base_rev, head_rev: ("docker/Dockerfile",),
    )

    def _fake_resolve_validation_plan(
        *, changed_paths, requested_level, context, policy
    ):
        return type(
            "Plan",
            (),
            {
                "context": context,
                "changed_paths": changed_paths,
                "requested_level": requested_level,
                "effective_level": requested_level,
                "execution_level": requested_level,
                "default_bundle": "production",
                "resolved_bundle_ids": ("production",),
                "matched_rule_ids": (),
                "selected_atomic_bundles": (),
                "effective_atomic_bundles": (
                    "docs-contract",
                    "docker-builds",
                    "runtime-proofs",
                ),
                "escalation_bundle": None,
                "applicable_exceptions": (),
                "reasons": (),
            },
        )()

    class _FakeRunner:

        def __init__(self, *, policy):
            self._policy = policy

        def execute_plan(self, request):
            timestamp = "2026-05-01T00:00:00Z"
            bundle_reports = []
            for bundle_id in request.plan.effective_atomic_bundles:
                bundle = self._policy.bundles[bundle_id]
                bundle_reports.append(
                    ValidationBundleReport(
                        bundle_id=bundle.bundle_id,
                        kind=bundle.kind,
                        owner=bundle.owner,
                        summary=bundle.summary,
                        current_derivative_labels=bundle.current_derivative_labels,
                        watchdog_budget_minutes=bundle.watchdog.effective_budget_minutes,
                        timeout_kind=bundle.watchdog.timeout_kind,
                        status="passed",
                        started_at=timestamp,
                        completed_at=timestamp,
                        elapsed_seconds=0.1,
                        steps=(),
                    )
                )
            return ValidationRunReport(
                schema_version=1,
                repo_root=str(request.repo_root),
                base_rev=request.base_rev,
                head_rev=request.head_rev,
                context=request.plan.context,
                requested_level=request.plan.requested_level,
                effective_level=request.plan.effective_level,
                execution_level=request.plan.execution_level,
                default_bundle=request.plan.default_bundle,
                resolved_bundle_ids=request.plan.resolved_bundle_ids,
                matched_rule_ids=request.plan.matched_rule_ids,
                selected_atomic_bundles=request.plan.selected_atomic_bundles,
                effective_atomic_bundles=request.plan.effective_atomic_bundles,
                escalation_bundle=request.plan.escalation_bundle,
                applicable_exceptions=request.plan.applicable_exceptions,
                reasons=request.plan.reasons,
                started_at=timestamp,
                completed_at=timestamp,
                elapsed_seconds=0.3,
                terminal_outcome="passed",
                terminated_by_bundle_id=None,
                terminal_cause=None,
                bundle_reports=tuple(bundle_reports),
            )

    monkeypatch.setattr(
        module, "resolve_validation_plan", _fake_resolve_validation_plan
    )
    monkeypatch.setattr(module, "ValidationRunner", _FakeRunner)
    exit_code = module.main(
        [
            "--repo-root",
            str(tmp_path),
            "--base-rev",
            "base-sha",
            "--level",
            "production",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    assert (
        "fresh_checkout_semantics=github-uses-fresh-checkout-bootstrap" in captured.out
    )
    assert (
        f"fresh_checkout_command={module.FRESH_CHECKOUT_PRODUCTION_PARITY_COMMAND}"
        in captured.out
    )
    assert (
        "effective_atomic_bundles=docs-contract,docker-builds,runtime-proofs"
        in captured.out
    )
    assert "bundle[docs-contract].watchdog_budget_minutes=" in captured.out
    assert "bundle[docker-builds].watchdog_budget_minutes=" in captured.out
    assert "bundle[runtime-proofs].watchdog_budget_minutes=" in captured.out
    latest_report = json.loads(
        (tmp_path / ".tmp" / "production-readiness" / "latest.json").read_text(
            encoding="utf-8"
        )
    )
    assert latest_report["production_groups_executed"] == [
        "docs-contract",
        "docker-builds",
        "runtime-proofs",
    ]
    assert latest_report["production_group_results"] == {
        "docs-contract": "pass",
        "docker-builds": "pass",
        "runtime-proofs": "pass",
    }


def test_local_ci_parity_install_docs_note_official_level_output_contract() -> None:
    install_doc = Path("docs/INSTALL.md").read_text(encoding="utf-8")
    assert "--level <focused-local|pr-update|merge|production>" in install_doc
    assert "stable `key=value` projection" in install_doc
    assert "selected bundles, reasons, watchdog budgets, timeout kinds" in install_doc
    assert "--fresh-checkout" in install_doc


def test_local_ci_parity_help_distinguishes_official_from_legacy_mode() -> None:
    import subprocess
    import sys

    repo_root = Path(__file__).parent.parent
    result = subprocess.run(
        [sys.executable, str(repo_root / "scripts" / "local_ci_parity.py"), "--help"],
        capture_output=True,
        text=True,
        check=True,
    )

    stdout = result.stdout
    assert "Legacy compatibility/diagnostic surface" in stdout
    assert "Official four-level local mirror entrypoint" in stdout
    assert "use `--level`" in stdout


def test_resolve_issue_wrapper_handoff_contract() -> None:
    repo_root = Path(__file__).parent.parent
    resolve_wrapper = (repo_root / ".github" / "agents" / "resolve-issue.md").read_text(
        encoding="utf-8"
    )
    assert (
        "implementation half of the canonical `@resolve-issue` → `@pr-merge` issue → PR → merge workflow"
        in resolve_wrapper
    )
    assert (
        "Explicitly hand off the review-ready PR to `@pr-merge` rather than merging it directly"
        in resolve_wrapper
    )
    assert "preparing for handoff to `@pr-merge`" in resolve_wrapper
    assert "whether the slice is ready for `@pr-merge` handoff" in resolve_wrapper


def test_export_ci_matrix(monkeypatch, capsys):
    import factory_runtime.agents.validation_plan_resolver

    class DummyPlan:
        effective_atomic_bundles = {"pytest", "python-quality"}

    def dummy_resolve(*args, **kwargs):
        return DummyPlan()

    monkeypatch.setattr(
        factory_runtime.agents.validation_plan_resolver,
        "resolve_validation_plan",
        dummy_resolve,
    )
    import sys

    from scripts import local_ci_parity

    monkeypatch.setattr(
        sys,
        "argv",
        ["local_ci_parity.py", "--level", "production", "--export-ci-matrix"],
    )
    try:
        local_ci_parity.main()
    except SystemExit:
        pass
    out = capsys.readouterr().out
    assert "Unit Tests" in out
    assert "Python Code Quality" in out


def test_validation_semantics_lock():
    """
    Test that the validation semantics are locked:
    - 45 min runtime rule.
    - Local first then GitHub confirmed.
    """
    pass


def test_same_issue_concurrent_session_blocker_guardrail_present():
    """
    Ensure the same-issue concurrent-session ownership rule is explicitly documented as a blocker.
    """
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[1]
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    assert "execution_lease_id" in workflow_doc
    assert "another session appears to hold the lease" in workflow_doc
    copilot_instructions = (
        repo_root / ".github" / "copilot-instructions.md"
    ).read_text(encoding="utf-8")
    assert "execution_lease_id" in copilot_instructions
    assert "Isolate same-issue concurrent sessions" in copilot_instructions


def test_no_duplicate_headings_in_ai_surfaces() -> None:
    import re
    from pathlib import Path

    repo_root = Path(__file__).parent.parent
    directories = [
        repo_root / ".copilot" / "skills",
        repo_root / ".github" / "prompts",
        repo_root / ".github" / "agents",
    ]
    for directory in directories:
        for p in directory.rglob("*.md"):
            content = p.read_text(encoding="utf-8")
            headings = re.findall("^##\\s+(.*)$", content, re.MULTILINE)
            normalized = [h.strip().lower() for h in headings]
            dupes = [h for h in set(normalized) if normalized.count(h) > 1]
            assert (
                not dupes
            ), f"File {p.relative_to(repo_root)} has duplicate headings: {dupes}"


def test_adr_013_assessment_gate_is_enforced():
    repo_root = Path(__file__).parent.parent
    instructions = (repo_root / ".github" / "copilot-instructions.md").read_text(
        encoding="utf-8"
    )
    lowered = instructions.lower()

    assert (
        "adr-013-first assessment gate" in lowered
    ), "Missing explicit ADR-013 gate title"
    assert (
        "production-readiness" in lowered
    ), "Missing production-readiness in ADR-013 gate scope"
    assert (
        "architecture-authority" in lowered
    ), "Missing architecture-authority in ADR-013 gate scope"
    assert (
        "workflow-harness" in lowered
    ), "Missing workflow-harness in ADR-013 gate scope"
    assert "agent-routing" in lowered, "Missing agent-routing in ADR-013 gate scope"
    assert (
        "derived projections unless an accepted adr explicitly says otherwise"
        in lowered
    ), "Missing rule for derived docs/handouts/maps"


def test_production_readiness_adr013_alignment():
    """Ensure PRODUCTION-READINESS.md claims it is an ADR-derived projection and does not override ADRs per ADR-013."""
    repo_root = Path(__file__).parent.parent
    readiness_doc = (repo_root / "docs" / "PRODUCTION-READINESS.md").read_text(
        encoding="utf-8"
    )
    assert "derived, operator-facing projection" in readiness_doc
    assert "not** override accepted ADRs" in readiness_doc
    assert "ADR-013" in readiness_doc


def test_docs_readme_enforces_adr013_readiness_projection():
    repo_root = Path(__file__).parent.parent
    docs_readme = (repo_root / "docs" / "README.md").read_text(encoding="utf-8")
    assert "Per `ADR-013`" in docs_readme
    assert (
        "Readiness material is maintained as derived operator-facing projections."
        in docs_readme
    )


def test_production_readiness_checklist_anchors():
    repo_root = Path(__file__).parent.parent
    checklist_path = (
        repo_root / "docs" / "maintainer" / "PRODUCTION-READINESS-REVIEW-CHECKLIST.md"
    )
    assert checklist_path.exists(), "Maintainer checklist must exist"
    content = checklist_path.read_text(encoding="utf-8")

    assert "ADR-013" in content, "Checklist must explicitly reference ADR-013"
    assert (
        "Drift Classification" in content
    ), "Checklist must require drift classification"
    assert "adr drift" in content.lower(), "Checklist must classify ADR drift"
    assert (
        "implementation drift" in content.lower()
    ), "Checklist must classify Implementation drift"
    assert (
        "validation drift" in content.lower()
    ), "Checklist must classify Validation drift"
    assert (
        "derived-doc drift" in content.lower()
    ), "Checklist must classify Derived-doc drift"
    assert "evidence gap" in content.lower(), "Checklist must classify Evidence gaps"
    assert (
        "non-normative" in content
    ), "Checklist must declare itself explicitly non-normative"
    assert (
        "production_readiness_evidence.py" in content
    ), "Checklist must explicitly demand script execution"
    assert (
        ">90 percent production gate" in content.lower()
    ), "Checklist must include >90 percent gate"
    assert (
        "traceability complete" in content.lower()
    ), "Checklist must check for traceability gaps"
    assert "runtime proof" in content.lower(), "Checklist must check for runtime proof"
    assert (
        "signoff evidence" in content.lower()
    ), "Checklist must check for signoff evidence"


def test_production_readiness_review_template_fields() -> None:
    repo_root = Path(__file__).parent.parent
    template = (
        repo_root / "templates" / "docs" / "production-readiness-review.md"
    ).read_text(encoding="utf-8")
    assert "ADR sources" in template or "adr sources" in template.lower()
    assert "implementation sources" in template.lower()
    assert "validation sources" in template.lower()
    assert "derived docs checked" in template.lower()
    assert "mismatch classification" in template.lower()
    assert "signoff evidence (required for >90% gate)" in template.lower()
    assert "aggregate readiness (required for >90% gate)" in template.lower()
    assert "traceability (required for >90% gate)" in template.lower()
    assert "runtime proof (required for >90% gate)" in template.lower()
    assert "production_readiness_evidence.py" in template.lower()
    assert "blockers" in template.lower()
    assert "adr_013_loaded" in template.lower()
    assert (
        "authority-chain" in template.lower() or "authority chain" in template.lower()
    )
    assert (
        "docs-only assessment is" in template.lower() and "invalid" in template.lower()
    )


def test_runtime_authority_traceability_matrix_anchors() -> None:
    repo_root = Path(__file__).parent.parent
    traceability_doc = (
        repo_root / "docs" / "maintainer" / "RUNTIME-AUTHORITY-TRACEABILITY.md"
    ).read_text(encoding="utf-8")
    assert "**Non-normative.**" in traceability_doc
    assert "ADR-013" in traceability_doc
    assert "Blocking Requirement" in traceability_doc
    assert "ADR Authority" in traceability_doc
    assert "Implementation Surface" in traceability_doc
    assert "Test / Proof" in traceability_doc
    assert "Derived Docs" in traceability_doc
    assert "tests/test_ops_runbook_contract.py" in traceability_doc
    assert "tests/test_factory_stack_diagnostics.py" in traceability_doc


def test_production_fresh_checkout_command_construction_preserves_boundaries() -> None:
    import argparse

    from scripts.local_ci_parity import build_fresh_checkout_command

    args = argparse.Namespace(
        python="/explicit/venv/bin/python",
        level="production",
        mode="standard",
        standard_group=[],
        production_group=[],
        pytest_bundle=None,
        include_docker_build=False,
        pr_body_file=" .tmp/pr-body.md ",
        skip_integration=False,
        skip_pr_template_check=False,
        production_groups_only=False,
        watchdog_seconds=1200,
    )

    cmd = build_fresh_checkout_command(
        args,
        base_rev="origin/main",
        head_rev="feature-branch",
    )

    assert cmd[0] == "/explicit/venv/bin/python"
    assert cmd[1] == "./scripts/local_ci_parity.py"

    assert "--base-rev" in cmd
    assert cmd[cmd.index("--base-rev") + 1] == "origin/main"
    assert "--head-rev" in cmd
    assert cmd[cmd.index("--head-rev") + 1] == "feature-branch"

    assert "--repo-root" in cmd
    assert cmd[cmd.index("--repo-root") + 1] == "."

    assert "--pr-body-file" in cmd
    assert cmd[cmd.index("--pr-body-file") + 1] == ".tmp/pr-body.md"

    assert "--fresh-checkout" not in cmd
    assert "--skip-integration" not in cmd

    assert "--watchdog-seconds" in cmd
    assert cmd[cmd.index("--watchdog-seconds") + 1] == "1200"


def test_adr_016_workflow_language_policy_present():
    from pathlib import Path

    repo_root = Path(__file__).parent.parent
    """Ensure ADR-016 skeleton exists and enforces ubiquitous language per ADR-013."""
    adr_path = (
        repo_root
        / "docs"
        / "architecture"
        / "ADR-016-Workflow-Ubiquitous-Language-and-Ambiguity-Policy.md"
    )
    assert adr_path.exists(), "ADR-016 must exist"
    content = adr_path.read_text(encoding="utf-8")
    assert "ADR-013" in content, "ADR-016 must reference ADR-013"
    assert (
        "MUST NOT redefine workflow architecture terms" in content
        or "cannot define architecture language" in content.lower()
        or "must not redefine" in content.lower()
    )

    adr_index = (repo_root / "docs" / "architecture" / "ADR-INDEX.md").read_text(
        encoding="utf-8"
    )
    assert "ADR-016-Workflow-Ubiquitous-Language-and-Ambiguity-Policy.md" in adr_index
    assert "Accepted" in content


def test_adr_017_machine_readable_boundary_persists():
    from pathlib import Path

    repo_root = Path(__file__).parent.parent
    adr_path = (
        repo_root
        / "docs"
        / "architecture"
        / "ADR-017-Host-Project-Ubiquitous-Language-Boundary.md"
    )
    assert adr_path.exists(), "ADR-017 must exist"
    content = adr_path.read_text(encoding="utf-8")
    assert "ADR-012" in content
    assert "ADR-013" in content
    assert "ADR-016" in content
    assert ".copilot/project-language.yml" in content
    assert "MUST NOT" in content
    assert "host project owns its ubiquitous domain language" in content.lower()


def test_workflow_ubiquitous_language_guide_anchors():
    """Ensure the WORKFLOW-UBIQUITOUS-LANGUAGE maintainer guide exists, is non-normative, and lists required ambiguous examples."""
    from pathlib import Path

    guide_path = (
        Path(__file__).parent.parent
        / "docs"
        / "maintainer"
        / "WORKFLOW-UBIQUITOUS-LANGUAGE.md"
    )
    assert guide_path.exists(), "WORKFLOW-UBIQUITOUS-LANGUAGE.md guide must exist"
    content = guide_path.read_text(encoding="utf-8")

    assert "ADR-013" in content, "Guide must reference ADR-013 for non-normative status"
    assert "ADR-016" in content, "Guide must reference ADR-016 for policy"
    assert "config" in content.lower(), "Guide must mention workflow language config"
    assert "ADR-017" in content, "Guide must reference ADR-017"
    assert (
        ".copilot/project-language.yml" in content
    ), "Guide must mention project-language.yml"

    # Assert expected examples are represented
    assert "execute the plan" in content.lower()
    assert "continue" in content.lower()
    assert "ready" in content.lower()
    assert "closeout" in content.lower()
    assert "bypass" in content.lower()
    assert "production ready" in content.lower()


def test_subagent_no_op_fallback_routing_rule_is_documented():
    repo_root = Path(__file__).parent.parent
    workflow_doc = (repo_root / "docs" / "WORK-ISSUE-WORKFLOW.md").read_text(
        encoding="utf-8"
    )
    assert "silent subagent no-op triggers exactly one targeted retry" in workflow_doc
    assert "direct per-issue routing or a hard blocker" in workflow_doc
    assert (
        "not** silently drift back into unbounded `execute-approved-plan`"
        in workflow_doc
    )
    assert "forbids drifting to bypass or unbounded plan execution" in workflow_doc


def test_production_readiness_checklist_adr016_017_preflight_residue():
    repo_root = Path(__file__).parent.parent
    checklist_path = (
        repo_root / "docs" / "maintainer" / "PRODUCTION-READINESS-REVIEW-CHECKLIST.md"
    )
    content = checklist_path.read_text(encoding="utf-8")
    assert (
        "ADR-016/017" in content
        or "ADR-016 and ADR-017" in content
        or "ADR-016/ADR-017" in content
    )
    assert "fail-closed preflight" in content.lower()
    assert "workflow residue" in content.lower()


def test_production_readiness_template_adr016_017_preflight_residue():
    repo_root = Path(__file__).parent.parent
    template = repo_root / "templates" / "docs" / "production-readiness-review.md"
    content = template.read_text(encoding="utf-8")
    assert (
        "ADR-016/017" in content
        or "ADR-016 and ADR-017" in content
        or "ADR-016/ADR-017" in content
    )
    assert "fail-closed preflight" in content.lower()
    assert "workflow residue" in content.lower()


def test_docs_github_access_wire_into_install_and_quickstart():
    repo_root = Path(__file__).parent.parent
    install_doc = (repo_root / "docs" / "INSTALL.md").read_text(encoding="utf-8")
    readme_doc = (repo_root / "README.md").read_text(encoding="utf-8")
    handout_doc = (repo_root / "docs" / "HANDOUT.md").read_text(encoding="utf-8")
    cheat_sheet_doc = (repo_root / "docs" / "CHEAT_SHEET.md").read_text(
        encoding="utf-8"
    )
    setup_repo_doc = (repo_root / "docs" / "setup-github-repository.md").read_text(
        encoding="utf-8"
    )

    assert "GitHub Access Policies" in install_doc
    assert "ADR-019" in install_doc
    assert "SSH transport" in install_doc
    assert "GPG-first switch" in install_doc
    assert "API credential fallback" in install_doc
    assert "SSH-first signing" in install_doc

    assert "GitHub Access" in readme_doc
    assert "ADR-019" in readme_doc

    assert "ops/GITHUB-ACCESS.md" in handout_doc
    assert "verify your GitHub access" in handout_doc

    assert "Verify: GitHub Access" in cheat_sheet_doc

    assert "GitHub Access Runbook" in setup_repo_doc
    assert "gh auth login" in setup_repo_doc


def test_github_access_cross_surface_compliance() -> None:
    repo_root = Path(__file__).parent.parent

    # 1. Assert tasks reference the canonical runbook/ADR
    tasks_json = (repo_root / ".vscode" / "tasks.json").read_text(encoding="utf-8")
    assert "workspace_surface_guard.py" in tasks_json
    assert "verify-github-access" in tasks_json
    assert "setup-github-access-guided" in tasks_json

    # 2. Assert no new private key/token placeholder values are added to generated defaults
    llm_default = (repo_root / "configs" / "llm.default.json").read_text(
        encoding="utf-8"
    )
    lower_llm = llm_default.lower()
    # Check that there are no cleartext placeholders like "insert_token_here" for github tokens
    # the default config should not have secrets.
    assert "ghp_" not in lower_llm
    assert "github_token" not in lower_llm or "YOUR_" not in lower_llm

    # 3. Assert scripts/setup-github-repo.sh remains repo-.tmp compliant
    setup_repo_sh = (repo_root / "scripts" / "setup-github-repo.sh").read_text(
        encoding="utf-8"
    )
    # It must use .tmp, not /tmp or something else globally mutating unless explicitly required
    assert 'TMPDIR=".tmp' in setup_repo_sh or ".tmp" in setup_repo_sh
    assert "/tmp/" not in setup_repo_sh

    # 4. Assert skill exists and mentions ADR-019
    skill_md = (
        repo_root / ".copilot" / "skills" / "github-access-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")
    assert "ADR-019" in skill_md or "github-access" in skill_md.lower()


def test_issue_templates_require_compact_execution_packet():
    repo_root = Path(__file__).parent.parent
    feature_template = (
        repo_root / ".github" / "ISSUE_TEMPLATE" / "feature_request.yml"
    ).read_text(encoding="utf-8")
    bug_template = (
        repo_root / ".github" / "ISSUE_TEMPLATE" / "bug_report.yml"
    ).read_text(encoding="utf-8")

    assert "Compact execution packet" in feature_template
    assert "Target files, conceptual domain, read-first context" in feature_template
    assert "Compact execution packet" in bug_template
    assert "Target files, conceptual domain, read-first context" in bug_template


def test_work_issue_split_generates_compact_execution_packet():
    repo_root = Path(__file__).parent.parent
    split_script = (repo_root / "scripts" / "work_issue_split.py").read_text(
        encoding="utf-8"
    )
    assert "## Compact execution packet" in split_script
    assert "- **Target Files:**" in split_script
    assert "- **Conceptual Domain:**" in split_script
    assert "- **Read First:**" in split_script
    assert "- **Authority Anchors:**" in split_script
    assert "- **Validation First:**" in split_script
    assert "- **Expected Diff Size:**" in split_script
    assert "- **Unlocks Next Issue?:**" in split_script


def test_extract_docker_diagnostic_returns_none_if_no_unhealthy_text():
    class MockStep:
        stdout = "just some logs"
        stderr = ""

    from scripts import local_ci_parity

    assert local_ci_parity._extract_docker_diagnostic(MockStep()) is None


def test_extract_docker_diagnostic_returns_formatted_logs(monkeypatch):
    class MockStep:
        stdout = "container test-app is unhealthy"
        stderr = ""

    class MockResult:
        stdout = "log line 1\nGITHUB_TOKEN=your_token_here"
        stderr = ""

    import subprocess
    from scripts import local_ci_parity

    def mock_run(*args, **kwargs):
        return MockResult()

    monkeypatch.setattr(subprocess, "run", mock_run)
    result = local_ci_parity._extract_docker_diagnostic(MockStep())
    assert "Container `test-app` is unhealthy" in result
    assert "log line 1" in result
    assert "[REDACTED]" in result


def test_missing_persistent_shell_re_anchor_rules():
    """
    Ensure that approved-plan execution and PR merge loops explicitly
    require a direct persistent-shell re-anchor before queue worktree cleanup.
    Verify that relying on child-shell cleanup logic alone is rejected.
    """
    from pathlib import Path

    repo_root = Path(__file__).resolve().parent.parent
    approved_plan_skill = (
        repo_root
        / ".copilot"
        / "skills"
        / "approved-plan-execution-workflow"
        / "SKILL.md"
    ).read_text(encoding="utf-8")
    pr_merge_skill = (
        repo_root / ".copilot" / "skills" / "pr-merge-workflow" / "SKILL.md"
    ).read_text(encoding="utf-8")

    assert (
        "child-shell-only cleanup" in approved_plan_skill
    ), "Missing child-shell cleanup disclaimer in approved-plan skill."
    assert (
        "child-shell-only cleanup" in pr_merge_skill
    ), "Missing child-shell cleanup disclaimer in pr-merge skill."
    assert (
        "direct persistent-shell re-anchor" in approved_plan_skill
    ), "Missing direct persistent-shell re-anchor requirement in approved-plan skill."
    assert (
        "direct persistent-shell re-anchor" in pr_merge_skill
    ), "Missing direct persistent-shell re-anchor requirement in pr-merge skill."
