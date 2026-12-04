# Esfuerzo por ticket

Cada ticket de una spec lleva el esfuerzo que necesita. La decisión es del 14 de noviembre de 2026; la evidencia está en `docs/research/fable-como-corrector-de-codigo.md`.

## Las etiquetas

| Etiqueta | `model` | `effort` | Para qué ticket |
|---|---|---|---|
| (ninguna) | `opus` | `medium` | Rutinario: una plantilla, un campo, una migración, un error obvio. Es el frontmatter de `implementador`. |
| `esfuerzo:opus-high` | `opus` | `high` | Con lógica: permisos, importes, cálculos de almacén, validaciones contra el presupuesto. |
| `esfuerzo:opus-xhigh` | `opus` | `xhigh` | Con lógica difícil: muchas reglas que se cruzan. |
| `esfuerzo:fable-high` | `fable` | `high` | Un ticket que Opus xhigh no resolvió. No se pone al crear el ticket: solo llega por la escalera. |

- Al partir la spec, propón la etiqueta junto con los criterios de cada ticket. El usuario la aprueba.
- Al lanzar el `implementador`, pásale `model` y `effort` en la llamada. El frontmatter solo vale para un ticket sin etiqueta.
- En el brief, di si ese implementador corre solo o con otros en marcha: solo, sus pruebas van con `-n 8 --dist loadfile`; con otros, sin `-n` (`.claude/agents/implementador.md`). Sin el dato, va sin `-n`.
- Los demás subagentes de `/implement-spec` no llevan etiqueta: el que explora (paso 2) y el que fusiona cada ticket en la rama de integración (paso 5) van con `model: sonnet`.

## La escalera

Escalones: Opus medium → Opus high → Opus xhigh → Fable high.

- Si un `implementador` regresa bloqueado o con sus pruebas en rojo, relánzalo un escalón arriba. Cambia la etiqueta del ticket: `gh issue edit <n> --remove-label <anterior> --add-label <nueva>`.
- El nuevo intento arranca de la punta de la rama de integración. Su brief apunta al informe y a la rama del intento anterior.
- Si Fable high también falla, ponle `ready-for-human` al ticket y avisa al usuario.
- Los hallazgos de la revisión no suben el escalón: los arreglan los correctores de las pasadas A y B (ver «Code review» en `CLAUDE.md`). La pasada A es la única que arranca en Fable high sin venir de la escalera.

## La medición

La tabla está en `%LOCALAPPDATA%\Temp\medicion-de-esfuerzo.md`, fuera del repo.

- Al arrancar `/implement-spec` y al terminar, pide al usuario el % del límite semanal que muestra `/usage`. Anótalo en «Por spec».
- Cuando termina cada agente de la spec (implementador, revisor o corrector), anota un renglón en «Por agente» con el `<usage>` de su aviso: los tokens y los minutos (`duration_ms` ÷ 60 000).
- Al terminar la revisión, anota en el renglón de cada ticket cuántos hallazgos graves y cuántas mutaciones vivas le tocaron; los revisores citan el ticket de cada mutación viva.
- Después de 10 a 15 tickets, revisa la tabla con el usuario. Las preguntas: si cada etiqueta vale lo que cuesta, cuánto límite gasta Fable por token contra Opus, y si los casos por criterio bajaron las mutaciones vivas (ver `casos-por-criterio.md`).
