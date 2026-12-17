# La comparación por línea se calcula al consultar, no se guarda y solo informa

Al ligar facturas a un pedido, compras ve cada concepto de la factura junto a la línea del pedido con que se empareja, para confirmar que es la factura de ese pedido. Se decidió que esa comparación por línea se calcule cada vez que se consulta, a partir de los conceptos de las facturas y de las líneas del pedido, con una regla fija: el SKU igual al número de identificación, luego el precio igual, luego el importe igual a lo que le queda a la línea, luego la cantidad en una unidad segura; la descripción solo desempata. No se guarda ni se corrige a mano, y solo informa: no impide ligar, no pide confirmación y no entra al cuadre, que sigue siendo por pedido y en dinero. Lo único que se guarda es el SKU que alguien toma, a mano y uno por uno, del número de identificación de un concepto, con la corrección de SKU que ya existía.

- Las facturas ya ligadas se emparejan en el orden en que se ligaron, y después las que se están por ligar, por fecha de emisión, para que lo que se vio al ligar sea lo que se ve después. Aun así, tomar un SKU o desligar una factura puede cambiar las parejas de las ya ligadas; la pantalla lo avisa.
- El anticipo del proveedor no se compara por línea. Los egresos restan solo del total, al pie, no de cada línea.
- Una factura que rebasa el pedido o trae conceptos que no están en él se liga igual, como ya se podía: el ADR 0029 asume que una factura que rebasa lo pedido se paga completa.

## Considered Options

- **Guardar las parejas al ligar:** daría una constancia fija, pero habría que mantenerlas al desligar, al sustituir o cancelar una factura en el SAT y al corregir un SKU, y al arrancar casi ninguna es segura: en producción, el 16 dic 2026, ningún renglón de pedido tenía SKU y más de la mitad de las facturas no tenía ni un concepto con el precio de una línea de sus pedidos.
- **Corregir las parejas a mano:** resolvería los empates, pero sería una captura por concepto que alguien tendría que revisar y deshacer. Guardar el SKU logra lo mismo hacia adelante, con una acción que ya existe y que el PDF del pedido refleja.
- **Bloquear o pedir confirmación cuando no cuadra por línea:** frenaría facturas legítimas que hoy se ligan (ajustes de precio, fletes, conceptos con otra descripción), y la comparación es una lectura aproximada, no una prueba.
- **Emparejar por la descripción:** cada proveedor describe con sus propias palabras; solo sirve para desempatar.
