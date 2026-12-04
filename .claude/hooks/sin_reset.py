"""Hook PreToolUse de Bash y PowerShell: un subagente no reescribe la historia con `git reset`.

En la spec #357, un implementador juntó sus commits con `git reset --soft origin/spec-357` sobre
una punta más nueva, y su commit revirtió un ticket ya fusionado. El hook niega cualquier
`git reset` que pida un subagente o que corra en un worktree de `.claude/worktrees/`, y le dice
qué usar en su lugar. En el checkout principal, el usuario y el orquestador lo siguen pudiendo.

Recibe en stdin el JSON del evento y, si niega, escribe la decisión en stdout. Ante una entrada
que no entiende no decide nada: un hook roto no debe frenar cada comando.
"""

import json
import re
import sys

# `git reset` al inicio del comando o después de `;`, `&`, `|`, `(` o un salto de línea, con
# variables de entorno antes (`X=1 git reset`) y opciones de git en medio (`git -C ruta reset`).
_GIT_RESET = re.compile(
    r"""(?:^|[;&|(\n])\s*(?:\w+=\S*\s+)*git"""
    r"""(?:\s+(?:-[Cc]\s+(?:"[^"]*"|'[^']*'|\S+)|--?[\w-]+(?:=\S+)?))*\s+reset\b"""
)
_WORKTREES = ".claude/worktrees/"

MOTIVO = (
    "Tu historia queda como la hiciste: el orquestador fusiona tu rama. Para traer la punta, "
    "`git merge origin/<rama>`; para deshacer un archivo sin commit, `git checkout -- <archivo>`. "
    "Si hace falta reescribir la historia, repórtalo al orquestador."
)


def _en_un_worktree(texto):
    return _WORKTREES in (texto or "").replace("\\", "/")


def motivo_para_negar(evento):
    """El motivo para negar el comando del evento, o None si pasa."""
    comando = (evento.get("tool_input") or {}).get("command") or ""
    if not _GIT_RESET.search(comando):
        return None
    de_un_subagente = bool(evento.get("agent_id") or evento.get("agent_type"))
    if de_un_subagente or _en_un_worktree(evento.get("cwd")) or _en_un_worktree(comando):
        return MOTIVO
    return None


def main():
    try:
        evento = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return
    if not isinstance(evento, dict):
        return
    motivo = motivo_para_negar(evento)
    if motivo:
        # Con ensure_ascii (por omisión) los acentos viajan como ó en cualquier consola.
        decision = {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": motivo,
        }
        sys.stdout.write(json.dumps({"hookSpecificOutput": decision}))


if __name__ == "__main__":
    main()
