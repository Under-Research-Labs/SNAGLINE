# Security Policy Schema & Validation Specification

The `snagline.security_policy` module defines a strict, deterministic schema and validation layer for SNAGLINE authorization policies.

## Validation Principles

- **Strict Field Validation**: Any unknown fields in policy definitions raise `PolicyValidationError` immediately instead of being silently ignored.
- **Conflict Prevention**: A tool cannot be simultaneously assigned to multiple conflicting lists (e.g., both allowed and denied).
- **Per-Agent Granularity**: Policies can specify agent-level rules that add to the global rules. They can tighten what an agent may do but cannot loosen a global rule: `Policy.decide` takes the strictest verdict, so a global `deny` or `ask` for a tool beats an agent-level `allow` for the same tool. `compile_policy` logs a warning on the `snagline` logger, naming the agent and the tool, for every agent-level allow that a global deny or ask cancels out.
- **Fail-Closed Security**: Invalid configurations cannot silently downgrade security restrictions.

## Example Policy (YAML/JSON)

> **Note:** loading a YAML policy requires `pyyaml` (install with `pip install pyyaml`, or the `dev` extra). SNAGLINE's core is dependency-free, so without it the loader declines YAML with a clear error rather than mis-parsing the policy. JSON policies need no extra dependency.

```yaml
version: "1.0"
name: "production_sandbox_policy"
profile: "fail_closed"
default_decision: "deny"

allowed_tools:
  - "Read"
  - "Grep"

ask_tools:
  - "Write"
  - "Edit"

denied_tools:
  - "Bash"
  - "Terminal"

allowed_roots:
  - "/workspace/app"

agent_rules:
  untrusted_subagent:
    allowed_tools:
      - "Read"
    denied_tools:
      - "Write"
      - "Edit"
      - "Bash"
```

> **Note:** `detector_settings` is a reserved field. It validates as a mapping, but nothing consumes it yet, so a non-empty block is rejected with `PolicyValidationError` instead of being silently dropped (issue #783). Leave it out (or empty) until it is wired through `compile_policy`.

## Cookbook

Each recipe below is a complete policy that parses with `load_security_policy`
and compiles with `compile_policy` using only shipped schema fields. YAML
recipes need `pyyaml`; JSON recipes use the stdlib. Every recipe sets
`profile: "fail_closed"` so unknown tools, rule errors, and unmatched requests
deny by default.

Precedence is strictest-wins: `deny` beats `ask` beats `allow`, regardless of
rule order. A per-agent `allow` cannot override a global `deny` or `ask` for
the same tool; `compile_policy` logs a warning when that happens.

### 1. Read-only repository agent (YAML)

An agent that may inspect a checkout but never modify it or run commands.

```yaml
version: "1.0"
name: "read_only_repo_agent"
profile: "fail_closed"
default_decision: "deny"
allowed_tools:
  - "Read"
  - "Grep"
  - "Glob"
denied_tools:
  - "Write"
  - "Edit"
  - "Bash"
  - "Terminal"
allowed_roots:
  - "/workspace/repo"
```

A `Read` of `/workspace/repo/src/main.py` is allowed by `allowed_tools` and
stays inside `allowed_roots`. A `Read` of `/etc/passwd` is denied by the
`allowed_roots` path rule even though `Read` is allowed; a `Write` is denied by
`denied_tools`, and any unlisted tool is denied by the fail-closed default.

### 2. Fail-closed policy with explicit allows (JSON)

An allowlist for a fixed tool set: everything not named is denied. The explicit
denylist documents the high-risk tools and makes their denial visible.

```json
{
  "version": "1.0",
  "name": "fail_closed_explicit_allows",
  "profile": "fail_closed",
  "default_decision": "deny",
  "allowed_tools": ["Read", "Grep", "Glob"],
  "denied_tools": ["Bash", "Write", "Edit"]
}
```

A `Read` is allowed by `allowed_tools`; `Bash` is denied by `denied_tools`; and
an unlisted tool such as `Deploy` is denied because `default_decision` is
`deny` (and `profile: "fail_closed"` also denies unknown tool actions).

### 3. Per-agent tool restrictions (YAML)

Different agents share one policy but receive different tool sets. Agent rules
can tighten global rules but never loosen them.

```yaml
version: "1.0"
name: "per_agent_tool_restrictions"
profile: "fail_closed"
default_decision: "deny"
allowed_tools:
  - "Read"
  - "Grep"
ask_tools:
  - "Write"
denied_tools:
  - "Bash"
agent_rules:
  researcher:
    allowed_tools:
      - "Read"
      - "Grep"
    denied_tools:
      - "Write"
      - "Edit"
      - "Bash"
  release_bot:
    allowed_tools:
      - "Read"
      - "Write"
    ask_tools:
      - "Deploy"
```

For `researcher`, `Read` is allowed and `Write` is denied by the agent rule.
For `release_bot`, `Deploy` asks for approval via its agent rule, but `Write`
still asks rather than being allowed: the global `ask_tools` rule is stricter
than the agent-level `allow`, so strictest-wins keeps the `ask` (and
`compile_policy` logs a warning naming the shadowed allow). An unlisted tool
without an `agent_id` is denied by the fail-closed default.

### 4. Filesystem confinement with `allowed_roots` (JSON)

An agent with read/write tools confined to two directories, with shell access
denied.

```json
{
  "version": "1.0",
  "name": "filesystem_confinement",
  "profile": "fail_closed",
  "default_decision": "deny",
  "allowed_tools": ["Read", "Write", "Edit", "Grep", "Glob"],
  "denied_tools": ["Bash"],
  "allowed_roots": ["/workspace/repo", "/workspace/shared"]
}
```

A `Read` of `/workspace/repo/src/main.py` or an `Edit` of
`/workspace/shared/notes.md` is allowed by the tool rule and passes the path
check. A `Read` of `/workspace/secrets/token.txt`
or a `Write` to `/tmp/out.txt` is denied by the `allowed_roots` path rule
(strictest-wins over the allowed tool), and `Bash` is denied by `denied_tools`.

### 5. MCP gateway / `POST /security/eval` policy (JSON)

A policy for `McpSecurityGateway` or `snagline serve --policy` on the sidecar,
covering common MCP tool names and per-agent tool confinement.

```json
{
  "version": "1.0",
  "name": "mcp_gateway_policy",
  "profile": "fail_closed",
  "default_decision": "deny",
  "allowed_tools": ["read_file", "list_dir"],
  "ask_tools": ["write_file"],
  "denied_tools": ["bash", "execute_command", "delete_file"],
  "allowed_roots": ["/workspace/repo"],
  "agent_rules": {
    "untrusted_worker": {
      "allowed_tools": ["read_file"],
      "denied_tools": ["write_file"]
    }
  }
}
```

An MCP `read_file` of `/workspace/repo/README.md` is allowed. A `write_file`
asks for approval, while `bash` and `delete_file` are denied. The same
`read_file` targeting `/etc/passwd` is denied by `allowed_roots`, and
`write_file` for `agent_id: "untrusted_worker"` is denied by the agent rule
even though the global rule is `ask` (strictest-wins).

## Compilation & Usage

```python
from snagline.security_policy import load_security_policy, compile_policy

schema = load_security_policy("config/security_policy.yaml")
policy = compile_policy(schema)

# Evaluate incoming requests
result = policy.decide(request)
```

---
*Licensed under the Apache License, Version 2.0. Contributions are welcome.*
