# Revisión por tamaño

La revisión de una rama (paso 7 de `/implement-spec`, o la que pida el usuario) no lanza dos revisores y dos correctores fijos. La decisión es del 19 de diciembre de 2026. La corre el workflow `.claude/workflows/revision-por-tamano.js`, que lee las cifras del diff de `scripts/medir_diff.py` y decide cuántos agentes lanza, con qué parte del diff y con qué modelo.

## Por qué

Con la tabla de medición (`%LOCALAPPDATA%\Temp\medicion-de-esfuerzo.md`) y la carga de 30 PRs fusionadas:

- Un revisor cuesta casi lo mismo sin importar el diff: casi siempre de 190 000 a 350 000 tokens (una excepción, de 84 000) y de 17 a 35 minutos en las specs #1, #2, #3, #20 y #28, que van de una carga de 650 a una de 5 960. Los diffs chicos pagaban dos revisores de Fable, y los grandes llegaban a dos revisores con diez veces más que leer: las PRs #148 y #162 (cargas de 8 500 y 7 000) necesitaron una segunda ronda de revisión.
- Cada pasada trae lo que trae: la A, de 8 a 14 hallazgos; la B, de 15 a 32. La B es la fase más larga de la revisión en cuatro de las cinco specs de la línea base (de 48 a 110 minutos) y la lleva un solo agente.

## Cómo se lanza

```
Workflow({name: "revision-por-tamano", args: {rama, carpeta, spec, pr, tickets, esfuerzoAlto, arbol, lineas}})
```

| Arg | Qué es |
|---|---|
| `rama` | La rama de integración, como está en origin. |
| `carpeta` | Una carpeta fuera del repo para el reparto (`porciones.json`), los informes y las notas de cada agente. |
| `base` | Contra qué se compara. Por omisión `main`. |
| `spec`, `pr` | Los números de la spec (o del issue) y de la PR. Con uno de los dos se nombran las ramas y las bases de cada agente (`reva150`, `rev-standards2_150`), como pide la memoria de varias specs a la vez. |
| `tickets` | Los números de los tickets, en su orden. Sin ellos, el issue de `spec` es el único ticket (un arreglo de un solo issue); sin ninguno de los dos, no hay eje Spec. |
| `esfuerzoAlto` | `true` si algún ticket lleva `esfuerzo:opus-xhigh` o más: muchas reglas que se cruzan. Cuenta como riesgo solo si el diff trae código (carga de más de 40). Las `esfuerzo:opus-high` no cuentan: casi todo ticket con lógica la lleva. |
| `ronda` | `2` en la segunda revisión de la misma rama: los nombres llevan `r2` (`reva150r2`). Por omisión, 1. |
| `arbol` | La ruta del worktree donde está sacada la rama. Con ella, el workflow fusiona cada pasada ahí (sin empujar) y hace el cierre. Sin ella, devuelve las ramas de los correctores y su commit: las fusionas tú y lanzas tú el cierre. |
| `lineas` | Las líneas con que termina cada commit. |
| `fase` | `plan` solo mide y devuelve el plan; `revisar` no corrige. Por omisión, todo. |

Los args van chicos: la notificación de fin de un workflow los repite.

Una corrida completa dura de una a tres horas y nadie la vigila: antes de lanzarla, mantén la laptop despierta (un proceso que llame `SetThreadExecutionState([uint32]2147483651)`, ver la memoria de la espera moderna) y pide al usuario que no cierre la tapa. En espera, las pruebas van de 5 a 10 veces más lento y a los ~13 min se corta la red; un agente que muere se relanza una vez, con otro nombre (`_i2`).

## Qué mide `scripts/medir_diff.py`

La **carga** es lo que el revisor lee con atención: las líneas de código de producción (Python, plantillas, CSS y JS) más una cuarta parte de las de las pruebas. Las migraciones, la documentación y lo generado no cuentan. Los **riesgos** salen de las rutas: un cambio en `cuentas/permisos.py`, `cuentas/acciones.py` u `obras/asignaciones.py` (permisos), en `cuentas/doble_envio.py`, o una migración con `RunPython` o `RunSQL` (de datos); más `esfuerzoAlto`, que viene de las etiquetas de los tickets.

Las cifras salen del script, no de un agente que las copie: el agente que lo corre solo devuelve lo que imprimió.

## Cuántos revisores

| El diff | Revisores |
|---|---|
| Carga de 40 o menos, sin riesgo | Ninguno: es configuración o documentos, y lo cubre el CI. |
| Carga de 700 o menos, sin riesgo y con tres tickets o menos | Uno solo, `ambos`: los dos ejes en una pasada (sin tickets ni spec, solo `standards`). |
| Cualquier otro | Un eje Standards y un eje Spec, cada uno con uno, dos o tres revisores: **Standards**, uno por cada 2 500 de carga; **Spec**, uno por cada 5 tickets. Con riesgo, nunca menos de uno por eje. El tope es de tres por eje: seis revisores a la vez, cada uno con un solo proceso de pytest, caben en la máquina (16 núcleos y 32 GB), y el workflow los lanza todos juntos para que los de Spec, que son los más lentos, no esperen. |

Cada revisor de Standards recibe un tramo de los archivos, por orden alfabético de app y nombre, de peso casi igual; el módulo, su prueba y su plantilla van juntos solo cuando se llaman igual. Un tramo es un corte parejo, no una función completa: el revisor puede mutar código de otro tramo para probar sus pruebas. Cada revisor de Spec recibe un grupo de tickets seguidos, y el primero (`spec1`, o el único) reporta además lo que el diff hace sin que nadie lo pidiera, en todo el diff. La lista de cada uno está en `porciones.json`.

