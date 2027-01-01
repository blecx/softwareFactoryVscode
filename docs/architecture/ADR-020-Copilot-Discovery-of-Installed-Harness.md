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
- **B — namespaced source plus native host projections:** one canonical source; the host receives a few tracked files in native locations.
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

Nothing outside this list may be written by install, update, runtime sync, or removal.

| Host path | What the factory may do |
| --- | --- |
| `.copilot/softwareFactoryVscode/` | Own the managed tree, including `.factory.env`, `lock.json`, and `.tmp/` (`ADR-012`) |
| `.github/softwareFactoryVscode/` | Own the namespaced subtree, including the committed ownership record (`ADR-012` rule 3) |
| `software-factory.code-workspace` | Create, merge managed values, remove |
| `.gitignore` | Add and remove only the factory's ignore block, including the legacy block |
| `.mcp.json` | Create; add, update, and remove only factory-owned `mcpServers` entries |
| `.github/copilot-instructions.md` | Create; add, update, and remove only the block between `<!-- softwareFactoryVscode:begin -->` and `<!-- softwareFactoryVscode:end -->` |
| `.github/instructions/<name>.instructions.md` | Create, update, and remove factory-owned files |
| `.github/skills/<name>/` | Create, update, and remove factory-owned files |
| `.github/agents/<name>.agent.md` | Create, update, and remove factory-owned files |
| `.softwareFactoryVscode/`, `.tmp/softwareFactoryVscode/`, `.factory.env`, `.factory.lock.json` | Remove only, as legacy install migration |

Parent directories may be created as needed. `.vscode/` and `.copilot/project-language.yml` (`ADR-017`) are never written.

### 4. Preserving host content

- **Rule:** Projected skills, agents, and rules are committed with the host project. The factory MUST NOT ignore them, and reports host ignore rules that exclude them.
- **Rule:** Two ownership records hold a hash of what the factory last wrote. `.github/softwareFactoryVscode/managed-files.json` records projected skills, agents, instruction files, and the instruction block, and is committed with them. `lock.json` records the machine-specific `.mcp.json` entries and workspace file. In native discovery locations and `.mcp.json`, only recorded content is factory-owned.
- **Rule:** A workspace file merge sets managed values and keeps other folders and settings. A file that cannot be merged is kept; only an explicit operator force option may overwrite it.
- **Rule:** Other `.gitignore` lines stay unchanged.
- **Rule:** Content that exists without a record is host-owned and MUST NOT be changed, adopted, or deleted. A host skill directory, or an agent with the same name (`.md` or `.agent.md`), blocks that whole projection.
- **Rule:** Recorded content that no longer matches its hash was edited by the user and MUST be kept as it is.
- **Rule:** For `.mcp.json`, other entries and top-level keys keep their values. A host server with a factory server name wins, and the factory server is not added.
- **Rule:** Text outside the instruction block stays unchanged. Host instructions win over the block, and the block says so.
- **Rule:** Invalid JSON, unbalanced or repeated block markers, and symlinked targets are left untouched.
- **Rule:** Every skipped item MUST be reported by install, update, and the post-install check.

### 5. Update and removal

- **Rule:** Update refreshes the managed tree first, then the projections. Unmodified recorded content is replaced; missing recorded content is recreated.
- **Rule:** Content the factory no longer ships is deleted if unmodified, otherwise kept and reported.
- **Rule:** Runtime sync may update only the URLs in unmodified factory-owned MCP entries, add or remove entries for the selected MCP profile, and then refresh their records.
- **Rule:** Removal first stops the runtime, and stops with a report if the managed tree has local changes. It then deletes unmodified recorded content (including the workspace file), the factory's `.gitignore` block, and directories and files that the factory created and that are now empty. It lists everything it keeps, and removes the ownership records and managed trees last.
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
- Whether the factory tree itself is committed or installed per machine is left to #704. A clone without the tree has the projections, but needs an installation for their references into the tree.
- The removal rules bind any future removal command; this ADR does not add one.
