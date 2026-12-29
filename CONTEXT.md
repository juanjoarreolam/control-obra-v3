# Control de Obra

Gestión interna de las obras de la constructora: lo que ocurre después de presupuestar (compras, almacén, avance, programa, subcontratos, destajos, mano de obra y estimaciones). El presupuesto se elabora en Opus y llega aquí en un solo sentido.

## Language

### Obra y presupuesto

**Obra**:
Un desarrollo físico contratado, surtido por un único almacén en sitio, que agrupa uno o varios presupuestos. Cada obra nace con su almacén; ese almacén puede surtir también a otras obras. Todo lo demás cuelga de una obra, salvo lo que es del almacén: sus existencias, sus traspasos, sus ajustes y sus conteos.
_Avoid_: Proyecto, contrato (una obra puede tener varios **contratos**)

**Ficha de la obra**:
Los datos generales de una obra, que llenan el administrador y control de obra: su domicilio, que la solicitud de cotización propone como lugar de entrega; el residente al que se busca al entregar, que sale con su teléfono en el PDF de sus pedidos mientras siga de alta (de baja, el PDF sale sin él hasta que se elija otro); y su semana de la obra.
_Avoid_: Ficha del proyecto, dirección (se reserva para el rol)

**Etapa**:
Agrupación de lotes de una obra que se construye y entrega junta; no tiene presupuesto propio. Un lote está a lo más en una etapa; la urbanización no lleva etapa.
_Avoid_: Frente

**Manzana**:
Bloque del plano de lotificación de una obra; agrupa lotes. Un lote está a lo más en una manzana.

**Ficha del lote**:
Lo que control de obra completa en pantalla sobre un lote: su manzana y su etapa, ambas opcionales y elegidas de los catálogos de la obra, que se cambian libremente, y sus viviendas, que llegan replicadas del prototipo y aquí admiten excepciones (en horizontal, la orientación del lote).

**Lote**:
Fracción de una manzana sobre la que se construye un edificio o una vivienda horizontal. Cada agrupador del nivel de lotificación de un presupuesto es un lote, con el nombre que trae de Opus, que no se edita; a él se carga la requisición.

**Nivel de lotificación**:
Nivel del árbol de un presupuesto en el que cada agrupador es un lote; lo elige el administrador al publicar la primera versión, se hereda en las siguientes y solo se cambia mientras el presupuesto no tenga partidas de control y ningún lote, ni retirado, tenga requisiciones. Un presupuesto sin nivel de lotificación, como la urbanización, no tiene lotes.
_Avoid_: Nivel de la unidad, rama repetida, «nivel» a secas (es el piso de un edificio)

**Lote retirado**:
Lote cuyo agrupador ya no existe en la versión vigente o ya no está en su nivel de lotificación; conserva sus requisiciones y no admite nuevas. Así los lotes vigentes nunca quedan uno dentro de otro.

**Edificio**:
Construcción de varios niveles con varias viviendas, levantada sobre un lote; solo existe en vivienda vertical.

**Nivel**:
Piso de un edificio (PB, N1, N2…). No es una ubicación: es la etiqueta de ubicación de las partidas de control de vivienda vertical, y los niveles de un prototipo son las etiquetas de sus posiciones (las de la partida donde se edita cada una), en el orden en que salen dentro de su lote.
_Avoid_: Nivel de lotificación, nivel del árbol, piso

**Vivienda**:
Unidad habitacional individual, ubicada en un lote (horizontal) o en un nivel de un edificio (vertical), con su orientación; la app la conoce una por una. En vertical se identifica por lote, nivel y orientación, única en su nivel, sin número propio; se captura por prototipo (cuántas por nivel, a lo más 50, y con qué orientación) y se replica en cada lote. En horizontal, el lote es la vivienda.

**Orientación**:
Hacia dónde da una vivienda (Norte, Sur, Oriente, Poniente…); texto corto que la distingue de las demás de su nivel y que el generador imprime.

**Presupuesto**:
El catálogo de conceptos, insumos y cantidades de una parte de la obra tal como se elaboró en un proyecto de Opus (un prototipo de vivienda, la urbanización…); la app lo consume, nunca lo edita.
_Avoid_: Catálogo (a secas), cotización, proyecto de Opus

**Tipo de presupuesto**:
Vivienda o urbanización: es de vivienda el presupuesto con nivel de lotificación y de urbanización el que no lo tiene. Lo dice el administrador al publicar la primera versión y solo se cambia mientras el presupuesto no tenga partidas de control. Una obra puede traer de los dos: comparten el almacén, la bolsa de la obra, la nómina y el reporte de costo, y su avance y su programa se leen aparte.
_Avoid_: Tipo de obra (la obra no tiene tipo), «sin lotes» como nombre en pantalla

**Prototipo**:
Modelo de vivienda o de edificio que se repite dentro de una obra; cada presupuesto de vivienda es un solo prototipo replicado N veces (una rama del árbol por lote). Los presupuestos sin repetición, como la urbanización, no son prototipos.

**Concepto**:
Renglón del presupuesto con su unidad, cantidad, precio y explosión de insumos; cuelga de los agrupadores del árbol de Opus.
_Avoid_: Concepto del contrato (es el del cliente), concepto de la factura (es una línea de la factura del proveedor)

**Partida de Opus**:
El agrupador que cuelga justo debajo del lote en el árbol de Opus (cimentación, estructura, acabados); en un presupuesto sin lotes, el que cuelga del agrupador que Opus pone debajo de la raíz para todo el presupuesto. Es una de las divisiones de la explosión de insumos; no se le requisita ni se le captura avance, salvo que control de obra la elija como partida de control.
_Avoid_: Partida (a secas), capítulo

**Tipo de recurso**:
La clase de un insumo como viene de Opus: material, mano de obra, herramienta, equipo, equipo con costo horario, auxiliar, concepto, trabajos a precio alzado o flete. Con él se filtra la explosión de insumos.
_Avoid_: Tipo de insumo (son los tres renglones del reporte de costo)

**Explosión de insumos**:
Los insumos hoja que pide un renglón del presupuesto (un concepto, un agrupador, un lote), un prototipo o una obra, sumados por insumo en la unidad de Opus, con su importe para quien ve costos. La de la obra suma las versiones vigentes de los presupuestos que se elijan. Se filtra por tipo de recurso y se lee sin dividir o dividida por partida de Opus, por concepto o por partida de control; al dividir un prototipo, lo mismo de todos sus lotes va junto, casado por su posición, y los prototipos de una obra van aparte. La mano de obra se lee a salario base, a salario real o a los dos; la de un lote, solo de mano de obra y a salario base, es la que se imprime para los maistros mayores. Se consulta en la app, se exporta a Excel y se imprime; lo que va en `(%)mo` solo lo ve quien ve la bolsa de la obra.
_Avoid_: Explosión de materiales, cuantificación

**Partida de control**:
Agrupador o concepto del presupuesto, o partida de varios conceptos, al que se requisita y en el que se captura el avance; los conceptos que cuelgan de un agrupador heredan su avance. Las elige control de obra sobre la versión vigente, viendo el árbol como viene de Opus y bajando en cada rama hasta donde quiere llevar el control (en un muro, sus conceptos de fierro, molde y colado, que llevan contratistas distintos) o juntando los conceptos de un agrupador que se ejecutan y se pagan juntos (las contraligas de una cimentación), o de una vez, en la rama modelo o en un presupuesto sin lotes, todos los conceptos que aún no cuelgan de una partida; sin anidar (ningún concepto está en dos); si una versión nueva deja una dentro de otra, queda pendiente y, mientras siga así, sus conceptos cuentan solo en la de adentro. Una partida con requisiciones o avance ya no se puede quitar. Puede llevar una etiqueta de ubicación y un nombre corto; sin nombre corto, lleva el de Opus, salvo la de varios conceptos, que siempre lleva el suyo. Su lote es el agrupador del nivel de lotificación del que cuelga en la versión vigente: si una versión nueva la mueve a otro lote, lo nuevo se carga al lote vigente y lo ya cargado conserva el suyo.
_Avoid_: Actividad, tarea, subpartida (un concepto elegido o una partida de varios conceptos es una partida de control como cualquier otra)

**Partida de varios conceptos**:
Partida de control que control de obra arma juntando varios conceptos de un mismo agrupador que se ejecutan y se pagan juntos, como las cuatro contraligas de una cimentación; el agrupador queda partido. Lleva siempre nombre corto («CIMENTACION EDIFICIO › Contraligas»), y sus conceptos solo cambian mientras no tenga requisiciones ni avance: un concepto nuevo de una versión no entra solo, queda pendiente, y uno que una versión mueve a otro agrupador sale de ella.
_Avoid_: Grupo (es el de «Agrupar por» y el del catálogo del contrato), subpartida, paquete

**Rama modelo**:
La rama de un lote de un prototipo sobre la que control de obra elige las partidas de control; la app las replica en los demás lotes por su posición (una partida de varios conceptos, con los suyos que casan), y lo que no casa queda pendiente solo en ese lote. Una partida de la rama modelo que una versión nueva mueve a otro lote deja de replicarse; la revisión antes de publicar lo avisa y, si tiene réplicas, queda pendiente para control de obra. También queda pendiente la partida, de la rama modelo o réplica, que una versión deja fuera de los lotes. Nunca queda retirada: si una versión retira su lote, la sucede el lote vigente con más réplicas (en empate, el primero del árbol), y la revisión antes de publicar lo avisa; sin lotes con réplicas, es el próximo lote en que se elija. Si otra versión trae de vuelta el lote que dejó con los mismos ID, la rama modelo se queda en el sucesor y ese lote queda como réplica, sin pendientes. Cualquier lote que vuelve con los mismos ID recibe al publicar las partidas de la rama modelo que no tiene, las que se eligieron mientras no estaba. La de la rama modelo que manda en su posición y una versión deja fuera de los lotes no se quita desde «Por revisar», en las partidas de control, porque se llevaría su posición de todos los lotes: se resuelve con otra versión que la regrese a su lote, y mientras tanto el saldo inicial de avance de la obra, si está abierto, no se cierra.

**Por revisar**:
La sección de Partidas de control donde control de obra revisa lo que las versiones del presupuesto le dejaron: los conceptos sin partida, las partidas pendientes para control de obra, cada una con su porqué y su salida, las retiradas y las posiciones sin partida en la rama modelo. Cada partida conserva su estado, pendiente para control de obra.
_Avoid_: Pendientes (es lo que espera la acción de cada usuario, en sus obras y fuera de ellas)

**Posición**:
Una partida de control de la rama modelo junto con sus réplicas en los demás lotes; quien requisita o saca material elige primero la posición y después los lotes. En un presupuesto sin lotes, cada partida de control es su propia posición. Se edita en su partida de la rama modelo o, si ahí no tiene, en la del primer lote del árbol que la tenga, que no se replica en lotes nuevos; la partida donde se edita es la que *manda* en la posición. Conserva su identidad aunque cambie la rama modelo, así que lo ligado a ella no cambia. Si todas sus partidas quedaron fuera de los lotes, quien requisita o saca material elige cuál; si tiene alguna en un lote, la que quedó fuera no se ofrece y la pantalla lo avisa.

**Partida de control retirada**:
Partida de control que ya no existe en la versión vigente (una de varios conceptos, cuando ya no le queda ninguno en su agrupador); su avance se conserva como histórico y no admite capturas nuevas.

**Traslado de avance**:
Operación de control de obra que pasa el avance y el alcance de los contratistas de una partida de control retirada a otra de la versión vigente, en las mismas ubicaciones; no es avance nuevo, así que no cuenta en ningún periodo ni reabre cortes.
_Avoid_: Reasignación, recaptura

