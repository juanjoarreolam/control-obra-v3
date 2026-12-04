# Los lotes nacen del árbol de Opus, no de un plano ni de un Excel

Los lotes de una obra salen del propio presupuesto. Al publicar la primera versión, el administrador elige el **nivel de lotificación**, el nivel del árbol de Opus en el que cada agrupador es un lote (en Bosques Arboleda, el nivel 2: «Entrega de Edificio 1» … «47»), y cada agrupador de ese nivel se vuelve un lote con el nombre que trae de Opus, que no se edita. Se eligió así porque la requisición se carga a partida de control × lote desde el corte 1 (#24), y así basta un clic para tener los lotes, sin capturar ni emparejar nada: en Arboleda las 47 ramas son idénticas y sus nombres no dicen manzana ni lote, de modo que emparejarlas con un plano habría sido a mano, 47 veces, y además ese dato no lo usa el corte 1. Manzana, etapa, niveles del edificio y viviendas con orientación los completa control de obra en pantalla sobre esos lotes, a partir del corte 3.

## Considered Options

- **Excel de lotificación** (una fila por vivienda, por edificio, o tipos de edificio + lotes; prototipo en la rama `prototype/excel-lotificacion`) **y emparejamiento de ramas con lotes**, como se había decidido en #6: describe la obra física completa desde el arranque, pero agrega una captura y un emparejamiento que el corte 1 no necesita.
- **Lotes capturados en pantalla independientes de Opus:** mismo emparejamiento, sin el Excel.

## Consequences

- Un lote es (archivo de Opus, ID del agrupador) y se hereda por ID como todo lo demás (ADR 0005); el emparejamiento de ramas con lotes que mencionaba ese ADR desaparece. Un agrupador nuevo en el nivel es un lote nuevo; uno que desaparece, o que Opus mueve a otro nivel, deja un lote retirado con sus requisiciones. Así los lotes vigentes nunca se anidan y el lote de un renglón es el agrupador del nivel de lotificación en su camino (decisión del 17 oct 2026, fase 5 de la spec #79).
- Cada presupuesto tiene sus propios lotes: hoy no hay dos presupuestos sobre los mismos lotes físicos. Si algún día los hay, habrá que unirlos.
- Un presupuesto sin nivel de lotificación (urbanización) no tiene lotes y se requisita solo por partida de control.
- El nivel solo se cambia mientras el presupuesto no tenga partidas de control y ningún lote, ni retirado, tenga requisiciones (la regla de las partidas viene de #52).
