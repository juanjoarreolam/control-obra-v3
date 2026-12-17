# Prototipo desechable: ligar facturas desde General › Facturas

Rama desechable, fuera de main. Reemplaza la pantalla «Ligar facturas al pedido» de la spec #129.
Abre cualquier `.html` de esta carpeta con doble clic: usa `../../static/css/app.css` real y datos inventados.

**Pregunta:** ligar desde General › Facturas eligiendo el pedido, con las facturas por ligar a la derecha
y una barra flotante al marcar la primera para comparar. ¿Cómo debe verse y qué debe decir la app?

**Veredicto:** el diseño de `ligar_en_facturas.prototipo.html` (quinta versión), variante A «Casillas».
Principio del usuario: la app no debe sugerir qué factura va con qué pedido (leyendas de parecido), porque
le da a quien liga una excusa para equivocarse. Muestra hechos y, cuando se pide, la comparación con su razón.

## Las versiones

| Archivo | Qué preguntó | Quedó |
|---|---|---|
| `ligar_en_facturas.variantes.prototipo.html` | Tres barras: A se despliega, B dock partido, C hoja de pares | La mecánica de A con los pares de C adentro |
| `ligar_en_facturas.v2.prototipo.html` | El flujo completo con escenarios (liga, fuera de la lista, no liga) | Aprobado, con ajustes |
| `ligar_en_facturas.v3.prototipo.html` | Sin leyendas; lo que tiene el pedido: A arriba, B en la lista, C lado a lado | C, lado a lado |
| `ligar_en_facturas.v4.prototipo.html` | El diseño elegido y la propuesta para el celular | Aprobado |
| `ligar_en_facturas.prototipo.html` | En qué coinciden: A casillas, B frase, C rejilla alineada | A, casillas |

## Las decisiones (Q1–Q35)

**Dónde se liga**
- Q1. La pestaña «Pedidos por facturar» de General › Facturas pasa a dos columnas, como «Por ligar»: la lista de pedidos a la izquierda y el pedido elegido a la derecha (`?pestana=pedidos_por_facturar&pedido=N`); abre con el primero elegido.
- Q2. Desaparece `/pedidos/<pk>/facturas/`: redirige a la pestaña con ese pedido y conserva lo marcado y lo desplegado. El atajo del cuadre del pedido, la tabla «Pedidos a {proveedor}» de «Por ligar» y la pestaña «Ligadas» llevan ahí. El menú resalta General › Facturas.
- Q9. Un pedido abierto que no está en la lista (desde el atajo) sale arriba, elegido, con «Abierto desde el pedido · no está por facturar», solo mientras está abierto.
- Q11. Cambiar de pedido suelta las marcadas sin preguntar.
- Q27 / Q24. La lista de pedidos va por folio, de menor a mayor.
- Q26 / Q20 / Q1. Cada pedido de la lista dice solo proveedor, falta por facturar, folio y obra: sin «M se parecen · N candidatas» y sin vista previa de líneas.

**El lado derecho**
- Q3. Encabezado compacto (folio, proveedor, estado, obra, falta por facturar, contra lo recibido; en tenue total, recibido y ya facturado); luego lo que tiene el pedido y las facturas por ligar; al final las ligadas con Desligar y su aviso.
- Q19. «Lo que tiene el pedido» y «Facturas por ligar» van lado a lado; el pedido se queda pegajoso al recorrer las facturas. Cada línea: descripción, SKU, cantidad y precio, recibido, ya facturado y lo que queda.
- Q21. Las facturas por ligar van en el orden establecido, en una sola lista, sin el grupo «No se parecen a ninguna línea»; las de otra moneda al final, «no se suma ni se compara».
- Cada factura dice solo folio, fecha, importe, su estatus en el SAT y el aviso del 69-B cuando toca, y «Ver sus conceptos» (desplegar no marca). Sin el resumen «3 conceptos: 3 iguales».
- Q22. Sin «Con esta factura: parcial: faltarían $X» en cada factura: la cuenta vive en la barra.
- Q23. Sin «También encaja en PE-0415»: era una sugerencia.
- Q7. Marcar no despliega la factura.
- Q8. (Superada por Q19: las líneas ya se ven sin marcar.)
- Q16. El mensaje de ligar y desligar sale en el lado derecho, arriba del pedido.

**La barra flotante**
- Q4 / Q6. Aparece al marcar la primera; ocupa el ancho del panel. Plegada: la falta con lo marcado, «N marcadas · $X con IVA · contra lo recibido», el resumen, [Ver comparación ▲] [Revisar estatus] [Ligar N facturas]. Desplegada sube hasta 70 % del alto (las facturas siguen a la vista arriba) con los pares línea del pedido | cómo se emparejan | concepto de la factura; luego «No están en el pedido», las líneas que no vienen (a pedido) y el pie del pedido. Se repinta con cada casilla. «Comparar las marcadas» queda solo como respaldo sin JavaScript.
- Q10. Al ligar, la pantalla se queda en el mismo pedido con el mensaje; la barra desaparece; no salta al siguiente.
- Q12. Quien no liga marca para comparar: barra sin Ligar ni Revisar estatus, con «Ver comparación» como botón principal.
- Q13. Celular (< 64rem): «Lo que tiene el pedido» plegable arriba de las facturas; barra plegada en dos renglones (la falta; Ver comparación y Ligar); desplegada, hoja de la barra de arriba a la navegación inferior, con los pares apilados.
- Q14. Flota también en la ventana baja; la excepción se escribe en DESIGN.md.
- Q32. El resumen cuenta conceptos por veredicto: «N coinciden en todo · N sin SKU o parciales · N con diferencias · N no están en el pedido».

**Cómo se emparejan**
- Q28. Casillas: arriba el veredicto en color; abajo una línea por dato con ✓ ✗ ◐ —: SKU, Cantidad (contra lo que queda antes de ese concepto) y Precio, cada diferencia con sus dos valores.
- Q29. Verde «Coinciden SKU, cantidad y precio» solo con los tres. Azul cuando no hay contradicción pero falta algo (el pedido no tiene SKU, o la cantidad es parcial). Ámbar «no asegura que sea la misma» con cualquier ✗: otro SKU, otro precio o una cantidad que rebasa. Unidad no segura: ◐ «dos cantidades», nunca verde.
- Q30. Una línea sin SKU nunca llega a verde; al lado sigue «Tomar … como SKU».
- Q31. «Se emparejó por …» se queda, chico, debajo de las casillas.
- Q35. Para quien no ve costos no sale la casilla de precio y el veredicto se juzga por SKU y cantidad: nunca verde.
- Q15. «Tomar … como SKU» se confirma dentro del par, con su aviso, y la barra no se cierra.
- Q33. El SKU se guarda por proveedor e insumo, en todas las obras, como hoy (spec #86); un artículo de la bolsa solo lo escribe en ese pedido.

**Fuera de la pantalla**
- Q34. La tabla «Pedidos a {proveedor}» del detalle en «Por ligar» pierde «Con esta factura» y su leyenda, va por folio y deja Total, Ya facturado y Falta por facturar, con enlace a la pestaña con el pedido elegido y esa factura marcada.
- Q17. El punto S-3 del issue #149 se cierra (la tabla de líneas desaparece, con la regla `.ligar__lineas` y su excepción en DESIGN.md). P-11 y P-15 siguen abiertos.
- Q18. Spec nueva con `/to-spec`, «Ligar facturas desde General › Facturas», que dice qué historias de #129 cambian.