**Ubicación**:
El lote en el que se captura el avance de una partida de control (un edificio en vertical, una vivienda en horizontal) o, en un presupuesto sin lotes como la urbanización, el presupuesto entero: la misma pareja a la que se cargan la requisición y la salida. El nivel del edificio y el área de urbanización no son ubicaciones, sino etiquetas de ubicación.
_Avoid_: Frente, zona, nivel

**Etiqueta de ubicación**:
El nivel del edificio o el área de urbanización al que pertenece una partida de control; control de obra la confirma en la rama modelo a partir del nombre de Opus (el de su agrupador, si la partida es un concepto o de varios conceptos) y se replica por posición. Sin etiqueta, la partida es de todo el edificio. Agrupa y reporta: no es donde se captura, y cambiarla no mueve capturas. En un prototipo, además, sus niveles definen qué viviendas cuentan: las de un nivel que se queda sin partidas dejan de contar.

**Nombre corto**:
Nombre que control de obra le pone a una partida de control para que se lea mejor que el de Opus («Fierro» en vez de «Malla electrosoldada 6-6/6-6…»); se pone en la rama modelo, se replica por posición, solo nombra y no cambia si Opus renombra el renglón. Una partida que es concepto o de varios conceptos se nombra siempre precedida de su agrupador («MURO N1 › Fierro», «CIMENTACION EDIFICIO › Contraligas»). La de varios conceptos lo lleva siempre, porque Opus no le da uno: se pide al juntar y después solo se cambia.

**Agrupador de la partida**:
El agrupador de Opus del que cuelga directamente una partida de control que es concepto o de varios conceptos: el que va antes de «›» en su nombre («MURO N1 › Fierro»). Una partida que es agrupador es su propio agrupador. Sirve para juntar las partidas de control al leerlas o al marcarlas («por agrupador» contra «cada partida»); nada se carga ni se programa a él: el cargo y la actividad siguen siendo de cada partida de control en su lote.
_Avoid_: Partida (a secas: así le dicen en obra, donde a la partida de control le dicen «concepto»; en la app «partida» es la partida de control), partida de Opus (es el agrupador que cuelga justo debajo del lote), capítulo

**Área de urbanización**:
Lugar de la urbanización (una calle, un pozo) que da nombre a la etiqueta de ubicación de sus partidas de control; sale del árbol de Opus, no se captura aparte.

**Importación**:
Carga unidireccional de un presupuesto desde un respaldo `.bak` de Opus, que solo hace el administrador; cada importación publica una nueva versión del presupuesto. Los renglones que Opus deja en blanco no entran al presupuesto.
_Avoid_: Sincronización

**Versión de presupuesto**:
El presupuesto tal como quedó en una importación concreta; una vez publicada no se modifica y se puede seguir consultando. Hereda de la versión anterior el nivel de lotificación y las partidas de control.
_Avoid_: Revisión

**Versión vigente**:
La última versión publicada de un presupuesto; contra ella se captura y se reporta. Una versión es vigente desde que se publica, y para regresar a un presupuesto anterior se vuelve a publicar su archivo como versión nueva.
_Avoid_: Versión activa

**Versión base**:
La primera versión publicada de un presupuesto; sirve de referencia para medir cuánto ha cambiado el presupuesto.
_Avoid_: Presupuesto original

**Modificación de presupuesto**:
Cambio que el presupuestador hace en Opus, como agregar conceptos no previstos o cambiar cantidades o precios, y que llega a la app como una versión nueva, sin otro trato.
_Avoid_: Ajuste (se reserva para los ajustes de inventario), extraordinario (se reserva para lo que se cobra al cliente)

**Cliente**:
Quien contrata la obra y a quien se le cobra por estimaciones; hoy es Infonavit.

**Contrato**:
Acuerdo con el cliente para ejecutar toda o parte de una obra, con su número, periodo, monto, viviendas contractuales, anticipos, apoyo complementario, % de retención, convenios, firmantes, planos de conjunto y catálogo; lo captura control de obra. Cubre un conjunto de lotes de la obra, y cada lote pertenece a lo más a un contrato y no sale de él mientras tenga unidades en una estimación emitida. Una obra puede tener uno o varios. Su monto para la carátula es el original más sus convenios.

**Anticipo**:
Monto que el cliente adelanta sobre un contrato, con número y fecha; un contrato puede tener varios. Se recupera por amortización en cada estimación.

**Apoyo complementario**:
Monto adicional que el cliente adelanta sobre un contrato, aparte de los anticipos, con su propio saldo por amortizar.

**Amortización**:
Lo que cada estimación al cliente descuenta de un anticipo o del apoyo complementario: el % que ese adelanto representa del monto del contrato, aplicado al importe de la estimación, hasta agotar su saldo; control de obra puede sobrescribirla con motivo.

**Retención**:
Lo que el cliente retiene de cada estimación: un % del contrato sobre el importe, que control de obra puede sobrescribir con motivo.

**Liberación de retención**:
Devolución de retenciones acumuladas, capturada como una retención negativa en la estimación donde se libera, con nota al pie.

**Deducción**:
Descuento a una estimación al cliente ajeno a anticipos y retenciones, capturado como texto libre con monto; sale en la carátula y como nota al pie.

**Penalización**:
Sanción del cliente que se descuenta de una estimación, capturada como texto libre con monto; sale en la carátula y como nota al pie.
_Avoid_: Multa, deducción (es otro renglón de la carátula)

**Catálogo del contrato**:
La lista de conceptos del contrato con los que se le cobra al cliente; no es el presupuesto de Opus y no se corresponde uno a uno con él.
_Avoid_: Catálogo (a secas), presupuesto del cliente

**Concepto del contrato**:
Renglón del catálogo del contrato, con su clave del cliente, grupo, cantidad contractual y precio alzado por unidad; se liga a una o más posiciones (y con ellas a todos los lotes del contrato de ese prototipo) y tiene una unidad de conteo. Sin posiciones ligadas, como los de urbanización o un extraordinario, se estima a mano. Rebasar su cantidad contractual avisa, no bloquea.
_Avoid_: Concepto (a secas, que es el de Opus)

**Unidad de conteo**:
Qué cuenta como una unidad de un concepto del contrato: un nivel (las partidas ligadas del lote con esa etiqueta), una vivienda (las de su nivel, tantas como viviendas tenga) o un edificio (el lote completo) en el que todas sus partidas de control ligadas tienen avance al 100 %; no hay unidades parciales. Una unidad ya estimada sigue estimada aunque después baje el avance. Mientras un concepto tenga unidades en una estimación emitida, no le cambia la unidad de conteo ni se le quitan posiciones.

**Unidad estimable**:
Unidad de conteo terminada con capturas al 100 % de fecha no posterior al fin del periodo de la estimación y que no se ha estimado; la app la propone y control de obra puede excluirla, con lo que pasa a la siguiente.

**Estimación a mano**:
Cobro de un concepto del contrato sin posiciones ligadas: control de obra captura el volumen de esta estimación y los renglones de su generador en texto, que suman el volumen, y sube sus fotos aparte.

**Convenio modificatorio**:
Cambio formal a un contrato con número, fecha, periodo, monto, tipo (monto, plazo o catálogo, uno o varios) y descripción; nunca reescribe lo ya estimado. Los cambios al catálogo se capturan sobre el catálogo citando el convenio, con historial.

**Extraordinario**:
Concepto del contrato que no venía en el catálogo original y entra por un convenio modificatorio.
_Avoid_: Modificación de presupuesto (es del lado de Opus)

**Fecha de corte**:
Fecha a partir de la cual una obra que ya estaba en curso empieza a controlarse en la app: lo de ese día ya es de la app. No se cambia una vez que la obra tiene saldo inicial de avance (abierto o cerrado) o compras previas.

**Saldo inicial**:
Los acumulados de una obra en curso a su fecha de corte (avance, lo ya estimado, etc.), capturados sin historial detallado. El de lo ya estimado al cliente aún no existe en la app: se decide antes de dar de alta una obra con estimaciones previas.
_Avoid_: Migración de historial

**Saldo inicial de avance**:
El avance (% entero de 0 a 100) de cada partida de control en cada ubicación al empezar el día de corte de una obra en curso, capturado en % o en la cantidad de su medida, con el mismo valor que la captura de avance. Control de obra lo abre (a lo más uno por obra, y solo si no hay capturas de avance), lo captura lote por lote y lo cierra una vez, no antes de la fecha de corte; mientras está abierto nadie captura avance en la obra, dirección no autoriza un contrato con contratista ni un cambio que le mete partidas, porque el avance base de sus partidas sale del saldo, el programa semanal lee el avance en 0 y lo avisa, la requisición propuesta no se genera y ninguna semana tiene cumplimiento; y cerrado no se reabre: lo que falte se corrige con capturas, que cuentan en su periodo contra él aunque sean del mismo día de corte. «Copiar del lote anterior» copia el %, no la cantidad: 45 % de un lote con total 40 queda en 45 % en un lote con total 36, no en 18 de 36 (que sería 50 %). «Todo al 100 hasta aquí» deja 100 %, con la cantidad igual al total donde hay medida (40 de 40 M2). Al cerrarlo, sus capturas llevan la cantidad, el total y la unidad del saldo. No cuenta en ningún periodo ni exige foto.

### Personas y acceso

**Usuario**:
Una persona de la constructora con inicio de sesión propio (usuario y contraseña) en la app; puede tener un teléfono, que sale como contacto en los pedidos que crea. Los contratistas no tienen usuario.
_Avoid_: Usuario interno, usuario externo

**Navegador conocido**:
Un navegador donde un usuario ya entró con su contraseña: la app lo recuerda (hasta 10 usuarios por navegador, 400 días desde su última entrada) y en «Entrar» los intentos fallidos de ese usuario ahí llevan su propia cuenta, aparte de la IP y de los navegadores desconocidos. Solo lo da «Entrar» al acertar la contraseña; «Cambiar contraseña» no distingue navegadores.
_Avoid_: Dispositivo de confianza, equipo registrado

**Rol**:
Función que un usuario desempeña en una obra concreta o en todas las obras (incluidas las futuras) y que determina qué puede ver y hacer en ellas; un usuario puede tener roles distintos en obras distintas, y varios roles en la misma obra. El administrador define qué permite cada rol y puede crear roles nuevos.
_Avoid_: Perfil, puesto

**Permiso**:
Lo que un rol deja hacer en una obra: una acción sobre un módulo (ver, editar, autorizar…), más ver costos. Las pantallas preguntan permisos, nunca nombres de rol.
_Avoid_: Acción (en pantalla), facultad (se reserva para el administrador)

**Administrador**:
Usuario que da de alta a los usuarios, les asigna roles y publica las versiones de los presupuestos (eligiendo su nivel de lotificación en la primera); es una facultad sobre la app, no un rol de obra. Valida a los proveedores cuyas facturas deben llegar a la app, y es el único que cambia o quita el RFC de un proveedor validado. Al publicar ve los costos de los conflictos de clave (también los de otra obra del mismo almacén), y en la bandeja de facturas los importes de las facturas de cada empresa; fuera de eso, sin un rol en la obra no ve sus costos. En «Pedidos por facturar» ve el proveedor, las cantidades y las facturas con sus importes, no los precios del pedido. Puede darse a sí mismo el rol Dirección: no se impide, pero quienes ya la tienen reciben un aviso. Quitarle permisos a un rol que tiene un superusuario o un usuario staff solo lo hace un superusuario; agregárselos o cambiarle el nombre, cualquier administrador.