| PR | Carga | Standards | (con 6 a 10 tickets) Spec |
|---|---|---|---|
| #58 PDF del pedido | 382 | uno solo, los dos ejes | |
| #18 Spec #1 | 650 | uno solo, si no pasa de 3 tickets | |
| #90 Spec #86 | 1 024 | 1 | 2 |
| #85 Spec #78 | 1 528 | 1 | 2 |
| #19 Spec #3 | 2 831 | 2 | 2 |
| #124 Spec #110 | 4 493 | 2 | 2 |
| #31 Spec #20 | 5 960 | 3 | 2 |
| #162 Spec #150 | 7 002 | 3 | 3 con 11 tickets |

## Cuántos correctores

Los hallazgos de todos los revisores se separan en dos pasadas, como antes: la **A** (graves y mutaciones vivas) y la **B** (menores, olores y documentación). Cada pasada se parte en correctores sin choque:

- Los hallazgos que comparten un archivo (el suyo o uno de sus «relacionados») van al mismo corrector, sean de la pasada que sean: así dos correctores no tocan el mismo archivo. Un archivo con hallazgos de las dos pasadas va con la A, que lleva también sus menores.
- Un corrector por cada 8 hallazgos de la A y por cada 12 de la B, con tope de 3 por pasada. Un solo archivo con 30 hallazgos es un solo corrector.
- Con 4 hallazgos o menos, en total, va un solo corrector (`revu`) con todos. Sin hallazgos, ninguno.
- Se llaman `reva<spec>`, `reva<spec>_1`, `reva<spec>_2`…, `revb<spec>`…, `revu<spec>` (con `r2` después del número en la segunda ronda): en su brief, el ticket se llama así, con rama `i<nombre>` y base `co_t<nombre>`. Sin número de spec ni de PR, la `<spec>` es `x`.

| Corrector | Modelo y esfuerzo |
|---|---|
| Cada corrector de la A (o `revu`) con un grave en código de producción | `fable` `high` |
| Cada uno de la A sin ese grave (mutaciones vivas y graves de pruebas) | `opus` `xhigh` |
| De la B | `opus` `xhigh`; `high` si todos sus hallazgos son documentación o diagramas |

Cada corrector comprueba primero los hallazgos de confianza baja y corre solo las pruebas de lo que toca (esto reemplaza la corrida completa del paso 2 de «Al terminar» en `.claude/agents/implementador.md`). Con `arbol`, cada pasada se fusiona en la rama en cuanto termina, de una en una, con Sonnet, sin empujar (empuja tú una vez, cuando estén todas). Como los correctores no comparten archivos, el choque es raro; si aparece, lo resuelve quien fusiona, que corre solo las pruebas de esos archivos. Quien fusiona corre siempre ruff, `makemigrations --check` y `pytest --collect-only -q`, y comprueba que el commit del corrector quedó dentro de la rama: si no, la corrida sale marcada como incompleta, no como fusionada.

## El cierre

Si los correctores arreglaron al menos un grave o una mutación viva y las pasadas se fusionaron, un revisor `cierre` revisa solo lo que cambiaron: ¿cada arreglo resuelve su hallazgo sin romper otra cosa?, ¿las pruebas nuevas se ponen rojas cuando se rompe lo que vigilan? Va en Fable high si arreglaron un grave en código de producción y en Opus xhigh si fueron solo pruebas. Es una sola ronda; si encuentra algo, se lo reportas al usuario en lugar de lanzar otra tanda. Sin `arbol`, el resultado dice que el cierre está pendiente y lo lanzas tú.

El resultado marca `estado` como `INCOMPLETA` si algún revisor falló dos veces (esa parte del diff no se revisó) o si una pasada no quedó dentro de la rama. Si fallan todos los revisores, el workflow termina con error: nunca dice «sin hallazgos».

## Lo que el reparto no ve

- Un defecto que cruza dos tramos de archivos: cada revisor lee el diff completo para entender su tramo, pero solo reporta lo del suyo. Si pasa seguido, parte Standards por los mismos grupos de tickets que Spec, con los archivos que cambió cada ticket (los commits «Fusiona i<ticket>» de la rama), en lugar de por nombre.
- Los umbrales salen de 30 PRs de una sola persona. Después de 5 specs con este workflow, revisa con el usuario si los revisores hallaron lo que la segunda ronda halló antes, si el reloj de la revisión bajó contra la línea base de `esfuerzo-por-ticket.md` y si alguna etiqueta del plan (un solo revisor, el tope de tres) sobra o falta. Los umbrales son constantes de `scripts/medir_diff.py` y del principio de `.claude/workflows/revision-por-tamano.js`.

## La medición

Los agentes del workflow no mandan cada uno su aviso. El aviso de fin trae el archivo de salida de la corrida (`<output-file>`): su `workflowProgress` da, por agente, la etiqueta, el modelo, los tokens y los milisegundos (÷ 60 000 para los minutos). De ahí salen los renglones de «Por agente»: un renglón por agente, con su pasada en la etiqueta. En «Por spec», anota el inicio y el fin de la corrida como «la revisión con sus correctores»: para compararla con la línea base, suma Revisores, Pasada A y Pasada B. Los hallazgos graves y las mutaciones vivas de cada ticket salen de los informes de los revisores, como antes.
