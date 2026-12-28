# El programa se captura en la app como programa semanal y de entregas, sin programa general ni el de Opus

> **Enmienda del 2026-12-01** (spec «El programa semanal pide solo lo que falta…»; decidido el 26 nov 2026). El cumplimiento queda fijo al terminar la semana, con una excepción: mientras el saldo inicial de avance de la obra está abierto, ninguna semana tiene cumplimiento. Dice «Su cumplimiento se conoce cuando control de obra cierre el saldo inicial de avance.», no suma en las cifras de la obra, del presupuesto ni del lote, y lo no cumplido no se sugiere. Al cerrarse, las capturas del saldo llevan la fecha de corte y el cumplimiento se calcula con ellas, también el de las semanas que ya terminaron; una semana que terminó antes de la fecha de corte no las alcanza y queda en 0. Desde entonces queda fijo. El saldo es la única captura fechada hacia atrás.

> **Enmienda del 2026-10-24** ([ADR 0017](0017-contratistas-sin-acceso-a-la-app.md)). Sin avance reportado, una captura tiene una sola fecha: el cumplimiento cuenta las capturas de fecha dentro de la semana o anteriores y queda fijo al terminar la semana. Queda sin efecto el día en que el cumplimiento queda definitivo de la enmienda del 2026-10-19, y la ficha ya no lo guarda. Los contratistas no entran a la app, así que nadie ve desde fuera las actividades de su contratista; el responsable sigue saliendo del alcance.

> **Enmienda del 2026-10-19** ([#210](https://github.com/juanjoarreolam/control-obra-v2/issues/210), corte 5). Tres cosas cambian respecto al texto original, que se conserva abajo:
>
> - **La semana no es siempre de lunes a domingo.** Cada obra elige en su ficha el día de inicio de semana (lunes por omisión); la semana del programa va de ese día al anterior de la siguiente y se congela desde ese día. Así la semana del programa es la semana de raya de la obra.
> - **El día en que el cumplimiento queda definitivo también lo elige la obra** (miércoles por omisión): la primera vez que cae ese día después de que termina la semana. Los dos días se cambian solo mientras la obra no tenga actividades programadas.
> - **El aviso de obra sin programa también llega a quien lo captura** (el residente), no solo a control de obra y dirección, y se emite cada día mientras alguna de las 2 semanas siguientes a la en curso esté vacía.
>
> Lo demás del corte 5 (suministros, requisición propuesta, cumplimiento calculado, entregas) está en el [ADR 0013](0013-requisicion-propuesta-desde-el-programa.md).

La app no importa el programa de obra de Opus y no tiene un programa general de toda la obra. Tiene dos programas, los dos capturados en la app:

- **Programa semanal.** Va desde la semana en curso hasta 4 semanas adelante. Cada actividad programada es una partida de control × ubicación × semana, con el paso de avance que se espera alcanzar. Lo captura el residente sin autorización y cada semana se congela desde su lunes. De él salen el programa de suministros y el cumplimiento semanal.
- **Programa de entregas.** Una fecha exacta comprometida por edificio o lote de un contrato. Lo captura control de obra, y cada cambio conserva la fecha original y pide motivo.

Se eligió así porque el programa de Opus casi nunca existe: Bosques Arboleda, la obra piloto, no lo tiene, y de los proyectos revisados solo el prototipo de demostración lo trae ([#2](https://github.com/juanjoarreolam/control-obra-v2/issues/2), [#10](https://github.com/juanjoarreolam/control-obra-v2/issues/10)). Además, un programa general de toda la obra, como el de Cumbres con 1 729 renglones programados, es una captura enorme que nadie mantiene. Lo que sí se usa es el programa de las próximas semanas, para pedir el material a tiempo, y la fecha de entrega que se le compromete al cliente.

## Considered Options

- **Importar el programa de Opus cuando exista y capturarlo cuando no:** son dos caminos que mantener y hace falta decodificar las distribuciones .NET BinaryFormatter. Además, el programa quedaría atado a la versión de presupuesto (ADR 0005): cada reprogramación pasaría por el presupuestador y por una republicación.
- **Subir un Excel con formato fijo:** permite armar el programa en otra herramienta, pero es otro formato que validar y no cambia que alguien tenga que mantenerlo.
- **Programa general, además del semanal y el de entregas:** mediría el atraso de toda la obra contra fechas de inicio y fin por partida de control × ubicación, pero es la captura que hoy nadie hace.

## Consequences

- **Avance contra programa se mide de dos formas:**
  - el **cumplimiento semanal**, es decir, qué actividades de una semana congelada alcanzaron su paso con avance validado;
  - y las **entregas**, que control de obra registra a mano con la fecha del acta, contra la fecha comprometida.
  - No hay curva de avance de toda la obra ni días de atraso por partida.
- **Para el cumplimiento cuenta la fecha del reporte del avance**, ya validado, y el de una semana queda definitivo el miércoles siguiente. Los cortes de pago y de estimación siguen contando con la fecha de validación (ADR 0003).
- **El responsable de una actividad programada no se captura.** Es el contratista que tiene esa partida en esa ubicación en su alcance, o mano de obra propia. Los externos ven, sin poder editarlas, las actividades de su contratista.
- **Una obra sin programa semanal no bloquea nada.** El programa de suministros sale vacío y se avisa a control de obra y a dirección de las obras sin programa para las 2 semanas siguientes.
- **El importador de Opus ignora** las columnas de programa de `RenglonDePresupuesto` y la tabla `Vinculo`.