**Dirección**:
Rol que ve todas las obras y autoriza lo que rebasa los límites de los demás roles, como los pedidos por encima de cierto monto. Recibe un aviso, sin montos, cuando alguien recibe Dirección u otro rol que autoriza algo donde ya la tiene, cuando a un rol asignado en sus obras se le agrega una autorización, cuando a alguien le quitan Dirección o lo dan de baja teniéndola en sus obras, cuando reactivan a quien conserva en sus obras Dirección u otro rol que autoriza algo, cuando se restablece la contraseña de alguien con rol en sus obras y cuando cambia el umbral de una de sus obras; nunca del que hizo él mismo. Un rol que solo ve costos no avisa.

**Autorización**:
Visto bueno que necesitan ciertas operaciones antes de surtir efecto: los pedidos que rebasan el umbral de la obra (contados con IVA de 16 %, sin restar ajustes y junto con los pedidos de la obra al mismo proveedor de los últimos 7 días, aunque ya estén autorizados), lo facturado de más de un pedido, el alta de subcontratos y destajos o los cambios a sus montos, las estimaciones de subcontrato antes de pasar a pago, los ajustes de inventario y los conteos físicos con diferencias, también el inventario inicial. Quien puede autorizar algo también lo abre, aunque sus montos solo los ve quien ve costos. Nadie autoriza lo que creó, salvo dirección. Quién lo creó depende de lo que se autoriza: del pedido, quien lo creó; de lo facturado de más, quien creó el pedido y quien ligó cualquiera de sus facturas ligadas, cuenten o no; del ajuste, quien lo solicitó; del cambio al contrato, quien lo propuso. Del contrato con contratista, de la estimación de subcontrato y del conteo físico o el inventario inicial, todo el que lo creó, lo llenó o lo envió en cualquier momento, aunque después se rechazara o lo reenviara otro: llenar es cambiar lo que se autoriza (del conteo, agregar, quitar, contar o vaciar un renglón); abrirlo, guardar sin cambios o cambiar solo la unidad de un renglón del conteo no cuenta. A quien tiene el permiso pero es su autor, la pantalla le dice por qué no lo autoriza. La nómina semanal no se autoriza: es un registro informativo.
_Avoid_: Aprobación, visto bueno

**Autor**:
Quien no autoriza algo por haberlo hecho, salvo dirección (ver Autorización). De un contrato con contratista, una estimación de subcontrato o un conteo, son autores quien lo creó, quien lo envió y quienes lo llenaron, en cualquier momento.
_Avoid_: Capturista (es un rol), responsable

**Historial de cambios**:
Registro permanente de quién autorizó qué, de quién dio, quitó o cambió usuarios, roles y permisos, de quién validó a un proveedor o le quitó la validación, y de quién cambió el nombre, la fecha de corte o el umbral de una obra, los datos de un proveedor, una compra previa o una cotización, con lo que decía antes, y cuándo. Lo abre solo el administrador. La frase nombra los montos que cambiaron, sin sus cifras; debajo de ella, las cifras de cada monto que cambió (el umbral de la obra, los precios y las otras condiciones de una cotización, el precio de una compra previa) las ve solo quien ve costos en la obra del renglón. Quien no los ve lee el renglón sin cifras ni señal de que las hay.
_Avoid_: Bitácora (se reserva para la bitácora de obra)

**Control de obra**:
Rol que, sobre los presupuestos publicados, elige las partidas de control y confirma sus etiquetas de ubicación; además completa la ficha de cada lote y las viviendas del prototipo, captura el avance y el saldo inicial de avance, el contrato con su catálogo y sus convenios, el programa de entregas, registra las entregas y prepara y emite las estimaciones al cliente.
_Avoid_: Costos, administración de obra

**Residente**:
Rol de quien dirige la ejecución en sitio; origina las requisiciones, captura el avance y el programa semanal, y recibe el aviso cuando falta programa.
_Avoid_: Superintendente, jefe de obra

**Compras**:
Rol que cotiza con proveedores y emite los pedidos. Conserva el cuadre de los pedidos de la obra, con lo pagado de cada uno, pero Pagos ya no es suyo: salió de Compras y es de contabilidad.

**Almacenista**:
Rol que recibe el material de los proveedores y lo distribuye.

**Contabilidad**:
Rol que registra los pagos, programa lo por pagar y captura los gastos indirectos, en Pagos, que salió de Compras: lo ve también dirección, sin registrar ni mover fechas.
_Avoid_: Contadora, administración

**Recursos humanos**:
Rol que mantiene el catálogo de maistros mayores y captura la nómina semanal, la nómina previa y las cuotas de mano de obra de cada obra; no ve costos ni el valor ganado.
_Avoid_: RH (en pantalla), nómina (es lo que captura, no el rol)

**Contratista**:
Empresa o persona externa con la que la constructora firma subcontratos o destajos, en una o varias obras. No entra a la app: su avance lo captura el personal de la constructora. Sus facturas no llegan a la app, salvo que también esté dado de alta como proveedor validado al que esa empresa le emitió algún pedido.
_Avoid_: Proveedor (vende material, no ejecuta obra), subcontratista y destajista (eran roles de usuario)

**Aviso**:
Mensaje corto, sin montos, que la app manda a los usuarios de una obra que deben enterarse de algo (un rebase, un rechazo, una obra sin programa, una versión del presupuesto que deja partidas pendientes o conceptos sin partida): llega a sus avisos en la app y, si el usuario capturó su número y dio su opt-in en su perfil, también por WhatsApp. Un aviso nuevo del mismo asunto reemplaza al anterior que nadie ha leído. Su liga solo le llega a quien abre la pantalla a la que lleva; los demás lo reciben sin ella. Hay avisos que no son de una obra, como los de dirección al restablecer una contraseña, al dar o quitar un rol en todas las obras, al dar de baja a quien tiene Dirección, al reactivar a quien conserva un rol que autoriza o al agregarle una autorización a un rol: no llevan liga, en la bandeja dicen «General» y los ve quien tenga algún rol.
_Avoid_: Notificación, alerta

**Pendientes**:
Lo que espera la acción de un usuario, en sus obras y fuera de ellas (lo que no es de ninguna obra, como los proveedores por validar del administrador, va aparte, en «General»): cada pendiente liga a una pantalla que su destinatario abre. Lo que una versión del presupuesto le deja a control de obra no entra: le llega en un aviso al publicarse y lo revisa en «Por revisar», en las partidas de control.
_Avoid_: Bandeja (a secas), tareas

**Formulario**:
Lo que una persona abre en una pantalla para registrar algo y manda con su botón; cada vez que lo abre es uno nuevo. Si es de los protegidos (ADR 0032), registra una sola vez: mandado otra vez (doble clic, mala señal, «Atrás»), no registra nada y avisa que ya se había enviado.
_Avoid_: Token (la marca oculta de cada apertura), envío (es cada vez que se manda, y un formulario se puede mandar varias veces; un traspaso también es un envío)

### Compras

**Requisición**:
Solicitud de insumos que un residente envía a compras para una obra. Cada renglón se carga a una partida de control en un lote (en urbanización, a la partida de control) y se compara con lo que falta por requisitar según la explosión de insumos; rebasarlo pide motivo, pero no se bloquea. Un insumo lleva a lo más un renglón por partida de control y lote: pedirlo otra vez ahí suma al que ya existe. Quien tiene una requisición en borrador en una obra no puede crear otra ahí.
_Avoid_: Solicitud, pedido (así le dicen en obra; en la app el pedido es el de compras al proveedor)

**Requisición propuesta**:
Requisición que la app arma desde el programa de suministros de una semana, a lo más una por obra y semana y sin dueño, con cada insumo cargado a las partidas de control y lotes de las actividades que lo piden y con cantidad = necesidad de la semana − existencia − pedido sin recibir. En una obra que comparte almacén la existencia no se resta (las obras contarían con el mismo material): cada insumo enseña cuánto hay en el almacén común y el residente decide. Se edita como un borrador, salvo los cargos de lo propuesto, mostrando junto a cada renglón lo que el programa propuso; si el programa cambia, se regenera descartando las ediciones. Enviada, es una requisición como cualquier otra con origen «programa».
_Avoid_: Requisición automática, borrador del programa

**Bolsa de la obra**:
Monto para herramienta menor, equipo de seguridad y lo que no viene en el presupuesto: la suma del importe explotado de los insumos en `(%)mo` de los presupuestos vigentes de la obra. El residente pide contra ella en texto libre sin ver su monto; compras ve el total, lo comprometido y lo disponible, y compra contra ella. Rebasarla avisa a compras y a dirección, sin bloquear. Lo que se compra con ella no entra al almacén: se da por consumido al recibirlo y cuenta en el costo real de la obra, fuera de las partidas de control, contra el total de la bolsa. Quien ve sus montos lee el presupuesto y los gastos de la obra completos; a quien no los ve se le restan la bolsa del presupuesto y lo recibido de ella. Su total, lo comprometido y lo recibido se cuentan al centavo.
_Avoid_: Fondo, caja chica

**Proveedor**:
Empresa que vende material a la constructora; no entra a la app, y sus cotizaciones las captura compras. Su RFC es opcional: sin él es que no factura. Con él, sus comprobantes a una empresa del grupo llegan a la app si es un proveedor validado y esa empresa le emitió algún pedido (ver Comprobante); si no, se quedan en resguardo. Mientras no esté validado, su RFC lo captura, lo cambia y lo quita compras; el de uno validado solo lo cambia el administrador. Mientras tenga facturas ligadas a sus pedidos, o con pagos que las nombran, su RFC no se cambia ni se quita.
_Avoid_: Contratista (ejecuta obra, no vende material)

**Proveedor validado**:
Proveedor del que el administrador decidió que sus comprobantes deben llegar a la app; la validación pide su RFC y vale para todas las empresas del grupo. Con RFC y algún pedido emitido pero sin validar, está por validar. Cambiar o quitar su RFC le quita la validación y saca de la app sus comprobantes de todas las empresas, así que su RFC solo lo cambia o lo quita el administrador; compras sigue editando su nombre y su correo. Mientras tenga facturas ligadas, o con pagos que las nombran, no se le quita. Sin ella, lo suyo sale de la app.
_Avoid_: Registrado (todo proveedor dado de alta lo está), autorizado (es lo que dirección hace con un pedido)

**SKU**:
La clave con que un proveedor identifica lo que vende, que le pide al pedido. Es de un proveedor para un insumo en una unidad (la de Opus o una de compra), puede repetirse entre insumos, y es la misma en todas las obras cuyo insumo tiene esa clave; se captura en el pedido, en cada insumo del pedido, que la trae escrita si ya se conoce y deja corregirla ahí mismo, y la corrección vale para los pedidos siguientes en cualquier obra, sin cambiar los anteriores. En un pedido por autorizar, autorizado, emitido o cerrado también se corrige: su PDF sale con la nueva, el cambio queda en su historial y no pide otra autorización. En un artículo de la bolsa se escribe en ese pedido y no se recuerda. Es opcional: sin ella, la línea sale sin SKU. Al ligar facturas al pedido también se puede tomar, a mano y una por una, del número de identificación de un concepto de la factura, con las mismas reglas que la corrección. La lleva el pedido en su PDF, en su pantalla y en la recepción; la solicitud de cotización y las compras previas no la llevan.
_Avoid_: Clave del proveedor, código del proveedor, número de parte, clave (a secas: es la de insumo de Opus)

**Catálogo de unidades**:
Lista única, para toda la app, de los nombres de unidad (PZA, SACO, TON…), en la que dos nombres son el mismo sin importar mayúsculas, acentos, espacios ni puntos; reúne las unidades de Opus de los presupuestos publicados y los nombres de las unidades de compra. Solo nombra: no guarda equivalencias.

