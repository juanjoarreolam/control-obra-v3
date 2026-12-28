## Agent skills

### Issue tracker

Los issues se registran en GitHub Issues y se gestionan con el CLI `gh`. See `docs/agents/issue-tracker.md`.

### Triage labels

Las cinco etiquetas por defecto: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: un `CONTEXT.md` y `docs/adr/` en la raíz. See `docs/agents/domain.md`.

### Exploración de `/implement-spec`

El brief del explorador (paso 2) le pide localizar el código primero con `codegraph_explore`, con `projectPath` = la raíz del checkout principal y nombrando archivos o funciones. El índice refleja la rama del checkout principal: sirve si está en la misma punta que la rama de integración, lo normal al explorar, cuando las dos son `main` (compáralas con `git rev-parse`); si no, el brief manda leer en el worktree de la rama. Las plantillas, que no están en el índice, y el texto se buscan con `git grep` o `rg`, que se saltan `.claude/worktrees`. Medido en cuatro tickets de la spec #172: los mismos archivos con menos de la mitad de llamadas. El explorador y el que fusiona cada ticket (paso 5) van con `model: sonnet` y `effort: medium`; cada `implementador`, con el modelo y el esfuerzo de su archivo de agente.

### Code review

La revisión de dos ejes de la skill `mattpocock-skills:code-review` (la del paso 7 de `/implement-spec`; no la `code-review` integrada de Claude Code) la corre el workflow `revision-por-tamano`: decide cuántos revisores pide el diff y pasa sus hallazgos al workflow `correccion-por-tamano`. Lánzalo con `Workflow({name: "revision-por-tamano", args})`. Para corregir hallazgos de otro origen (un cierre, una suite roja), lanza solo `correccion-por-tamano`. Los args y las reglas están en `docs/agents/revision-por-tamano.md`. Con `args.arbol`, los correctores quedan fusionados ahí sin empujar: empuja tú una vez al terminar. Si el resultado trae `estado`, algo quedó sin revisar, sin corregir o sin fusionar: no la des por revisada.

Mientras la PR de `/implement-spec` está en borrador, el CI solo corre lint, arquitectura y migraciones. Cuando el último ticket entra a la rama de integración, ponle la etiqueta y márcala lista: `gh pr edit <n> --add-label suite-completa` y luego `gh pr ready <n>`. Desde ahí, el CI corre la suite completa en cada push. Lanza la revisión enseguida, sin esperar el verde de esa primera suite. Si sale roja, corre la prueba que falló en cada fusión de la tanda para hallar el ticket.

Para fusionar: trae `main` a la rama si cambió; ese push corre la suite. GitHub exige en `main` una PR, la rama al día y el check «Suite completa en verde (completa)», que solo existe y pasa si la suite completa corrió en la punta; no hay push directo ni forzado, tampoco del dueño. Con la suite en verde y los correctores fusionados, avisa al usuario con `PushNotification` y espera su OK; fusiona con ese verde. `gh pr merge` pregunta siempre (`.claude/settings.json`); el OK del usuario va antes, y luego se aprueba el aviso o se fusiona en GitHub. La regla puede no reconocer un `gh pr merge` con variables de entorno delante (`GH_REPO=… gh pr merge`) ni todas las formas de `gh api …/pulls/N/merge`: no escribas así una fusión. En `main` no se repite la suite. Con varias specs a la vez, no fusiones `main` en las demás ramas cada vez que una entra: solo en la que sigue.

### Casos por criterio

Al partir una spec, escribe debajo de cada criterio de aceptación sus casos: los datos y el resultado esperado, con los valores tal cual, para cada borde, negativa y cruce de reglas del criterio. Propónlos al usuario junto con los criterios y publícalos en el ticket. See `docs/agents/casos-por-criterio.md`.

### Revisión de arquitectura

Al correr la skill `improve-codebase-architecture`, verifica el efecto real de cada hallazgo y arma el reporte con `scripts/reporte_de_arquitectura.py`, por secciones de efecto, en lugar del andamio de HTML de la skill. See `docs/agents/revision-de-arquitectura.md`.

### Recetas

Antes de dar de alta una app, un permiso o un cron que corre Django en Render, o proteger un formulario contra el doble envío: qué archivos tocar y qué guarda vigila cada paso. See `docs/agents/recetas.md`.

Al escribir o al partir una spec que agrega una operación que registra dinero o existencia, di en la spec su postura frente al doble envío: se protege con la receta «Proteger un formulario contra el doble envío», o entra con su razón a la lista de lo que no se protege del ADR 0032.

## Diagramas

Crear o borrar un diagrama se propone primero y espera confirmación; `/diagramas` revisa el código contra `docs/diagramas/catalogo.md`. Las reglas para dibujarlos están en `docs/diagramas/CLAUDE.md`.

## Pruebas

Una prueba sirve si se pone roja cuando el código que vigila se equivoca:

- Busca lo afirmado dentro del elemento que la prueba vigila, no en la página entera: el menú, el encabezado, un mensaje o una etiqueta repiten textos y enlaces. `tests/elementos.py` lo recorta: `elemento(html, "#contenido")`, `elemento(html, "[data-mis-obras]")` o, para varios renglones, `elementos(html, "[data-renglon]")`; si el elemento aún no tiene marca, dale en la plantilla un `id` o un atributo `data-` propio. Una negativa («no aparece») sí puede buscar en toda la página.
- Elige datos con los que una implementación equivocada dé otro resultado: cifras distintas entre sí, más de un renglón, IVA y retención distintos de cero, horas cerca de medianoche.
- Cada negativa lleva su control positivo: algo que la misma pantalla o el mismo usuario sí muestra o sí puede, para que la negativa no pase porque la página salió vacía o la regla nunca se preguntó.
