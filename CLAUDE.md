## Agent skills

### Issue tracker

Los issues se registran en GitHub Issues y se gestionan con el CLI `gh`. See `docs/agents/issue-tracker.md`.

### Triage labels

Las cinco etiquetas por defecto: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: un `CONTEXT.md` y `docs/adr/` en la raíz. See `docs/agents/domain.md`.

### Code review

Al correr la skill `mattpocock-skills:code-review` (la de dos ejes, que es también la del paso 7 de `/implement-spec`; no la `code-review` integrada de Claude Code), lanza sus dos subagentes (Standards y Spec) con el agente `revisor` (`.claude/agents/revisor.md`). En sus briefs quita el «Under 400 words» de la skill: los modelos actuales siguen el tope al pie de la letra y reportan menos hallazgos; pide todos, breves cada uno.

Los hallazgos de la revisión de `/implement-spec` (su paso 7) los corrigen dos `implementador` en serie, cada uno con contexto nuevo:

- **Pasada A**, lanzada con `model: fable` y `effort: high`: los hallazgos graves y las mutaciones vivas. En su brief, el ticket se llama `reva`: rama `ireva`, base `co_treva`.
- **Pasada B**, lanzada con `model: opus` y `effort: xhigh` cuando la fusión de A ya está en la rama de integración: los menores, los olores y la documentación. En su brief, el ticket se llama `revb`: rama `irevb`, base `co_trevb`. Su brief apunta también al informe de A.

Si una pasada no tiene hallazgos, no se lanza. A cada una se le pasa el enlace al informe de los revisores y la lista de los hallazgos que le tocan, por su identificador. Su brief le pide comprobar primero cada hallazgo de confianza baja, con una prueba o una corrida, y arreglar solo los que se confirmen; los que descarte van en su informe con la evidencia. Su corrida completa lleva solo las apps que tocan sus arreglos, más `tests/`, no todas las de la spec: después viene la suite completa del CI.

Mientras la PR de `/implement-spec` está en borrador, el CI solo corre lint, arquitectura y migraciones. Antes de lanzar la revisión, márcala lista con `gh pr ready` y espera el verde de esa corrida: es la primera suite completa de la spec. Si sale roja, corre la prueba que falló en cada fusión de la tanda para hallar el ticket.

Después, los pushes a la PR (las pasadas, las fusiones de `main`) solo corren lint, arquitectura y migraciones; en `main` tampoco se repite la suite. Para fusionar: trae `main` a la rama si cambió desde su última suite completa, ponle la etiqueta `suite-completa` (`gh pr edit <n> --add-label suite-completa`) y fusiona con ese verde. Con varias specs a la vez, no fusiones `main` en las demás ramas cada vez que una entra: solo en la que sigue.

### Esfuerzo por ticket

Al partir una spec, propón a cada ticket una etiqueta de esfuerzo (`esfuerzo:opus-high` o `esfuerzo:opus-xhigh`) y espera la aprobación del usuario; sin etiqueta, el ticket va en Opus medium. En `/implement-spec`, lanza cada `implementador` con el `model` y el `effort` de su etiqueta; si regresa bloqueado o con pruebas en rojo, relánzalo un escalón arriba. Anota cada agente en la tabla de medición. See `docs/agents/esfuerzo-por-ticket.md`.

### Casos por criterio

Al partir una spec, escribe debajo de cada criterio de aceptación sus casos: los datos y el resultado esperado, con los valores tal cual, para cada borde, negativa y cruce de reglas del criterio. Propónlos al usuario junto con los criterios y publícalos en el ticket. See `docs/agents/casos-por-criterio.md`.

### Revisión de arquitectura

Al correr la skill `improve-codebase-architecture`, verifica el efecto real de cada hallazgo y arma el reporte con `scripts/reporte_de_arquitectura.py`, por secciones de efecto, en lugar del andamio de HTML de la skill. See `docs/agents/revision-de-arquitectura.md`.

### Recetas

Antes de dar de alta una app, un permiso o un cron que corre Django en Render: qué archivos tocar y qué guarda vigila cada paso. See `docs/agents/recetas.md`.

## Diagramas

Crear o borrar un diagrama se propone primero y espera confirmación; `/diagramas` revisa el código contra `docs/diagramas/catalogo.md`. Las reglas para dibujarlos están en `docs/diagramas/CLAUDE.md`.

## Pruebas

Una prueba sirve si se pone roja cuando el código que vigila se equivoca:

- Busca lo afirmado dentro del elemento que la prueba vigila, no en la página entera: el menú, el encabezado, un mensaje o una etiqueta repiten textos y enlaces. `tests/elementos.py` lo recorta: `elemento(html, "#contenido")`, `elemento(html, "[data-mis-obras]")` o, para varios renglones, `elementos(html, "[data-renglon]")`; si el elemento aún no tiene marca, dale en la plantilla un `id` o un atributo `data-` propio. Una negativa («no aparece») sí puede buscar en toda la página.
- Elige datos con los que una implementación equivocada dé otro resultado: cifras distintas entre sí, más de un renglón, IVA y retención distintos de cero, horas cerca de medianoche.
- Cada negativa lleva su control positivo: algo que la misma pantalla o el mismo usuario sí muestra o sí puede, para que la negativa no pase porque la página salió vacía o la regla nunca se preguntó.
