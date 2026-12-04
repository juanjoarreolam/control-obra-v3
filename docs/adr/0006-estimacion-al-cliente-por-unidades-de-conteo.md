# La estimación al cliente se deriva del avance por unidades de conteo

Cada concepto del catálogo del contrato se liga a una o más partidas de control y tiene una unidad de conteo (nivel, vivienda o edificio). Una unidad es estimable cuando todas sus partidas ligadas tienen avance validado al 100 % en esa ubicación; no hay unidades parciales, y cada partida de control se liga a lo más a un concepto del contrato. La app propone lo estimable y control de obra solo puede excluir unidades, nunca agregar volumen sin avance; el generador se deriva de las unidades. Se eligió así porque el cliente (Infonavit) paga unidades enteras a precio alzado, y derivar el volumen del mismo avance que paga a los externos evita conciliar a mano lo cobrado con lo ejecutado. Con esto se resuelve la traducción que el ADR 0001 dejó pendiente.

## Considered Options

- **Capturar los volúmenes de cada estimación aparte del avance**, como hoy en Excel: es flexible, pero vuelve a abrir la puerta a cobrar lo que no está validado o a dejar de cobrar lo que sí, y el generador hay que armarlo a mano.
- **Estimar en proporción al avance en % (unidades parciales):** aprovecha los pasos de 25 %, pero el cliente no los paga y los volúmenes dejarían de ser enteros.
- **Ligar una partida de control a varios conceptos del contrato:** permite catálogos que parten una misma partida, pero duplica su costo en el reporte de cobrado contra costo.

## Consequences

- Un concepto del contrato que no se pueda expresar con partidas de control al 100 % (o un extraordinario sin partida) se estima a mano con su generador; es la única excepción.
- Las partidas de control sin concepto del contrato son costo incluido en el precio alzado de otros conceptos y el reporte las muestra aparte.
- En una obra en curso, lo validado al 100 % a la fecha de corte se considera ya estimado, salvo las excepciones que marque control de obra, y tiene que cuadrar con el acumulado por concepto de la última estimación.
- Elegir partidas de control al importar (ADR 0001) ahora también decide qué se puede cobrar: si un concepto del contrato no tiene partidas que lo representen, hay que elegirlas.
