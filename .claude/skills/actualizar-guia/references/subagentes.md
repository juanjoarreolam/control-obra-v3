# Plantillas de subagentes para actualizar la guía

Un subagente no sabe nada del proyecto: ponle en el prompt las rutas, lo que ya descartaste y el
formato exacto de lo que debe devolver. Lánzalos todos en el mismo turno. Sus resultados te llegan
como resumen, así que pídeles que lo largo (código, textos) vaya a un archivo del scratchpad y que
te devuelvan solo la ruta y tres líneas de lo importante.

## Explorador de módulo (paso 2)

Un agente por app nueva o cambiada. Tipo `Explore` (solo lectura) o `general-purpose` si debe
escribir el borrador de la receta. Lánzalo con `model: sonnet`.

```
Estás ayudando a actualizar la guía visual de una app Django de control de obra (repo en <ruta>).
La guía muestra capturas reales de cada pantalla sobre una base demo sembrada con los servicios de
la app. Falta cubrir la app `<app>`.

Lee `<app>/urls.py`, `<app>/views*.py`, `<app>/templates/` y los servicios del módulo (los
archivos .py que no son vistas ni modelos; el docstring de cada uno dice su interfaz), y las
pruebas de `<app>/tests/` para ver cómo arman datos. No modifiques nada ni toques la base de datos.
Ya existe `scripts/guia/sembrar_demo.py` y `scripts/guia/sembrar_cortes.py` (míralos para el
estilo: usuarios, `el_dia(mes, día, hora)`, `Demo` con obras y presupuestos) y
`scripts/guia/capturas.py` (cómo se declara una `toma`).

Devuelve, en un archivo `<scratchpad>/ficha-<app>.md`:
1. Pantallas: para cada una, la URL con sus pk, el usuario demo que la ve (las acciones en
   `cuentas/acciones.py` y la matriz de cada rol en las migraciones de datos de
   `cuentas/migrations/`, desde la `0003_roles_de_serie.py`), qué muestra y qué estado de
   datos la hace interesante (vacía no sirve).
2. Receta de sembrado: funciones de servicio con su firma y los argumentos de un ejemplo, en
   orden, con la fecha en que debe ocurrir cada paso y quién lo hace. Anota las reglas que la
   harían fallar (permisos, fechas, estados previos).
3. Dependencias: qué datos de otros módulos necesita antes.
4. Las tomas propuestas, ya escritas como llamadas `toma(...)`.
Tu respuesta final: la ruta del archivo y, en tres líneas, lo más delicado.
```

## Redactor de grupo (paso 5)

Un agente por grupo nuevo. Necesita que el servidor esté arriba (`regenerar.py --servir`).
Lánzalo con `model: sonnet`.

```
Escribe las páginas de la guía para el grupo `<grupo>` de la guía de Control de Obra (repo en
<ruta>). Mira cómo están escritas las existentes en `scripts/guia/armar_guia.py` (la función
`pag(grupo, id, título, quién, [(imagen(flujo, clave), «pie»)], «qué haces», «qué ves», nota=…,
tipo=…)`) y copia su tono: español de México, frases cortas, sin jerga técnica; quien lee es
dirección, no un programador.

Material: las capturas de `docs/guia/capturas/<flujo>/` (ábrelas con Read) y el texto de cada
pantalla con `uv run --with playwright python scripts/guia/textos.py <flujos>`.
Cada cifra de un pie o de una nota sale de lo que dice la pantalla, no de tu memoria.

Escribe solo las llamadas `pag(...)` de ese grupo, sin tocar `armar_guia.py`, en
`<scratchpad>/paginas-<grupo>.txt`, con la sangría de 4 espacios que tienen dentro de `paginas()`.
Devuelve la ruta y una línea por página.
```

## Revisor de capturas (paso 5)

Tres o cuatro agentes, cada uno con unos flujos. Solo lectura. Lánzalos con `model: sonnet`.

```
Revisa las capturas de la guía de Control de Obra (repo en <ruta>) de estos flujos: <flujos>. Están
en `docs/guia/capturas/<flujo>/<clave>-escritorio.png` y `-celular.png`; `docs/guia/capturas/
indice.json` dice qué pantalla es cada una. Las páginas armadas, con sus textos, están en
`docs/guia/guia.json`.

Para cada captura (ábrela con Read) busca: pantalla sin estilos o con iconos gigantes, página de
error o «no encontrado», texto cortado o tapado por una barra, formularios vacíos donde debería
haber datos, datos absurdos para una obra (fechas, montos, nombres) y que el título de la toma
describa lo que se ve. Para cada página de `guia.json` de esos flujos, compara cada cifra del texto
y de los pies con la pantalla (`uv run --with playwright python scripts/guia/textos.py <flujos>`
imprime el texto de cada una; necesita el servidor de `regenerar.py --servir`).

No modifiques nada. Devuelve una lista corta, una línea por defecto: flujo/clave, qué pasa y qué
arreglarías. Si todo está bien, dilo en una línea y no inventes defectos.
```
