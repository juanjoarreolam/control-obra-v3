# La plantilla de compras previas identifica la partida por su texto

La hoja Partidas de la plantilla nombra cada partida de control por presupuesto, lote y ruta de texto, y la carga la busca por esos tres textos, sin una clave estable. Se queda así para no mover esa carga: la plantilla se descarga, se llena y se sube una sola vez por obra, y si alguien renombra una partida en medio, se rechaza el archivo completo con un error que nombra la fila y se corrige rápido con quienes la suben.

## Considered Options

- **Una clave estable en la plantilla (la posición y el lote, o el pk), con el texto solo para leer:** evita el rechazo y el caso raro de abajo, pero cambia el formato de una carga que se usa una vez por obra.

## Consequences

- Queda un riesgo conocido y muy raro: si dos partidas se llaman igual en un lote y la primera sale entre descargar y subir, la «(2)» toma su nombre, y la fila escrita para la primera se carga a la otra, sin error. Se vio leyendo el código, sin medirlo.
- Si la carga deja de ser de una sola vez por obra, esta decisión se revisa.
