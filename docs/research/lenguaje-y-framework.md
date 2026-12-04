# Lenguaje y framework: ¿Python o algo más óptimo?

Investigación del issue #11 (hijo del mapa #1). Fuentes verificadas el **2026-10-15**: documentación oficial y registros de paquetes (PyPI, npm). Complementa [Opciones de stack y hosting](https://github.com/juanjoarreolam/control-obra-v2/blob/research/stack-y-hosting/docs/research/stack-y-hosting.md) (#3), que solo evaluó Node, y [Estructura de los respaldos de Opus](https://github.com/juanjoarreolam/control-obra-v2/blob/research/estructura-respaldos-opus/docs/research/estructura-respaldos-opus.md) (#2). Lo que no tiene fuente se marca como *juicio* o *no verificado*.

## Respuesta corta

**No hay nada *claramente* mejor que Python.** Recomendación: **Django 6.1 (o 5.2 LTS) monolítico, con plantillas del servidor + HTMX, en Render + Postgres + R2**, igual que #3 pero con Python en lugar de Node y con `django.contrib.auth` en lugar de Better Auth. Node/TypeScript gana en un solo punto (plantillas con tipos), y eso se compensa con pruebas. Python gana o empata en todo lo demás: login sin email nativo, el driver oficial de Microsoft para SQL Server y la experiencia probada del proyecto anterior. La fricción que hubo en ese proyecto no vino del lenguaje: vino de la infraestructura (Celery + Redis, pruebas lentas en Windows ↔ Docker) y de las plantillas sin red de pruebas. Las tres cosas se pueden evitar desde el día uno (ver «Cómo evitar la fricción observada»).

## Evidencia del proyecto anterior (Django, descartado)

Se leyó solo como evidencia: `docs/adr/`, `docs/auditoria-*.md`, `docs/arquitectura.md`, `CLAUDE.md`, `pyproject.toml`, `render.yaml` y `assets/js/app.js` de `C:\Users\usuario\Documents\control-obra`. No se copió código.

**Lo que funcionó:**

- **Productividad muy alta con agentes.** Del 2026-09-28 al 2026-10-15 (≈ 17 días): 595 commits, ≈ 26.6 k líneas de Python de app, ≈ 20.5 k de pruebas, 184 plantillas (≈ 9.3 k líneas), 570 líneas de JS y 62 ADR. La suite tenía 707 pruebas y 94 % de cobertura de `apps/` (`auditoria-2026-10-11.md`). El lenguaje no fue el cuello de botella.
- **Django resolvió solo lo genérico:** usuarios con `username`, sesiones, CSRF, migraciones y ORM. La auditoría del 4 de octubre lo confirma en «Lo que ya está bien»: todas las vistas piden sesión, no hay SQL armado con datos del usuario, CSRF está activo y no hay `float` en dinero.
- **El extractor de Opus en Python** (pyodbc contra SQL Server Express en Docker, en el equipo de quien importa; ADR-0012) funcionó y se validó contra los totales de Opus.
- **Render + Postgres + R2 con subidas firmadas** (ADR-0014) funcionó con `render.yaml` y despliegue automático tras CI.

**La fricción y su causa:**

