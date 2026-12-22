# El doble envío se reconoce con un registro común de formularios ya enviados

> **Enmienda del 2026-12-11** (revisión de arquitectura del 11 dic). **Toda operación nueva que registra dinero o existencia dice su postura** en la spec que la agrega: se protege, o entra a la lista de lo que no se protege con su razón. `CLAUDE.md` lo pide al escribir y al partir una spec. Se decidió porque la captura del gasto indirecto (spec #36) entró a main el mismo día que este registro (spec #61) y quedó fuera de las dos listas: un doble clic cargaba dos veces la bolsa de indirectos. La spec #92 la protege y, al entrar, la suma aquí a lo que se protege. Se descartó una prueba que buscara en el código las altas de filas de dinero: nada distingue un campo de dinero de una cantidad (los dos son decimales), son unos 50 lugares y casi todos ya tienen su razón. Se reconsidera si otra operación vuelve a entrar sin postura.
>
> La lista de lo que no se protege suma las operaciones que tenían razón sin escribirla:
>
> - fija un valor: las cuotas de mano de obra, la nómina previa y corregir un gasto indirecto;
> - otra regla lo frena: el alta de un contrato con el cliente, su anticipo y su convenio modificatorio (con número único), el concepto del catálogo (con clave única), el borrador de la estimación al cliente (uno por contrato), subir las facturas del SAT (con UUID único) y la carga de compras previas por Excel (una vez por obra);
> - duplica algo visible en un borrador o que pasa por una autorización: el renglón de la carátula de la estimación al cliente, el alta de un contrato con contratista y proponerle un cambio;
> - quita algo: quitar un gasto indirecto. El segundo envío no encuentra qué quitar y da la página de «no encontrado», como las demás pantallas que quitan un registro por su número; si se cruza con el primero, dice «ya no existe: alguien lo quitó».
>
> Glosario: **Formulario** entra, como lo que la persona abre y manda. En este registro y en la receta, «el formulario que mandó el token» es otra cosa: la clase de formulario más el documento o la obra de su pantalla (`doble_envio.Formulario`). El texto original se conserva abajo.
>
> **Enmienda del 2026-12-15** ([ADR 0033](0033-solo-llegan-los-comprobantes-de-proveedores-validados-con-pedidos.md), spec #110). La lista de lo que no se protege suma **Validar a un proveedor**: fija un valor: validar dos veces deja lo mismo. El segundo envío no cambia ni la fecha ni quién lo validó, no deja otro renglón en el historial de cambios y dice que ya estaba validado. Suma también **Quitar la validación a un proveedor** (ticket #121): quita algo: el segundo envío encuentra que ya no está validado y lo dice, sin sacar otra vez sus comprobantes ni dejar otro renglón en el historial de cambios. Ninguna de las dos registra dinero ni existencia. La enmienda del 2026-12-11 se conserva arriba.
>
> **Enmienda del 2026-12-16** (spec #92, ticket #95). La lista de lo que se protege suma **la captura del gasto indirecto** (Pagos › Gastos indirectos), la que la enmienda del 2026-12-11 dejó fuera de las dos listas: un doble clic o un reintento cargaba dos veces la bolsa de indirectos y podía dar un aviso de rebase falso. Su formulario es la captura en la obra que se elige en él mismo (`pagos.gastos_indirectos.formulario`), no la de su pantalla, y por eso tiene una **excepción** a la consecuencia de volver con «Atrás»: quien vuelve con «Atrás», cambia la obra y manda otra vez ve «El formulario caducó: vuelve a abrirlo.» y no el mensaje de que ya se había enviado, aunque el primero sí entró, porque un token que ya usó otra obra se rechaza como caducado. Volver con «Atrás» y cambiar cualquier otro campo sí ve el mensaje. Corregir un gasto indirecto sigue en lo que no se protege: fija un valor. Las enmiendas de arriba se conservan.
>
> **Enmienda del 2026-12-17** (spec #129, ticket #138). La lista de lo que no se protege suma **desligar una factura de su pedido**: quita algo. Desligar vive en la pantalla «Ligar facturas al pedido», y su formulario manda el pk del pedido de esa pantalla: el segundo envío encuentra la factura ya no ligada a ese pedido y lo dice («ya no está ligada a este pedido»), sin tocar nada ni dejar otro renglón en el historial de cambios. Lo vigila `compras/tests/test_desligar_desde_el_pedido.py` (el doble clic). Las enmiendas de arriba se conservan.
>
> **Enmienda del 2026-12-17** (spec #129, ticket #137). La lista de lo que se protege suma **ligar facturas al pedido** (la pantalla «Ligar facturas al pedido»): ligar sube lo facturado y lo por pagar del pedido. Su formulario es la clase `facturas.LIGAR_FACTURAS` más el pk del pedido (`facturas.formulario_de_ligar`). La vista pregunta por el token después del permiso, y `facturas.ligar_varias` lo aparta justo después del candado del pedido (ADR 0010). El segundo envío no liga nada y lleva a la pantalla del pedido con «Ese formulario ya se había enviado: no se ligaron otras facturas. Para ligar otras, abre la pantalla de nuevo.», aunque lo marcado ya no se pudiera ligar o las cifras hubieran cambiado. Un envío que no liga ninguna (alguna marcada ya no se liga, o cambiaron las cifras) no gasta el token: la pantalla se pinta otra vez con el mismo. Las enmiendas de arriba se conservan.
>
> **Enmienda del 2026-12-17** (spec #129, ticket #145). La lista de lo que no se protege suma **Tomar un número de identificación como SKU**, desde «Ligar facturas al pedido»:
>
> - Fija un valor en una línea sin SKU. No registra dinero ni existencia.
> - Con el candado del pedido tomado, si la línea ya tiene SKU, se rechaza con «esa línea ya tiene SKU» y no cambia nada: ni el SKU de la línea, ni el historial de cambios, ni el PDF, ni lo recordado para el proveedor.
> - Ese rechazo cubre tres casos:
>   - el segundo envío del mismo «Tomar»;
>   - el «Tomar» de otro número en la misma línea, porque se ofrece uno por cada número de identificación distinto de los conceptos que la línea recibe;
>   - el SKU que otra persona le puso entre tanto, sea el mismo número u otro.
> - La corrección del SKU desde la página del pedido no cambia: sigue corrigiendo un SKU que ya existe.
>
> Las enmiendas de arriba se conservan.
>
> **Enmienda del 2026-12-17** (spec #150, ticket #156). **Ligar facturas al pedido** se liga ahora desde la barra de la pestaña «Pedidos por facturar» de la bandeja de facturas, con el mismo token y la misma clase de formulario más el pk del pedido: la pantalla protegida que se declara es la bandeja (`compras/tests/pantallas_protegidas.py`), abierta y pintada otra vez tras un rechazo. El segundo envío no liga nada y lleva a la pestaña con el pedido elegido y el mismo aviso. Un envío que no liga ninguna no gasta el token: la pestaña se pinta otra vez, sin redirigir, con el mismo. «Revisar estatus de las marcadas» no registra dinero ni existencia: no se protege. «Ligar facturas al pedido» sigue declarada mientras siga en pie (#161 la quita). Las enmiendas de arriba se conservan.
>
> **Enmienda del 2026-12-17** (spec #150, ticket #159). **Tomar un número de identificación como SKU** también se pulsa desde la barra de «Pedidos por facturar», y se confirma dentro de su par. Sigue en la lista de lo que no se protege, con las razones de la enmienda del ticket #145: es la misma acción, con el mismo candado y el mismo rechazo «esa línea ya tiene SKU». Las enmiendas de arriba se conservan.
>
> **Enmienda del 2026-12-17** (spec #150, ticket #161). **Desligar una factura, ligar las marcadas y tomar un número de identificación como SKU se piden ahora desde la pestaña «Pedidos por facturar»** de la bandeja de facturas: desligar, desde las ligadas del pedido elegido, con el pk de ese pedido en su formulario; ligar y tomar, desde la barra de lo marcado. La pantalla «Ligar facturas al pedido» se quitó: su dirección lleva a la pestaña con el pedido elegido y la selección que traía, y ya no se declara como pantalla protegida; la de ligar es la bandeja (`compras/tests/pantallas_protegidas.py`). Las posturas no cambian: ligar se protege, con el mismo token y la misma clase de formulario más el pk del pedido; desligar y tomar un SKU siguen en lo que no se protege, con sus razones. Donde las enmiendas de arriba dicen «la pantalla "Ligar facturas al pedido"», hoy es la pestaña. Las enmiendas de arriba se conservan.
>
> **Enmienda del 2026-12-21** ([ADR 0033](0033-solo-llegan-los-comprobantes-de-proveedores-validados-con-pedidos.md)). La lista de lo que no se protege suma **sacar de la app un comprobante que no debió entrar** (`compras.sacar_comprobantes`, del administrador): quita algo. El segundo envío ya no lo encuentra, vuelve a la bandeja con «Ese comprobante ya salió de la app.» y no deja otro renglón en el historial de cambios ni otro registro de lo sacado; si se cruza con el primero, espera su candado y dice lo mismo. Lo vigila `compras/tests/test_sacar_comprobante.py` (el doble clic). Las enmiendas de arriba se conservan.

> **Enmienda del 2026-12-21** (lo facturado de más). La lista de lo que no se protege suma **Autorizar lo facturado de más** de un pedido: quita algo que espera. El segundo envío encuentra que ya nada espera y lo dice, sin otro renglón en el historial de cambios ni otro aviso; si lo que espera cambió desde que se abrió la pantalla, no autoriza y pide revisarlo. No registra dinero: fija hasta cuánto de lo facturado se puede pagar. Las enmiendas de arriba se conservan.

Un doble clic, el reintento del celular con mala señal o volver con «Atrás» y mandar otra vez no deben registrar dos veces la misma salida, el mismo pago ni la misma recepción. Cada formulario protegido lleva un token que nace al abrirlo, y la app anota en **un solo registro común**, en `cuentas`, cada token ya enviado con el formulario que lo mandó y lo que registró su primer envío; la operación lo anota dentro de su misma transacción. El segundo envío de ese token no registra nada y no se ve como error: lleva a donde llevó el primero, con un mensaje informativo en la página («Ese formulario ya se había enviado: no se registró otra salida. Para registrar otra, abre el formulario de nuevo.»), aunque sus datos sean otros.

Hasta el 9 dic 2026 el token vivía en un campo de cada modelo (el pedido nuevo y la devolución a proveedor), decidido el 26 nov 2026 como «un campo por registro, sin lista común». Se cambió porque el alcance creció de dos registros a diez y dos cosas dejaron de caber. La salida a varios conceptos registra varias salidas sin un registro que las junte, así que no hay modelo donde poner un token único. Y almacén va antes que compras en las capas, así que no puede usar lo que vivía en compras. El pedido nuevo y la devolución a proveedor pasan al registro común y pierden su campo; los tokens que ya tenían se copian al registro.

## Qué formularios se protegen

Los que registraban dos veces existencia o dinero: la salida del almacén (a una partida y a varios conceptos), la devolución al almacén, enviar un traspaso, el pago de un pedido, el pago a un contratista (de una estimación de subcontrato o de un anticipo al contratista, que comparten pantalla) y la compra previa capturada en pantalla. Además, los dos que ya lo estaban (el pedido nuevo y la devolución a proveedor) y la recepción. La recepción no duplicaba, porque la foto de la remisión sirve una sola vez, pero su segundo envío pedía «toma una nueva» después de un envío que sí entró, y quien obedecía podía registrar otra recepción: ahí se pregunta por el formulario ya enviado antes que por la foto.

No se protegen, a propósito:

- lo que fija un valor y por eso no duplica: la captura de avance, el saldo inicial de avance, la nómina semanal y lo contado en un conteo físico;
- lo que otra regla ya frena: el ajuste de inventario por autorizar, el conteo abierto, la requisición en borrador, recibir un traspaso y enviar una estimación de subcontrato;
- lo que duplica algo visible en un borrador o que aún pasa por una autorización: agregar a la requisición, la cotización, pedir a la bolsa, la deducción al contratista, la devolución de retención y el alta de un anticipo al contratista.

## Considered Options

- **Un campo token en cada modelo**, como estaba. Son ocho migraciones más, y cada operación repite la pregunta «¿ya se registró con este token?» y el manejo de dos envíos a la vez. En la salida a varios conceptos las salidas compartirían el token, sin índice único que resuelva dos envíos a la vez.

## Consequences

- El token es obligatorio en todo formulario protegido: sin él, o ilegible, «El formulario caducó: vuelve a abrirlo.». No caduca por tiempo, así que el registro no se limpia.
- Un token que ya usó otro formulario u otra obra se rechaza como caducado: nunca lleva al registro de alguien más.
- Quien vuelve con «Atrás» a la misma página, cambia algo y manda otra vez ve el mensaje y no registra nada: para registrar otra, abre el formulario de nuevo. El servidor no distingue ese caso del reenvío sin querer. Si el navegador vuelve a pedir la página, es un formulario nuevo.
- El registro común no liga con llaves a los modelos de otras apps: guarda el formulario que mandó el token y lo que registró su primer envío, y con eso la pantalla arma a dónde lleva; no guarda la dirección armada. Las capas no cambian.
- La foto de un solo uso sigue siendo otra regla: la ficha de la foto no hace de token.
- El botón que se deshabilita al enviar es solo una ayuda contra el doble clic: va únicamente en los formularios que el servidor protege y no se deshabilita si otro script canceló el envío.
