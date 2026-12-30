# Un almacén surte a una o varias obras, y la existencia es del almacén y la clave

Dos etapas de un desarrollo son dos obras (cada una con sus presupuestos, su avance y su costo) y usan la misma bodega. Con un almacén por obra, el almacenista tendría que partir en la app un montón que en la bodega es uno. Se decidió que el almacén deje de ser la obra: es un registro propio, surte a una o varias obras, y la existencia y el costo promedio se llevan por **almacén y clave**, no por insumo de la obra. Quien no comparte no nota nada: cada obra nace con su almacén, con su nombre.

- **Tres tablas, en `almacen`:** `Almacen`; `ObraDelAlmacen`, la liga, con la obra única (la base impide dos almacenes por obra), y `Existencia`, una clave en un almacén. La liga no vive en `Obra` porque `obras` no conoce el almacén (las capas de `tests/arquitectura.py`). `almacen.almacenes` es el dueño de las dos primeras y el libro, el de la tercera.
- **`Existencia` no guarda cifras.** Dice de qué es cada movimiento y es la fila que se bloquea. El saldo, el valor y el costo promedio siguen en cada movimiento; guardarlos también en ella sería una segunda verdad.
- **Los insumos siguen siendo de una obra.** La descripción, la unidad y el costo de Opus de una clave en una obra son su **ficha**, y los documentos siguen apuntando a ella. Ante una obra, a una clave la representa la ficha de esa obra; si no la tiene, la de pk menor entre las obras de su almacén.
- **Las claves se comparan exactas**, como las trae Opus: «MAT-CEM» y «mat-cem» ya eran dos insumos y son dos existencias. Normalizarlas juntaría saldos y cambiaría cifras.
- **El movimiento dice de qué obra es:** el de una recepción, una devolución a proveedor, una salida o una devolución al almacén, la de su insumo; el de un traspaso, un ajuste o un conteo es del almacén y no lleva. Lo decide el libro al escribirlo, por su origen. Lo del almacén se lee por la existencia (existencias, costo promedio, cuadre) y lo de la obra, por la obra del movimiento (consumo). El libro no pregunta en ningún lado si un almacén se comparte.
- **Una obra con historia en su almacén no cambia de almacén.** Sus movimientos ya se mezclaron con los de las demás en un saldo y un promedio, y no hay cómo repartirlos.
- **La obra nace con su almacén** por una señal al crearla. El alta en pantalla las guarda en una transacción: o quedan las dos o ninguna. A la que se crea sin señal (`bulk_create`, o la versión anterior mientras se despliega) se lo da la primera operación que lo necesita. Si otro almacén ya lleva el nombre de la obra, el suyo se llama «Torre Norte (2)»: quien da de alta la obra no tiene por qué saber de ese almacén.
- **Qué se bloquea y en qué orden** está en la enmienda del 2026-12-29 al [ADR 0010](0010-orden-global-de-candados.md). El nombre del almacén es único con un índice parcial, y no con `unique=True`, para que renombrarlo no detenga a quien da de alta algo con llave a él.
- **Las migraciones no recalculan.** Con un almacén por obra, la clave en el almacén y el insumo son uno a uno: el saldo, el valor y el promedio de cada movimiento siguen valiendo tal cual, con sus residuos de redondeo. La que llena se comprueba a sí misma y, si algo no cuadra, se deshace entera.
- **Frente al doble envío** no cambia nada: no agrega ninguna operación que registre dinero o existencia (ADR 0032).

## Considered Options

- **Sin tabla de existencias, bloqueando las fichas de la clave en todas las obras del almacén:** no migra el libro, pero el movimiento no diría de qué almacén es, y conectar una obra mientras se recibe en ella obligaría al libro a volver a empezar.
- **`Obra.almacen` como llave obligatoria:** la base garantizaría que toda obra tenga uno, pero la relación iría contra el sentido de las capas, y habría que fijarla sobre la fila de la obra, que diez operaciones toman al final: tomarla compartida al principio las trabaría.
- **Triggers para que la versión anterior siga registrando mientras se despliega:** evitarían unos minutos sin movimientos a cambio de los primeros triggers del repo, un puente más en cada migración siguiente y el riesgo de tapar un descuido del código nuevo.
- **El saldo en `Existencia`:** la segunda verdad de arriba.

## Consequences

- **Conectar la primera obra a un almacén compartido es el punto sin regreso.** Mientras ningún almacén surta a dos obras, las migraciones se revierten y las cifras quedan intactas; con uno compartido, los saldos ya no son de un insumo y la reversión se niega antes de deshacer nada. Toda migración posterior que dependa de esto lleva la misma negativa como su última operación.
- **Entre migrar y cambiar el tráfico, la versión anterior lee bien pero no registra movimientos:** le fallan completos, sin guardar nada. Se despliega fuera del horario del almacén.
- **Un movimiento con obra espera, al confirmar, a quien tenga tomada la obra con `FOR UPDATE`** (cambiar sus parámetros, capturar avance, enviar una requisición…), y mientras tanto conserva sus existencias. Es corto y no es una traba; el detalle, en la enmienda del 2026-12-29 al ADR 0010.
- Toda obra tiene un almacén, así que una obra ya no se borra sin borrar antes su liga.
- Quien crea obras sin que Django mande la señal llama a `almacenes.dar_a`.
