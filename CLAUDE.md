## Agent skills

### Issue tracker

Los issues se registran en GitHub Issues y se gestionan con el CLI `gh`. See `docs/agents/issue-tracker.md`.

### Triage labels

Las cinco etiquetas por defecto: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: un `CONTEXT.md` y `docs/adr/` en la raíz. See `docs/agents/domain.md`.

### Exploración de `/implement-spec`

El brief del explorador (paso 2) le pide localizar el código primero con `codegraph_explore`, con `projectPath` = la raíz del checkout principal y nombrando archivos o funciones. El índice refleja la rama del checkout principal: sirve si está en la misma punta que la rama de integración, lo normal al explorar, cuando las dos son `main` (compáralas con `git rev-parse`); si no, el brief manda leer en el worktree de la rama. Las plantillas, que no están en el índice, y el texto se buscan con `git grep` o `rg`, que se saltan `.claude/worktrees`. Medido en cuatro tickets de la spec #172: los mismos archivos con menos de la mitad de llamadas.

### Code review

La revisión de dos ejes de la skill `mattpocock-skills:code-review` (la del paso 7 de `/implement-spec`; no la `code-review` integrada de Claude Code) no lleva dos revisores ni dos correctores fijos: la corre el workflow `revision-por-tamano` (`.claude/workflows/revision-por-tamano.js`), que mide el diff con `scripts/medir_diff.py` y decide cuántos revisores lanzar y con qué parte del diff, y cuántos correctores y con qué modelo. Se lanza con `Workflow({name: "revision-por-tamano", args})`; los args y las reglas están en `docs/agents/revision-por-tamano.md`. Sus revisores son el agente `revisor` (`.claude/agents/revisor.md`), sin el «Under 400 words» de la skill: los modelos actuales siguen el tope al pie de la letra y reportan menos hallazgos; el brief pide todos, breves cada uno.

Los hallazgos los corrigen `implementador` con contexto nuevo, en dos pasadas que el workflow parte en correctores que no comparten archivos:

- **Pasada A**: los hallazgos graves y las mutaciones vivas. Cada corrector va con `model: fable` y `effort: high` si tiene un grave en código de producción; si no, con `model: opus` y `effort: xhigh`. En su brief, el ticket se llama `reva<spec>` (o `reva<spec>_1`, `reva<spec>_2`…): rama `i<nombre>`, base `co_t<nombre>`.
- **Pasada B**: los menores, los olores y la documentación, con `model: opus` y `effort: xhigh` (`high` si todos son documentación o diagramas). Su ticket se llama `revb<spec>`.
- Con 4 hallazgos o menos, un solo corrector (`revu<spec>`) los toma todos. Una pasada sin hallazgos no se lanza.

A cada corrector se le pasa el enlace al informe de los revisores y la lista de los hallazgos que le tocan, por su identificador. Su brief le pide comprobar primero cada hallazgo de confianza baja, con una prueba o una corrida, y arreglar solo los que se confirmen; los que descarte van en su informe con la evidencia. Corren solo las pruebas de lo que tocan sus arreglos, sin corrida completa: la suite la corre el CI en cada push. Los hallazgos de un mismo archivo van al mismo corrector, así que las pasadas casi nunca chocan; si chocan, lo resuelve quien las fusiona en la rama de integración, que corre solo las pruebas de los archivos donde resolvió un choque. Con `args.arbol`, el workflow fusiona cada pasada en esa rama, sin empujar (empuja tú una vez al terminar), y comprueba que su commit quedó dentro. Si los correctores arreglaron un grave o una mutación viva, lanza un revisor de cierre sobre lo que cambiaron; solo una ronda, y lo que halle se lo reportas al usuario. Sin `arbol`, la fusión y el cierre los haces tú. Si el resultado trae `estado: INCOMPLETA`, a alguna parte del diff no la revisó nadie o una pasada no entró: no la des por revisada.

Mientras la PR de `/implement-spec` está en borrador, el CI solo corre lint, arquitectura y migraciones. Cuando el último ticket entra a la rama de integración, ponle la etiqueta y márcala lista: `gh pr edit <n> --add-label suite-completa` y luego `gh pr ready <n>`. Desde ahí, el CI corre la suite completa en cada push. Lanza la revisión enseguida, sin esperar el verde de esa primera suite. Si sale roja, corre la prueba que falló en cada fusión de la tanda para hallar el ticket.

Para fusionar: trae `main` a la rama si cambió; ese push corre la suite. GitHub exige en `main` una PR, la rama al día y el check «Suite completa en verde (completa)», que solo existe y pasa si la suite completa corrió en la punta; no hay push directo ni forzado, tampoco del dueño. Con la suite en verde y las pasadas fusionadas, avisa al usuario con `PushNotification` y espera su OK; fusiona con ese verde. `gh pr merge` pregunta siempre (`.claude/settings.json`); el OK del usuario va antes, y luego se aprueba el aviso o se fusiona en GitHub. La regla puede no reconocer un `gh pr merge` con variables de entorno delante (`GH_REPO=… gh pr merge`) ni todas las formas de `gh api …/pulls/N/merge`: no escribas así una fusión. En `main` no se repite la suite. Con varias specs a la vez, no fusiones `main` en las demás ramas cada vez que una entra: solo en la que sigue.

### Esfuerzo por ticket

Al partir una spec, propón a cada ticket una etiqueta de esfuerzo (`esfuerzo:opus-high` o `esfuerzo:opus-xhigh`) y espera la aprobación del usuario; sin etiqueta, el ticket va en Opus medium. En `/implement-spec`, lanza cada `implementador` con el `model` y el `effort` de su etiqueta; si regresa bloqueado o con pruebas en rojo, relánzalo un escalón arriba. Anota cada agente en la tabla de medición. See `docs/agents/esfuerzo-por-ticket.md`.

### Casos por criterio

Al partir una spec, escribe debajo de cada criterio de aceptación sus casos: los datos y el resultado esperado, con los valores tal cual, para cada borde, negativa y cruce de reglas del criterio. Propónlos al usuario junto con los criterios y publícalos en el ticket. See `docs/agents/casos-por-criterio.md`.

### Ruta crítica

Al partir una spec, muestra en la propuesta su ruta crítica: la cadena más larga de bloqueos, con los minutos estimados de cada ticket por su etiqueta de esfuerzo. En cada eslabón di qué necesita el ticket del anterior; si es solo una parte, propón pasarla a un ticket chico al inicio, para que lo demás arranque en paralelo. See `docs/agents/ruta-critica.md`.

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
