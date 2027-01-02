---
name: execute-github-issues-in-order
description: "Run GitHub issues in canonical repository order with interruption-safe checkpoints and one-issue-per-PR stop gates."
---

# Execute GitHub Issues In Order

## Objective
Execute GitHub issues in canonical order without creating a second
implementation or merge workflow.

This is the manual ordered-queue variant. For a bounded approved set that may
continue automatically, use `execute-approved-plan`.

## When to Use
- The user wants GitHub issues executed in the correct repository order.
- The user wants an interruption-safe, one-issue-at-a-time issue to PR loop.
- The user explicitly permits the manual queue checkpoint to continue.

## When Not to Use
- The task is only to create an issue, or only to merge an already-ready PR.
- The task is not tied to GitHub issues.
- The user has approved a bounded issue set; route to `execute-approved-plan`.
- The work is ad-hoc coding outside the canonical workflow.

## Required Sources
- `docs/WORK-ISSUE-WORKFLOW.md`
- `.github/copilot-instructions.md`
- `.copilot/skills/resolve-issue-workflow/SKILL.md`
- `.copilot/skills/pr-merge-workflow/SKILL.md`
- `.github/prompts/resume-after-interruption.prompt.md`

## Constraints
1. Treat `docs/WORK-ISSUE-WORKFLOW.md` and the referenced accepted ADRs as
   binding policy; do not redefine their authority or process here.
2. Use GitHub as the source of truth for issue, PR, CI/check, and merge state.
3. Enforce one issue, one dedicated branch, one registered isolated worktree,
   and one PR at a time.
4. Select the next issue in canonical order unless the user approves an override:
   backend-first, then lowest issue number.
5. Never edit on `main`. Use `.tmp/`, never `/tmp`.
6. Maintain `.tmp/github-issue-queue-state.md` at every major state change.
7. After interruption, timeout, compaction, or tool uncertainty, re-anchor by
   checking the current branch, worktree, GitHub truth, and checkpoint before
   continuing.
8. Use the repository's issue and PR templates.
9. Run the required local validation before opening or finalizing a PR.
10. Stop immediately on CI failure, merge conflict, template violation, missing
    validation evidence, workflow ambiguity, or missing operator approval.
11. Delegate implementation to `resolve-issue` and merge validation to
    `pr-merge`; this skill is queue orchestration, not a competing workflow.
12. Do not start the next issue automatically after a merge. Require an
    explicit operator checkpoint and approval.

## Inputs
- Optional starting issue number.
- Optional label, milestone, or scope filter.
- Optional backend, phase-two, or explicit approved-list preference.
- Optional stop condition such as one issue, until blocked, or a fixed count.
- Optional user-approved override of the default repository order.

## Required Working Method
1. Discover the candidate issue set from fresh GitHub truth.
2. Publish the ordered queue and the rule that produced it.
3. Select only the first executable issue.
4. Create or update `.tmp/github-issue-queue-state.md` with at least:

   ```md
   # GitHub issue queue state

   - active_issue: <number>
   - execution_lease_id: <identifier>
   - active_branch: <branch>
   - active_worktree: <absolute path>
   - active_pr: <number or none>
   - status: selected | implementing | validating | pr-open | blocked | merged
   - last_validation: <command or none>
   - next_gate: <what must happen next>
   - blocker: <none or explanation>
   ```

5. Execute the current issue only through the canonical
   `resolve-issue` to `pr-merge` path.
6. Before handoff, interruption recovery, or completion narration, refresh
   GitHub truth. If continuity was lost, run
   `./.venv/bin/python ./scripts/capture_recovery_snapshot.py`, review
   `.tmp/interruption-recovery-snapshot.md`, and update the queue checkpoint
   before resuming.
7. End each iteration at one safe gate: `blocked`, `waiting-for-approval`,
   `ready-for-pr-merge`, or `merged-and-closed`.

## Output Format

### Queue order
- ordered issue list and selection rule
- explicit note of any user-approved override

### Active issue
- issue number and title
- why it is the correct next item
- branch and PR status

### Checkpoint
- whether `.tmp/github-issue-queue-state.md` was created or updated
- current state and last validation command

### Stop gate
- exactly one supported stop gate
- the precise next action required

## Completion Contract
Return the queue order, active issue, checkpoint state, and safe stop gate.
Never claim completion until fresh GitHub evidence confirms the required state.
