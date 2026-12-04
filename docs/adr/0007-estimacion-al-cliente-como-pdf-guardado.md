# La estimación al cliente se emite como un PDF guardado, sin Excel

La app genera la estimación al cliente como un **PDF directo**, en carta horizontal, con las cinco secciones del formato de Infonavit: Carátula, Estimación, Generador, Croquis y Reporte Fotográfico. No genera ningún Excel con formato. Mientras es borrador hay una vista previa en HTML y un PDF con marca de agua «BORRADOR» y sin firmas. Al emitir, el PDF se genera una sola vez, dentro de la petición, y se guarda en R2 como documento oficial; las descargas siguientes sirven ese archivo y nunca se vuelve a generar. Se eligió así porque Infonavit solo recibe el PDF firmado y el `.xlsx` de hoy es nada más la herramienta para armarlo. Un archivo que se pueda retocar después de emitir permitiría que lo cobrado dejara de coincidir con el avance que registra la app, que es justo lo que el ADR 0006 quiso evitar. Además, rellenar el archivo real con openpyxl pierde los planos EMF y los cuadros de texto de las firmas ([hallazgos de #4](https://github.com/juanjoarreolam/control-obra-v2/blob/research/formato-estimacion-infonavit/docs/research/formato-estimacion-infonavit.md)).

## Considered Options

- **Excel desde una plantilla limpia o generado con XlsxWriter, impreso a PDF por una persona:** permite retocar antes de imprimir, pero el archivo puede apartarse de la app y hay que mantener una plantilla con miles de celdas combinadas y escalas de impresión.
- **Ambos, un PDF oficial y un Excel con formato:** es el doble de trabajo para mantener el mismo formato y deja abierta la misma puerta al retoque.
- **Volver a generar el PDF en cada descarga:** se ahorra almacenamiento, pero lo que recibió Infonavit cambiaría en cuanto cambiara un logo, una firma, un plano o la plantilla.

## Consequences

- **La única forma de corregir es en la app.** Antes de emitir se corrige el borrador. Una estimación emitida solo admite la **cancelación**, con motivo y mientras no se haya emitido la siguiente: sus unidades vuelven a ser estimables, se reemite otra con el mismo número y el PDF de la cancelada se conserva sin cambios.
- **La app guarda las imágenes de firma de los dos firmantes de cada contrato**, «Realizó» (empresa) y «Autorizó» (Infonavit). Solo el administrador las sube o las cambia, cada cambio queda en el historial de cambios y ningún otro rol puede verlas ni descargarlas. La firma entra solo al emitir y nunca en un borrador.
- **Los planos de conjunto se suben una vez por contrato**, en PDF o PNG, y se asignan a conceptos del contrato. Se pueden reemplazar y no llevan anotaciones variables, porque eso ya lo dice el Generador.
- **Las fotos del Reporte fotográfico salen del avance validado** de las unidades estimadas, a 4 por página por concepto. Control de obra elige cuáles salen y puede subir otras.
- **Para emitir, cada concepto estimado necesita** al menos 1 foto y un plano de conjunto.
- **El PDF tiene que pesar 20 MB o menos.** Las fotos se reducen a unos 1600 px y los planos se insertan a resolución de impresión. Como no hay cola (ADR 0004), generarlo tiene que caber en una petición sobre la instancia de 512 MB.
- Si algún día hace falta revisar los datos en Excel, se exportan sin formato, como cualquier otro reporte.
