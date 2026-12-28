# Un almacén surte a varias obras y la existencia es suya, no de cada obra

Hay obras que se controlan aparte (cada una con su presupuesto, sus pedidos y su costo) y que en sitio usan la misma bodega. Con un almacén por obra, la app dice que hay cemento en una y no en la otra cuando es el mismo montón, y cada bulto que toma la vecina pide un traspaso que nadie hace. Se decidió (spec #210) que el almacén sea una cosa aparte de la obra, con su nombre, que surte a una o a varias, y que la existencia, el saldo de cada movimiento y el costo promedio se lleven por **almacén y clave**, y no por insumo de la obra.

- **Cada obra tiene un almacén y solo uno.** Nace con él, con su nombre (si ya está tomado, « (2)», « (3)»…), en la misma transacción que la da de alta. Mientras surta solo a ella y se llame como ella, se renombra con ella: quien no comparte almacén no nota que existe, y sus cifras son las de siempre.
- **La existencia es una fila de almacén y clave** (`almacen.models.Existencia`), única. No guarda cuánto hay: eso lo sigue diciendo el último movimiento (`saldo`, `valor`, `promedio`). Es la fila que se bloquea para mover el material, así que dos obras del mismo almacén que sacan a la vez se forman en fila aunque cada una traiga su insumo.
- **Los insumos siguen siendo por obra y clave**, porque los publica el presupuesto de cada una. El cemento de dos obras del mismo almacén son dos insumos y una sola existencia. Ante una obra, a cada clave la representa su propio insumo; si no lo tiene, el del último movimiento de esa existencia: hay siempre un renglón por clave, y el movimiento, que ya apunta a un insumo de verdad, no amarra el almacén a una obra que no ha movido nada.
- **Cada movimiento dice de qué obra es.** El de una recepción, una devolución a proveedor, una salida, una devolución al almacén o una entrega directa es de la obra de su insumo: con eso el consumo de cada obra sigue siendo suyo aunque el material sea común. El de un traspaso, un ajuste o un conteo es del almacén y no lleva obra. Lo deduce el libro del registro que lo causó; quien mueve no lo escribe.
- **El consumo es de la obra y el cuadre, del almacén.** Comprado, traspasos, ajustes y lo que queda se leen de todos los movimientos del almacén, y cuadran contra la suma del consumo de todas sus obras. El faltante del inventario inicial es consumo de la obra mientras su almacén surta solo a ella; en uno compartido se queda en los ajustes hasta que se decida cómo se reparte (ticket #216).
- **La liga vive en `almacen`, no en `obras`** (`ObraDelAlmacen`, una fila por obra). Las dependencias van en un solo sentido (`cuentas` → `obras` → `presupuesto` → `almacen`…): una llave en `Obra` haría que `obras` conociera el almacén. Por lo mismo el almacén se entera por señales de que nació una obra o cambió su nombre.

**Los candados, en orden** ([ADR 0010](0010-orden-global-de-candados.md), enmienda del 2026-12-28): el documento, la liga de cada obra (por pk de obra), el almacén (por pk), las existencias (por pk), las requisiciones, los renglones y artículos, las partidas y, al final, la obra. Los insumos se toman compartidos, después de las existencias, solo para que ninguna publicación les cambie la unidad mientras se mueven. Nadie toma un almacén con una obra ya tomada: por eso el almacén se renombra cuando el cambio de la obra ya se confirmó, en su propia transacción.

El doble envío no cambia: nada de esto agrega una operación que registre dinero o existencia (ADR 0032).

## Considered Options

- **Una sola obra con varios presupuestos** (el [ADR 0024](0024-urbanizacion-y-vivienda-no-se-suman-en-lo-que-se-lee.md)): sirve para un desarrollo que se controla junto; estas obras llevan aparte su costo, su bolsa y sus contratos, y solo la bodega es común.
- **Traspasos automáticos entre obras al sacar:** conservan un almacén por obra, pero inventan envíos que no pasaron, cada uno a su costo promedio, y la existencia que ve cada obra seguiría sin ser la que hay en la bodega.
- **Compartir el insumo entre obras:** una sola fila por clave ahorraría la existencia, pero la descripción, la unidad y el costo de Opus son del presupuesto de cada obra, y publicar en una se los cambiaría a la otra.
- **Guardar el saldo en la existencia:** la salida leería una fila menos, pero habría dos lugares que dicen cuánto hay y que pueden discrepar; el último movimiento ya lo dice y se lee por índice.
- **La llave al almacén en `Obra`:** más corta de consultar, y rompe el sentido de las dependencias.

## Consequences

- Una obra creada sin pasar por `save` (`bulk_create`) no manda la señal y se queda sin almacén: quien lo haga llama a `almacenes.nace_con`. Tampoco lo recibe la que da de alta la versión anterior de la app mientras se despliega esta. A las dos se lo da la unidad de trabajo la primera vez que mueven material (`almacenes.asegurar`); hasta entonces se leen vacías, que es lo que son.
- Mientras se migra, la versión anterior sigue atendiendo: la 0024 completa, con la tabla de movimientos tomada, los que haya registrado sin existencia antes de hacerla obligatoria. De ahí al cambio de versión, mover material desde la anterior falla y se repite en la nueva.
- La migración le da a cada obra que ya existe un almacén con su nombre y no toca el saldo, el valor ni el promedio de ningún movimiento. Se puede regresar mientras ningún almacén con movimientos surta a varias obras; después se niega, porque un saldo común no se puede repartir entre los insumos de cada una.
- Se enmienda el ADR 0010: lo que se bloquea al mover el almacén es la existencia.
