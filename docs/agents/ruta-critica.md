# Ruta crítica

En `/implement-spec`, la fase de implementadores dura lo que su ruta crítica: la cadena más larga de tickets en la que cada uno espera al anterior. En las 6 specs medidas en diciembre de 2026 duró entre el 99 y el 100 % de esa cadena. En la #20, la cadena #22 → #23 → #24 → #26 → #27 tomó 208 min; en la #35, la cadena #40 → #41 → #42 → #44 → #47 → #49 tomó 193 min. Corrían de 1.2 a 1.8 implementadores a la vez, en promedio. La tanda se acorta acortando esa cadena: los tickets fuera de ella ya corren en paralelo.

## La estimación

Minutos de reloj de un `implementador` en esas specs, la mediana por etiqueta:

| Etiqueta | Minutos | Tickets medidos |
|---|---|---|
| (ninguna): Opus medium | 7 | 3 |
| `esfuerzo:opus-high` | 20 | 21 |
| `esfuerzo:opus-xhigh` | 44 | 8 |

Cada fusión a la rama de integración suma unos 2 min. Cuando la tabla de medición (`esfuerzo-por-ticket.md`) junte más tickets, actualiza estas cifras con ella.

## En la propuesta

Debajo de la lista de tickets, con la etiqueta que propones a cada uno:

1. La cadena más larga de «Bloqueado por» y su suma. Por ejemplo: `Ruta crítica: #1 → #3 → #4 (high, xhigh, medium): 20 + 44 + 7 + 3 × 2 = 77 min`.
2. En cada eslabón, qué necesita el ticket del anterior, en concreto: un modelo y su migración, una función, una URL, la pantalla entera.
3. Si un eslabón necesita solo una parte del anterior, propón pasar esa parte a un ticket chico al inicio que bloquee a los dos; así los dos grandes arrancan en paralelo. Es el mismo movimiento que el prefactor que pide la skill `to-tickets`. Muestra la ruta con el corte y sin él; el usuario decide.

Un eslabón que necesita el comportamiento entero del anterior se queda como está.

## Al terminar la spec

El reporte final de `/implement-spec` compara la ruta crítica real contra esta estimación (`esfuerzo-por-ticket.md`, «La medición»).
