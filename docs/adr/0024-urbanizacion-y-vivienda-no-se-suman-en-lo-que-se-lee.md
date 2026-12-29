# Urbanización y vivienda no se suman en lo que se lee

> **Enmienda del 2026-11-11** (grill del 11 nov, #485). Con un filtro de etapa o manzana, el aviso de lo que no entra en el % también es solo de vivienda: sigue siendo de toda la obra, porque lo que no entra no se filtra por etapa, pero ya no suma lo de urbanización bajo una cifra que no la mide. Antes sumaba las dos: $500 de vivienda y $17,772.44 de urbanización salían como $18,272.44 bajo el avance de una etapa.

> **Enmienda del 2026-11-12** (grill del 12 nov, #514). Se volvió a considerar separar vivienda y urbanización en dos obras, con un almacén que pudieran compartir. Se dejó como está: separar obliga a partir también el almacén, la bolsa, la nómina y los contratos con contratista, que en la operación son uno. Lo que faltaba era decir en pantalla de cuál tipo de presupuesto es cada cosa y qué es de toda la obra, empezando por la publicación (#525).

> **Enmienda del 2026-12-29** (spec #210, ticket #220; [ADR 0038](0038-un-almacen-surte-a-varias-obras-y-la-existencia-es-suya.md)). Dos obras ya pueden compartir almacén, así que separar vivienda y urbanización en dos obras ya no obliga a partirlo: el material se guarda y se valúa junto, el consumo de cada una es suyo, el cuadre del reporte de costo es el del almacén con las dos y «Material entre obras» dice cuánto tomó una de más sobre lo que entró por ella ([ADR 0016](0016-costo-real-por-consumo-y-devengado-contra-presupuesto-ganado.md), enmienda del 2026-12-29). La bolsa, la nómina y los contratos con contratista sí se partirían, y por eso lo decidido el 12 de noviembre no cambia: una obra puede traer de los dos y su reporte de costo los junta. Las enmiendas de arriba se conservan.

En Avance y en Programa, los presupuestos de vivienda (con lotes) y los de urbanización (sin lotes) se leen en cifras aparte, y los filtros de etapa y manzana son solo de lotes: un área de urbanización ya no lleva etapa. Se eligió así porque, de momento, no interesa leerlas juntas: la cifra combinada no dice cuánto va de ninguna, y con la etapa en el área la misma pantalla daba dos cifras para una etapa. Con lotes de $1M al 40 % y un área de $1M al 100 %, el título decía 70 % y la banda de lotes 40 %.

El reporte de costo sigue siendo de la obra, y es la única cifra que las junta, rotulada así: la nómina, lo recibido de la bolsa, el consumo sin partida y el cuadre del almacén no saben de qué presupuesto son, y su % físico se lee contra un % de costo que no se puede separar.

## Considered Options

- **Separar también el reporte de costo:** habría que inventar una regla para repartir esos costos entre presupuestos, y dirección dejaría de poder comparar el % físico con el % de costo.
- **Partir el almacén, los insumos, la bolsa y las requisiciones:** sería tener dos obras dentro de una.
- **Dar de alta la urbanización como otra obra:** separa todo sin código, pero da dos almacenes donde físicamente hay uno, con traspasos entre ellos.
- **Dejar que el área cuente en su etapa y aclararlo con rótulos:** las dos cifras seguirían en la misma pantalla, para una conexión que no interesa.

## Consequences

- El almacén, la bolsa, el catálogo de insumos y las requisiciones siguen siendo de la obra. Un contrato con contratista puede seguir mezclando las dos: es del contratista, no una lectura de la obra.
- Con un filtro de etapa o manzana puesto solo sale la vivienda; «Sin etapa» y «Sin manzana» tampoco traen urbanización.
- Unirlas de nuevo pide volver a capturar la etapa de cada área, porque el dato se quita.