| Fricción | Evidencia | ¿Es por Python/Django? |
|---|---|---|
| **Importes visibles a quien no debe verlos**, por condiciones en plantillas | Hallazgos 4 (4 oct) y A6, A9, A15 y A16 (11 oct). Sección «Plantillas que muestran importes»: «La cobertura de líneas no ve plantillas», y 3 de las 6 pantallas no tenían prueba de que se ocultaran | **En parte.** Las plantillas de Django no tienen tipos y una variable inexistente se pinta como `''` sin error ([docs](https://docs.djangoproject.com/en/6.1/ref/templates/api/)). En TS/JSX el compilador atrapa una variable mal escrita, pero no un `if` de permiso que falta: eso es diseño, no lenguaje |
| **Celery + Redis**: el worker no recarga solo, el plan gratis no tiene worker (`CELERY_EN_PROCESO`) y la columna «C» de la auditoría | `CLAUDE.md`, `render.yaml` | **No del lenguaje:** fue una elección de infraestructura. Con Node habría sido BullMQ + Redis, el mismo problema |
| **Pruebas lentas:** 707 pruebas en 285 s; desde Windows cada consulta cruza a Docker (~1 ms contra ~0.3 ms dentro); trucos de una base por worktree | `CLAUDE.md` § Comandos | **Mayormente no:** viene de que casi todas las pruebas tocan Postgres en Docker desde Windows. Con Node + Postgres pasaría lo mismo |
| **Dependencias circulares entre apps** (`core → almacen → … → core`), con un script para mapearlas | `docs/arquitectura.md` | **No:** es diseño de módulos |
| **Guardar con mala señal**: token anti-duplicado y JS propio de reintento | ADR-0051, `assets/js/app.js` | **No:** es del dominio. Con React habría que hacer lo mismo |
| ODBC Driver 18 para el extractor y pruebas `opus_sql` que piden SQL Server | `pyproject.toml` (markers) | **Ya no aplica:** `mssql-python` no necesita driver externo en Windows (ver abajo) |
| `localhost` en Windows intenta IPv6 hacia Postgres | `CLAUDE.md` | No: es Windows |

*Juicio:* el proyecto se descarta por alcance y modelo, no por el stack. Ninguna de las fricciones se resuelve cambiando de lenguaje.

## Opciones comparadas

- **A. Django monolítico + plantillas + HTMX** (lo que se recomienda). Un solo código, HTML del servidor y HTMX para fragmentos.
- **B. Python API (Django Ninja / DRF / FastAPI) + frontend separado (React/Vue)**: dos bases de código y un contrato entre ellas.
- **C. Node/TypeScript full-stack** (p. ej. React Router 8 o Next.js 16 + Drizzle + Better Auth), la opción implícita en #3.

### Tabla resumen

| Criterio | A. Django + HTMX | B. Python API + SPA | C. Node/TS full-stack |
|---|---|---|---|
| Productividad (1 persona + agentes) | **Alta, probada** (17 días, ≈ 26 k líneas) | Media: dos códigos y un contrato | Alta; un lenguaje y tipos de punta a punta |
| Login con usuario sin email | **Nativo** (`username` obligatorio, `email` opcional) | Nativo (mismo `auth`) | Better Auth **pide email**: hay que usar uno sintético |
| Permisos por rol y obra | Propios (Django no trae permisos por objeto) | Propios | Propios |
| UI móvil + fotos a R2 | Plantillas + HTMX + JS mínimo; URLs firmadas con boto3 | Mejor UI posible, más trabajo | JSX con tipos; URLs firmadas con AWS SDK v3 |
| Excel Infonavit sobre plantilla | openpyxl 3.1.5 (jun 2024) | Igual que A | ExcelJS 4.4.0 (oct 2023) |
| Importador SQL Server (local) | **`mssql-python`, driver oficial de Microsoft**, sin ODBC en Windows | Igual que A | `mssql`/`tedious` (JS puro), activos |
| Costo en Render | 7 web + 6-19 DB + ~1 cron ≈ **14-27 USD** | ≈ igual (+ sitio estático) | ≈ igual |
| Testing | pytest + pytest-django (`--fail-on-template-vars`) | pytest + pruebas de frontend | Vitest/Playwright + `tsc` |
| Riesgo principal | Plantillas sin tipos | Doble trabajo, divergencia de contrato | Auth sin email, ExcelJS sin mantenimiento, curva nueva |

## Detalle por criterio

### 1. Productividad para una persona con agentes de IA

- **A:** el proyecto anterior es la mejor evidencia disponible: el ritmo de producción con Claude Code en Django fue muy alto (ver arriba). Django 6.0 trajo **template partials** (`{% partialdef %}` / `{% partial %}`, con la sintaxis `template_name#partial_name`), que encajan con HTMX: un fragmento vive en la misma plantilla que la página. También trajo **CSP integrado**, que era un pendiente de la auditoría del 4 de octubre ([notas de 6.0](https://docs.djangoproject.com/en/6.0/releases/6.0/)).
- **B:** ADR-0001 del proyecto anterior ya lo descartó: «más tiempo y dos bases de código». Para una sola persona, cada cambio toca dos repos o dos capas y un esquema de API. *Juicio:* sin necesidad de una UI muy rica (es captura de formularios, listas y fotos), no compensa.
- **C:** TypeScript da tipos de la base a la vista, y eso es una buena señal de retroalimentación para agentes (*juicio*). En contra: el ecosistema full-stack JS cambia rápido (React Router 8.4.0 del 2026-09-15, Next.js 16.4.1 del 2026-10-14, Better Auth 1.7.10 publicado hoy, según npm), y no hay un admin equivalente al de Django para las altas de usuarios y catálogos.

### 2. Auth: usuario sin email, permisos por rol y obra

- **Django:** el `User` estándar tiene `username` «Required. 150 characters or fewer» y `email` «Optional (`blank=True`)» ([docs de auth](https://docs.djangoproject.com/en/dev/ref/contrib/auth/)). El login con usuario y contraseña sale sin trabajo extra, y el admin sirve para dar de alta usuarios.
- **Permisos por obra:** `ModelBackend` acepta un objeto en `has_perm()`, pero «does not implement them other than returning an empty set of permissions if `obj is not None`» ([docs de auth](https://docs.djangoproject.com/en/dev/ref/contrib/auth/)). Es decir, el «rol en esta obra» hay que modelarlo en la app (una tabla `Usuario × Obra × Rol` y una función `puede(usuario, obra, acción)`), igual que en el proyecto anterior. Existe `rules` 3.5 (PyPI, sep 2024) para predicados por objeto, opcional.
- **Better Auth (opción C):** el plugin `username` agrega usuario «to the email and password authenticator». En su ejemplo de registro, `email` está marcado como «required» y en el tipo es `email: string`, sin `?` ([username plugin](https://www.better-auth.com/docs/plugins/username)). Se puede usar un email sintético, pero es un parche que hay que mantener en el alta, la recuperación de contraseña y el admin. Los permisos por obra también serían propios.

**Empate en permisos; Python gana en el login sin email.**

### 3. UI mobile-first y subida de fotos a R2

- R2 acepta **URLs firmadas de PUT** para subir directo desde el navegador, con ejemplos oficiales en **boto3** y en **AWS SDK for JavaScript v3**. Pide reglas CORS en el bucket y fijar `Content-Type` para evitar `SignatureDoesNotMatch` ([R2 presigned URLs](https://developers.cloudflare.com/r2/api/s3/presigned-urls/)). Da igual el lenguaje.
- La reducción de fotos en el cliente (canvas a JPEG de 1600 px) y el «guardar con mala señal» son JS del navegador en cualquier opción. En el proyecto anterior cupieron en ≈ 570 líneas de JS sin dependencias.
- HTMX: la versión estable de uso general sigue siendo la 2.x (el inicio de htmx.org carga `htmx.org@2.0.11`). htmx 4.0 ya salió, pero «will be marked `latest` sometime in 2027» ([htmx.org](https://htmx.org/)). Hay que empezar en 2.x y fijar la versión.
- Con C (React), la UI puede ser más rica, pero el ADR-0049 y el ADR-0052 del proyecto anterior (interfaz móvil plana y captura rápida) no pedían nada que HTMX no resolviera.

### 4. Excel de estimación de Infonavit (rellenar una plantilla con formato)

Ninguno de los dos ecosistemas tiene una librería activa que preserve el 100 % de una plantilla arbitraria:

- **openpyxl** (Python): última versión **3.1.5, del 2024-06-28** (PyPI). La documentación advierte: «openpyxl does currently not read all possible items in an Excel file so shapes will be lost from existing files if they are opened and saved with the same name». En modo solo lectura «not all features are available (charts, images, etc.)» ([tutorial](https://openpyxl.readthedocs.io/en/stable/tutorial.html)). Sí permite insertar imágenes (`openpyxl.drawing.image.Image`, [API](https://openpyxl.readthedocs.io/en/stable/api/openpyxl.drawing.image.html)), por si la plantilla trae un logo que se pierde.
- **XlsxWriter** (Python, activo, 3.2.9 de sep 2025) no sirve para esto: «It cannot read or modify an existing Excel file» ([FAQ](https://xlsxwriter.readthedocs.io/faq.html)).
- **ExcelJS** (Node): última versión **4.4.0, del 2023-10-19** (npm), sin publicaciones en tres años. El README documenta límites al leer y reescribir: `ignoreNodes` (drawing, picture, dataValidations…), «only a subset of conditional formatting rules are supported» y que las imágenes no se soportan en modo streaming ([README](https://raw.githubusercontent.com/exceljs/exceljs/master/README.md)).
- **SheetJS** (Node): ya no se distribuye por npm («registry is out of date… 0.18.5»); se instala desde su CDN ([docs](https://docs.sheetjs.com/docs/getting-started/installation/nodejs)).

**Empate, con ventaja leve para Python:** openpyxl está más quieto que activo, pero ExcelJS lleva más tiempo sin publicar. La prueba que decide es abrir **la plantilla real de Infonavit**, rellenarla y comparar en Excel (formato, celdas combinadas, fórmulas, encabezados de impresión, logo). Hay que hacerla en la spike, sea cual sea el lenguaje.

### 5. Importador desde SQL Server (Opus) y dónde corre

- Dónde corre no cambia: **en el equipo de quien importa**. SQL Server pide 2 GB de RAM como mínimo y no cabe junto a la app en Render (#3, ADR-0012 anterior). La lógica es casi toda SQL (árbol `RenglonDePresupuesto`, explosión recursiva; #2), así que el lenguaje del script pesa poco.
- **Python:** Microsoft publica **`mssql-python`** (1.16.0, 2026-10-13), «Microsoft's Python driver for SQL Server», que «uses Direct Database Connectivity (DDBC), so you can connect without installing an external driver manager» ([Microsoft Learn](https://learn.microsoft.com/en-us/sql/connect/python/python-driver-for-sql-server)). En Windows: «Zero external dependencies on Windows (`pip install mssql-python` is all you need)» ([PyPI](https://pypi.org/project/mssql-python/)). Esto quita la fricción del ODBC Driver 18 que tenía pyodbc en el proyecto anterior. También hay una guía oficial «Migrate from pyodbc». pyodbc 5.3.0 (oct 2025) y pymssql 2.4.4 (oct 2026) siguen siendo alternativas.
- **Node:** `mssql` 12.7.9 y `tedious` 20.3.7 (npm, octubre de 2026) son JS puro y están activos. Empate técnico.
- **Ventaja de Python:** si el importador y la app comparten lenguaje, el script local puede reutilizar las validaciones y los tipos de la app. *Juicio:* con Node pasaría igual, así que solo importa que sean el mismo lenguaje.

### 6. Despliegue y costo en Render (≤ 50 USD/mes)

- Render soporta Python y Node de forma nativa, además de Docker ([language support](https://render.com/docs/language-support)). Precios ([render.com/pricing.md](https://render.com/pricing.md)): web service de 512 MB a **7 USD**, background worker de 512 MB a **7 USD**, Key Value (Redis) desde **10 USD**. Un cron job cuesta por segundo con un mínimo de **1 USD** al mes ([cron jobs](https://render.com/docs/cronjobs)).
- **Total recomendado (A):** web 7 + Postgres 6-19 + cron de `pg_dump` hacia R2 ≈ 1 + R2 ≈ 0 = **≈ 14-27 USD/mes**, el mismo rango que #3. Sin worker ni Redis.
- **Tareas en segundo plano:** Django 6 trae el framework `django.tasks`, pero sus backends integrados «are for development and testing only» y Django no trae worker ([Tasks](https://docs.djangoproject.com/en/dev/topics/tasks/)). Si algún día hace falta, `django-tasks-db` 0.13.0 (ago 2026) guarda la cola en Postgres (sin Redis) y solo suma el worker de 7 USD. *Juicio:* para el alcance actual no hace falta. Las miniaturas se hacen en el cliente, el Excel se genera en la petición y la importación corre local.
- Django 6.1.2 es la versión actual. La 5.2 LTS tiene soporte extendido hasta abril de 2028 y la 6.2 LTS sale en abril de 2027 ([download](https://www.djangoproject.com/download/)). Django 6.x requiere Python ≥ 3.12.

### 7. Testing

- **Python:** pytest + pytest-django. `--fail-on-template-vars` «Fail tests that render templates which make use of invalid template variables» ([pytest-django](https://pytest-django.readthedocs.io/en/latest/usage.html)), lo que tapa buena parte del hueco de las plantillas sin tipos.
- **Node:** Vitest + `tsc` + Playwright. El compilador atrapa errores de nombres en las vistas sin correr pruebas.
- **En ambos:** las pruebas de permisos por pantalla («quien no ve importes no los ve») hay que escribirlas a mano. El lenguaje no las sustituye.

## Recomendación

**Python + Django (6.1, o 5.2 LTS si se prefiere estabilidad hasta 2028), monolito con plantillas + HTMX 2.x + Tailwind, Postgres en Render, fotos en R2 con URLs firmadas (boto3), login con `django.contrib.auth` por `username`, Excel con openpyxl, importador local con `mssql-python`.** Esto actualiza la recomendación de #3: **se mantiene Render + Postgres + R2 y el respaldo `pg_dump` hacia R2**, y Better Auth (Node) se reemplaza por el auth de Django.

**Umbral:** Node/TS sería *claramente* mejor solo si la app necesitara una UI muy interactiva (offline, edición en tiempo real) o si el Excel exigiera algo que solo ExcelJS hiciera. Ninguna de las dos se cumple: no hay modo offline (mapa #1) y ExcelJS está más estancado que openpyxl.

### Cómo evitar la fricción observada (para el ticket de construcción)

1. **Sin Celery ni Redis.** Todo en la petición o en el equipo local. Si algo pesa de verdad, `django.tasks` + `django-tasks-db` + un worker.
2. **Permisos en un solo lugar:** una función `puede(usuario, obra, acción)` y helpers de vista o plantilla que la usen. **Prueba obligatoria por pantalla** de que quien no ve importes no los ve, y `--fail-on-template-vars` en CI.
3. **Pruebas rápidas:** la lógica de dinero y cantidades en funciones puras sin base de datos, y las pruebas con Postgres para lo transaccional. En Windows, correr Postgres nativo o las pruebas dentro del contenedor desde el inicio.
4. **Módulos con dependencias en un solo sentido** desde el inicio (p. ej. `presupuesto ← compras ← almacén`), revisado en CI.
5. **Importador:** `mssql-python` (sin ODBC) contra SQL Server en Docker local. Las pruebas con `.bak` reales quedan fuera de CI, como antes.

## Preguntas abiertas

- **Plantilla de Infonavit:** ¿qué trae (logo, formas, fórmulas, celdas combinadas, áreas de impresión)? Hay que probar openpyxl con la plantilla real en una spike antes de la construcción del módulo de estimaciones.
- ¿Django **6.1** (actual, soporte hasta dic 2027 y luego migrar a 6.2 LTS) o **5.2 LTS** (soporte hasta abr 2028)? *Juicio:* 6.1, por partials y CSP, y migrar a 6.2 LTS en 2027.
- ¿El importador corre como script suelto de quien importa, o la app lo empaqueta (CLI con `uv`)? Lo decide el ticket del importador.
- ¿Alguien más necesita el admin de Django (alta de usuarios) o lo hace solo el usuario?

## Fuentes

- Django: [download / soporte](https://www.djangoproject.com/download/), [notas de 6.0](https://docs.djangoproject.com/en/6.0/releases/6.0/), [auth](https://docs.djangoproject.com/en/dev/ref/contrib/auth/), [Tasks](https://docs.djangoproject.com/en/dev/topics/tasks/), [plantillas: variables inválidas](https://docs.djangoproject.com/en/6.1/ref/templates/api/).
- [pytest-django usage](https://pytest-django.readthedocs.io/en/latest/usage.html).
- [htmx.org](https://htmx.org/).
- openpyxl: [tutorial](https://openpyxl.readthedocs.io/en/stable/tutorial.html), [drawing.image](https://openpyxl.readthedocs.io/en/stable/api/openpyxl.drawing.image.html), [PyPI](https://pypi.org/project/openpyxl/). [XlsxWriter FAQ](https://xlsxwriter.readthedocs.io/faq.html).
- ExcelJS: [README](https://raw.githubusercontent.com/exceljs/exceljs/master/README.md), [npm](https://registry.npmjs.org/exceljs). [SheetJS: instalación en Node](https://docs.sheetjs.com/docs/getting-started/installation/nodejs).
- Microsoft: [mssql-python en Learn](https://learn.microsoft.com/en-us/sql/connect/python/python-driver-for-sql-server), [mssql-python en PyPI](https://pypi.org/project/mssql-python/).
- [Better Auth: plugin username](https://www.better-auth.com/docs/plugins/username).
- Cloudflare: [R2 presigned URLs](https://developers.cloudflare.com/r2/api/s3/presigned-urls/).
- Render: [pricing](https://render.com/pricing.md), [language support](https://render.com/docs/language-support), [cron jobs](https://render.com/docs/cronjobs).
- Versiones y fechas de publicación: API JSON de PyPI (`/pypi/<paquete>/json`) y registro de npm (`registry.npmjs.org/<paquete>`), consultados el 2026-10-15.
- Proyecto anterior (solo lectura): `docs/adr/0001`, `0012`, `0014`, `0046`, `0051`, `0056`; `docs/auditoria-2026-10-04.md`, `docs/auditoria-2026-10-11.md`, `docs/arquitectura.md`, `CLAUDE.md`, `pyproject.toml`, `render.yaml`, `assets/js/app.js`; `git log`.
