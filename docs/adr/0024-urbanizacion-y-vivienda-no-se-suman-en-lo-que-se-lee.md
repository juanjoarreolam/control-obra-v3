# Urbanización y vivienda no se suman en lo que se lee

> **Enmienda del 2026-12-29** (spec #210). **Un almacén ya puede surtir a varias obras** ([ADR 0039](0039-un-almacen-surte-a-una-o-varias-obras.md)), que la enmienda del 12 de noviembre descartó para vivienda y urbanización. Esa razón no aplica aquí: era que partir en dos una obra que en la operación es una obliga a partir también la bolsa, la nómina y los contratos. El almacén compartido es para obras que ya se controlan aparte (dos etapas de un desarrollo, cada una con su presupuesto, su nómina y su bolsa) y que solo tienen en común la bodega. Vivienda y urbanización de una misma obra siguen juntas, como dice este ADR, y partir en dos un desarrollo que hoy las lleva en una no se ofrece.
>
> El cuadre del almacén deja de ser siempre de una obra: si comparte almacén, es el de todas las que surte ([ADR 0016](0016-costo-real-por-consumo-y-devengado-contra-presupuesto-ganado.md), enmienda del 2026-12-29). El costo y el % físico del reporte siguen siendo de cada obra.

> **Enmienda del 2026-11-11** (grill del 11 nov, #485). Con un filtro de etapa o manzana, el aviso de lo que no entra en el % también es solo de vivienda: sigue siendo de toda la obra, porque lo que no entra no se filtra por etapa, pero ya no suma lo de urbanización bajo una cifra que no la mide. Antes sumaba las dos: $500 de vivienda y $17,772.44 de urbanización salían como $18,272.44 bajo el avance de una etapa.

> **Enmienda del 2026-11-12** (grill del 12 nov, #514). Se volvió a considerar separar vivienda y urbanización en dos obras, con un almacén que pudieran compartir. Se dejó como está: separar obliga a partir también el almacén, la bolsa, la nómina y los contratos con contratista, que en la operación son uno. Lo que faltaba era decir en pantalla de cuál tipo de presupuesto es cada cosa y qué es de toda la obra, empezando por la publicación (#525).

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
