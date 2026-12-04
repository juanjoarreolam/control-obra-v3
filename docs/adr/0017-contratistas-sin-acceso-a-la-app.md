# Los contratistas no entran a la app: el avance lo captura solo la constructora

Los contratistas (los de subcontrato y los de destajo) ya no tienen usuario en la app. El avance de lo que ejecutan lo captura el residente o control de obra, igual que el de la mano de obra propia, y cuenta desde que se captura: ya no hay avance reportado ni validación de avance. Toda captura que sube el paso lleva de una a cinco fotos, en cualquier partida, para que la evidencia que antes ponía el externo la ponga quien captura. Se eligió así porque pocos contratistas son capaces de capturar: en la práctica el residente iba a capturar casi todo, y mantener el reporte con validación para unos cuantos costaba más de lo que ahorraba. Esto reemplaza en parte los ADR [0002](0002-permisos-configurables-con-tope-para-externos.md) y [0003](0003-alcance-de-externos-en-partidas-de-control.md) y enmienda los [0008](0008-programa-semanal-capturado-sin-programa-general.md) y [0013](0013-requisicion-propuesta-desde-el-programa.md).

## Considered Options

- **Acceso opcional para los contratistas que sí pueden capturar:** serían dos caminos para el mismo avance (el reporte con validación y la captura directa), cada uno con sus reglas fijas de acceso, sus pantallas y sus pruebas, para unos cuantos usuarios.
- **Dos pasos internos (el residente captura y control de obra valida):** daría cuatro ojos sobre lo que se paga, pero frenaría todo el avance, también el de la mano de obra propia. El control de lo que se le paga a un contratista ya está en la autorización de su estimación de subcontrato.
- **Foto obligatoria solo al llegar al 100 % o solo en las partidas de un contratista:** serían menos fotos, pero cada incremento de paso es lo que se le paga a un destajista y lo que cuenta en el valor ganado de mano de obra.

## Consequences

- El contratista sigue siendo la contraparte de los contratos con contratista (alcance, estimaciones de subcontrato, pagos, devengado y responsable del programa), sin usuarios. Lo que necesite ver se le comparte fuera de la app desde la pantalla imprimible de la estimación autorizada.
- Lo que se le paga a un contratista lo controla dirección al autorizar la estimación de subcontrato, no una validación del avance.
- Una captura tiene una sola fecha, la del día en que se captura, y esa cuenta para pagos, estimaciones, costo real y cumplimiento. El cumplimiento de una semana queda fijo al terminar la semana: ya no hay día definitivo.
- La captura en masa de la hoja de un lote lleva las mismas fotos para todas las partidas que marca. Bajar el paso pide motivo y no foto; el saldo inicial de avance y el traslado de avance no piden foto. Quien captura desde la oficina sube las fotos que le mandan de la obra.
- De las cuatro reglas fijas del ADR 0002 quedan dos: nadie autoriza lo que creó, salvo dirección, y siempre queda al menos un administrador activo.
