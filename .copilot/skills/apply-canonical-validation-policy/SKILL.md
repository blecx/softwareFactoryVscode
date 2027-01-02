---
name: apply-canonical-validation-policy
description: "Apply the repository's configured validation level and evidence rules without redefining the policy."
---

# Apply Canonical Validation Policy

## Objective
Resolve the applicable validation level from the repository policy and execute the
corresponding local parity gate. This skill applies policy; it does not own or
replace the validation rules.

## When to Use
- The current task needs a repository-defined validation level.
- A caller needs a non-authoritative route to the canonical validation policy.
- Validation should be selected from the changed scope and current workflow state.

## When Not to Use
- Do not use this skill to invent checks or skip required bundles.
- Do not use it to redefine architecture authority, validation bounds, or exclusions.

## Required Sources
- `configs/validation_policy.yml`
- `scripts/local_ci_parity.py`
- `.github/copilot-instructions.md`
- `docs/architecture/ADR-013-Architecture-Authority-and-Plan-Separation.md`
- `docs/architecture/ADR-020-Copilot-Discovery-of-Installed-Harness.md`

## Process
1. Read `configs/validation_policy.yml` as the single policy source.
2. Determine the level required by the current task, such as `focused-local`,
   `pr-update`, `merge`, or `production`.
3. Run `./.venv/bin/python ./scripts/local_ci_parity.py --level <level>` with the
   required repository Python environment and bounded-runtime rules.
4. Use the command's explicit exit status and output as validation evidence.
5. If a gate fails, apply the repository's evidence-first repair workflow rather
   than guessing or widening validation.

Do not invent validation rules. If the policy excludes a bundle for the selected
level, do not run it as part of that level.
