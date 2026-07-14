# OpenProject MCP — install runbook (agent-executable)

**How to use:** hand this file to an existing Claude Code instance —
*"install the OpenProject MCP by following `openproject-mcp-install.md`."*
The agent runs the steps below. Tier = **read + safe-write** (create/update work
packages + comments on the Transcend board; **no** bulk, delete, or admin). The token
acts as the user; their OpenProject role is the permission wall.

**One human handoff:** step 4 (the API token — it's passkey-gated, only the human can mint it).
Everything else is non-interactive shell.

---

## Preconditions (agent: verify, else stop and report)
- OS macOS or Linux; `git` and `python3` ≥ 3.10 (`uv` optional) on PATH.
- `claude` CLI on PATH.
- Target OpenProject reachable: `curl -sfI https://pm.lamaral.org/api/v3 >/dev/null` (temporary domain — update if moved).

## 1. Clone the fork branch (carries the safety patch)
```bash
git clone -b transcend-tool-denylist \
  https://github.com/mateuslamaral/openproject-ce-mcp ~/openproject-ce-mcp
```

## 2. Build the venv
```bash
cd ~/openproject-ce-mcp
if command -v uv >/dev/null; then uv venv && uv pip install -e .;
else python3 -m venv .venv && .venv/bin/pip install -e .; fi
```

## 3. Write the launcher (read + safe-write tier)
```bash
mkdir -p ~/.config/openproject-mcp
cat > ~/.config/openproject-mcp/run.sh <<'EOF'
#!/usr/bin/env bash
# Team-member launcher — READ + SAFE-WRITE (no bulk, no delete, no admin). Acts as YOU.
set -euo pipefail
VENV="$HOME/openproject-ce-mcp/.venv"
"$VENV/bin/python" -c "from openproject_ce_mcp.config import Settings; import sys; sys.exit(0 if 'tool_denylist' in Settings.__dataclass_fields__ else 1)" || {
  echo "openproject-mcp: fork build not detected — refusing to launch." >&2; exit 1; }
export OPENPROJECT_BASE_URL="https://pm.lamaral.org"
export OPENPROJECT_API_TOKEN="$(tr -d '[:space:]' < "$HOME/.config/openproject-mcp/op.token")"
export OPENPROJECT_READ_PROJECTS="*"
export OPENPROJECT_WRITE_PROJECTS="transcend-tech-suite"
export OPENPROJECT_TOOLS="projects,work-packages,memberships,versions,boards,extended"
export OPENPROJECT_ENABLE_WORK_PACKAGE_WRITE="true"
export OPENPROJECT_TOOL_DENYLIST="bulk_create_work_packages,bulk_update_work_packages,delete_work_package,delete_reminder,delete_relation,delete_attachment,delete_time_entry,delete_file_link"
exec "$VENV/bin/openproject-ce-mcp"
EOF
chmod +x ~/.config/openproject-mcp/run.sh
```

## 4. Token — HUMAN HANDOFF (do not skip, do not print the token)
Ask the user:
> Generate a personal API token at **https://pm.lamaral.org/my/access_tokens**
> (My account → Access tokens → **API** → **+ API token** → Generate → Copy), then paste it here.

Then validate + store it without echoing it (`$TOK` = the pasted value):
```bash
TOK='<pasted>'   # agent: take from the user; never print it
printf 'user = "apikey:%s"\n' "$TOK" | curl -sS -K - https://pm.lamaral.org/api/v3/users/me \
  | python3 -c "import sys,json;d=json.load(sys.stdin);print('OK',d['login'],'id',d['id'])" \
  || { echo "token invalid — ask the user to re-copy"; exit 1; }
( umask 077; printf '%s' "$TOK" > ~/.config/openproject-mcp/op.token )
chmod 600 ~/.config/openproject-mcp/op.token
```

## 5. Register with Claude Code
```bash
claude mcp add openproject -- ~/.config/openproject-mcp/run.sh
```
(Equivalent `.mcp.json`: `{"mcpServers":{"openproject":{"command":"~/.config/openproject-mcp/run.sh"}}}` — use an absolute path.)

## 6. Connect + verify
Tell the user to run **`/mcp`** (reconnect) or restart Claude Code. Then confirm live by
calling the MCP tool `get_current_user` — it must return the user's own login/id. Done.

---

## Failure handling (terse)
| Symptom | Fix |
|---|---|
| `fork build not detected` on launch | venv isn't the fork — re-run step 2 inside `~/openproject-ce-mcp` (not PyPI). |
| MCP won't start | `run.sh` not executable (`chmod +x`), venv missing, or bad path in registration. |
| 401 / not authorized | token wrong/expired → redo step 4; confirm the account may create API tokens. |
| `get_current_user` = wrong person | wrong token in `op.token` → redo step 4. |
| `uv: command not found` | the `else` branch of step 2 (`python3 -m venv`) already covers it. |

## Uninstall
```bash
claude mcp remove openproject
rm -rf ~/openproject-ce-mcp ~/.config/openproject-mcp
# then delete the API token in OpenProject → My account → Access tokens
```

> Visual overview for humans: `docs/OpenProject-MCP-Team-Install-Guide.pdf`.
