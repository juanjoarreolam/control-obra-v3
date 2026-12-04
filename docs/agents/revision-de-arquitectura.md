# Revisión de arquitectura

Lo que este repo agrega a la skill `improve-codebase-architecture`. La exploración, los candidatos, su fuerza, el vocabulario de codebase-design y el ciclo de preguntas después del reporte siguen como dice la skill. Aquí se agregan dos verificaciones y un formato fijo: el reporte se ordena por cómo afecta cada hallazgo al proyecto y sale de `scripts/reporte_de_arquitectura.py`, en lugar del andamio de HTML de la skill.

## Pasos

1. **Candidatos.** Explora y verifica como pide la skill: exploradores por zona y verificadores que intentan refutar cada candidato. Termina cuando cada candidato tiene veredicto y fuerza (Fuerte, Vale explorar, Especulativo) y cada bug que salió en el camino tiene su traza.
2. **Efecto real.** Un verificador por zona toma cada bug o fricción y traza el uso normal, sin URL tecleada ni POST forjado: quién tropieza (el rol), en qué pantalla, cuándo pasa, qué ve (con el mensaje y las cifras), cómo sale y qué pierde, y qué decisión, pago o registro queda mal. Es adversarial: intenta refutar el efecto, y entre dos secciones elige la de menos efecto. Termina cuando cada candidato tiene sus hallazgos o una línea de «sin efecto», y lo refutado queda como descartado con su porqué.
3. **Reporte.** Escribe el JSON (abajo) en `%LOCALAPPDATA%\Temp` y corre `uv run python scripts/reporte_de_arquitectura.py <datos.json> --abrir`. Termina cuando el script sale en 0: revisa secciones, tarjetas, marcas, enlaces y que el HTML cierre.
4. **Reporte contra el código.** Revisores por grupo de secciones (operación y cifras; rendimiento, orden, rótulos y guardas; profundidad, descartados, mapa y recomendación) buscan lo falso, lo inexacto y lo que una sección contradice de otra, con archivo:línea y la corrección lista para pegar. Corrige el JSON y vuelve a generar. Termina cuando cada corrección quedó aplicada o rechazada con su razón y el script vuelve a salir en 0.
5. **Entrega.** La ruta, lo esencial por sección y la pregunta de la skill.

Los verificadores y revisores solo leen: sin pytest ni base, porque corren en paralelo. Si una cifra de rendimiento sale de contar lecturas, lleva el camino exacto («al guardar desde la hoja») y la marca «sin medir».

Modelos: los exploradores del paso 1 y los revisores del paso 4 van con `model: sonnet`; los verificadores de los pasos 1 y 2, con `model: opus`. Ninguno hereda el de la sesión.

## Secciones

Cada hallazgo va en la sección de su efecto principal. Cada tarjeta va en la sección de su hallazgo principal y lleva las etiquetas de las demás; una tarjeta sin hallazgos va en Profundidad con su «sin efecto».

| Clave | Sección | Qué va ahí |
|---|---|---|
| `operacion` | Operación | Alguien no puede terminar su trabajo o tiene que rodear la app. |
| `rendimiento` | Rendimiento | Las cifras salen bien, pero la pantalla hace esperar. |
| `cifras` | Cifras | Un número que alguien usa para decidir o pagar sale distinto o inflado. |
| `orden` | Orden | Mismas cifras, otro orden de lectura. |
| `rotulos` | Rótulos y avisos | Cifras bien; el texto confunde o falta un aviso. |
| `guardas` | Guardas | El código no lo impide, aunque ninguna pantalla lo ofrece. |
| `profundidad` | Profundidad | Tarjetas sin efecto en la operación: valen por locality y leverage. |
| `descartados` | Descartados | Afirmaciones que la verificación refutó, para que otra revisión no las vuelva a sugerir. |

## Marcas de cada hallazgo

- **Frecuencia**: `cotidiano`, `ocasional`, `raro` o `solo forjando`. Se deduce del código y del dominio; ninguna está medida.
- **`version_de_opus`**: solo aparece al publicar una versión nueva del presupuesto.
- **`pide_decision`**: hay que decidir algo de producto, del glosario o de un ADR antes de tocar código.
- **Veredicto**: `confirmado` (traza en el código) o `plausible` (depende de datos reales).
- **`sin_medir`**: un costo de rendimiento deducido del código.

## El JSON

El script valida la forma y dice qué falta. Los textos aceptan HTML en línea (`<code>`, `<b>`). Los diagramas antes/después aceptan cualquier HTML, también `<pre class="mermaid">`.

```json
{
  "titulo": "Revisión de arquitectura · 25 oct 2026",
  "contexto": "Control de Obra · rama main",
  "resumen": "Qué se revisó y cómo se verificó.",
  "fecha_de_verificacion": "26 oct",
  "encabezado": [{"titulo": "Se reabren aquí", "texto": "6 · 8 y 25"}],
  "lecturas": [{"titulo": "Lo que traba", "tono": "bug", "texto": "…"}],
  "tarjetas": [{
    "id": "c-contratos-modifica", "numero": 9, "seccion": "operacion",
    "titulo": "Todas las pantallas del contrato…", "fuerza": "Vale explorar", "fuerza_nota": "",
    "dependencia": "in-process", "etiquetas": [{"texto": "reapertura del 14B", "tono": "historia"}],
    "archivos": ["subcontratos/views.py"], "corta": false,
    "antes": {"titulo": "Antes · …", "html": "…", "clases": ""},
    "despues": {"titulo": "Después · …", "html": "…"},
    "problema": "…", "solucion": "…", "ganancias": ["…"], "texto": "",
    "notas": [{"tono": "bug", "html": "<b>Bug confirmado.</b> …"}],
    "sin_efecto": ""
  }],
  "hallazgos": [{
    "id": "op-contrato", "seccion": "operacion", "tarjeta": "c-contratos-modifica",
    "corto": "Contrato atorado", "titulo": "…", "linea": "…",
    "quien": "…", "cuando": "…", "ve": "…", "salida": "…", "donde": "archivo:línea",
    "frecuencia": "raro", "veredicto": "confirmado",
    "version_de_opus": true, "pide_decision": false, "sin_medir": false
  }],
  "descartados": [{"afirmacion": "…", "por_que": "…", "tarjeta": "c-…"}],
  "revisado_sin_tarjeta": "Modules que se revisaron y ya son deep.",
  "recomendacion": {
    "titulo": "…", "tarjeta": "c-…", "cuerpo": "…",
    "pasos": [{"titulo": "Después, medir", "tono": "rendimiento", "html": "…"}],
    "nota": "…"
  }
}
```

- **Tarjeta corta** (`"corta": true`): sin `problema`, `solucion` ni `ganancias`; un solo párrafo en `texto`, y antes/después en cajas chicas. Es para las especulativas.
- **Tonos**: `etiquetas` usa `bug`, `historia`, `adr` o `neutro`; `notas` y `lecturas` usan `bug`, `adr`, `rendimiento` o `freno`; `pasos` usa `operacion`, `rendimiento`, `decision` o `profundidad`.
- **Orden**: las tarjetas salen en el orden del arreglo dentro de su sección, igual que los hallazgos.
