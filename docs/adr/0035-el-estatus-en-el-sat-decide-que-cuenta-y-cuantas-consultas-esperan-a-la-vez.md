# El estatus en el SAT decide qué cuenta, y a lo más dos consultas lo esperan a la vez

## A lo más dos consultas esperan al SAT a la vez

Cada consulta de estatus espera al SAT hasta 25 s, y mientras espera ocupa un hilo del web. El web corre en Render con un solo proceso de ocho hilos (`gunicorn.conf.py`): con ocho consultas a la vez, nadie más recibía respuesta, ni la revisión de salud de Render, que reinicia la instancia cuando no contesta. Se decidió que a lo más **dos** consultas esperen al SAT a la vez. Cada «Revisar estatus» (el del detalle de la factura, el de las marcadas en «Pedidos por facturar» y el del pedido) y cada subida ocupan un solo lugar, pregunten por cuantos comprobantes pregunten, y lo sueltan al terminar, también si algo falla a media consulta. Una revisión sin nada que preguntar no lo ocupa.

- La que llega sin lugar no espera ni pregunta nada: dice «El SAT está ocupado, intenta en un momento.» y no cambia ningún estatus.
- La subida no se detiene por el SAT: guarda lo suyo igual y lo deja «sin consultar», que cuenta como vigente. A mano, la pantalla lo avisa; al script no se le dice nada, porque nadie lo lee en ese momento.
- El tope es por proceso, como el turno de los trabajos pesados (`archivos.turno`). Con un solo proceso en Render es el de toda la app. Con dos lugares del SAT y los tres del turno, quedan al menos tres hilos de ocho para lo demás.

## Lo que el SAT no encuentra no cuenta hasta que lo reconozca

Un comprobante que el SAT no encuentra («No Encontrado», con el código que traiga: 601 o 602) contaba igual que uno vigente. Se decidió que no cuente, no reste, no sustituya a otro ni se ligue hasta que el SAT lo reconozca: el SAT no tiene un CFDI con esos datos, y pagarlo sería pagar algo que el SAT no reconoce. Uno sin consultar, en cambio, sigue contando como vigente, para no frenar los pagos cuando el SAT se cae. Cualquier otro estado se muestra tal cual y cuenta.

- Para que lo no encontrado y lo sin consultar no se queden así, cada envío del script con archivos vuelve a consultarlos, en la misma consulta y el mismo lugar que lo que sube, hasta completar los 20 de una subida: primero lo sin consultar, del primero que se subió, y luego lo no encontrado, del que se consultó hace más. La subida a mano y la pregunta del script no lo hacen; siempre queda «Revisar estatus».
- Una ligada que pasa a «No Encontrado» no se desliga sola: sigue a la vista en su pedido, en gris, y deja de contar.

## La que sustituye a una ligada se liga sola solo si es del mismo proveedor y vale lo mismo o menos

Una factura que relacionaba a una ligada con 04 la sacaba de la cuenta en cuanto se subía, y se ligaba sola al mismo pedido, sin mirar quién la emitía, a qué empresa, ni cuánto valía. Se decidió:

- **Qué está sustituida.** Una factura A está sustituida si otra factura S guardada la relaciona con 04, S es del mismo RFC emisor y de la misma empresa que A, el SAT no reporta S cancelada ni dice que no la encuentra, y además S está ligada o A no lo está. Así una ligada sigue contando mientras la que dice sustituirla sigue por ligar, y una por ligar ya no se liga: se liga la otra. Lo que dice sustituir una factura de otro emisor o de otra empresa no se toma en cuenta. Lo mismo vale para los egresos: solo acreditan y solo sustituyen lo de su mismo emisor y su misma empresa.
- **Cuándo se liga sola.** S se liga sola al pedido P si está por ligar y nada la sustituye; el SAT la reporta exactamente «Vigente» (sin consultar no basta: la reconsulta del script la vuelve a evaluar); está en pesos; lo que sustituye de su mismo emisor y empresa está ligado, todo a P, en pesos, y ninguna otra ligada lo sustituye ya; no dice sustituir a una ligada de otro emisor o de otra empresa; no consume del pedido más que lo que consumen las que sustituye (aunque el SAT ya las cancelara) más un peso; y a mano se ligaría a P. La evalúan igual la subida, la bandeja y la reconsulta del script (`facturas.por_que_no_se_liga_sola`); «Revisar estatus» a mano no liga.
- **La razón, a la vista.** La que no se liga sola queda por ligar con la primera razón que aplique, en este orden: lo que vale contra lo que sustituye; que el SAT aún no la reconoce como vigente; que sustituye facturas de pedidos distintos; la moneda; que el pedido ya no está emitido ni cerrado; que dice sustituir un comprobante de otro emisor o de otra empresa; que lo que sustituye ya lo sustituye otra ligada. La dicen el detalle de la bandeja y la subida a mano; el script solo recibe que no se ligó sola y que la razón está en la bandeja, sin cifras ni folios, porque su token no ve importes (ADR 0033).
- **Cómo quedaría.** La barra de lo marcado y la comparación por línea aplican la misma regla al conjunto supuesto: una marcada que sustituye a una ligada la saca de la cuenta, y la barra lo dice («A-1 deja de contar: la sustituye S-1»).
- «Revisar estatus» del pedido consulta toda factura que relacione con 04 a una de sus ligadas, del emisor que sea, salvo las que el SAT ya reporta canceladas: de ellas depende que la ligada cuente o que la otra se ligue.
- No hay migración: la regla se calcula al leer, y las facturas que ya se ligaron solas no se tocan.

## Considered Options

- **Formar en fila a las que no alcanzan lugar:** nadie leería el aviso, pero cada una ocuparía un hilo mientras espera, que es justo lo que deja a la app sin contestar.
- **Que «No Encontrado» siguiera contando:** no frenaba nada, pero dejaba pagar un comprobante que el SAT no tiene.
- **Que tampoco contara lo sin consultar:** cerraba lo mismo, pero una caída del SAT frenaría todos los pagos.
- **Que la sustituta tuviera que estar ligada siempre para sustituir:** cerraba lo mismo para una ligada, pero cambiaba el caso de la sustituida por ligar, que hoy se resuelve ligando la nueva.
- **Ligarla sola con cualquier importe:** dejaba que una factura de más valor tomara el lugar de la ligada sin que nadie lo viera.
- **Más hilos:** cada hilo pesa en una instancia de 512 MB, y ocho consultas lentas los volverían a agotar.
