# El estatus en el SAT decide qué cuenta, y a lo más dos consultas lo esperan a la vez

## A lo más dos consultas esperan al SAT a la vez

Cada consulta de estatus espera al SAT hasta 25 s, y mientras espera ocupa un hilo del web. El web corre en Render con un solo proceso de ocho hilos (`gunicorn.conf.py`): con ocho consultas a la vez, nadie más recibía respuesta, ni la revisión de salud de Render, que reinicia la instancia cuando no contesta. Se decidió que a lo más **dos** consultas esperen al SAT a la vez. Cada «Revisar estatus» (el del detalle de la factura, el de las marcadas en «Pedidos por facturar» y el del pedido) y cada subida ocupan un solo lugar, pregunten por cuantos comprobantes pregunten, y lo sueltan al terminar, también si algo falla a media consulta. Una revisión sin nada que preguntar no lo ocupa.

- La que llega sin lugar no espera ni pregunta nada: dice «El SAT está ocupado, intenta en un momento.» y no cambia ningún estatus.
- La subida no se detiene por el SAT: guarda lo suyo igual y lo deja «sin consultar», que cuenta como vigente. A mano, la pantalla lo avisa; al script no se le dice nada, porque nadie lo lee en ese momento.
- El tope es por proceso, como el turno de los trabajos pesados (`archivos.turno`). Con un solo proceso en Render es el de toda la app. Con dos lugares del SAT y los tres del turno, quedan al menos tres hilos de ocho para lo demás.

## Considered Options

- **Formar en fila a las que no alcanzan lugar:** nadie leería el aviso, pero cada una ocuparía un hilo mientras espera, que es justo lo que deja a la app sin contestar.
- **Más hilos:** cada hilo pesa en una instancia de 512 MB, y ocho consultas lentas los volverían a agotar.
