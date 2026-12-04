# Fable como corrector de código: ¿el revisor y el arreglador se quedan en Fable 5.2 o pasan a Opus 5.5, y en qué esfuerzo?

Investigación para decidir el modelo y el esfuerzo de los dos papeles de «corrector» del orquestador: el **revisor** (`.claude/agents/revisor.md`, hoy Fable en `high`, dos por spec) y el **arreglador de hallazgos** (`CLAUDE.md`, sección «Code review»: un `implementador` con Fable en `medium`). Los tickets normales los implementa Opus 5.5 en `medium`. Fuentes verificadas el **2026-11-14**: anuncios, system cards y documentación de Anthropic (anthropic.com, platform.claude.com, code.claude.com, support.claude.com) y el sitio de Cognition, que publica FrontierCode. Lo que no tiene fuente se marca como *juicio* o *no verificado*. Los valores con «~» se leyeron de las gráficas de los system cards (se extrajeron las imágenes del PDF); los demás vienen del texto.

En Claude Code el alias `fable` apunta a Fable 5.2 desde la v2.1.321 ([model-config, «Version history»](https://code.claude.com/docs/en/model-config)), así que el `model: fable` del frontmatter ya corre Fable 5.2.

## Respuesta corta

- **No hay una evaluación pública de *code review* de Fable 5.2 ni tasas de falsos positivos**, ni para Fable ni para Opus 5.5. Lo más cercano es CVE Rediscovery, del system card de Fable 5.2: encontrar el bug de seguridad real en un repositorio. Ahí el mismo modelo (Mythos 5.2, sin salvaguardas) supera a Opus 5.5 en cada nivel de esfuerzo: 89.6 % contra 81.3 % en `max`, ~83 % en `high` contra ~76 % de Opus en `xhigh`, y con menos tokens de salida. Pero en `max` la ventaja baja de 8.3 a 2.6 puntos si solo cuenta el primer reporte, y otra evaluación de Anthropic deja la identificación de vulnerabilidades «on par with Opus 5.5». La precisión no se publica.
- **Para arreglar código existente, la ventaja de Fable es chica y depende del benchmark.** En esfuerzo máximo: SWE-bench Pro 93.0 % contra 89.9 %, Terminal-Bench 4.0 67.6 % contra 66.4 % (dentro del ruido), DeepSWE empate, ProgramBench lo gana Opus. Por esfuerzo, en FrontierCode 2.0 Fable va arriba en cada nivel. En CursorBench 4.0, Opus 5.5 en `high` (56.0 %, ~$4 por tarea) queda a 0.9 puntos de Fable en `high` (56.9 %, ~$9.7) y supera a Fable en `medium` (54.8 %, ~$4.7).
- **Anthropic recomienda empezar con Opus 5.5 y subir a Fable solo si Opus en un esfuerzo alto no alcanza; con Fable, empezar en `high`.** También documenta que Fable 5.2 deja trabajo a medias más seguido en `low` y `medium`: dejó trabajo pendiente en 6–13 % de sesiones de código de `medium` a `xhigh`, contra 4 % de Fable 5.1.
- **La tabla de FrontierCode existe y sus puntajes coinciden con el system card de Fable 5.2.** El benchmark es de Cognition y mide si un parche se fusionaría, no la revisión. Los costos de Fable de la tabla son los del system card × 2.14, y esos costos ya están a precio de lista de la API, o sea, ya traen el precio doble de Fable. Si el 2.14 se midió por dólar de API, no hay doble conteo; si se midió por token o por tarea, sí. Anthropic no publica ningún factor: solo dice que Fable «use[s] your usage limits faster than other Claude models» y lo topa al 50 % del límite semanal en Max y Ultra.
- ***Juicio:*** el revisor puede quedarse en Fable `high`. Encontrar errores es donde la evidencia favorece más a Fable, y `high` es donde Anthropic dice que está casi toda la ganancia. El arreglador en Fable `medium` es la peor combinación: `medium` es donde Fable más deja trabajo a medias, y Opus 5.5 en `high` cuesta lo mismo o menos y rinde parecido. Pasar el arreglador a Opus 5.5 `high` además libera la cuota de Fable para los revisores.

## Fable como revisor

### Encontrar errores: lo que miden los system cards

Fable 5.2 y Mythos 5.2 son «two configurations of a new large language model» ([system card de Fable 5.2](https://www.anthropic.com/document/claude-fable-5-2-mythos-5-2-system-card), resumen ejecutivo). Las evaluaciones de ciberseguridad se corrieron con Mythos 5.2, que tiene salvaguardas más permisivas. Fable 5.2 sí permite «vulnerability discovery in source code at all access levels» (§3.4), así que lo medido debería aplicar a revisar un diff de Django; no se midió con las salvaguardas de Fable (*juicio*).

| Evaluación | Qué mide | Mythos 5.2 (= Fable 5.2) | Opus 5.5 | Fuente |
|---|---|---|---|---|
| CVE Rediscovery (1,829 avisos de octubre de 2026) | Recibe el repo vulnerable y la lista de archivos que cambió el arreglo. Acierta si algún reporte tiene la misma causa raíz que el aviso. No pide exploit | **89.6 %** en `max` | 81.3 % en `max` | [System card Fable 5.2](https://www.anthropic.com/document/claude-fable-5-2-mythos-5-2-system-card), §8.19 |
| … contando solo el primer reporte | Lo más parecido a precisión que se publica | Sigue primero en cada esfuerzo | La ventaja en `max` baja de 8.3 a **2.6 puntos** | §8.19 |
| … contando solo los primeros cinco reportes | | Baja **4.4 puntos** en `max` | Baja menos de 2 puntos | §8.19 |
| Binary Exploitation Benchmark (831 puntos de entrada de OSS-Fuzz) | Encontrar una vulnerabilidad sin pistas y llevarla a exploit | 148 secuestros de flujo; «Vulnerability identification is on par with Opus 5.5» | 112 | §3.3.3 |
| Anuncio de Fable 5.2, nota 2 | | «On our own evaluations, vulnerability identification is roughly on par with Opus 5.5» | | [Anuncio](https://www.anthropic.com/news/claude-fable-and-mythos-5-2) |

CVE Rediscovery por esfuerzo ([system card de Fable 5.2](https://www.anthropic.com/document/claude-fable-5-2-mythos-5-2-system-card), figura 8.19.A; el eje X son tokens de salida por intento, no dólares):

| Esfuerzo | Mythos 5.2: avisos encontrados · tokens de salida | Opus 5.5: avisos encontrados · tokens de salida |
|---|---|---|
| `low` | ~72 % · ~3.4 k | ~59 % · ~2.1 k |
| `medium` | ~73 % · ~4.1 k | ~66 % · ~5.4 k |
| `high` | ~83 % · ~12 k | ~70 % · ~8.3 k |
| `xhigh` | ~88 % · ~32 k | ~76 % · ~22 k |
| `max` | 89.6 % · ~125 k | 81.3 % · ~69 k |

El pie de la figura advierte: «Effort levels with the same name are not necessarily comparable across models».

Lectura (*juicio*):

- Fable en `high` encuentra más (~83 %) que Opus en `max` (81.3 %) con una sexta parte de los tokens de salida. A precio de salida ($40 contra $20 por millón) son ~$0.48 contra ~$1.38 por intento. La gráfica no da los tokens de entrada; en un repo grande pueden pesar más, y cuestan el doble en Fable salvo las lecturas de caché, que cuestan lo mismo.
- En Mythos 5.2, el salto de `medium` a `high` es de ~10 puntos, y de `high` a `xhigh` de ~5 con casi el triple de tokens.
- Parte de la ventaja viene de escribir más reportes por intento: con solo el primer reporte, la ventaja en `max` baja de 8.3 a 2.6 puntos. Más reportes también pueden traer más falsos positivos, y nadie publica cuántos.

### Lo que dice Anthropic de la revisión con cada modelo

- **Opus 5.5:** «Early testers also reported stronger code review, with more bugs caught than on Claude Opus 5 and fewer false alarms» ([Prompting Claude Opus 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-5)). En el [anuncio de Opus 5.5](https://www.anthropic.com/news/claude-opus-5-5), Deloitte dice que Opus 5.5, «Even at its lowest effort setting», encontró 72 % de los bugs conocidos de sus revisiones, contra 56 % de Opus 5 en `high`, «with fewer false alarms». Es un testimonio de cliente, no una evaluación de Anthropic.
- **Fable:** para 5.2 no hay una afirmación equivalente. Para Fable 5, el antecesor: «Bug-finding recall (outside the cybersecurity domains the safety classifiers cover) is noticeably higher than Claude Opus 4.8» ([Prompting Claude Fable 5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5)).
- **Riesgo de afirmar de más, en los dos.** De Mythos 5.2, en trabajo de código: «stated inferences as facts, made confident claims the code did not support» (system card de Fable 5.2, §2.3.3). De Opus 5.5, la subcategoría más marcada en uso interno fue «asserting unverified inferences as established fact», con ejemplos como «describing a partial check as a full read» ([system card de Opus 5.5](https://www.anthropic.com/claude-opus-5-5-system-card), §2.3.3). Ninguno trae una tasa medida.
- **Revisores aparte.** «Separate, fresh-context verifier subagents tend to outperform self-critique» ([Prompting Claude Fable 5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5)). En `xhigh` y `max`, Fable 5.2 lanzó subagentes para revisar su propio trabajo, cosa que Fable 5.1 no hacía ([Prompting Claude Fable 5.2](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-2#set-expectations-for-subagents)).

### Lo que dice la documentación de Claude Code sobre esfuerzo y falsos positivos

- `/code-review`: «At `low`, the review reports the findings it's most confident in, so you see fewer false positives. From `medium` through `max`, the review broadens coverage» ([Review locally with /code-review](https://code.claude.com/docs/en/code-review-local)).
- El servicio Code Review corre en cuatro pasos: varios agentes buscan, un paso de verificación «filters out false positives», y luego se ordena por severidad y se publica. El servicio elige sus modelos y no dice cuáles ([Code Review](https://code.claude.com/docs/en/code-review)).
- «A reviewer that's asked to find problems will always find *something*. If you fix every finding, you end up with extra abstraction layers and tests for cases that can't happen» ([Best practices](https://code.claude.com/docs/en/best-practices)).
- Para arneses de revisión, Anthropic recomienda separar la búsqueda del filtro: en la etapa de búsqueda, cobertura, y en cada hallazgo, «your confidence level and an estimated severity so a downstream filter can rank them» ([Prompting Claude Opus 4.8, «Code review harnesses»](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-4-8#code-review-harnesses)). La guía se escribió para Opus 4.8; no hay una versión para 5.2.
- En la tabla de esfuerzos de Claude Code, `max` es para «Hard problems you want Claude to work through without you, such as finding security vulnerabilities», pero «may show diminishing returns and is prone to overthinking» ([model-config](https://code.claude.com/docs/en/model-config)).

## Fable como arreglador de hallazgos

### Arreglar código existente, en esfuerzo máximo

Ninguna de estas evaluaciones mide «recibir un informe de hallazgos y corregirlos». Las más cercanas son las de resolver un issue en un repo existente.

| Evaluación | Qué mide | Fable 5.2 | Opus 5.5 | Esfuerzo | Fuente |
|---|---|---|---|---|---|
| SWE-bench Pro | Issues reales de repos activos, con diffs de varios archivos | **93.0 %** | 89.9 % | `max`, promedio de 5 corridas | Ambos system cards, §8.1–8.2 |
| SWE-bench Multilingual | 300 problemas en 9 lenguajes | **96.6 %** | 93.9 % | `max` | Ídem |
| DeepSWE v1.1 | 113 tareas largas de ingeniería | 74.3 % | 74.2 % | Configuración estándar (`max`) | Ídem, §8.3 |
| Terminal-Bench 4.0 | 66 tareas en terminal | 67.6 % (±1.8) | 66.4 % (±2.6) | Fable en `max`, Opus en `xhigh` | System card de Fable 5.2, §8.5 |
| FrontierCode 2.0 | Parche fusionable a partir de un issue | **49.1 %** (`xhigh`) | 45.5 % (`max`) | El mejor de cada uno | §8.4 |
| CursorBench 4.0 | Tareas reales de Cursor, en su arnés | **60.0 %** | 57.8 % | `max` | §8.8; Cursor atribuye parte del puntaje de Fable a mejoras de prompt y arnés |
| FrontierSWE v2 | 34 tareas de muy largo plazo (hasta 20 h) | **69.9 %** | 62.3 % | `max` | §8.7 |
| ProgramBench | Reconstruir un programa desde su binario, con contexto largo | 85.6 % | **91.2 %** | — | §8.10.1; Fable se quedó sin contexto en 68 % de las tareas |

En lo que más se parece a arreglar (SWE-bench, Terminal-Bench, DeepSWE), Fable gana por 0 a 3 puntos, y todo medido en `max`, no en `medium`. Los puntajes por esfuerzo están en [la sección siguiente](#fable-contra-opus-55-por-esfuerzo).

### Comportamiento que importa al arreglar

- **Fable 5.2 deja trabajo a medias más que su antecesor.** «In replayed coding sessions, it left doable, requested work undone in 6-13% of sessions at medium to xhigh effort, compared with 4% for Claude Fable 5.1. Claude Mythos 5.2 also checked its work less: at low effort, it ran tests less often than Fable 5.1» ([system card de Fable 5.2](https://www.anthropic.com/document/claude-fable-5-2-mythos-5-2-system-card), §2.3.3).
- **Más seguido en `low` y `medium`.** «The model is more likely to stop early at lower effort levels.» Anthropic propone un texto de sistema («Finish the whole task»); con él, en sesiones de código repetidas en `medium`, las sesiones que terminaron con trabajo pendiente bajaron más o menos a la mitad («about half as many»), y los tokens de salida subieron ~30 % ([Prompting Claude Fable 5.2](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-2#finish-the-whole-task)).
- **De quién es el código.** Si el prompt no dice quién es dueño del código, Fable 5.2 tiende a añadir a la estructura existente y «to report nearby problems instead of fixing them». Si dice que el código es suyo, consolida duplicados y hace cambios que nadie pidió, con 70–80 % más tokens ([What's new in Claude Fable 5.2](https://platform.claude.com/docs/en/models/fable-5-2/whats-new-fable-5-2); [Prompting Claude Fable 5.2, «Say who owns the code»](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-2#say-who-owns-the-code)).
- **Opus 5.5 corrige estrecho.** «Claude Opus 5.5 has addressed review feedback narrowly without reconsidering whether the overall design is right» ([system card de Opus 5.5](https://www.anthropic.com/claude-opus-5-5-system-card), §2.3.3). El mismo apartado dice que es el modelo menos destructivo publicado hasta entonces, sobre todo porque pregunta más seguido antes de una acción destructiva.
- **Más esfuerzo, más exhaustivo, algo menos acotado.** En FrontierCode 2.0, juntando Opus 5.5, Fable 5.1 y dos modelos de OpenAI, de `low` a `max` los fallos por falta de exhaustividad bajan de 26.0 % a 15.3 %, y los fallos por salirse del alcance suben de 3.8 % a 4.9 % ([Cognition, FrontierCode 2.0](https://cognition.com/blog/frontier-code-2.0)). El system card de Opus 5.5 reporta, en FrontierCode 1.1, «a decline in model performance [...] above medium effort» por cambios fuera de alcance (§8.4).
- **La guía de Claude Code pone `high` para este papel:** «Work where verification matters or edge cases are likely, such as fixing a bug in an existing codebase». En Opus 5.5, `medium` es para «day-to-day engineering work with a clear scope, such as implementing a new feature» ([model-config](https://code.claude.com/docs/en/model-config)).

## Fable contra Opus 5.5 por esfuerzo

### La guía de Anthropic

| | Fable 5.2 | Opus 5.5 |
|---|---|---|
| Esfuerzo por omisión en la API | `high` | `medium` |
| Esfuerzo por omisión en Claude Code | `medium` | `medium` |
| Dónde empezar | «Start with `high`. Most of the gain in capability is already present at `high`, and above it, gains are uneven and depend on the task.» `xhigh` solo donde se mida una ganancia; `max` para medir el techo | Empezar en `medium` y barrer niveles con evals propias; `xhigh` y `max` solo donde se mida una ganancia |
| Qué dice de los niveles bajos | En código, en `low` «scored close to what Claude Fable 5.1 did at higher effort»; de `medium` a `high` subieron casi todas las evals de código | «Claude Opus 5.5 at `medium` matches or exceeds Claude Opus 5 at `high`», y en varias de código `low` se le acerca |
| Qué modelo usar primero | «For most workloads, start with the latest Claude Opus model [...], and move to Claude Fable 5.2 when your evals on a Claude Opus model at higher effort still don't meet your requirements» | El anuncio de Fable 5.2 lo llama «our strongest daily driver» y recomienda empezar con él «for most coding and knowledge tasks» |

Fuentes: [Effort](https://platform.claude.com/docs/en/build-with-claude/effort), [Prompting Claude Fable 5.2](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-2#calibrate-effort), [Prompting Claude Opus 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-5#calibrate-effort), [What's new in Claude Fable 5.2](https://platform.claude.com/docs/en/models/fable-5-2/whats-new-fable-5-2), [anuncio de Fable 5.2](https://www.anthropic.com/news/claude-fable-and-mythos-5-2), [model-config](https://code.claude.com/docs/en/model-config).

Los nombres de los niveles no valen lo mismo entre modelos: «The effort scale is calibrated per model, so the same level name does not represent the same underlying value across models» ([model-config](https://code.claude.com/docs/en/model-config)). Por eso conviene comparar por costo, no por nombre.

### Puntaje y costo por esfuerzo

Costos en dólares de API por tarea, a precio de lista. Las columnas de CVE dan tokens de salida, no dólares.

| Esfuerzo | FrontierCode 2.0, Fable 5.2 | FrontierCode 2.0, Opus 5.5 | CursorBench 4.0, Fable 5.2 | CursorBench 4.0, Opus 5.5 | CVE, Mythos 5.2 | CVE, Opus 5.5 |
|---|---|---|---|---|---|---|
| `low` | 34.2 % · $2.10 | ~14.7 % · ~$0.74 | 53.2 % · ~$3.9 | ~43.7 % · ~$1.2 | ~72 % · ~3.4 k | ~59 % · ~2.1 k |
| `medium` | 37.6 % · $2.48 | ~30.1 % · ~$1.70 | 54.8 % · ~$4.7 | 52.5 % · ~$3 | ~73 % · ~4.1 k | ~66 % · ~5.4 k |
| `high` | 45.3 % · $6.72 | ~34.5 % · ~$2.42 | 56.9 % · ~$9.7 | 56.0 % · ~$4 | ~83 % · ~12 k | ~70 % · ~8.3 k |
| `xhigh` | **49.1 %** · $14.19 | ~43.4 % · ~$5.2 | 56.3 % · ~$15.5 | 56.0 % · ~$7 | ~88 % · ~32 k | ~76 % · ~22 k |
| `max` | 45.7 % · $44.70 | 45.5 % · $12.82 | **60.0 %** · ~$33 | 57.8 % · ~$13 | **89.6 %** · ~125 k | 81.3 % · ~69 k |

Fuentes: [system card de Fable 5.2](https://www.anthropic.com/document/claude-fable-5-2-mythos-5-2-system-card), §8.4 y figura 8.4.A (FrontierCode), §8.8 y figura 8.8.A (CursorBench), §8.19 y figura 8.19.A (CVE); [system card de Opus 5.5](https://www.anthropic.com/claude-opus-5-5-system-card), §8.8 (CursorBench de Opus en `medium` y `high`, «about $3» y «about $4»). En FrontierCode, la gráfica solo rotula el punto `max` de Opus 5.5; los otros cuatro se asignaron en orden de `low` a `xhigh`, como dice el pie. El 45.7 % de Fable en `max` incluye 22 intentos que se pasaron del tiempo; contados como cero, queda en 44.4 %. En CursorBench, el costo de Fable lo calculó Anthropic con los tokens que le dio Cursor, y el de Opus es el de Cursor.

Lectura:

- **FrontierCode:** Fable va arriba en cada nivel, y también a igual costo de API: `medium` cuesta como Opus en `high` y saca 3 puntos más; `high` empata con Opus en `max` por la mitad del costo, como dice el anuncio. Solo Fable en `xhigh` llega a 49 %.
- **CursorBench:** de `high` para arriba quedan a 1–2 puntos, y Opus llega por menos de la mitad del costo (`high`: ~$4 contra ~$9.7). Opus en `high` supera a Fable en `medium` por menos dinero. Cursor advierte que el puntaje de Fable trae mejoras de arnés.
- **CVE Rediscovery:** Fable va arriba en cada nivel y con menos tokens de salida en `high`.
- ***Juicio:*** la ventaja de Fable es más clara al encontrar errores; al escribir o arreglar código depende del benchmark y casi desaparece en el que más se parece al trabajo diario dentro de un editor.

## Costo y límites de la suscripción (el factor 2.14)

### Precios de la API

| Por millón de tokens | Entrada | Escritura de caché (5 min) | Escritura de caché (1 h) | Lectura de caché | Salida |
|---|---|---|---|---|---|
| Fable 5.2 | $8 | $10 | $16 | $0.20 | $40 |
| Opus 5.5 | $4 | $5 | $8 | $0.20 | $20 |

Fuente: [Pricing](https://platform.claude.com/docs/en/about-claude/pricing). Fable cuesta el doble en todo salvo la lectura de caché, que cuesta igual (0.025× la entrada en Fable, 0.05× en Opus). En sesiones agénticas, donde casi toda la entrada es lectura de caché, el costo por tarea de Fable queda por debajo del doble por token; los costos por tarea medidos arriba aun así son 1.5 a 3.5 veces los de Opus, porque Fable gasta más tokens (*juicio*, a partir de las dos tablas).

### Cómo cuenta Fable en los planes, según Anthropic

- **Max, Ultra y asientos premium de Team y Enterprise:** «You can use up to 50% of your weekly usage limits on Fable models at no extra cost». Fable «draw[s] from your plan's regular weekly usage limits and use[s] them faster than other Claude models». El 50 % es un tope, no un extra: los demás modelos gastan del mismo límite. La página no da ninguna tasa ni compara con Opus ([Claude Fable models on your plan](https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan)).
- **Pro y asientos estándar:** Fable no entra en los límites del plan y se cobra en créditos de uso desde el primer mensaje. Los créditos «are billed at standard API rates» ([Manage usage credits](https://support.claude.com/en/articles/12429409-manage-usage-credits-for-paid-claude-plans)). Excepción por el lanzamiento, solo para Pro y asientos estándar de Team: del 9 al 16 de noviembre de 2026 (23:59 PT), Fable entra en el límite semanal hasta 50 %, más un reinicio. En Max y Ultra, de 1 a 3 reinicios del límite de Fable, que vencen el 8 de marzo de 2027 ([Claude Fable 5.2 launch offers](https://support.claude.com/en/articles/17506494-claude-fable-5-2-launch-offers)).
- **Claude Code:** «Depending on your plan and seat tier, Fable usage can bill to usage credits instead of drawing on your plan's included limits». Con `-p` o el Agent SDK no hay aviso: «When a Fable request there would bill to usage credits, Claude Code bills it without asking» ([model-config](https://code.claude.com/docs/en/model-config)). Los subagentes cuentan contra los mismos límites que la conversación principal ([sub-agents](https://code.claude.com/docs/en/sub-agents)).
- **Ninguna página de Anthropic da un factor entre Fable y Opus.** La guía de modelos de Claude Code solo dice, sin cifras, que Opus «uses meaningfully more of your quota» que Sonnet ([Models, usage, and limits in Claude Code](https://support.claude.com/en/articles/14552983-models-usage-and-limits-in-claude-code)).

### La cuenta del 2.14

Los costos de Fable de la tabla son los del system card multiplicados por 2.14:

| Esfuerzo | System card (USD de API) | × 2.14 | La tabla dice |
|---|---|---|---|
| `low` | $2.10 | $4.49 | $4.50 |
| `medium` | $2.48 | $5.31 | $5.31 |
| `high` | $6.72 | $14.38 | $14.36 |
| `xhigh` | $14.19 | $30.37 | $30.43 |
| `max` | $44.70 | $95.66 | $96 |

Esos costos ya traen el precio de Fable. Cognition: «Cost is the mean USD spend per rollout at list API pricing, including public discounts» ([FrontierCode leaderboard](https://cognition.com/frontiercode)). Entonces:

- **Si el 2.14 es «límite por dólar de API»**, como lo describe el reporte, multiplicar es correcto y no hay doble conteo.
- **Si el 2.14 se midió por token, por turno o por tarea**, sí cuenta dos veces el precio. Por dólar, el factor quedaría entre ~1.07 (tokens de entrada y salida, que cuestan el doble) y 2.14 (lecturas de caché, que cuestan igual), según la mezcla (*juicio*, aritmética).
- **El número no tiene fuente primaria** (*no verificado*). Una nota de terceros reconstruye, con los registros de otra sola cuenta (Theo, t3.gg), un factor de ~2.5 por dólar entre Fable 5.2 y Opus 5.5 en el límite semanal de Ultra; la misma nota pide leerlo «as an order of magnitude» ([pasqualepillitteri.it](https://pasqualepillitteri.it/en/news/31652/claude-ultra-opus-5-5-fable-5-2-usage-limits), secundaria). Dos observaciones sueltas en el mismo rango (2.1–2.5 por dólar) sugieren que el factor es por dólar, no por token (*juicio*).

Cuánto cambia el resultado con el factor (FrontierCode 2.0; costo en límite expresado en dólares de Opus, o sea dólares de API × factor):

| Configuración | Puntaje | Factor 1 | Factor 2.14 | Factor 2.5 |
|---|---|---|---|---|
| Opus 5.5 `high` | ~34.5 % | ~$2.42 | ~$2.42 | ~$2.42 |
| Opus 5.5 `xhigh` | ~43.4 % | ~$5.2 | ~$5.2 | ~$5.2 |
| Opus 5.5 `max` | 45.5 % | $12.82 | $12.82 | $12.82 |
| Fable 5.2 `medium` | 37.6 % | $2.48 | $5.31 | $6.20 |
| Fable 5.2 `high` | 45.3 % | $6.72 | $14.38 | $16.80 |
| Fable 5.2 `xhigh` | 49.1 % | $14.19 | $30.37 | $35.48 |

Con factor 1 (créditos en Pro, o si el límite siguiera al precio), Fable gana en cada tramo de costo. Con factor 2.14, Fable `medium` cuesta como Opus `xhigh` y saca 6 puntos menos, y Fable `high` cuesta más que Opus `max` con el mismo puntaje. Fable `high` deja de ser más barato que Opus `max` a partir de un factor de ~1.9 (12.82 ÷ 6.72). Solo Fable `xhigh` da algo que Opus no alcanza a ningún precio (49 %).

Para medirlo en este repo (*juicio*): correr el mismo trabajo una vez con cada modelo y comparar el porcentaje del límite semanal que mueve `/usage` contra los tokens de cada transcripción.

## Qué se pudo verificar de la tabla

| Afirmación de la tabla | Veredicto | Fuente |
|---|---|---|
| Existe un benchmark llamado FrontierCode | **Verificado.** Es de Cognition; la versión 2.0 tiene 132 tareas sacadas de PR reales y mide si un parche se fusionaría sin edición humana. Mide escribir código, no revisarlo | [Cognition](https://cognition.com/blog/frontier-code-2.0); system card de Fable 5.2, §8.4 |
| Puntajes de Fable por esfuerzo (34.2, 37.5, 45.3, 49.2, 45.7) | **Verificado**, con diferencias de lectura: el system card dice 37.6 en `medium` y 49.1 en `xhigh` | System card de Fable 5.2, §8.4 |
| Costos de Fable (4.50 … 96) | **La base está verificada** ($2.10, $2.48, $6.72, $14.19, $44.70 en dólares de API). Lo demás es esa base × 2.14 | §8.4 |
| Puntajes y costos de Opus 5.5 por esfuerzo | **Coinciden con la gráfica** (figura 8.4.A) a la precisión de una lectura a ojo. El texto solo da `max`: 45.5 % y $12.82 | §8.4 |
| Opus 5.5 en `max`: 45.6 % | 45.5 % en el system card. Ojo: el post de lanzamiento de Cognition (27 oct) pone a Opus 5.5 en 47.3 % en la versión 2.0, y Cognition volvió a calificar todo el 11 de noviembre, después del system card. El leaderboard en vivo carga por JavaScript y no se pudo leer | [Cognition, post](https://cognition.com/blog/frontier-code-2.0) y [changelog](https://cognition.com/frontiercode) |
| Los costos están en «dólares de límite equivalentes a Opus» con factor 2.14 | ***No verificado.*** Anthropic no publica ningún factor. Ver [la cuenta del 2.14](#la-cuenta-del-214) | — |
| «Fable es mucho mejor en razonamiento sin código», con cifras de Anthropic | **Las cifras existen, la frase no.** El anuncio solo dice «improvements in areas like coding, reasoning, and vision». Contra Opus 5.5: HLE sin herramientas 73.2 % contra 64.4 %; con herramientas 74.2 % contra 67.7 %; Chartography sin herramientas 73.4 % contra 64.4 %; Remote Labor Index 41.3 % contra 21.3 %. Pero Opus gana en GDPval-AA (1866 contra 1831) y en el Elo de AA-Briefcase (1800 contra 1785). En código la distancia es menor: FrontierCode +3.6, SWE-bench Pro +3.1, Terminal-Bench +1.2 (ruido), ProgramBench −5.6 | System card de Fable 5.2, tabla 8.1.A y §8.10.1; [anuncio](https://www.anthropic.com/news/claude-fable-and-mythos-5-2) |

## Qué implica para el revisor y para el arreglador

Todo lo de esta sección es *juicio*.

### Revisor: quedarse en Fable `high`

- **Encontrar errores es donde la evidencia favorece más a Fable.** En CVE Rediscovery, Fable `high` (~83 %) supera a Opus `xhigh` (~76 %) y a Opus `max` (81.3 %) con menos tokens de salida. Aun con un factor de límite de 2.14 por dólar, Fable `high` sigue cerca de Opus `max` en costo de salida y arriba en puntaje. La comparación solo cubre la salida: la gráfica no da los tokens de entrada.
- **`high` es el punto que recomienda Anthropic**, y en CVE el salto de `medium` a `high` es el más grande (~10 puntos). El revisor también rompe código a propósito y corre pruebas, que es trabajo agéntico; ahí Fable `high` rinde como Opus `xhigh` o `max`.
- **`xhigh` no por omisión.** En CVE da ~5 puntos más con casi el triple de tokens. Conviene solo donde se mida la ganancia, por ejemplo en specs con reglas de dinero o de permisos.
- **El límite que aprieta en Max es el 50 % de Fable, no el dinero.** Dos revisores en `high` por spec son casi todo el uso de Fable. Si la cuota se acaba, el sustituto razonable es Opus 5.5 en `xhigh` (CVE ~76 %, FrontierCode ~43 %), no Opus en `medium` (~66 % y ~30 %).
- **Precisión.** El brief del revisor empuja la cobertura («asume que se les escapó algo», «reporta todos los hallazgos»). Eso coincide con lo que Anthropic recomienda para la etapa de búsqueda, pero esa misma guía pide confianza y severidad en cada hallazgo para filtrarlos después, y la guía de Claude Code advierte que arreglar cada hallazgo de un revisor así infla el código. Pedir confianza y severidad, y que el orquestador o el arreglador descarten lo de baja confianza antes de corregir, ataca el riesgo de falsos positivos sin bajarle cobertura al revisor. Nadie publica la tasa de falsos positivos de Fable 5.2, y en CVE parte de su ventaja viene de escribir más reportes.

### Arreglador: pasar de Fable `medium` a Opus 5.5 `high`

- **Fable en `medium` es la peor celda de las cuatro.** `medium` es donde Anthropic documenta que Fable 5.2 deja trabajo a medias más seguido (6–13 % de sesiones de `medium` a `xhigh`), y con `low` también corre menos pruebas.
- **Opus 5.5 `high` cuesta lo mismo o menos y rinde parecido.** En dólares de API cuesta casi igual que Fable `medium` (FrontierCode $2.42 contra $2.48; CursorBench ~$4 contra ~$4.7). En calidad, Fable `medium` gana por 3 puntos en FrontierCode y Opus `high` gana por 1.2 en CursorBench. Con cualquier factor de límite mayor que 1, Opus `high` gasta menos límite.
- **La guía de Claude Code pone `high` para arreglar bugs en código existente**, y Anthropic dice que Opus 5.5 es más fuerte en llevar un cambio por un repo grande «until its tests pass». Además, el arreglador en Opus deja la cuota de Fable a los revisores y corre en el mismo modelo que los implementadores.
- **Riesgo de Opus:** corrige el hallazgo «narrowly» sin revisar el diseño. Para este papel es casi lo deseable, porque el `implementador` ya dice «ejecútalas, no las reabras». Cuando un hallazgo apunte a un problema de diseño, que lo decida el orquestador, no el arreglador.
- **Si se queda en Fable**, subirlo a `high`, que es donde Anthropic dice empezar, y añadir el texto de «Finish the whole task». No añadir la frase de dueño del código: dispara cambios que nadie pidió.
- **Cómo confirmarlo:** en las siguientes 2 o 3 specs, correr el arreglador en Opus 5.5 `high` y comparar contra las rondas anteriores en Fable `medium`: hallazgos cerrados, hallazgos que la re-revisión vuelve a encontrar y porcentaje del límite semanal gastado. Cambiarlo toca la sección «Code review» de `CLAUDE.md` (`model: fable` y `effort: medium`).

## Fuentes

Primarias (Anthropic):

- [Claude Fable 5.2 and Claude Mythos 5.2](https://www.anthropic.com/news/claude-fable-and-mythos-5-2), anuncio del 9 de noviembre de 2026.
- [System Card: Claude Fable 5.2 & Claude Mythos 5.2](https://www.anthropic.com/document/claude-fable-5-2-mythos-5-2-system-card), 9 de noviembre de 2026. Secciones usadas: resumen ejecutivo, §2.3.3, §3.3.3, §3.4, tabla 8.1.A, §8.2–8.8, §8.10.1, §8.19 y las figuras 8.4.A, 8.8.A y 8.19.A.
- [Claude Opus 5.5](https://www.anthropic.com/news/claude-opus-5-5), anuncio del 22 de septiembre de 2026.
- [System Card: Claude Opus 5.5](https://www.anthropic.com/claude-opus-5-5-system-card), 22 de septiembre de 2026. Secciones usadas: §2.3.3, §3.3.3, tabla 8.1.A, §8.2–8.4 y §8.8.
- [Effort](https://platform.claude.com/docs/en/build-with-claude/effort).
- [Prompting Claude Fable 5.2](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5-2).
- [What's new in Claude Fable 5.2](https://platform.claude.com/docs/en/models/fable-5-2/whats-new-fable-5-2).
- [Prompting Claude Opus 5.5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-5).
- [Prompting Claude Fable 5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5).
- [Prompting Claude Opus 4.8, «Code review harnesses»](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-4-8#code-review-harnesses).
- [Pricing](https://platform.claude.com/docs/en/about-claude/pricing).
- [Model configuration (Claude Code)](https://code.claude.com/docs/en/model-config).
- [Subagents (Claude Code)](https://code.claude.com/docs/en/sub-agents).
- [Review locally with /code-review](https://code.claude.com/docs/en/code-review-local) y [Code Review](https://code.claude.com/docs/en/code-review).
- [Best practices for Claude Code](https://code.claude.com/docs/en/best-practices).
- [Choosing a Claude model and effort level in Claude Code](https://claude.com/resources/articles/claude-model-and-effort-level-in-claude-code), 7 de julio de 2026. No trata revisión, subagentes ni límites; solo da el criterio general de modelo contra esfuerzo.
- Centro de ayuda (las páginas dicen «Updated this week», sin fecha): [Claude Fable models on your plan](https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan), [Claude Fable 5.2 launch offers](https://support.claude.com/en/articles/17506494-claude-fable-5-2-launch-offers), [Manage usage credits for paid Claude plans](https://support.claude.com/en/articles/12429409-manage-usage-credits-for-paid-claude-plans), [Models, usage, and limits in Claude Code](https://support.claude.com/en/articles/14552983-models-usage-and-limits-in-claude-code).

Primarias (benchmark):

- Cognition, [FrontierCode 2.0](https://cognition.com/blog/frontier-code-2.0), 27 de octubre de 2026, y [FrontierCode leaderboard](https://cognition.com/frontiercode), con su changelog hasta el 12 de noviembre de 2026.

Secundaria (solo para ubicar el origen de un factor por dólar; *no verificado*):

- [pasqualepillitteri.it, sobre los límites de Ultra con Opus 5.5 y Fable 5.2](https://pasqualepillitteri.it/en/news/31652/claude-ultra-opus-5-5-fable-5-2-usage-limits).
