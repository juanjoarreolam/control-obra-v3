# Diagramas

Diagramas de la app en Mermaid. Qué diagramas existen, qué muestra cada uno y cuándo se generó por
última vez está en [`catalogo.md`](catalogo.md).

## Carpetas

- `fuentes/`: los `.mmd`, la única parte que se edita a mano. `general/` lleva el flujo general
  de una obra y el reporte de costo, y `usuarios/` un diagrama por usuario (cada rol de serie y el
  administrador).
- `exportados/`: el `.svg`, el `.png` y el `.pdf` de cada fuente, con la misma ruta. Se regeneran con el
  script; nunca se editan a mano.
- `mermaid.json`: tema y opciones de Mermaid para todos los diagramas.
- `puppeteer.json` (opcional): argumentos de Chromium. No hace falta en Windows; en Linux o WSL,
  si mmdc falla al abrir Chromium, crear uno con `{"args": ["--no-sandbox"]}`.

## Regenerar

Requiere mermaid-cli (`npm install -g @mermaid-js/mermaid-cli`, se verifica con `mmdc -V`). Desde
la raíz del repo, con el entorno virtual:

```
uv run python scripts/exportar_diagramas.py            # solo los .mmd más nuevos que sus exportados
uv run python scripts/exportar_diagramas.py --todo     # todos
uv run python scripts/exportar_diagramas.py --solo general/flujo-general.mmd
```

El script reporta cuántos exportó y, por cada fallo, el archivo y el error de mmdc; termina con
código distinto de 0 si alguno falló. También avisa de los `.mmd` que no están en el catálogo y de
las entradas del catálogo que no tienen `.mmd`.

Después de exportar, actualizar la columna «Última generación» del catálogo.

Las reglas para crear o cambiar diagramas están en la sección «Diagramas» de `CLAUDE.md`; el comando
`/diagramas` revisa el código contra el catálogo y propone cambios.
