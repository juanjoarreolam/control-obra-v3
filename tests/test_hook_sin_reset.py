"""El hook `.claude/hooks/sin_reset.py`: un subagente no reescribe la historia con `git reset`.

En la spec #357, un implementador juntó sus commits con `git reset --soft` sobre una punta más
nueva, y su commit revirtió un ticket ya fusionado. El hook niega `git reset` a los subagentes y a
lo que corre en `.claude/worktrees/`; en el checkout principal pasa, y un `reset` dentro de un
mensaje o de una búsqueda nunca cuenta como el comando.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / ".claude" / "hooks" / "sin_reset.py"
PRINCIPAL = "C:/Users/u/control-obra"
WORKTREE = "C:/Users/u/control-obra/.claude/worktrees/agent-a1"
SUBAGENTE = {"agent_id": "a1", "agent_type": "implementador"}


def _correr(entrada):
    return subprocess.run(
        [sys.executable, "-I", str(HOOK)], input=entrada, capture_output=True, check=True
    ).stdout


def _decide(comando, cwd=PRINCIPAL, **del_agente):
    evento = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "cwd": cwd,
        "tool_input": {"command": comando},
        **del_agente,
    }
    salida = _correr(json.dumps(evento).encode())
    if not salida.strip():
        return "pasa"
    return json.loads(salida)["hookSpecificOutput"]["permissionDecision"]


@pytest.mark.parametrize(
    "comando",
    [
        "git reset --soft origin/spec-357",
        "cd C:/Users/u/otra && git reset --soft aa7f984",
        "git -C C:/Users/u/otra reset --hard",
        "git status; git reset HEAD~1",
        "POSTGRES_DB=co_t1 git --no-pager reset --mixed",
    ],
)
def test_un_subagente_no_corre_git_reset(comando):
    assert _decide(comando, **SUBAGENTE) == "deny"


@pytest.mark.parametrize(
    "comando",
    [
        'git commit -m "reset del filtro"',
        'grep -n "git reset" README.md',
        "git checkout -- almacen/unidades.py",
        "git merge origin/spec-357",
    ],
)
def test_lo_que_no_es_un_git_reset_pasa_aunque_lo_pida_un_subagente(comando):
    assert _decide(comando, **SUBAGENTE) == "pasa"


def test_en_un_worktree_se_niega_aunque_el_evento_no_diga_que_es_un_subagente():
    assert _decide("git reset --soft HEAD", cwd=WORKTREE) == "deny"
    assert _decide(f"cd {WORKTREE} && git reset --soft HEAD") == "deny"


def test_en_el_checkout_principal_el_orquestador_si_puede():
    # Control: el mismo comando que se le niega a un subagente pasa en el checkout principal.
    assert _decide("git reset --soft HEAD") == "pasa"
    assert _decide("git reset --soft HEAD", **SUBAGENTE) == "deny"


def test_el_motivo_dice_que_usar_en_su_lugar():
    salida = _correr(
        json.dumps({"tool_input": {"command": "git reset --soft HEAD"}, **SUBAGENTE}).encode()
    )
    motivo = json.loads(salida)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "git merge origin/<rama>" in motivo
    assert "git checkout -- <archivo>" in motivo


def test_una_entrada_que_no_entiende_no_frena_nada():
    assert _correr(b"no es json") == b""
    assert _correr(b"[]") == b""
