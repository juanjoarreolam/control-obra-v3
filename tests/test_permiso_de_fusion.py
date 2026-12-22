"""Fusionar una PR siempre pregunta, aunque una copia local de los permisos lo deje correr sin
preguntar: el OK del usuario antes de fusionar no depende de que el agente se acuerde (CLAUDE.md,
«Para fusionar»). Una regla `ask` de `.claude/settings.json` gana a una `allow`."""

import json
from pathlib import Path

from django.conf import settings

AJUSTES = Path(settings.BASE_DIR) / ".claude" / "settings.json"


def test_fusionar_una_pr_pregunta_en_bash_y_en_powershell():
    permisos = json.loads(AJUSTES.read_text(encoding="utf-8"))["permissions"]

    assert set(permisos["ask"]) >= {
        "Bash(gh pr merge *)",
        "PowerShell(gh pr merge *)",
        "Bash(gh api *pulls/*/merge*)",
        "PowerShell(gh api *pulls/*/merge*)",
    }
    # Nada de lo versionado lo deja correr sin preguntar, ni manda a preguntar lo de todos los
    # días (control: ver, revisar, marcar lista o etiquetar una PR).
    reglas = [regla for lista in permisos.values() for regla in lista]
    assert not [r for r in permisos.get("allow", []) if "merge" in r]
    assert not [
        r for r in reglas if any(o in r for o in ("pr view", "pr checks", "pr ready", "pr edit"))
    ]
