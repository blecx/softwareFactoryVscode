---
name: execute-approved-plan
description: "Route explicit bounded approved-plan requests to the canonical approved-plan execution workflow."
---

# Execute Approved Plan

## Objective
Provide the native Copilot discovery surface for aliases such as `execute the plan`,
`continue the plan`, `run the approved queue`, `work through the approved backlog`,
and `finish the approved issue set`.

This skill is an activation and routing surface. It does **not** define a second implementation workflow,
nor a second repair, checkpoint, or merge workflow.

## When to Use
- A finite approved GitHub-backed issue set is explicit or already published in
  the queue checkpoint.
- A single approved issue or umbrella-derived bounded child set is the requested
  plan.
- The request needs the specialized approved-plan workflow instead of generic
  planning or ad-hoc coding behavior.

## When Not to Use
- The task is one ad-hoc implementation request with no approved bounded set.
- The request is only to create issues.
- More than one plausible plan exists and the operator has not clarified the
  approved set.

## Required Sources
- `.copilot/skills/approved-plan-execution-workflow/SKILL.md`
- `.copilot/skills/resolve-issue-workflow/SKILL.md`
- `.copilot/skills/pr-merge-workflow/SKILL.md`
- `.github/copilot-instructions.md`
- `docs/WORK-ISSUE-WORKFLOW.md`
- `docs/architecture/ADR-013-Architecture-Authority-and-Plan-Separation.md`
- `docs/architecture/ADR-020-Copilot-Discovery-of-Installed-Harness.md`

## Routing Procedure
1. Confirm that one bounded approved issue set is unambiguous.
2. Delegate execution to
   `.copilot/skills/approved-plan-execution-workflow/SKILL.md`.
3. Keep every issue on the canonical `resolve-issue` to `pr-merge` path.
4. Keep `.tmp/github-issue-queue-state.md` and the interruption-recovery snapshot
   as the shared execution and recovery surfaces.
5. If the approved set is ambiguous, stop for explicit clarification instead of
   falling back to generic assistant behavior.

## Completion Contract
Report whether the request was routed to the specialized approved-plan workflow
or stopped for clarification. Do not claim execution, merge, or completion that
the delegated workflow did not prove.
