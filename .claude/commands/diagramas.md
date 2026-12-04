---
description: Revisa el código contra docs/diagramas/catalogo.md, propone cambios a los diagramas y, con lo aprobado, los regenera
---

Mantén al día los diagramas de `docs/diagramas/` siguiendo `docs/diagramas/CLAUDE.md`.

## 1. Leer el catálogo y volver a analizar el código

Lee `docs/diagramas/catalogo.md` y cada `.mmd` que lista. Para saber por dónde empezar, mira `git log --since=<Última generación>` de cada diagrama (sin `docs/` ni pruebas): los commits desde esa fecha dicen qué apps y módulos cambiaron. Es un punto de partida, no un sustituto: el criterio sigue siendo el código de hoy. Después analiza el código actual con estos criterios, citando rutas de archivo como evidencia:

- **Apps propias** de `INSTALLED_APPS` en `config/settings.py` (ignora las de Django y terceros): ¿apareció o desapareció alguna?
- **Usuarios**: los roles de serie y sus permisos (`cuentas/acciones.py` y las migraciones de datos de `cuentas/migrations/` que arman la matriz) y la facultad de administrador (`DEL_ADMINISTRADOR`). Un rol nuevo, un permiso que cambia de rol o una acción nueva mueven el diagrama de ese usuario.
- **Modelos y estados**: `models.py` de cada app; campos de estado (`TextChoices`, `choices`, booleanos como validada o vigente) y las funciones que hacen cada transición.
- **Pantallas y acciones**: `urls.py`, vistas, formularios y plantillas; qué secuencia sigue cada usuario y qué decide en cada paso.
- **Servicios**: los módulos de servicio de cada app (`requisiciones.py`, `libro.py`, `emision.py`…), los `apps.py` que registran ganchos en otras apps, los management commands y los cron de `render.yaml`. Fíjate en las validaciones contra el presupuesto y si avisan, piden motivo o bloquean.
- **Integraciones externas**: Opus, buckets R2, correo, WhatsApp y cualquier conexión nueva; si están implementadas, a medias o solo planeadas.

Para cada diagrama del catálogo compara lo que dibuja contra lo que encontraste, nodo por nodo.

## 2. Presentar los cambios

Presenta tres listas, cada punto con su evidencia:

1. **Diagramas nuevos sugeridos**: un usuario o un flujo que existe en el código y no tiene diagrama. Proponlo con las columnas del catálogo.
2. **Diagramas cuyo código cambió**: por cada uno, un resumen de qué cambió (nodos que sobran, pasos o decisiones que faltan, una validación que pasó de aviso a bloqueo…).
3. **Diagramas que ya no corresponden** a código existente.

Si una lista queda vacía, dilo.

## 3. Detenerte

Pregunta cuáles cambios apruebo y espera mi respuesta antes de tocar cualquier archivo.

## 4. Aplicar lo aprobado

Solo con lo que apruebe:

1. Actualiza `docs/diagramas/catalogo.md` (filas nuevas, cambiadas o quitadas).
2. Crea o actualiza los `.mmd` en `docs/diagramas/fuentes/`, y borra los que se quitaron junto con sus exportados.
3. Corre `uv run python scripts/exportar_diagramas.py --todo` y corrige hasta que termine sin errores y sin avisos de desajuste con el catálogo.
4. Anota la fecha de hoy en «Última generación» de cada diagrama que tocaste.

## 5. Resumir

Por cada diagrama tocado, di en una o dos líneas qué cambió, y lista lo que quedó pendiente.
