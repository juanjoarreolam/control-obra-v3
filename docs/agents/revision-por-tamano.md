# Revisión y corrección por tamaño

La revisión de una rama (paso 7 de `/implement-spec`, o la que pida el usuario) no lanza dos revisores y dos correctores fijos. La corren dos workflows:

- `.claude/workflows/revision-por-tamano.js` lee las cifras del diff de `scripts/medir_diff.py` y decide cuántos revisores lanza y con qué parte del diff. Al terminar, le pasa los hallazgos al otro.
- `.claude/workflows/correccion-por-tamano.js` reparte los hallazgos entre los correctores que pida su tamaño, los fusiona en la rama y cierra. También se lanza solo, con hallazgos de cualquier origen.

Medir el diff se decidió el 19 de diciembre de 2026. El 21 de diciembre, con la salida de Opus 5.6, el usuario decidió pasar a los revisores de Fable a Opus, darles a los correctores su propio workflow y quitar las pasadas A y B. Los dos van en `xhigh`: lo que se les escape a ellos ya no lo revisa nadie.

## Por qué

Con lo medido en las specs de diciembre de 2026 y la carga de 30 PRs fusionadas:

- Un revisor cuesta casi lo mismo sin importar el diff: casi siempre de 190 000 a 350 000 tokens (una excepción, de 84 000) y de 17 a 35 minutos en las specs #1, #2, #3, #20 y #28, que van de una carga de 650 a una de 5 960. Los diffs chicos pagaban dos revisores de Fable, y los grandes llegaban a dos revisores con diez veces más que leer: las PRs #148 y #162 (cargas de 8 500 y 7 000) necesitaron una segunda ronda de revisión.
- Con las pasadas fijas, la de los graves (A) traía de 8 a 14 hallazgos y la de los menores (B), de 15 a 32, cada una con un solo agente. La B era la fase más larga de la revisión en cuatro de esas cinco specs (de 48 a 110 minutos). Ahora todos los hallazgos van en una lista y se parten entre los correctores que pida.

## Cómo se lanza

```
Workflow({name: "revision-por-tamano", args: {rama, carpeta, spec, pr, tickets, arbol, lineas}})
```

| Arg | Qué es |
|---|---|
| `rama` | La rama de integración, como está en origin. |
| `carpeta` | Una carpeta fuera del repo para el reparto (`porciones.json`), los informes y las notas de cada agente. |
| `base` | Contra qué se compara. Por omisión `main`. |
| `spec`, `pr` | Los números de la spec (o del issue) y de la PR. Con uno de los dos se nombran las ramas y las bases de cada agente (`corr150`, `rev-standards2_150`), como pide la memoria de varias specs a la vez. |
| `tickets` | Los números de los tickets, en su orden. Sin ellos, el issue de `spec` es el único ticket (un arreglo de un solo issue); sin ninguno de los dos, no hay eje Spec. |
| `ronda` | `2` en la segunda revisión de la misma rama: los nombres llevan `r2` (`corr150r2`). Por omisión, 1. |
| `arbol` | La ruta del worktree donde está sacada la rama. Con ella, cada corrector se fusiona ahí (sin empujar) y hay cierre. Sin ella, devuelve las ramas de los correctores y su commit: las fusionas tú y lanzas tú el cierre. |
| `lineas` | Las líneas con que termina cada commit. |
| `fase` | `plan` solo mide y devuelve el plan; `revisar` no corrige. Por omisión, todo. |

Los args van chicos: la notificación de fin de un workflow los repite.

Una corrida completa dura de una a tres horas y nadie la vigila: antes de lanzarla, mantén la laptop despierta (un proceso que llame `SetThreadExecutionState([uint32]2147483651)`, ver la memoria de la espera moderna) y pide al usuario que no cierre la tapa. En espera, las pruebas van de 5 a 10 veces más lento y a los ~13 min se corta la red; un agente que muere se relanza una vez, con otro nombre (`_i2`).

### Solo corregir

```
Workflow({name: "correccion-por-tamano", args: {rama, carpeta, informes, spec, pr, arbol, lineas}})
```

Para lo que halló un cierre, una suite roja, una revisión con `fase: "revisar"` o una lista del usuario. `informes` son las rutas de los archivos con los hallazgos: el `informe.md` de un revisor, o uno que escribas tú en `carpeta` con el archivo, qué está mal y si es grave. Un agente los pasa a una lista antes de repartir. Los demás args son los de arriba; `fase: "plan"` solo devuelve el reparto.

## Qué mide `scripts/medir_diff.py`

La **carga** es lo que el revisor lee con atención: las líneas de código de producción (Python, plantillas, CSS y JS) más una cuarta parte de las de las pruebas. Las migraciones, la documentación y lo generado no cuentan. Los **riesgos** salen de las rutas: un cambio en `cuentas/permisos.py`, `cuentas/acciones.py` u `obras/asignaciones.py` (permisos), en `cuentas/doble_envio.py`, o una migración con `RunPython` o `RunSQL` (de datos).

