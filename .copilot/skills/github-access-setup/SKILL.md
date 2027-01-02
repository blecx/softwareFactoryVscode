---
name: github-access-setup
description: "Verify or guide GitHub credential setup by routing to the canonical GitHub-access workflow."
---

# GitHub Access Setup

## Objective
Activate the canonical GitHub-access workflow for SSH, GPG, or API access
verification without duplicating credential logic.

## When to Use
- "token refresh broken"
- "SSH/GPG setup"
- "verify GitHub access"
- A GitHub operation fails because credentials are missing or invalid.

## When Not to Use
- General repository queries or git operations that do not involve credentials.

## Required Sources
- `.copilot/skills/github-access-workflow/SKILL.md`

## Constraints
- Delegate credential verification and setup directly to
  `github-access-workflow`.
- Do not restate, redefine, or duplicate its credential lanes, commands, secret
  handling, or completion checks.
- Preserve ADR-013 and ADR-019 authority boundaries through that delegation.

## Completion Contract
Return the `github-access-workflow` result, including verification status,
specific findings, and required next steps without exposing secrets.
