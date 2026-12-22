# El estatus en el SAT decide qué cuenta, y a lo más dos consultas lo esperan a la vez

## A lo más dos consultas esperan al SAT a la vez

Cada consulta de estatus espera al SAT hasta 25 s, y mientras espera ocupa un hilo del web. El web corre en Render con un solo proceso de ocho hilos (`gunicorn.conf.py`), y esos hilos atienden también a todos los demás y a la revisión de salud de Render, que reinicia la instancia cuando no contesta. Se decidió que a lo más **dos** consultas esperen al SAT a la vez. Cada «Revisar estatus» (el del detalle de la factura, el de las marcadas en «Pedidos por facturar» y el del pedido) y cada subida ocupan un solo lugar, pregunten por cuantos comprobantes pregunten, y lo sueltan al terminar, también si algo falla a media consulta. Una revisión sin nada que preguntar no lo ocupa.

- La que llega sin lugar no espera ni pregunta nada: dice «El SAT está ocupado, intenta en un momento.» y no cambia ningún estatus.
- La subida no se detiene por el SAT: guarda lo suyo igual y lo deja «sin consultar», que cuenta como vigente. A mano, la pantalla lo avisa; al script no se le dice nada, porque nadie lo lee en ese momento.
- El tope es por proceso, como el turno de los trabajos pesados (`archivos.turno`). Con un solo proceso en Render es el de toda la app. Con dos lugares del SAT y los tres del turno, quedan al menos tres hilos de ocho para lo demás.

## Lo que el SAT no encuentra no cuenta hasta que lo reconozca

Se decidió que un comprobante que el SAT no encuentra («No Encontrado», con el código que traiga: 601 o 602) no cuente, no reste, no sustituya a otro ni se ligue hasta que el SAT lo reconozca: el SAT no tiene un CFDI con esos datos, y pagarlo sería pagar algo que el SAT no reconoce. Uno sin consultar, en cambio, sigue contando como vigente, para no frenar los pagos cuando el SAT se cae. Cualquier otro estado se muestra tal cual y cuenta.

- Para que lo no encontrado y lo sin consultar no se queden así, cada envío del script con archivos vuelve a consultarlos, en la misma consulta y el mismo lugar que lo que sube, hasta completar los 20 de una subida: lo sin consultar, del primero que se subió, y lo no encontrado, del que se consultó hace más. De los lugares que deja lo que sube, hasta 5 son para lo no encontrado; los que no use van a lo sin consultar, y los que lo sin consultar no llene, a lo no encontrado. Así, lo que el SAT nunca contesta no deja sin reconsulta a lo no encontrado. La subida a mano y la pregunta del script no lo hacen; siempre queda «Revisar estatus».
- Una ligada que pasa a «No Encontrado» no se desliga sola: sigue a la vista en su pedido, en gris, y deja de contar.

## La que sustituye a una ligada se liga sola solo si es del mismo proveedor y vale lo mismo o menos

Una factura que relaciona a otra con 04 dice sustituirla. Qué factura cuenta y cuál se liga sola lo deciden su emisor, su empresa, su estatus en el SAT y su valor. Se decidió:

- **Qué está sustituida.** Una factura A está sustituida si otra factura S guardada la relaciona con 04, S es del mismo RFC emisor y de la misma empresa que A, el SAT no reporta S cancelada ni dice que no la encuentra, y además S está ligada o A no lo está. Así una ligada sigue contando mientras la que dice sustituirla sigue por ligar, y una por ligar ya no se liga: se liga la otra. Lo que dice sustituir una factura de otro emisor o de otra empresa no se toma en cuenta. Lo mismo vale para los egresos: solo acreditan y solo sustituyen lo de su mismo emisor y su misma empresa.
- **Cuándo se liga sola.** S se liga sola al pedido P si está por ligar y nada la sustituye; el SAT la reporta exactamente «Vigente» (sin consultar no basta: la reconsulta del script la vuelve a evaluar); está en pesos; de lo que sustituye de su mismo emisor y empresa, lo que está ligado está todo ligado a P, en pesos, y ninguna otra ligada lo sustituye ya (basta con eso: la que sustituye a A-1, ligada a P, y a A-5, por ligar, se liga sola, y A-5 ya no se liga); no dice sustituir a una ligada de otro emisor o de otra empresa; no consume del pedido más que lo que vale lo que sustituye más un peso, y lo que sustituye vale lo que consumen las que sustituye (aunque el SAT ya las cancelara) menos lo que hoy restan los egresos que con ella dejarían de restar (sin descontarlo, ligarla subiría lo facturado); a mano se ligaría a P; y con ella ligada, P no tendría facturado de más esperando autorización. Esto último porque la que se liga sola no la liga nadie: quien ligó la que sustituye, al desligarla, dejaría de ser su autor y autorizaría el excedente que causó. La sustituta no hereda lo que se le autorizó a la que sustituye, así que con ese excedente ya autorizado tampoco se liga sola; quien la liga a mano queda entre quienes no lo autorizan. La evalúan igual la subida, la bandeja y la reconsulta del script (`facturas.por_que_no_se_liga_sola`); «Revisar estatus» a mano no liga, y la que así queda cumpliendo todo sigue por ligar y lo dice la bandeja: «Sustituye a A-1, ligada al pedido COD-7: se liga a mano.». El siguiente envío del script tampoco la liga, porque ya no la vuelve a consultar.
- **La razón, a la vista.** La que no se liga sola queda por ligar con la primera razón que aplique, en este orden: lo que vale contra lo que sustituye; que el SAT aún no la reconoce como vigente; que sustituye facturas de pedidos distintos; la moneda; que el pedido ya no está emitido ni cerrado; que dice sustituir un comprobante de otro emisor o de otra empresa; que lo que sustituye ya lo sustituye otra ligada; que con ella lo facturado de más del pedido esperaría autorización. La dicen el detalle de la bandeja y la subida a mano; el script solo recibe que no se ligó sola y que la razón está en la bandeja, sin cifras ni folios, porque su token no ve importes (ADR 0033).
- **Cómo quedaría.** La barra de lo marcado y la comparación por línea aplican la misma regla al conjunto supuesto: una marcada que sustituye a una ligada la saca de la cuenta, y la barra lo dice («A-1 deja de contar: la sustituye S-1»).
- «Revisar estatus» del pedido consulta toda factura que relacione con 04 a una de sus ligadas, del emisor que sea, salvo las que el SAT ya reporta canceladas: de ellas depende que la ligada cuente o que la otra se ligue.
- No hay migración: la regla se calcula al leer, y las facturas que ya se ligaron solas no se tocan.

## Considered Options

- **Formar en fila a las que no alcanzan lugar:** nadie leería el aviso, pero cada una ocuparía un hilo mientras espera, que es lo que el tope cuida.
- **Que «No Encontrado» contara:** no frenaría nada, pero lo por pagar incluiría un comprobante que el SAT no tiene.
- **Que tampoco contara lo sin consultar:** cerraba lo mismo, pero una caída del SAT frenaría todos los pagos.
- **Que la sustituta tuviera que estar ligada siempre para sustituir:** cerraba lo mismo para una ligada, pero cambiaba el caso de la sustituida por ligar, que hoy se resuelve ligando la nueva.
- **Ligarla sola con cualquier importe:** un cambio de valor en lo ligado debe pasar por alguien que liga en la obra.
- **Más hilos:** cada hilo pesa en una instancia de 512 MB, y el tope seguiría haciendo falta.