Las cifras salen del script, no de un agente que las copie: el agente que lo corre solo devuelve lo que imprimió.

## Cuántos revisores

Todos van con el agente `revisor` (`.claude/agents/revisor.md`), en Opus `xhigh`. No llevan el «Under 400 words» de la skill: los modelos actuales siguen el tope al pie de la letra y reportan menos hallazgos. El brief pide todos, breves cada uno.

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

Los hallazgos de todos los revisores van en una sola lista, graves y menores juntos:

- Los que se arreglan en el mismo archivo van al mismo corrector. Los «relacionados» (otros archivos que el arreglo tiene que cambiar) solo inclinan: un grupo va al corrector con el que más archivos comparte, si ahí cabe. Hasta el 22 de diciembre también juntaban, y encadenaban casi todo: en la PR #182, 62 de 71 hallazgos cayeron en un solo corrector, que tardó 45 minutos contra 2 a 4 de los otros cinco. Con el reparto de ahora, esos 71 salen de 10 a 14 por corrector.
- Un grave o una mutación viva pesa 3 y cualquier otro, 2. Va un corrector por cada 24 de peso (ocho graves o doce menores), con tope de 6 y cuatro a la vez. Cada uno lleva su parte pareja y a lo más 3 de peso extra, salvo que un solo archivo pese más: con 30 hallazgos, es un solo corrector.
- A cada corrector se le dice qué archivos puede cambiar también otro, y de quién son. En los ajenos cambia solo lo que pide su hallazgo.
- Cada corrector recibe primero sus graves y sus mutaciones vivas.
- Se llaman `corr<spec>` si es uno solo, o `corr<spec>_1`, `corr<spec>_2`… (con `r2` después del número en la segunda ronda): en su brief, el ticket se llama así, con rama `i<nombre>` y base `co_t<nombre>`. Sin número de spec ni de PR, la `<spec>` es `x`.

Todos son `implementador` con contexto nuevo, en Opus `xhigh`: los graves, las pruebas, los menores y la documentación. El modelo, los pesos y los topes son constantes del principio de `correccion-por-tamano.js`.

Cada corrector comprueba primero los hallazgos de confianza baja y corre solo las pruebas de lo que toca (esto reemplaza la corrida completa del paso 2 de «Al terminar» en `.claude/agents/implementador.md`). Con `arbol`, cada corrector se fusiona en la rama en cuanto termina, de uno en uno, con Sonnet, sin empujar (empuja tú una vez, cuando estén todos). Antes de terminar, cada corrector trae a su rama la punta local, con lo de los que acabaron antes, y resuelve ahí lo que choque. Si aun así choca al fusionarlo, quien fusiona no lo toca: lo resuelve un agente en Opus `xhigh`, porque ahí se juntan dos arreglos. Quien fusiona corre siempre ruff, `makemigrations --check` y `pytest --collect-only -q`, y comprueba que el commit del corrector quedó dentro de la rama: si no, la corrida sale marcada como incompleta, no como fusionada.

## El cierre

Si los correctores arreglaron al menos un grave o una mutación viva, o si dos chocaron al fusionarse, un revisor `cierre` revisa solo lo que cambiaron: ¿cada arreglo resuelve su hallazgo sin romper otra cosa?, ¿las pruebas nuevas se ponen rojas cuando se rompe lo que vigilan? Va en Opus `xhigh`. Es una sola ronda; si encuentra algo, se lo reportas al usuario en lugar de lanzar otra tanda. Sin `arbol`, el resultado dice que el cierre está pendiente y lo lanzas tú.

El resultado trae `estado` si algo quedó incompleto: un revisor que falló dos veces (esa parte del diff no se revisó), un corrector que falló dos veces (sus hallazgos siguen sin arreglar), un archivo de hallazgos que no se pudo leer o un corrector que no quedó dentro de la rama. Si fallan todos los revisores, el workflow termina con error: nunca dice «sin hallazgos».

## Lo que el reparto no ve

- Un defecto que cruza dos tramos de archivos: cada revisor lee el diff completo para entender su tramo, pero solo reporta lo del suyo. Si pasa seguido, parte Standards por los mismos grupos de tickets que Spec, con los archivos que cambió cada ticket (los commits «Fusiona i<ticket>» de la rama), en lugar de por nombre.
- Los umbrales salen de 30 PRs de una sola persona. Después de 5 specs con este workflow, revisa con el usuario si los revisores hallaron lo que la segunda ronda halló antes y si algún umbral del plan (un solo revisor, el tope de tres) sobra o falta. Los umbrales son constantes de `scripts/medir_diff.py` y del principio de los dos workflows.

## Cuánto tardó y gastó

Los agentes del workflow no mandan cada uno su aviso. El aviso de fin trae el archivo de salida de la corrida (`<output-file>`): su `workflowProgress` da, por agente, la etiqueta, el modelo, los tokens y los milisegundos (÷ 60 000 para los minutos). Míralo si el usuario pregunta cuánto tardó o gastó una revisión.
