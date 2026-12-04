# Diagramas

Reglas para crear y editar los diagramas de esta carpeta. Las carga Claude al trabajar aquí y las sigue `/diagramas`.

`docs/diagramas/catalogo.md` define qué diagramas existen: hoy, el flujo general, el reporte de costo, las facturas del proveedor y uno por usuario (cada rol de serie y el administrador). Crear o borrar un diagrama se propone primero y espera confirmación; `/diagramas` revisa el código contra el catálogo.

- Las fuentes son `.mmd` en `docs/diagramas/fuentes/`: el flujo general, el reporte de costo y las facturas del proveedor en `general/`, y cada usuario en `usuarios/<rol>.mmd`. `exportados/` repite esas carpetas y sale solo del script.
- Diagrama lo que hace el código de hoy, leído antes de dibujar, con los nombres de `CONTEXT.md`. Lo planeado entra solo si el usuario lo aprueba, como «(planeado)» con la clase `planeado`.
- Tamaño: un diagrama por usuario puede crecer lo que pida su rol; agrupa por módulo con `subgraph` para que siga legible, y propón dividirlo si un `subgraph` solo ya pasa de unos 25 nodos.
- Acomodo de un diagrama grande: `flowchart TB` con cada `subgraph` en franja (`direction LR`), y las flechas que cruzan de un `subgraph` a otro van entre los `subgraph` mismos, con una etiqueta de lo que pasa entre ellos. Mermaid ignora el `direction` de un `subgraph` en cuanto un nodo de adentro tiene una flecha hacia afuera, y el diagrama se vuelve una tira de miles de píxeles. Etiquetas de nodo: `<b>Rol</b><br/>` y luego texto corrido, sin más saltos; Mermaid lo ajusta.
- Sintaxis Mermaid: etiquetas con acentos, signos o paréntesis entre comillas (`A["¿Rebasa el saldo?"]`); ids en ASCII sin espacios (`rebasaSaldo`). Escribe la palabra «end» siempre con mayúscula o dentro de una etiqueta entrecomillada: en minúsculas, suelta, cierra un `subgraph` y rompe el diagrama.
- Convenciones visuales: decisiones como rombos (`{"..."}`); y estas clases, copiadas igual en cada diagrama:

  ```
  classDef presupuesto fill:#e8f0fe,stroke:#1a56db,stroke-width:2px
  classDef advertencia fill:#fff4e5,stroke:#d97706,stroke-width:2px
  classDef bloqueo fill:#fdecea,stroke:#c62828,stroke-width:2px
  classDef planeado stroke-dasharray:5 5
  ```

  `presupuesto` para cada validación contra el presupuesto (saldo por requisitar, explosión), `advertencia` para lo que avisa o pide motivo sin detener, `bloqueo` para lo que detiene la operación, `planeado` para lo aprobado que aún no existe (y su flecha con `-.->`).
- Al terminar de crear o editar un diagrama: `uv run python scripts/exportar_diagramas.py`, corregir hasta que no quede ningún error, y anotar la fecha en «Última generación» del catálogo.

