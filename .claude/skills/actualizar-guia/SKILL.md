---
name: actualizar-guia
description: Actualiza la guía visual para dirección de Control de Obra (capturas reales de la app, guía interactiva) y republica su artifact. Úsala siempre que el usuario pida actualizar, regenerar o revisar la guía o su artifact, volver a tomar capturas, o diga que entró un corte, módulo o pantalla nueva y la guía quedó atrás, aunque no mencione la palabra «skill». Cubre desde ver qué cambió hasta publicar, repartiendo el trabajo en subagentes donde de verdad acelera.
---

# Actualizar la guía y su artifact

La guía vive en `scripts/guia/` (README ahí) y sale en `docs/guia/` (ignorada por git). Su artifact
es `https://claude.ai/artifact/MbK7aCJzPDQCtcU5gsEqQ6`: se republica siempre sobre ese enlace, para
que nadie pierda la dirección. `scripts/guia/ULTIMA_ACTUALIZACION` guarda el commit con el que se
publicó por última vez.

El flujo caro ya está automatizado en un solo comando (~6 min): `regenerar.py` recrea la base demo,
siembra, toma las capturas en varios navegadores a la vez, arma la guía y deja lista la pieza del
artifact. Lo que cuesta tiempo de verdad es lo que cambia con la app: sembrar datos de pantallas
nuevas, escribir sus textos y revisar el resultado. Ahí es donde se reparten subagentes.

## 1. Diagnóstico (tú solo, un minuto)

```bash
python scripts/guia/cambios.py          # qué tocó pantallas desde la última actualización
```

Lee también la frase de `scripts/guia/ULTIMA_ACTUALIZACION`: si dice «artifact por republicar», la
vez anterior se regeneró sin publicar (no estaba la herramienta Artifact). Díselo al usuario: el
enlace muestra una guía más vieja que ese commit.

Con la base demo sembrada (si no existe, `uv run python scripts/guia/regenerar.py --solo-base` la
crea en un minuto):

```bash
uv run --with playwright python scripts/guia/cobertura.py   # pantallas de la app sin captura
```

(El entorno de cada comando es el de `regenerar.py`: `POSTGRES_DB=co_guia_demo` y las `R2_*` del S3
local. Los scripts de la guía lo ponen solos; para correr un script suelto, exporta esas variables.)

Decide el caso:

- **A. Solo cambió lo que hay** (datos, textos, estilos, cifras): salta al paso 4.
- **B. Hay pantallas o módulos nuevos**: sigue en el paso 2.
- **C. Cambió una pantalla que ya está en la guía** (otro orden, otros botones): basta recapturar
  su flujo (`--solo flujo`) y repasar su texto en el paso 5.

## 2. Pantallas nuevas: ficha y receta por módulo (subagentes, en paralelo)

Lanza un subagente de solo lectura por app o módulo nuevo, todos en el mismo turno. Cada uno
devuelve una **ficha**: las pantallas (URL, rol que la ve, qué muestra), y la **receta de
sembrado**: qué funciones de servicio llamar, con qué argumentos, en qué fechas y con qué usuario,
para que la pantalla salga con datos creíbles. Plantilla en `references/subagentes.md`.

Esto es lo que más ahorra: leer los servicios y las pruebas de un módulo toma muchos minutos y
ensucia tu contexto; la ficha te llega resumida.

## 3. Sembrar y capturar lo nuevo (tú, en serie)

No repartas esto: todos comparten una sola base y el calendario simulado viaja por fechas, así que
dos sembrados a la vez se pisan. Lo único paralelizable es que los agentes **escriban borradores**
de las funciones, que tú integras:

1. Agrega una función por módulo a `scripts/guia/sembrar_cortes.py` y llámala desde `sembrar()`.
   Usa los servicios de la app, nunca filas a mano, y viaja con `el_dia(mes, día, hora)` a las
   fechas en que de verdad habría pasado (así salen cumplimientos, saldos y avisos coherentes).
2. Prueba sobre una copia de la base sembrada, para no resembrar entero en cada intento:
   `docker exec control-obra-v2-db createdb -U control_obra -T co_guia_demo co_guia_base` y, antes
   de cada prueba, recréala desde esa copia. `sembrar_cortes.py` corre sola sobre una base ya
   sembrada.
3. Agrega las `toma(...)` a `tomas()` en `capturas.py` (flujo nuevo = grupo nuevo en la guía).
4. Corre `regenerar.py --sin-sembrar --solo flujo1,flujo2` solo cuando ya sembraste bien.

## 4. Regenerar

```bash
uv run python scripts/guia/regenerar.py                          # todo, desde cero (~6 min)
uv run python scripts/guia/regenerar.py --sin-sembrar --solo programa
uv run python scripts/guia/regenerar.py --sin-sembrar --sin-capturas   # solo rearma: cambiaron textos
```

Córrelo en segundo plano si vas a hacer otra cosa mientras. Termina con el fragmento del artifact
en `docs/guia/artifact/Guia_Control_de_Obra.html` y avisa si alguna pantalla respondió con error o
si la guía rebasa los 16 MB del artifact (baja la calidad JPEG sola).

## 5. Textos y revisión (subagentes, en paralelo)

**Redactores.** Para cada grupo nuevo, un subagente lee las capturas y el texto de cada pantalla
(`textos.py`, con `regenerar.py --servir` corriendo) y escribe sus páginas `pag(...)` en un
archivo del scratchpad. Tú los pegas en `armar_guia.py` y cuidas lo transversal: la lista `GRUPOS`
(color y número), la tabla de roles, los usuarios demo, la página «Qué hay hoy y qué sigue» y el
texto del ciclo de la portada. Cada agente escribe su propio archivo, así no se pisan.

**Revisores.** Con la guía ya armada, reparte los flujos entre 3 o 4 subagentes que revisan las
capturas y los textos contra la pantalla real y devuelven una lista de defectos: pantallas sin
estilos, páginas de error, texto cortado o tapado, datos incoherentes y leyendas con cifras que ya
no coinciden. Es la tarea donde más contexto se gasta (imágenes grandes) y la más fácil de
repartir. Plantilla en `references/subagentes.md`. Corrige lo que reporten y vuelve al paso 4 solo
para los flujos afectados.

## 6. Publicar y cerrar

1. Publica con la herramienta Artifact sobre `url` el archivo `docs/guia/artifact/Guia_Control_de_Obra.html`
   (`description` de una frase, `label` corto). Si en la sesión no se cargó `artifact-design`,
   cárgala antes; el archivo ya trae título, tema claro y oscuro y gutter de celular.
2. Escribe en `scripts/guia/ULTIMA_ACTUALIZACION` el commit actual, la fecha y una frase.
3. `uv run ruff format scripts/guia` y `uv run ruff check scripts/guia`; actualiza el README de la
   guía si cambió algo del flujo.
4. Al usuario, en pocas líneas: qué entró, cuántas páginas, el enlace y lo que dejaste sin commit.

## Dónde no usar subagentes

| Tarea | Por qué se hace sola |
|---|---|
| Sembrar y probar datos | Base única y reloj simulado: en paralelo se pisan |
| `regenerar.py` | Ya reparte las capturas en procesos; otro agente no suma |
| Publicar el artifact | Una sola llamada; el contenido ya está listo |
| Integrar los bloques en `armar_guia.py` | Un solo archivo; los agentes entregan texto y tú lo unes |

Las trampas de este entorno (Windows, S3, estáticos, codificación) están en
`references/trampas.md`: léelo antes de la primera corrida o si algo falla sin explicación.
