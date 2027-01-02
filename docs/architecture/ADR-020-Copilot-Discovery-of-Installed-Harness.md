# ADR-020: Copilot Discovery of the Installed Harness

## Status

Accepted

## Context

After installation, Copilot does not get the factory's tools, skills, rules, or most of its agents:

- skills live in `.copilot/skills/`, which is not a project skill location;
- most main agents keep their metadata in a fenced `chatagent` block instead of YAML frontmatter;
- MCP servers are written to `settings.mcp.servers` in the workspace file, while Copilot reads `mcpServers` from `.mcp.json`;
- factory rules sit inside the factory folder, not in the host project that Copilot works in.

`ADR-012` keeps host tooling surfaces host-owned, and `ADR-013` approved the formats above, so both need an explicit decision. Documented locations: [skills](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference), [agents](https://code.visualstudio.com/docs/agents/reference/custom-agent-file-reference), [instructions](https://code.visualstudio.com/docs/agents/reference/custom-instructions-reference), [MCP](https://code.visualstudio.com/docs/agents/reference/mcp-configuration).

Options considered:

- **A — native locations as the only source:** simple discovery, but factory content would be authored in host-owned surfaces.
- **B — namespaced source plus native host projections:** one canonical source; the host receives generated files in native locations.
- **C — editor location settings only:** no host files, but other Copilot clients do not inherit those settings.

Option B is chosen.

## Decision

### 1. Authority / precedence

- **Rule:** Canonical factory content stays in the factory tree, installed at `.copilot/softwareFactoryVscode/`. In the source repository that tree is the repository root.
- **Rule:** Files in native host locations are generated projections. They are never an authoring source and carry no authority beyond their canonical source.
- **Rule:** This ADR is the only exception to `ADR-012` that lets the factory write into `.mcp.json`, or into host `.github/` paths outside the namespaced subtree.

### 2. Canonical form / contract

| Content | Source repository (canonical) | Installed host project (discovered) | Format |
| --- | --- | --- | --- |
| Skills | `.copilot/skills/<name>/SKILL.md` | `.github/skills/<name>/SKILL.md` | YAML frontmatter with `name` (lowercase, digits, hyphens; equal to the directory) and `description`, then Markdown |
| Agents | `.github/agents/<name>.agent.md` | `.github/agents/<name>.agent.md` | YAML frontmatter from line 1 with `name` and `description`, then Markdown |
| Project-wide rules | `.copilot/host-rules/copilot-instructions.md` | managed block in `.github/copilot-instructions.md` | Markdown |
| File-scoped rules | `.copilot/host-rules/<name>.instructions.md` | `.github/instructions/<name>.instructions.md` | YAML frontmatter with `applyTo`, then Markdown |
| MCP servers | `.copilot/config/vscode-agent-settings.json` (`workspace.mcp.servers`) | `.mcp.json` at the workspace root | source: existing JSON; host: `mcpServers` |

- **Rule:** The source repository's own rules stay in `.github/copilot-instructions.md` and `.github/instructions/`. They are not projected; only `.copilot/host-rules/` is delivered to hosts.
- **Rule:** The required host rules are: the host project is the default task focus and the factory tree is tooling (`ADR-012` rule 7); host content and host instructions win; `.copilot/project-language.yml` applies when present (`ADR-017`); and a suitable factory MCP server is preferred over generic terminal execution. Rules that concern only the factory repository MUST NOT be delivered.
- **Rule:** `chatagent` blocks are not a supported factory-agent format. Factory agents, including aliases, are `.agent.md` files.
- **Rule:** Prompt files are not a supported factory workflow format; factory workflows are delivered as skills.
- **Rule:** Projected content MUST resolve its file references from the host root, pointing into the factory tree or another projected file.
- **Rule:** Each `.mcp.json` entry uses `type: "http"`, the workspace's generated localhost URL (`ADR-007`), and `tools: ["*"]`. Secrets appear only as `${NAME}` environment references. Tool approvals still apply.
- **Rule:** The host `.mcp.json` is generated during installation from an analysis of the host, such as free ports and the selected MCP profile, and is specific to that machine. The factory shares only an example with placeholder ports, under another file name, that is never read as configuration.
- **Rule:** A `.mcp.json` that the factory creates is listed in its `.gitignore` block. If the host already has one, the factory adds its entries, does not ignore the file, and warns that the factory entries must not be committed.
- **Rule:** The source checkout MUST NOT commit a `.mcp.json` with factory endpoints (`ADR-012` rule 5). The factory removes its own servers from the workspace file's `settings.mcp.servers`.
- **Affected surface families:** ADRs, skills, agent wrappers, prompts, instructions, MCP client configuration.

### 3. Host files the factory may create or change

Nothing outside this list may be written inside the host project by install, update, runtime sync, or removal. Shared lifecycle metadata outside the host project remains governed by `ADR-009` and related runtime ADRs.

| Host path | What the factory may do |
| --- | --- |
| `.copilot/softwareFactoryVscode/` | Own the managed tree, including `.factory.env`, `lock.json`, and `.tmp/` (`ADR-012`) |
| `.github/softwareFactoryVscode/` | Own the namespaced subtree if GitHub integration needs it (`ADR-012` rule 3) |
| `software-factory.code-workspace` | Create, merge managed values, remove |
| `.gitignore` | Add and remove only the factory's ignore block, including the legacy block |
| `.git/info/exclude` (shared by all worktrees) | Add, update, and remove only the factory's own block |
| `.mcp.json` | Create; add, update, and remove only factory-owned `mcpServers` entries |
| `.github/copilot-instructions.md` | Create; add, update, and remove only the block between the `softwareFactoryVscode:begin` and `softwareFactoryVscode:end` comment markers |
| `.github/instructions/<name>.instructions.md` | Create, update, and remove factory-owned files |
| `.github/skills/<name>/` | Create, update, and remove factory-owned files |
| `.github/agents/<name>.agent.md` | Create, update, and remove factory-owned files |
| `.softwareFactoryVscode/`, `.tmp/softwareFactoryVscode/`, `.factory.env`, `.factory.lock.json` | Remove only, as legacy install migration |

Parent directories may be created as needed. `.vscode/` and `.copilot/project-language.yml` (`ADR-017`) are never written.

### 4. Preserving host content

- **Rule:** Projected skills, agents, and instruction files are per machine and are not committed. Each developer installs them, and `lock.json` is their only ownership record.
- **Rule:** `lock.json` records every projected skill, agent, and instruction file, every MCP entry, and the factory-owned portions of the workspace file with their hashes. It records whether the workspace file was created by the factory or merged into an existing host file. In native discovery locations and `.mcp.json`, only recorded content is factory-owned; the instruction block is identified by its marker instead.
- **Rule:** Git ignores the projected files through a factory block in `.git/info/exclude`, not `.gitignore`, so that different factory versions cause no changes in committed files. The block lists each factory-owned file path explicitly, anchors it at the repository root with a leading `/`, and never uses a directory pattern.
- **Rule:** `.git/info/exclude` is shared by all worktrees of a repository; its path is resolved with `git rev-parse --git-path info/exclude`. Before changing the block, install, update, and removal enumerate every registered worktree and reconcile the exact path entries that each worktree's `lock.json` marks as factory-owned. A stale worktree is not consulted.
- **Rule:** An ignore entry is eligible only when every existing worktree either has no file at that path or has that path in its own `lock.json` with the matching hash. If a tracked, unrecorded, or changed file exists at that path in any worktree, the path is host-owned for shared-exclude purposes.
- **Rule:** When one relative path is host-owned in any worktree, it is never put in the shared block and any existing entry for it is removed. No host file is changed. The factory reports the conflict, leaves any factory-owned copies in other worktrees visible to Git, and does not install that projection in the current worktree.
- **Rule:** A projected file that Git already tracks is reported. Without a local record it stays host-owned.
- **Rule:** The host may commit the instruction block in `.github/copilot-instructions.md`, so the block does not depend on `lock.json`. Its begin marker, `<!-- softwareFactoryVscode:begin ... -->`, carries the factory version and a hash of the text between the begin and end markers, excluding both markers and normalizing line endings. A matching hash means unmodified factory content on any machine.
- **Rule:** An older factory never replaces a newer instruction block unless explicitly asked.
- **Rule:** The instruction block holds only the required host rules and says that they apply only when the factory folder exists.
- **Rule:** A workspace file merge sets managed values and keeps other folders and settings. The ownership record distinguishes whole-file ownership from the specific factory-owned folders and settings. A file that cannot be merged is kept; only an explicit operator force option may overwrite it.
- **Rule:** Other `.gitignore` lines stay unchanged.
- **Rule:** Apart from a marked instruction block, content that exists without a record is host-owned and MUST NOT be changed, adopted, or deleted. A host skill directory, or an agent with the same name (`.md` or `.agent.md`), blocks that whole projection.
- **Rule:** Recorded content, or an instruction block, that no longer matches its hash was edited by the user and MUST be kept as it is.
- **Rule:** For `.mcp.json`, other entries and top-level keys keep their values. A host server with a factory server name wins, and the factory server is not added.
- **Rule:** Text outside the instruction block stays unchanged. Host instructions win over the block, and the block says so.
- **Rule:** Invalid JSON, unbalanced or repeated block markers, and symlinked targets are left untouched.
- **Rule:** Every skipped item MUST be reported by install, update, and the post-install check.

### 5. Update and removal

- **Rule:** Update refreshes the managed tree first, then the projections. Unmodified recorded content is replaced; missing recorded content is recreated. The `.git/info/exclude` block is kept in line with each worktree's `lock.json`, subject to the shared host-ownership check.
- **Rule:** Content the factory no longer ships is deleted if unmodified, otherwise kept and reported.
- **Rule:** Runtime sync may update only the URLs in unmodified factory-owned MCP entries, add or remove entries for the selected MCP profile, and then refresh their records.
- **Rule:** Removal first stops the runtime, and stops with a report if the managed tree has local changes. It then deletes unmodified recorded content, an unmodified instruction block, the factory's `.gitignore` block, and directories and files that the factory created and that are now empty. A workspace file created by the factory is deleted only when it still matches its whole-file record. A merged workspace is never deleted solely because the whole file matches; removal removes only the still-unmodified factory-owned folders and settings and keeps all host-owned values. If that granular removal cannot be proved, the file is kept and reported. Removal removes only its eligible entries from `.git/info/exclude`; it deletes the factory's shared block only when no other registered worktree still has the factory installed. It lists everything it keeps, and removes the managed trees last, because the installed tree holds the record.
- **Rule:** The `ADR-012` reset of the managed tree never applies to projections.

### 6. Runtime / discovery preservation

- **Rule:** Existing `chatagent` wrappers, `.md` agents, and prompt files are known drift. Keep them working and unchanged until a tracked conversion replaces each one; remove a `chatagent` fence only by moving its metadata into frontmatter in that conversion.
- **Rule:** New factory agents MUST use `.agent.md` from the acceptance of this ADR.

## Downstream projections

- `scripts/bootstrap_host.py`, `scripts/factory_workspace.py`, `scripts/verify_factory_install.py`
- `scripts/validate-ai-surfaces.py`, `manifests/ai-surface-catalog.json`, `templates/docs/ai-surface-template-checklist.md`
- `.github/copilot-instructions.md`, `docs/HARNESS-INTEGRATION-SPEC.md`, `docs/INSTALL.md`

## Consequences

- Conversion and installer work can proceed in #683, #684, #685, #686 and #687. Until then, the repository does not yet implement this decision.
- The factory tree is also a workspace folder, so implementations must verify that agents are not listed twice.
- A clone, a new Git worktree, or a cloud agent gets no factory skills or agents without an installation.
- The bundled Copilot runtime discovers Git-ignored skills, agents, and instruction files (tested). #685 keeps this as a regression check.
- A shared exclude entry cannot be conditional on the worktree. Host ownership therefore takes precedence across the whole repository: an unsafe path is not ignored anywhere, and any other worktree's copy is visible in `git status` until the collision is removed or that copy is removed.
- Whether the factory tree itself is committed with the host project is left to #704. `lock.json` stays per machine either way.
- The removal rules bind any future removal command; this ADR does not add one.