**Unidad de compra**:
Nombre del catálogo de unidades con su factor a la unidad de Opus de una clave de insumo (p. ej. «1 PZA = 0.00672 TON» de la varilla de 3/8"), en el que se requisita, cotiza, pide, recibe, sale, traspasa, ajusta y cuenta ese insumo; la comparten todas las obras cuyo insumo tiene esa clave y esa unidad de Opus. La dan de alta quienes editan requisiciones, pedidos o almacén, el administrador la revisa después, y cada documento guarda el nombre y el factor con que se capturó, y los conserva aunque la unidad deje de aplicar. Dos cantidades van en la misma unidad de compra solo si coinciden el nombre y el factor con que se capturaron. El saldo contra el presupuesto se lleva siempre en la unidad de Opus.
_Avoid_: Unidad (a secas: también están la unidad de Opus y la unidad de conteo), unidad de cotización (es la unidad de compra en que se pide o se captura un precio)

**Corrección de factor**:
Cambio del factor de una unidad de compra, que compras propone con motivo y surte efecto al autorizarlo el administrador (o al hacerlo él directo); vale, en todas las obras que la comparten, para lo que se capture después.
_Avoid_: Cambio de unidad (es elegir otra unidad al capturar)

**Cotización**:
Precio y condiciones que un proveedor ofrece para uno o varios insumos requisitados: su vigencia, tiempo de entrega, si incluye el flete y su forma de pago. El pedido toma al crearse los menores días de crédito de las cotizaciones de sus renglones, y con ellos vencen sus facturas: basta un renglón de contado, sin cotización o con una cotización que no diga los días para que sea de contado, y corregir después la cotización no los cambia. Pasada su vigencia queda vencida: se puede elegir igual, con aviso. El pedido guarda la vigencia que tenía al crearlo, y corregir después la cotización no la cambia; si al crearlo no guardó ninguna, vale la que diga su cotización. Toda corrección que cambia algo de una cotización queda en el historial de cambios, la use un pedido o no.

**Solicitud de cotización**:
PDF que compras arma para pedirle precio a uno o varios proveedores: a nombre de una empresa, con su logo, con los insumos y artículos de la bolsa por cotizar que elige y sus cantidades, el lugar de entrega, la fecha límite para cotizar, las condiciones que se piden, el uso del CFDI y su contacto, sin precios ni costos de Opus ni datos internos (partidas, lotes, requisiciones, equivalencias de unidades). Cada insumo va en la unidad que compras escoge, la de Opus o una de sus unidades de compra, y arranca en la unidad en que más se requisitó (en un empate, la de la requisición más antigua); un artículo de la bolsa va siempre en la suya. No se guarda ni lleva folio, así que la unidad escogida vale solo para ese PDF; se descarga y se comparte fuera de la app.
_Avoid_: Cotización (es lo que contesta el proveedor), requisición

**Comparativo**:
La confrontación de las cotizaciones de los insumos requisitados para elegir proveedor por insumo. No es obligatorio: basta una cotización, pero dirección lo ve al autorizar un pedido sobre el umbral. Cada precio se muestra con las condiciones de su cotización y contra el costo de Opus solo como referencia, y los precios quedan registrados para ajustar costos. Quien ve costos ve las ofertas de la más barata a la más cara; a quien no ve costos se le ordenan por nombre del proveedor, porque el orden también diría cuál cotizó más barato.

**Ahorro de compra**:
Lo que una compra cuesta por debajo del costo de Opus: el costo de Opus del día en que se crea el pedido (el de la versión vigente del presupuesto de cada renglón) menos el precio pedido, por la cantidad pedida, sin IVA, de cada renglón de pedido (los de la bolsa no tienen); se suma por pedido y por obra, y negativo es sobrecosto. Es una lectura, no un monto que se gaste; el del pedido lo ve quien ve costos, y el reporte por obra, quien ve costos y además los reportes o los montos de la bolsa.
_Avoid_: Bolsa de ahorro (no se gasta: la bolsa es la de la obra), descuento

**Empresa**:
Razón social del grupo a la que el proveedor factura un pedido y que le paga a un contratista; la da de alta el administrador y se elige en cada pedido, proponiendo la última usada con ese proveedor. Los folios de pedido son consecutivos por empresa. Su RFC es obligatorio: es el que la reconoce como receptora de una factura. Puede llevar un logo, que encabeza sus pedidos y sus solicitudes de cotización (siempre el actual, también en los ya emitidos), y un uso habitual del CFDI. La firma de autorización no es suya: es de la obra. Mientras tenga comprobantes, su RFC no se cambia.

**Firma de autorización**:
La imagen de la firma con que una obra respalda sus pedidos, sea cual sea la empresa a cuyo nombre se emiten, con el cargo de quien firma y, si se quiere, su nombre; hay a lo más una por obra, y solo el administrador la sube, la cambia o la quita. Va en todo pedido emitido de la obra, haya pasado o no por la autorización de dirección, y cada pedido conserva la firma con que se emitió: cambiarla o quitarla no toca los anteriores, y uno emitido sin firma sigue sin ella. El PDF de un pedido cancelado sale sin firma. La solicitud de cotización no la lleva: nadie la autoriza.
_Avoid_: Firmante (es quien firma las estimaciones al cliente de un contrato); firma de la empresa

**Pedido**:
Compromiso de compra emitido a un proveedor, a nombre de una empresa, con renglones de una o varias requisiciones de la misma obra; si supera el umbral de la obra requiere autorización de dirección. Contra el umbral no cuenta su total sino su valor para el umbral, sumado al de los pedidos de la misma obra al mismo proveedor (de cualquier empresa) por autorizar, emitidos o cerrados, creados hoy o en los 6 días anteriores: una compra partida en varios pedidos se mide junta. Se mide una vez, al crearlo, y la medida queda fija: no cambia al pasar los días, al cancelar uno de los sumados ni al cambiar el umbral. Quien lo crea por encima del umbral escribe por qué, y dirección lo lee junto con cuánto rebasa, con qué se midió (su valor, el de los pedidos sumados y cuáles fueron) y, como información, los precios sobre el costo de Opus y las cotizaciones vencidas. Sale como PDF, con el logo de la empresa, la firma de autorización de la obra, el uso del CFDI, la obra con su domicilio y el contacto de quien lo creó (su nombre y su teléfono, si lo tiene), estos dos siempre los actuales; quien lo creó no firma el PDF: solo firma «Autorizó».
_Avoid_: Orden de compra, OC

**Valor para el umbral**:
Lo que un pedido cuenta contra el umbral de su obra: lo mayor entre lo que sigue pedido con IVA de 16 % por renglón, sin el ajuste de IVA, y su total. Un pedido con IVA de 0 % u 8 % cuenta como si fuera de 16 %, y un ajuste de IVA negativo no le resta. Solo decide si pide autorización: lo que se paga, el PDF y lo por pagar siguen con su IVA y su ajuste reales.
_Avoid_: Total (es lo que se paga)

**Renglón de pedido**:
Lo pedido de un origen del pedido: un insumo en una partida de control y un lote (o un artículo), con su cantidad, su precio y su IVA. Es lo que se aparta de lo por pedir, se recibe y vuelve a quedar por pedir; su parte del excedente del pedido no se aparta ni vuelve. Un pedido lleva más de uno del mismo insumo, partida de control y lote cuando vienen de requisiciones distintas; al leerse no se separan: el pedido se lee por insumo, lote y partida de control, y de cada insumo dice una sola vez de qué requisiciones viene.

**Insumo del pedido**:
Lo que un pedido lleva de un insumo: la suma de sus renglones de pedido, en la unidad y al precio de su cotización, con un solo IVA. Es la línea que el proveedor ve en el PDF y la que el almacenista recibe y devuelve.
_Avoid_: Renglón (a secas: es el de un origen del pedido)

**Línea del pedido**:
Cada fila del pedido tal como la ve el proveedor en su PDF: un insumo del pedido o un artículo, con su SKU, su cantidad en su unidad, su precio y su IVA.
_Avoid_: Renglón (es el de un origen del pedido), artículo (a secas: es solo el de texto libre)

**Ajuste de IVA**:
Lo que se suma o se resta, en pesos, al IVA que dan los renglones de un pedido, para que su IVA sea el que cobra el proveedor. Se escribe al crear el pedido y queda fijo; no lleva tope ni motivo, el IVA del pedido con él no baja de cero y un pedido sin IVA en sus renglones no lo lleva. El total con el ajuste es el que se paga; contra el umbral, en cambio, el IVA cuenta a 16 % y el ajuste no resta (valor para el umbral). Cuando algo vuelve a quedar por pedir, baja en proporción al IVA de los renglones que sigue pedido; lo recibido lo lleva en proporción al IVA de los renglones recibido. El proveedor solo ve el IVA ya ajustado.
_Avoid_: Redondeo de IVA (no es solo de centavos)

**Uso del CFDI**:
La clave del catálogo del SAT (p. ej. «G01 Adquisición de mercancías») con la que un pedido o una solicitud de cotización le dice al proveedor cómo timbrar su factura; compras la elige en cada uno, con el uso habitual de la empresa como propuesta, y es opcional. En el pedido queda fija al crearlo. Solo se imprime: la app no la compara con la factura que llega.

**Origen del pedido**:
Lo que pide un renglón de pedido: un renglón de requisición o un artículo.
_Avoid_: Origen (a secas: es el almacén que envía un traspaso)

**Artículo**:
Lo que se pide en texto libre, con su unidad, contra una bolsa: la de la obra o la de indirectos; no es un insumo de Opus ni pasa por una requisición. Quien ve todas las requisiciones ve todos los artículos; quien ve los montos de la bolsa de la obra ve además todos los de esa bolsa, para saber de qué sale lo comprometido; los demás ven solo los que pidieron.
_Avoid_: Insumo (es de Opus), artículo de la bolsa (a secas, cuando puede ser de cualquiera de las dos)

**Por pedir**:
Lo que falta de un origen del pedido para quedar en pedidos vigentes. Vuelve a quedar por pedir lo de un pedido rechazado o cancelado, el faltante de un pedido cerrado con faltante y lo devuelto al proveedor, nunca más de lo requisitado: el excedente del pedido no vuelve a quedar por pedir.

**Excedente del pedido**:
Lo que un pedido pide de un insumo (o de un artículo) por encima de lo por pedir de sus renglones, porque el proveedor vende por unidad entera, paquete o tramo. Se escribe en el total del insumo, solo cuando ese total completa todos sus renglones del pedido, sin tope y con un motivo; se divide entre esos renglones en proporción a lo por pedir de cada uno. No cambia lo requisitado ni el saldo por requisitar: llega al almacén como existencia, o directo al frente cargado a la partida de control y el lote donde cayó. Su motivo se lee en el pedido y dirección lo ve al autorizar; el proveedor solo ve la cantidad y la requisición solo dice que quedó pedida.
_Avoid_: Redondeo (es el de residuos de conversión y centavos)

**Recepción**:
Registro que hace el almacenista, con foto de la remisión, de lo que llegó de un pedido; puede ser parcial o distinta de lo pedido (con aviso). Compras puede cerrar un pedido con faltante, que vuelve a quedar por pedir salvo lo que consume el excedente del pedido; un pedido con recepciones ya no se cancela. El almacenista recibe por insumo del pedido, y lo recibido se acredita a sus renglones en orden: primero la requisición más antigua y, en ella, el orden del árbol, con lo que está fuera de los lotes al final de su presupuesto. Cada insumo de una recepción llega al almacén o directo al frente, no a los dos. Lo que llega directo al frente entra y sale a la vez, cargado a la partida de control y el lote de su requisición; solo se recibe así cuando no hay duda de a qué lote va (le queda uno por recibir, o llega justo lo que falta). Si no, entra al almacén y el almacenista le da salida a su lote.

**Pago**:
Registro de que contabilidad pagó (fecha, monto, referencia) a un proveedor, un subcontrato o un destajo, en una o varias parcialidades; el pago en sí ocurre fuera de la app. El pago a un proveedor es una transferencia de una empresa a ese proveedor, con uno o varios renglones: cada renglón es una factura ligada, o un pedido sin factura (un anticipo o un contado), y los renglones suman su monto. Lo registra quien registra pagos en la obra de cada pedido que toca. La app propone como monto lo que se puede pagar ya de cada documento, con IVA, que contabilidad confirma o baja; solo a quien ve costos, y nada con saldo cero o a favor. La nómina de la mano de obra propia no se paga en la app: se registra como nómina semanal. En un subcontrato o destajo que ya iba antes de la app (con algún saldo a la fecha de alta), los anticipos con fecha hasta su alta no se pagan en la app: se dan por pagados y ya van en su saldo del anticipo por amortizar a la fecha de alta.

**Fecha de vencimiento**:
Cuándo se debe pagar algo por pagar según su crédito; la app la propone desde los días de crédito y contabilidad la puede mover. Pasada sin pagarse, lo por pagar está vencido.
_Avoid_: Fecha programada (es cuándo piensa pagar contabilidad)

**Fecha programada**:
Cuándo piensa pagar contabilidad algo por pagar; parte de la fecha de vencimiento y contabilidad la mueve. Con ella se lee qué tan próximo está un pago.
_Avoid_: Fecha de vencimiento, fecha de pago (es la del pago registrado)

**Por pagar**:
Lo que contabilidad debe pagar: cada factura ligada a un pedido, por su saldo, con la fecha de vencimiento de su fecha más los días de crédito del pedido, congelados al crearse desde sus cotizaciones (de contado, su propia fecha); lo pedido aún sin factura, como por facturar, que no tiene fecha de vencimiento y nunca está vencido; cada estimación de subcontrato autorizada, que vence a los días de crédito de su contrato desde que se autoriza; y cada anticipo al contratista, que vence en su fecha. El pago que nombra una factura se aplica a esa factura, hasta su saldo (su total menos los egresos que la restan y lo ya pagado). El pago sin factura es del pedido, hasta lo que le queda por facturar, y cubre las facturas que el pedido tenga, de la más antigua a la más nueva; lo pagado de más en una factura queda a favor de su pedido y cubre igual las siguientes. El pago de una factura que deja de contar (cancelada, sustituida o que el SAT no encuentra) pasa a ser pago sin factura de su pedido, el de su liga o, sin ella, el último al que estuvo ligada: así cubre a la que la sustituye en cuanto se liga. Los pagos registrados antes de que el pago nombrara facturas son pagos sin factura. Lo que se puede pagar ya es menos cuando hay facturado de más en espera de autorización: de cada factura, su saldo menos lo que espera de ella, y de todo el pedido, su saldo menos lo que espera. Un pago cumple las dos.
_Avoid_: Cuentas por pagar (en pantalla), saldo (a secas)

**Bolsa del pedido**:
De lo pagado a un pedido, lo que no se queda en la factura que nombra: sus pagos sin factura, lo pagado de más en una factura y el pago de una factura suya que dejó de contar (cancelada, sustituida o que el SAT no encuentra), aunque después se desligue o el pedido se cancele. Cubre lo que quede de sus facturas, de la más antigua a la más nueva, y después lo por facturar; lo que sobra queda a favor del pedido. No se guarda: se lee con lo por pagar.
_Avoid_: Bolsa (a secas: es la de la obra)

**Pasivo**:
Todo lo por pagar a una fecha, dividido en vencido y por vencer, con lo retenido a contratistas aparte.
_Avoid_: Deuda, adeudo

**Reporte de pagos**:
Consulta, por semana o quincena y por empresa y obra, de lo pagado en el periodo, lo programado en él y el pasivo a su último día; se exporta a Excel.

**Factura**:
Comprobante fiscal de ingreso que un proveedor emite a una empresa del grupo. Llega a la app como todo comprobante: la sube la descarga del SAT o, a mano, el administrador; compras la liga a un solo pedido de ese proveedor y esa empresa; un pedido puede tener varias. Si su pedido se cancela, vuelve a quedar por ligar. No impide recibir; solo se paga ligada, hasta lo que se puede pagar ya de ella y de su pedido, y desligarla no le quita sus pagos, salvo que ya no cuente (ver Bolsa del pedido). Del pedido consume su importe con IVA o, si es más, su total más lo retenido, que es lo que cobra antes de retener, con sus impuestos locales: eso es lo que cuenta como facturado, que se compara con el pedido y con lo recibido, y lo que resta de lo por facturar. Sus conceptos se comparan con las líneas del pedido (comparación por línea); su total, que ya descuenta lo retenido, con los pagos. Cancelada o sustituida por otra, deja de contar y ya no se liga. Solo la sustituye otra factura del mismo emisor y la misma empresa que la relaciona con 04: una ligada, mientras la que la sustituye sigue por ligar, sigue contando; una por ligar ya no se liga, y se liga la otra. La que sustituye a una ligada se liga sola solo si el SAT la reporta «Vigente», está en pesos, no vale más que lo que sustituye (lo que eso consume del pedido, menos lo que restan los egresos que con ella dejarían de restar; con un peso de tolerancia), lo que sustituye y está ligado está todo en un mismo pedido, ninguna otra ligada lo sustituye ya y con ella el pedido no tendría facturado de más esperando autorización; si no, queda por ligar con su razón a la vista. Si el SAT no la encuentra, no cuenta, no sustituye ni se liga hasta que la reconozca; una ligada que pasa a «No Encontrado» no se desliga sola.
_Avoid_: CFDI (en pantalla), comprobante (es el genérico de factura, egreso y complemento de pago)

**Facturado de más**:
Lo que las facturas de un pedido cobran por encima de lo que sigue pedido, cuando lo facturado (lo que consumen sus facturas que cuentan menos lo que consumen sus egresos que restan) rebasa el umbral de autorización de hoy de su obra y lo pedido; igual al umbral no rebasa. Lo pedido se llena con las facturas, de la más antigua a la más nueva, y la parte de más de cada una es lo que de su consumo cae fuera, a lo más lo que cobra. Espera autorización de quien autoriza pedidos en la obra, sin ser quien creó el pedido ni quien ligó sus facturas (dirección sí): lo que pasa de lo pedido no se paga, salvo que sea de un peso o menos. Lo que se le debe al proveedor se sigue viendo completo; lo que se puede pagar ya baja. Autorizarlo guarda en cada factura su parte de más de ese momento: si después baja lo pedido o llega otra factura, lo nuevo vuelve a esperar, y si una factura se desliga o deja de contar, lo que quede de más en el pedido vuelve a esperar. Si esa misma factura vuelve a contar en el pedido, lo autorizado vuelve a valer, salvo lo guardado en ella si se desligó: desligarla lo borra, y no revive al ligarla otra vez. No se rechaza: la salida es desligar la factura. Se compara con el IVA real de las facturas y solo con lo de ese pedido.
_Avoid_: Excedente (es el excedente del pedido), sobrefacturado

**Concepto de la factura**:
Cada línea de una factura tal como la timbró el proveedor: su descripción, su cantidad con su unidad del SAT, su valor unitario, su descuento, su importe sin IVA, su tasa de IVA y, si la trae, su número de identificación, que suele ser el SKU. La app lo lee y lo muestra sin cambiarlo, y al ligar lo empareja con una línea del pedido (comparación por línea).
_Avoid_: Concepto (a secas: es el renglón del presupuesto), artículo (es lo que se pide en texto libre)

**Anticipo del proveedor**:
Lo que un proveedor factura de un pedido por adelantado, antes de entregar, y descuenta después con un egreso que lo aplica; no se compara por línea.
_Avoid_: Anticipo (a secas: es el del cliente sobre su contrato), anticipo al contratista

**Egreso**:
Comprobante con el que un proveedor acredita una o varias facturas: una nota de crédito, una devolución o la aplicación de un anticipo. No se liga a mano: resta de lo facturado de un pedido cuando todas las facturas que acredita están ligadas a él y alguna sigue contando: si todas están canceladas, sustituidas o el SAT no las encuentra, no resta. Si el SAT no lo encuentra, no resta ni sustituye a otro egreso hasta que lo reconozca. Solo acredita y solo sustituye lo de su mismo emisor y su misma empresa. Un egreso que sustituye a otro acredita lo que acreditaba aquel: resta por las facturas que relaciona, sin contar al que sustituye, o, si solo relaciona a ese, por las que acreditaba aquel, y así por la cadena; y el sustituido deja de restar aunque el SAT aún no lo reporte cancelado y aunque el que lo sustituye no reste (en dólares, por ejemplo), mientras alguno de los que van después de él en la cadena (el que lo sustituye, el que sustituye a ese, y así) no esté cancelado: si el SAT los cancela a todos, vuelve a restar.
_Avoid_: Nota de crédito (es solo uno de sus usos)

**Complemento de pago**:
Comprobante con el que un proveedor reconoce que le pagaron una factura. Se guarda y se consulta, pero no entra al cuadre.
_Avoid_: Pago (es el registro de contabilidad)

**Comprobante**:
En pantalla, el genérico de factura, egreso y complemento de pago: lo que se sube, lo que cuenta el tope de una subida y lo que lista la pestaña de egresos y complementos. De uno solo se dice cuál es. Solo entra si su sello coincide con su contenido: el emisor lo firmó tal como llegó, con un certificado suyo, vigente en su fecha y de una autoridad del SAT; si algo se le cambió después de timbrarse, se rechaza. Solo llega a la app el de un proveedor validado al que esa empresa le emitió algún pedido, aunque después se cerrara o se cancelara; no cuentan los pedidos por autorizar ni los rechazados, que nunca le llegaron. Los demás se quedan en resguardo.
_Avoid_: CFDI (en pantalla)

**Estatus en el SAT**:
Lo que el SAT responde de un comprobante al consultarlo, tal como lo dice: «Vigente», «Cancelado», «No Encontrado»… Se consulta al subirlo y al pulsar «Revisar estatus». Uno que aún no se consulta, o por el que el SAT no respondió, está sin consultar y cuenta como vigente, para que una caída del SAT no frene los pagos. Si el SAT contesta «No Encontrado», no cuenta, no resta ni se liga hasta que lo reconozca. Cada envío del script vuelve a consultar lo que sigue sin consultar y lo que el SAT no encontró. Cualquier otro estado se muestra tal cual y cuenta. A lo más dos consultas esperan al SAT a la vez: la siguiente dice que el SAT está ocupado y no cambia nada; la subida guarda lo suyo igual y lo deja sin consultar (ADR 0035).
_Avoid_: Estado (a secas: es el del pedido)

**Sello**:
La firma con que el emisor cubre todo lo que trae un comprobante, salvo su timbre, hecha con su certificado de sello digital, que emite una autoridad del SAT. Coincide con su contenido si nadie le cambió nada después de timbrarse. La app la verifica al subir cada comprobante; la autoridad se reconoce en la fecha en que empezó el certificado.
_Avoid_: Firma (es la de autorización de la obra y la de los contratos)

**Comprobante sacado**:
El comprobante que el administrador sacó de la app porque no debió entrar, con un motivo obligatorio que queda en el historial de cambios: una factura por ligar o «no es de pedido» (la ligada se desliga antes), un egreso o un complemento de pago, siempre que su salida no cambie lo facturado ni lo pagado de ningún pedido. Sale con su XML; de él la app guarda solo su UUID, quién lo sacó, cuándo y el motivo. El script de descarga no lo vuelve a subir: si lo reenvía, la app lo rechaza con el día y el motivo. El administrador sí puede volver a subirlo a mano, y entonces entra como uno nuevo.
_Avoid_: Borrado, cancelado (lo cancela el SAT), en resguardo (es lo que el script guarda porque su emisor no cumple la regla)

**Por reintentar**:
El comprobante que no se guarda porque aún no puede llegar y que vale la pena volver a intentar: el de una empresa que aún no está dada de alta en la app, que el script no envía y avisa que se dé de alta hasta que entra, o el de un emisor que no cumple lo que pide un comprobante para llegar, que el script deja en resguardo, o el que firmó una autoridad del SAT que esa versión de la app no conoce, que el script reenvía cada noche y cuenta como falla hasta que la app la conozca. Si le llega a la app, no lo guarda ni lo da por entregado; subido a mano, se rechaza con su motivo.

**En resguardo**:
El comprobante que el script de descarga guarda en su equipo sin subirlo, porque su emisor no es un proveedor validado al que esa empresa le emitió algún pedido; también el que sale de la app cuando su proveedor pierde la validación. La app no sabe que existe; sube en la primera corrida después de que su emisor cumpla la regla.
_Avoid_: Retenido (es lo que se retiene de impuestos o al contratista), sin mostrar (era guardarlo en la app sin mostrarlo)

**Bandeja de facturas**:
La pantalla, por empresa, donde compras decide cada factura: la liga a un pedido desde la pestaña «Pedidos por facturar», eligiendo el pedido y marcando sus facturas candidatas, o la marca «no es de pedido»; mientras tanto está por ligar. Solo le llegan las de un proveedor validado al que esa empresa le emitió algún pedido; las demás no llegan a la app. Es de la empresa, no de una obra: cada factura la ve, con sus importes, quien liga (edita pedidos y ve costos) en alguna obra donde esa empresa le emitió pedidos a su proveedor, y el administrador las ve todas (ADR 0002, ADR 0033).
_Avoid_: Bandeja (a secas), pendientes (son lo que espera la acción de un usuario)

**Falta por facturar**:
Lo que le queda a un pedido por facturar cuando se le ligan facturas: su total con IVA menos lo facturado del cuadre, que ya resta los egresos; negativo, lo facturado lo rebasa. Se lee también contra lo recibido.
_Avoid_: Lo por facturar (es el de lo por pagar, que no resta egresos ni baja de cero; en «Pedidos por facturar» se llama «lo pedido aún sin factura»), diferencia (salvo en el resumen de la barra de comparación, que cuenta «4 con diferencias», #158 y DESIGN.md)

**Comparación por línea**:
La lectura que, al ligar facturas a un pedido, empareja cada concepto de la factura con una línea del pedido y dice de cada concepto si coinciden su SKU, su cantidad y su precio con los de su línea, cada dato por separado, con un veredicto: verde si coinciden los tres, ámbar si alguno es distinto y azul en los demás casos (sin el precio, a quien no ve costos, nunca es verde). De cada línea dice, sobre lo que sigue pedido, lo ya facturado, lo que trae la factura y lo que queda; las cantidades se comparan solo en la misma unidad (por su nombre, un alias corto o la clave del SAT de una medida, o, a quien ve costos, porque el precio es el mismo) y si no, no se juzgan; tampoco se juzga la cantidad si la línea, o alguna de su grupo, ya recibió algo en otra unidad, antes de esa factura o en ella misma («no se sabe cuánto queda: dos cantidades»); la línea que las ligadas ya cubrieron dice «facturada completa» y, a quien ve costos, al lado las piezas que quedan o que sobran («facturada completa · quedan 5 PZA»), o que no se sabe cuánto queda; a quien no ve costos, que lo completo se le mide por piezas y no en pesos, no se le dice nada al lado; los conceptos sin línea salen como «no está en el pedido». A quien no ve costos solo se le empareja por SKU y por cantidad, para que nada de lo que ve dependa de un precio: sus conceptos sin pareja dicen «sin pareja por SKU ni cantidad», no «no está en el pedido», que podría ser falso, y sus facturas por ligar van por antigüedad, sin los pesos emparejados (ADR 0034). Se calcula al consultar, no se guarda y sigue solo informando: el veredicto no impide ligar ni entra al cuadre, y la app no sugiere qué factura va con qué pedido.
_Avoid_: Cuadre (es por pedido y en dinero), conciliación, cotejo (es el del almacenista con la remisión), diferencia (salvo en el resumen de la barra, que cuenta los conceptos ámbar como «4 con diferencias», #158 y DESIGN.md)

**Cuadre**:
La comparación, por pedido y en dinero con IVA, de cuatro cifras: lo pedido, lo recibido, lo facturado y lo pagado. Lo facturado suma lo que consume del pedido cada factura ligada que cuenta, en pesos, menos sus egresos; un pedido sin ellas dice «sin factura». Solo informa.
_Avoid_: Conciliación, validación (es la del proveedor)

**Diferencia**:
Lo que el cuadre marca, con su monto, cuando lo facturado supera al pedido, lo facturado supera a lo recibido o lo pagado supera a lo facturado, por más de un peso. Se ve en pantalla: no es un aviso ni un pendiente.
_Avoid_: Aviso, alerta, discrepancia

### Almacén

**Almacén**:
La bodega en sitio, con su nombre, que surte a una obra o a varias; los pedidos se entregan directo en ella y abastece a todos los presupuestos de sus obras. Nace con su obra y con su nombre. Las obras que surte un mismo almacén comparten sus existencias y su costo promedio, y cada una conserva sus recepciones, sus salidas y su consumo. En un almacén cada clave se lleva en una sola unidad de Opus: ni conectar una obra ni publicar un presupuesto meten otra. Quien administra obras **conecta** una obra al almacén de otra, o la **separa** y le vuelve a tocar el suyo, solo mientras la obra no tenga historia en su almacén; el almacén que se queda sin obras desaparece.
_Avoid_: Almacén central (el almacén está en sitio: uno común es el de las obras que comparten la bodega)

**Existencia**:
Cantidad de una clave de insumo en un almacén, una sola aunque surta a varias obras que tengan esa clave, llevada en unidad de Opus y consultable en cualquiera de sus unidades de compra (por omisión, la última con que la movió la obra desde la que se mira; si no la ha movido en ninguna, solo en la de Opus). Un resto de menos de una milmillonésima de la unidad de Opus es residuo de redondeo y no es existencia: vale cero en todas las pantallas, y la siguiente entrada lo absorbe.
_Avoid_: Stock, inventario (a secas)

**Costo promedio**:
Costo ponderado de una clave de insumo en un almacén, el mismo para todas las obras que surte, con el que se valúan sus existencias, salidas, traspasos y ajustes.

**Imputación**:
La partida de control y el lote a los que se carga un movimiento del almacén, fijados el día que se registra: no cambian si una versión mueve la partida a otro lote. Vacía, el movimiento no se carga a ninguna partida: es de la obra (una recepción, una devolución a proveedor) o del almacén (un traspaso, un ajuste, un conteo).
_Avoid_: cargo (es si una partida admite cargos)

**Salida**:
Registro que hace el almacenista del material que sale del almacén a la obra, cargado a una partida de control en un lote (en urbanización, a la partida de control) y con quién lo recibe, y, si el almacenista quiere, con fotos; nunca rebasa la existencia. La que se captura en una unidad de compra y cubre la existencia salvo un residuo de convertir se lleva toda la existencia y la deja en cero; un residuo de convertir nunca pasa de 0.00005 de esa unidad ni de la de Opus. Cuenta en el consumo el día que se registra.
_Avoid_: Vale, consumo (es el importe valuado, no el registro)

**Devolución al almacén**:
Regreso del material sobrante del frente al almacén; resta de la partida de control y el lote de su salida.

**Devolución a proveedor**:
Regreso al proveedor de material ya recibido de un pedido; lo devuelto vuelve a quedar por pedir salvo lo que consume el excedente del pedido. Lo devuelto de un insumo del pedido se descuenta de sus renglones en el orden inverso al de la recepción.

**Traspaso**:
Envío de material de un almacén a otro, que el origen envía y el destino recibe con lo que llegó, al costo promedio del origen; no requiere autorización. Entre dos obras que surte el mismo almacén no hay traspaso: el material ya es de las dos. Lo recibido entra a la existencia común del destino y no es consumo de ninguna obra. Si de algún renglón llega menos de lo enviado, quien recibe escribe por qué (es obligatorio) y se avisa a quienes autorizan ajustes en alguna obra del almacén que lo envió; el faltante no se vuelve ajuste.

**Ajuste de inventario**:
Corrección de existencias en más o en menos, con motivo (merma, robo, error de captura, conteo físico), que solicita el almacenista y surte efecto al autorizarse. Es del almacén, no de una obra: si surte a varias, se ve desde todas, lo autoriza quien puede en cualquiera de ellas y no es costo de ninguna. Un insumo no tiene dos por autorizar a la vez en el mismo almacén. Lo que nunca ha entrado entra al costo de Opus de la obra desde la que se pidió.
_Avoid_: Ajuste (a secas)

**Compras previas**:
Lo que se compró para una obra en curso antes de su fecha de corte, capturado como saldo inicial sin pedidos ni pagos; descuenta del saldo por requisitar y cuenta en el consumo de antes de la app, en su partida de control y lote cuando los lleva y, si no, sin partida de control. Lo que de ellas seguía en el almacén al cerrar el inventario inicial (el sobrante, o la parte que tocó a la obra si el almacén surte a varias) no cuenta en ese consumo: cuenta cuando sale.
_Avoid_: Pedidos históricos

**Conteo físico**:
Captura de lo que de verdad hay en el almacén, de algunos o de todos los insumos; cada diferencia que se alcanza a ver en pantalla se vuelve un ajuste de inventario y el conteo se autoriza completo. Sin diferencias se cierra solo. Es del almacén: hay uno abierto a la vez, el mismo desde todas las obras que surte, y basta el permiso en una para capturarlo o autorizarlo, pero quien lo abrió, lo contó o lo envió no lo autoriza con el permiso de otra (Dirección en alguna, sí). El inventario inicial se captura y se autoriza igual.

**Inventario inicial**:
Captura de lo que de verdad hay en el almacén con la que las obras en curso que surte fijan sus existencias en una fecha, una sola vez. Se captura y se envía como un conteo físico y, como él, se autoriza una sola vez: cambia las existencias y los costos de todas ellas, así que lleva segunda firma. Sin diferencias se cierra solo. Al autorizarse, el faltante contra lo registrado se toma como consumo previo, sin partida, y el sobrante entra al precio de las compras previas (o al costo de Opus si no las hay), el mismo con que lo ve quien lo autoriza. En un insumo con compras previas el sobrante es material de ellas: el reporte de costo se lo descuenta, al importe con que entró y hasta lo comprado. Si entran varias obras, cada diferencia se reparte entre ellas y sus partes quedan fijas al autorizarlo: el sobrante, según la cantidad que cada una compró antes (el de lo que ninguna compró no se descuenta a nadie), y el faltante, según lo que cada una había recibido en el almacén hasta que se contó (si ninguna recibió, en partes iguales). A ninguna se le descuenta más de lo que compró: lo que rebasa se descuenta a las demás. Si después se conecta al almacén una obra con compras previas, se hace otro para ella: solo se reparte el sobrante de lo que ella compró, y lo demás es un ajuste del almacén que no es costo de ninguna obra. Su fecha es la de la autorización (o la del cierre, sin diferencias); desde entonces toda salida se registra. Uno rechazado no cuenta: se puede hacer otro.

### Ejecución y cobro

**Subcontrato**:
Contrato con un contratista, a nombre de la empresa que le paga, con anticipo, retenciones al contratista y días de crédito (de 0 a 999; cero: de contado), cuyo alcance son partidas de control en ciertas ubicaciones y que se paga mediante estimaciones de subcontrato. La empresa y los días los pide el alta, que propone la última empresa usada con ese contratista; quien edita contratos con contratista en la obra los cambia en cualquier estado, sin cambio al contrato, y la empresa no se vacía una vez puesta. Cada estimación congela al autorizarse los días de su contrato: los días nuevos valen para las que se autoricen después. Un contrato de antes de Pagos que aún no tiene empresa sale como «Sin empresa».

**Destajo**:
Trabajo encargado a un contratista que encabeza una cuadrilla, cuyo alcance son partidas de control en ciertas ubicaciones, y que se paga por su avance, normalmente cada semana. Como el subcontrato, lleva la empresa que le paga y sus días de crédito, con las mismas reglas.
_Avoid_: Subcontrato

**Fecha de alta**:
El día en que un subcontrato o destajo se dio de alta en la app, cuando se creó su borrador; no el día en que se autorizó.

**Retención al contratista**:
Lo que la constructora retiene de cada estimación de subcontrato, con nombre y un % sobre su importe (un fondo de garantía, por ejemplo), y que después le devuelve; un contrato con contratista puede llevar varias, cada una con lo suyo por devolver.
_Avoid_: Retención (a secas: es la que el cliente retiene), deducción (no se devuelve)

**Lo retenido a la fecha de alta**:
Lo que la constructora ya le había retenido al contratista por una de sus retenciones antes de la fecha de alta del contrato. Se captura con el contrato en borrador y no se corrige una vez autorizado; en un contrato nuevo es cero.
_Avoid_: Acumulado

**Por devolver**:
Lo que falta regresarle al contratista de una de sus retenciones: lo retenido a la fecha de alta, más lo retenido en sus estimaciones, menos lo devuelto. Nunca es menos de cero.
_Avoid_: Acumulado

**Devolución de retención**:
Renglón de una estimación de subcontrato que le regresa al contratista lo por devolver de una de sus retenciones, o una parte, sin rebasarlo.
_Avoid_: Liberación de retención (es la del cliente), retención negativa

**Deducción al contratista**:
Descuento a una estimación de subcontrato que no se devuelve (material que surtió la constructora, préstamos, multas), capturado como texto libre con monto.
_Avoid_: Retención al contratista (esa se devuelve)

**Anticipo al contratista**:
Monto sin IVA que la constructora adelanta a un contratista sobre su subcontrato o destajo, con fecha; un contrato puede tener varios. Contabilidad lo paga en una o varias parcialidades y se recupera por amortización en sus estimaciones. Lo ya pagado conserva el IVA con que se pagó: si un cambio al contrato cambia el IVA, el nuevo aplica solo a lo que falta por pagar. Lo pagado se aplica a los anticipos del contrato del más antiguo al más nuevo; lo que sobra (de uno que un cambio quitó ya pagado, por ejemplo) queda a favor del contrato.
_Avoid_: Anticipo (a secas: es el que adelanta el cliente)

**Avance**:
% entero de 0 a 100, capturado en % o en la cantidad de su medida, de lo ejecutado de una partida de control en una ubicación. Se guarda el %, no la cantidad: una cantidad se convierte al % truncando, y el 100 solo llega con la partida completa (ADR 0031). De él sale el % físico de un lote, un presupuesto o una obra.

**% físico**:
Cuánto se ha ejecutado de lo que tiene partida de control: el importe de Opus de cada partida en la versión vigente, sin la bolsa de la obra, por su avance, entre ese mismo importe; es la misma cuenta en todas las pantallas. Avance lee aparte los presupuestos de vivienda y los de urbanización; solo el reporte de costo los junta, como el de la obra. Lo que ninguna partida cubre y las partidas que una versión dejó fuera de los lotes no entran, y se avisa que no entran: con su importe a quien ve costos, sin monto a los demás.
_Avoid_: «Físico» de la carátula (es el importe de la estimación entre el monto vigente del contrato), ganado entre el total (ese total incluye lo que ninguna captura puede subir)

**Captura de avance**:
Registro, con la fecha de hoy y quien lo hizo, del avance de una partida de control en una ubicación, capturado en % o en la cantidad de su medida, con comentario opcional. Una captura en cantidad guarda además la instantánea de la cantidad, el total y la unidad con que se capturó, pero lo que cuenta es el %. Capturar el % que ya tiene, o una cantidad que da el mismo % (30 de 40 sobre una partida al 75 %), no crea nada, aunque sea de más sobre una partida al 100 %. Subir el avance exige de una a cinco fotos, y bajarlo, motivo. Las fotos de un envío de la hoja de un lote quedan en cada captura que el envío crea. No se edita ni se borra: se corrige con otra captura, y el historial las conserva todas. Cuenta desde que se captura, sin revisión aparte, también en las partidas de un contratista; si la partida en esa ubicación no pertenece a un contratista, lleva el maistro mayor que hizo el trabajo, y si pertenece, la marca de que era de un contratista. Quién hizo cada cambio de avance queda así escrito al capturar, aunque el alcance cambie después.
_Avoid_: Edición de avance, actualización, avance reportado (los contratistas no capturan)

**Medida del avance**:
La cantidad y la unidad, en el lote de la captura y en la versión vigente, contra la que se mide el avance de una partida de control: «18 de 40 M2». Tiene medida una partida que es concepto (su renglón) y una de varios conceptos cuyos conceptos vigentes tienen todos la misma unidad, según la regla de unidades de Opus que compara sin mayúsculas, acentos, espacios ni puntos: con «M2» y «m2» se suman (120.50 + 378.30 = 498.80); con «M2» y «ML» no tiene medida. No tienen medida un agrupador (hasta que se decida cómo se mide), ni la partida con total en cero, unidad vacía, concepto en porcentaje o concepto fuera de la vigente; esas se capturan solo en %.
_Avoid_: Unidad (a secas: también están la vivienda, la unidad de conteo, la unidad de compra y la unidad de Opus)

**Mano de obra**:
Personal propio de la constructora, organizado en cuadrillas que encabeza un maistro mayor; ejecuta las partidas de control que no pertenecen a un contratista y se paga fuera de la app, que solo registra su nómina semanal y sus cuotas de mano de obra.
_Avoid_: Destajo, lista de raya (la app no la lleva)

**Maistro mayor**:
Encargado de una cuadrilla de mano de obra propia, con nombre y categoría en texto libre; es un catálogo de la constructora y está en una o varias obras a la vez. Lo mantienen recursos humanos y control de obra, se da de baja sin borrarse y no tiene usuario en la app. Su nombre, su categoría y su baja son los mismos en todas sus obras: los cambia quien lo mantiene en todas las obras donde está; quien lo mantiene solo en algunas, solo lo pone o lo quita en ellas. Guarda solo su último cambio, con quién y cuándo. El residente lo elige en cada captura de avance de mano de obra propia.
_Avoid_: Maestro de obra, encargado, cabo

**Nómina semanal**:
El monto que la empresa pagó en una semana de la obra a la cuadrilla de un maistro mayor, sin desglose; lo captura recursos humanos, a lo más uno por obra, maistro y semana, y lo edita cuando quiere, sin autorización ni pago en la app. Es costo real de la mano de obra propia, junto con la nómina previa y las cuotas de mano de obra.
_Avoid_: Lista de raya, raya, nómina (a secas: la fiscal se lleva fuera)

**Nómina previa**:
Lo pagado de mano de obra propia en una obra en curso antes de usar la app: un solo monto por obra a la fecha del saldo inicial de avance, que captura recursos humanos y entra solo en el acumulado de la obra.
_Avoid_: Saldo inicial de nómina, carga inicial

**Salario base**:
Lo que la constructora paga por jornada a una categoría de mano de obra (peón, oficial albañil, cabo), como lo trae Opus. La mano de obra de un concepto a salario base es lo que se le paga al maistro mayor por ejecutarlo. No se captura en la app: si cambia, se corrige en Opus y se publica otra versión.
_Avoid_: Salario nominal, tabulador, precio de destajo

**Salario real**:
El salario base por el factor de salario real (FSR) de su categoría: lo que le cuesta la jornada a la empresa con IMSS, Infonavit y prestaciones. Es el costo de la mano de obra en el presupuesto de Opus; esa carga se paga fuera de la app y entra al costo real como cuotas de mano de obra.
_Avoid_: Salario integrado, costo de nómina

**Valor ganado de mano de obra**:
Lo que valía, a salario base, el trabajo de mano de obra propia que avanzó: por cada captura de avance con maistro mayor, el importe de mano de obra a salario base de la partida de control en su ubicación por el incremento de su avance; se calcula con la versión vigente, en la semana de la obra de la captura, y se compara contra la nómina semanal por maistro y para la obra. A su lado va, como dato, el mismo importe a salario real; mientras la versión vigente no traiga el salario base, se calcula a salario real y se avisa. El del saldo inicial de avance no tiene maistro y se compara con la nómina previa. Se redondea a centavos, la mitad hacia arriba, una sola vez por semana y maistro mayor (y lo sin maistro) y una vez el del saldo inicial, no por captura; las diferencias, los totales y los acumulados se calculan sobre esas cifras.
_Avoid_: Valor ganado (a secas), producción

**Estimación al cliente**:
Cobro periódico al cliente por la obra ejecutada, que se entrega como un PDF en el formato que exige el cliente, sin IVA. Lleva número consecutivo por contrato y un periodo que captura control de obra (la app propone la quincena siguiente). Propone las unidades estimables; control de obra puede excluir unidades, que pasan a la siguiente, pero no agregar unidades que no estén terminadas. Se arma como borrador (uno por contrato, cuando la anterior está emitida) y, una vez emitida sin más autorización, queda cerrada: no se edita ni se retoca el archivo.

**Periodo de estimación**:
Las fechas que cubre una estimación al cliente, normalmente una quincena; en ella entra lo terminado hasta su fin que no se haya estimado antes, sin periodos cerrados.

**Carátula**:
Primera sección de la estimación al cliente, con todas las estimaciones del contrato y sus montos: importe, amortizaciones, retenciones, deducciones, penalizaciones, líquido a pagar y saldos. Se deriva del contrato y de las estimaciones; lo único que se captura son las sobrescrituras con motivo, las deducciones, las penalizaciones y las viviendas a construir en el periodo.

**Cancelación de estimación**:
Anulación, con motivo, de una estimación al cliente ya emitida, posible solo mientras no se haya emitido la siguiente; sus unidades vuelven a ser estimables y la app crea el borrador con el mismo número, precargado con la cancelada. La cancelada se conserva.
_Avoid_: Reapertura, corrección

**Plano de conjunto**:
Plano de la lotificación de un contrato, con los lotes coloreados según el programa de entregas, que control de obra sube una vez y acompaña a uno o varios conceptos del contrato en el croquis de cada estimación al cliente.
_Avoid_: Croquis (es la sección de la estimación, no el plano)

**Firmante**:
Persona que firma las estimaciones al cliente de un contrato, «Realizó» (de la empresa) o «Autorizó» (del cliente), con su nombre, cargo e imagen de firma; solo el administrador los da de alta o los cambia, y la firma solo entra en una estimación al emitirla.

**Reporte fotográfico**:
Sección de la estimación al cliente con fotos de lo estimado por concepto del contrato, elegidas por control de obra de entre las del avance de las unidades estimadas o subidas aparte.

**Generador**:
Detalle de dónde está cada unidad estimada de un concepto del contrato (manzana, lote o edificio, nivel y orientación); se deriva de las unidades de la estimación y solo se captura en texto en una estimación a mano.

**Estimación de subcontrato**:
Cobro periódico de un contrato con contratista (subcontrato o destajo) por su avance, que la app propone, control de obra envía y dirección autoriza antes de pasar a pago.
_Avoid_: Estimación (a secas)

**Monto del contrato con contratista**:
Lo que un subcontrato o destajo ya traía estimado a su fecha de alta, más lo que sigue en su alcance de su avance base a 100 %, más lo devengado por lo que salió de él, con el avance con que salió (en negativo si salió por debajo de su avance base); sacar algo ya ejecutado no lo baja en lo que ya se ganó.

**Importe de Opus del alcance**:
Lo que valen en Opus al 100 %, con la versión vigente, las partidas × lote del alcance de un contrato con contratista, solo como referencia para pactar su precio: en un subcontrato, su importe completo (sin la bolsa de la obra para quien no la ve); en un destajo, solo su mano de obra a salario base o, si a algún presupuesto vigente de la obra le falta el salario base, la de todos los destajos de la obra a salario real, con aviso. Al registrar el precio de una posición se lee por lote; no lo tienen un lote retirado ni el lote viejo de una partida que ya es de otro.
_Avoid_: Monto de Opus, presupuesto del contrato

**Saldo por ejercer**:
Lo que falta por estimar de un contrato: su monto menos el importe acumulado. En un contrato con contratista, negativo significa que se le estimó más que el monto.

### Programa

**Semana de la obra**:
La semana con la que una obra programa y mide: empieza el día que elige su ficha (lunes por omisión) y termina el día anterior de la siguiente. Ese día se cambia solo mientras la obra no tenga actividades programadas, nóminas semanales ni una requisición propuesta viva (sin enviar ni descartar).
_Avoid_: Semana de raya, semana natural

**Programa semanal**:
Lo que se planea ejecutar en una obra desde la semana en curso hasta 4 semanas adelante; lo captura el residente sin autorización, por lote y en masa por posición, y de él sale el programa de suministros. La semana en curso está congelada desde su día de inicio y nadie la edita; las 4 siguientes se editan.
_Avoid_: Programa de obra (a secas), programa de Opus

**Actividad programada**:
Renglón del programa semanal: una partida de control en una ubicación en una semana de la obra, con el paso de avance acumulado (0, 25, 50, 75 o 100) que se espera alcanzar al terminarla; el trabajo de la semana es la diferencia contra el mayor entre la semana anterior programada y el avance (sin semana anterior, contra el avance). No se programa una partida al 100 %, el paso esperado supera el avance al capturar y las semanas sucesivas no decrecen. Guarda quién la capturó por última vez. Su responsable no se captura: es el contratista que tiene esa partida en esa ubicación en su alcance, o mano de obra propia. El programa sigue en pasos aunque la captura admita cualquier entero de 0 a 100, hasta la spec del programa: una partida al 99 % (99.9 de 100) se puede programar a 100, una al 100 % no, y una al 40 % se programa a 50, no a 25.

**Cumplimiento semanal**:
Qué parte de las actividades programadas de una semana congelada alcanzó el paso esperado, según las capturas de fecha dentro de la semana o anteriores; se calcula, no se guarda. Lo no cumplido se sugiere para la semana siguiente y el residente lo acepta con un clic.

**Programa de entregas**:
La fecha comprometida con el cliente para entregar cada edificio (vertical) o lote (horizontal) de un contrato; la captura control de obra y cada cambio conserva la fecha original y pide motivo.
_Avoid_: Programa de obra

**Entrega**:
Registro, con la fecha del acta, de que el cliente recibió un edificio o lote; la captura control de obra, no se deduce del avance y bloquea la fecha comprometida.

**Leyenda de entregas**:
Lista de los lotes de un contrato agrupados por fecha comprometida, con la que control de obra colorea fuera de la app el plano de conjunto; la app no pinta planos.

**Programa de suministros**:
Los insumos que pide el programa semanal, semana por semana: la explosión de cada partida de control en su lote por lo que le falta para llegar al paso programado, desde el mayor entre la semana anterior programada y el avance, junto a la existencia, lo pedido sin recibir y el saldo por requisitar, sin costos. De él se arma la requisición propuesta.

### Reportes

**Reporte de costo**:
Consulta por obra que compara el costo real contra el presupuesto ganado, en tres vistas: la obra (por tipo de insumo, con el cuadre del almacén y, si comparte almacén, Material entre obras), cada partida de control (filtrable por lote) y cada semana de la obra (con acumulados y una primera fila con lo de antes de la app). Se calcula al consultar, con la versión vigente, acumulado a una fecha que elige quien consulta; se exporta a Excel. Lo ven dirección, control de obra y contabilidad; exige ver costos, y quien no ve la bolsa lo lee sin ella. El cuadre de un almacén que surte a varias obras es de todas ellas, y solo lo lee quien ve costos en todas; los demás leen aparte lo pagado de los pedidos de la obra.
_Avoid_: Reporte físico-financiero (sin cobro al cliente son las mismas dos curvas), costos (a secas)

**Bolsa de indirectos**:
Monto para los gastos indirectos de una obra (oficina de campo, sueldos del personal de obra, fianzas): un % que dirección fija en la casa de la obra, de 0 a 100 con dos decimales, sobre el importe de Opus de los presupuestos vigentes sin la bolsa de la obra (vivienda y urbanización juntos, el de cada concepto y no la explosión), redondeado a centavos; lo cargado también se cuenta al centavo. Sigue a los presupuestos vigentes, y en una obra que no lo ha fijado el % es 0. Se carga con artículos de indirectos, que se piden como los de la bolsa de la obra, y con gastos indirectos; cuenta en el costo real como renglón propio y no toca el % físico.
_Avoid_: Indirectos de Opus (la app no importa el sobrecosto), bolsa (a secas: es la de la obra)

**Gasto indirecto**:
Gasto de una obra que no pasa por un pedido (la renta de la oficina, un sueldo, una fianza), que contabilidad captura en Pagos ya pagado, con concepto, fecha y monto sin IVA, y se carga a la bolsa de indirectos. No es por pagar: no sale en lo por pagar ni en el reporte de pagos.
_Avoid_: Gasto (a secas)

**Cuotas de mano de obra**:
Lo pagado al IMSS, al Infonavit y de impuesto sobre nómina por la mano de obra de una obra en un mes, por tipo, que recursos humanos captura ya repartido entre obras; cubre a la mano de obra propia y a las cuadrillas de los destajos, y es costo real de mano de obra junto a la nómina.
_Avoid_: Carga social (es el FSR de Opus), impuestos de nómina

**Reporte de la bolsa**:
Consulta por obra de la bolsa de la obra: su total por presupuesto e insumo, lo comprometido, lo recibido a una fecha y por semana de la obra, y cada artículo con lo pedido y lo recibido; se exporta a Excel. Lo ve quien ve los montos de la bolsa. El reporte de costo conserva su renglón, solo para quien la ve.

**Por pagar a contratistas**:
PDF de una semana de lunes a domingo, la misma para todas las obras, con lo que hay que pagarles a los contratistas, agrupado por obra: cada estimación de subcontrato (de un subcontrato o un destajo) autorizada en la semana, con la hora de Ciudad de México, que sigue con saldo por pagar (su líquido menos lo pagado hasta hoy, el mismo saldo de los pagos del contrato) y, en una sección aparte de su obra, «Pendiente de semanas anteriores», las autorizadas antes de la semana que siguen con saldo; con su subtotal por obra, que suma las dos, y el total general. No lleva las estimaciones en borrador ni por autorizar, las ya pagadas, la nómina de la mano de obra propia, los anticipos ni los pedidos a proveedores. Lo genera, desde General, quien abre los pagos o los contratos con contratistas de una obra y además ve costos ahí, solo con esas obras; se le manda a recursos humanos por fuera de la app.
_Avoid_: Orden de pago (a secas), nómina de contratistas (la nómina es de la mano de obra propia)

**Costo real**:
Lo que de verdad ha costado una obra, sin IVA: el consumo del almacén, el devengado de los contratistas, la nómina de la mano de obra propia (previa y semanales), las cuotas de mano de obra, lo recibido de la bolsa de la obra y lo cargado a la bolsa de indirectos. No es lo comprado ni lo pagado: lo que está en el almacén aún no es costo, y los pagos solo se muestran como información.
_Avoid_: Costo ejercido, gasto, costo contable

**Presupuesto ganado**:
Lo que vale en Opus lo que ya avanzó: el importe de cada partida de control en su lote, con la versión vigente, por su avance. Para la obra es el numerador del % físico; por tipo de insumo, la parte de ese importe de cada tipo. Su parte de mano de obra va a salario real; el valor ganado de mano de obra es esa misma parte a salario base.
_Avoid_: Presupuesto devengado, avance financiero, valor ganado (a secas: se reserva para la mano de obra)

**Tipo de insumo**:
Los tres renglones en que el reporte de costo junta los tipos de recurso de Opus: materiales y equipo, mano de obra y subcontrato.
_Avoid_: Tipo de recurso (es el de Opus, con el que se filtra la explosión de insumos)

**Consumo**:
El material que salió del almacén a una partida de control en un lote, valuado a costo promedio, menos lo que volvió por devolución al almacén; más las compras previas, en su partida de control y lote cuando los llevan, y, sin partida de control, el faltante del inventario inicial (la parte de la obra, si se repartió) y las compras previas que no la llevan. De las compras previas, con partida o sin ella, se descuenta lo que seguía en el almacén al cerrar el inventario inicial, que cuenta cuando sale. Cuadra con lo comprado: comprado más compras previas, traspasos y ajustes, menos lo que queda en almacén, es lo consumido (en un almacén que surte a varias obras, por todas ellas juntas); ni el faltante del inventario inicial que es consumo de una obra ni el sobrante que se descuenta de las compras previas son ajustes.
_Avoid_: Salidas (es el registro), gasto de material

**Material entre obras**:
En una obra que comparte almacén, la parte del reporte de costo que dice por insumo y obra, en cantidad y en importe, cuánto **entró** por ella (lo recibido de sus pedidos en el almacén menos lo devuelto a proveedor, al precio medio de lo que ella recibió, más su parte del sobrante del inventario inicial), cuánto **usó** (sus salidas menos sus devoluciones al almacén, más su parte del faltante) y cuánto **tomó** (lo que usó de más sobre lo que entró por ella, nunca menos de cero, al costo promedio de lo que usó). Lo que le sobra de un insumo no tapa lo que tomó de otro, y no se dice de qué obra lo tomó, porque el material de un almacén común no se distingue. Lo que llegó directo al frente no pasa por el almacén y no cuenta. Es información: no cambia el costo de ninguna obra. Cada quien ve solo los renglones de las obras donde ve costos.
_Avoid_: Traspaso (es entre almacenes distintos y se registra), préstamo, deuda entre obras

**Devengado de contratista**:
Lo que un contratista ya ganó por su avance, estimado o no: el precio de cada posición de su alcance por el incremento de su avance desde su avance base, sin IVA; es lo mismo que la app propone en su estimación de subcontrato. Es el costo real de los subcontratos y destajos; lo estimado y lo pagado se muestran a su lado.
_Avoid_: Ejecutado, estimado (es lo que ya está en una estimación)
