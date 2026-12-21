# Django monolítico en Render, con fotos en R2 y login propio sin email

> **Enmienda del 2026-12-18.** Precisa la consecuencia «Sesión». El intento de entrada se anota antes de revisar la contraseña y se borra si acierta: los que llegan a la vez tampoco pasan de 5 por usuario ni de 20 por IP. Solo cuenta la contraseña que no era: si la base falla antes de que la revisión conteste, el intento también se borra. «Cambiar contraseña» cuenta aparte los fallos de la contraseña actual, con el mismo límite de 5 en 15 minutos y sin el de la IP, así que los de una pantalla no bloquean la otra; y la nueva no puede ser igual a la actual. El cambio guarda solo la contraseña y que ya no es temporal, así que no deshace lo que el administrador cambie del usuario mientras tanto. «Salir», también desde el admin de emergencia, pide al navegador olvidar las páginas que guardó (`Clear-Site-Data: "cache"`). Los roles de un superusuario o de un usuario staff también los cambia solo un superusuario. En Render el web no arranca si `PROXIES_DE_CONFIANZA` falta o es menor que 1, porque de ella depende el límite por IP; con un valor que no es un número, el despliegue se detiene desde el build y dice qué poner. El bloqueo en sí (5 por usuario y 20 por IP, 15 minutos) no cambia.

La app es un monolito **Django 6.1** con plantillas del servidor y **HTMX 2.x**. Corre en **Render** (plan Hobby, región Ohio) con **Postgres** de Render. Las fotos se suben directo a **Cloudflare R2** con URLs firmadas. El login es por usuario y contraseña con `django.contrib.auth`, sin email. No hay Celery ni Redis: todo se resuelve en la petición o en el equipo local. Se eligió así porque cabe con holgura en el tope de **50 USD/mes con IVA** (≈ 32 USD), porque Django trae de serie el login sin email y porque el proyecto anterior demostró en Django una productividad muy alta con agentes. La fricción de ese proyecto vino de Celery, de las pruebas lentas en Windows y de las plantillas sin pruebas, no del lenguaje ([#3](https://github.com/juanjoarreolam/control-obra-v2/issues/3), [#11](https://github.com/juanjoarreolam/control-obra-v2/issues/11)).

## Considered Options

- **Node/TS full-stack con Better Auth:** tipos de punta a punta, pero Better Auth pide email y el ecosistema cambia muy rápido.
- **Supabase Pro + app en Render:** unos 32 USD, pero Supabase Auth solo acepta email o teléfono.
- **VPS en CDMX (Vultr):** la latencia más baja y unos 13 USD, pero toda la operación (parches, TLS, respaldos) recae en una sola persona.
- **Django 5.2 LTS:** soporte hasta 2028, pero sin template partials ni CSP integrado. Se usa 6.1 y se migra a 6.2 LTS en abril de 2027.

## Consequences

- **Un solo ambiente.** Mientras no haya una obra real usa `obra.example.com`. Al salir a producción toma `obra.example.com`, con DNS en Cloudflare, y se retira `stage`. Los cambios se prueban en local y en CI.
- **Solo el administrador tiene acceso al panel de Render**: un segundo miembro cuesta 25 USD/mes.
- **Respaldos en dos capas:** los 3 días de PITR de Render y un `pg_dump` nocturno a R2, fuera de Render. Los diarios se guardan 30 días y uno mensual, 12 meses. Cada trimestre se prueba una restauración. Las fotos no se borran nunca y no tienen respaldo aparte.
- **Sesión:** dura 30 días mientras se use. Tras 5 intentos fallidos el usuario se bloquea 15 minutos, y además hay un límite de intentos por IP. La contraseña pide 8 caracteres como mínimo y que no sea de las comunes. No hay 2FA. Como no hay email, solo el administrador restablece contraseñas.
- **Pantalla propia de usuarios, roles y asignaciones.** El admin de Django queda solo para emergencias técnicas.
- **El importador corre en el equipo del administrador**, porque SQL Server pide al menos 2 GB de RAM y no cabe en Render. Restaura el `.bak` en Docker, genera un archivo y el administrador lo sube a la app, donde queda como una versión de presupuesto inmutable. Ninguna máquina local tiene credenciales de producción.
- **Desde la primera línea:** permisos en un solo lugar, una prueba por pantalla de que quien no debe ver montos no los ve, `--fail-on-template-vars` y dependencias entre módulos en un solo sentido.
