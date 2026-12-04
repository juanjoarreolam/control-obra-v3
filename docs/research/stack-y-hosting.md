# Opciones de stack y hosting por ≤ 50 USD/mes

Investigación del issue #3 (hijo del mapa #1). Precios verificados contra páginas oficiales el **2026-10-15**. Todos los precios en USD **sin impuestos**: los proveedores los facturan aparte (p. ej. Vercel: "All prices are in USD and exclude VAT, GST, and other applicable taxes"). Ojo: a un cliente en México normalmente se le suma IVA (16 %) a servicios digitales extranjeros, *no verificado contra fuente primaria*. En la práctica el tope real queda en ~43 USD antes de impuestos.

## Supuestos de carga

| Concepto | Supuesto | Consecuencia |
|---|---|---|
| Usuarios | 30-60 cuentas, uso concurrente bajo | Cualquier instancia mínima alcanza; MAU muy por debajo de los límites de auth gestionado |
| Fotos de avance | 3-6 obras × 50-100 fotos/semana × 0.3-0.5 MB (comprimidas en el cliente) | **≈ 2.5-15 GB/año**. El almacenamiento de fotos cuesta centavos en cualquier opción |
| Base de datos | Presupuestos importados de Opus + capturas | Pocos GB en los primeros años |
| Excel (estimación Infonavit) | Se genera en el servidor (p. ej. ExcelJS) | Mejor un runtime Node "normal" que uno edge con restricciones |
| Importación `.bak` (Opus) | SQL Server solo para restaurar el `.bak` | Corre **en local/Docker**, no en el hosting (ver abajo) |

## Las 4 opciones

### A. Supabase Pro (DB + Auth + Storage) + host de la app

- **Costo:** Supabase Pro **25 USD/mes**, que incluye 10 USD de crédito de cómputo (cubre una instancia Micro de 1 GB de RAM), 8 GB de disco, **100 GB de Storage**, 250 GB de egress y **respaldos diarios con 7 días de retención** ([pricing](https://supabase.com/pricing), [backups](https://supabase.com/docs/guides/platform/backups)). A eso se suma el host de la app:
  - Vercel Pro: 20 USD/mes por asiento, y el total queda en **45 USD**, sin margen. **Vercel Hobby no sirve:** es "for personal, non-commercial use" ([vercel.com/pricing](https://vercel.com/pricing)).
  - Render web service de 7 USD: total **≈ 32 USD**.
- **Capa gratuita:** no sirve para producción. Los proyectos Free "are paused after 1 week of inactivity" y no tienen respaldos automáticos ([pricing](https://supabase.com/pricing)).
- **Respaldos:** 7 días de respaldos diarios en Pro. El PITR cuesta ~100 USD/mes y además exige cómputo Small, así que queda fuera del presupuesto. **Los respaldos de la DB no incluyen los archivos de Storage** ([backups](https://supabase.com/docs/guides/platform/backups)).
- **Auth:** Supabase Auth usa **email o teléfono** como identificador de contraseña ([passwords](https://supabase.com/docs/guides/auth/passwords)). No tiene login con usuario: hay que simularlo con correos sintéticos (`usuario@interno.local`, sin confirmación) o saltarse Supabase Auth y usar Better Auth sobre su Postgres.
- **Región / latencia:** no hay región en México. Las más cercanas son `us-east-1`, `us-east-2`, `us-west-1` y `us-west-2` ([regions](https://supabase.com/docs/guides/platform/regions)).
- **Lock-in:** medio. El Postgres es estándar y exportable con `pg_dump`; Storage, Auth y RLS amarran.
- **Agentes:** muy bien. Tiene MCP oficial (migraciones, SQL, tipos TS), aunque advierte del riesgo de prompt injection y recomienda modo solo-lectura contra producción ([MCP](https://supabase.com/docs/guides/getting-started/mcp)). Hay mucho corpus público.

### B. Render (app Node + Render Postgres) + Cloudflare R2 (fotos) + Better Auth  ← recomendada

- **Costo** ([render.com/pricing.md](https://render.com/pricing.md)):
  - Workspace Hobby: 0 USD, 1 miembro, 2 dominios propios incluidos ([custom domains](https://render.com/docs/custom-domains)).
  - Web service de 0.5 CPU / 512 MB: **7 USD**.
  - Postgres de 0.5 CPU / 1 GB: **19 USD**. Hay uno de 0.1 CPU / 256 MB a 6 USD para empezar. Almacenamiento: 1 GB incluido y luego 0.30 USD/GB.
  - Ancho de banda: 5 GB incluidos en Hobby, luego 0.15 USD/GB. Las fotos se sirven directo desde R2 con URLs firmadas, así que no pasan por Render.
  - R2: 10 GB-mes gratis, luego 0.015 USD/GB-mes, **egress gratis** ([R2 pricing](https://developers.cloudflare.com/r2/pricing/)).
  - **Total ≈ 14 USD (DB de 256 MB) a ≈ 28 USD (DB de 1 GB).**
- **Capa gratuita:** no sirve. El web service gratis se duerme tras 15 min (tarda ~1 min en despertar), y el Postgres gratis **expira a los 30 días** y no tiene respaldos ([free](https://render.com/docs/free)).
- **Respaldos:** PITR de **3 días en Hobby y 7 en Pro**, más exportaciones lógicas descargables que se retienen 7 días ([backups](https://render.com/docs/postgresql-backups)). El workspace Pro cuesta 25 USD/mes y llevaría el total a ~53, así que mejor quedarse en Hobby y agregar el **respaldo externo propio** (ver "Recomendación").
- **Auth:** Better Auth (librería TS, corre en la propia app) tiene plugin `username` con `signIn.username` y adaptadores para Postgres, Drizzle, Prisma y Kysely ([username](https://www.better-auth.com/docs/plugins/username), [installation](https://www.better-auth.com/docs/installation)). Al registrar, el plugin todavía pide `email` en los ejemplos: hay que confirmar en la spike si se puede dejar opcional o usar uno sintético. Los permisos por rol y por obra van en la app.
- **Región / latencia:** Render no tiene región en México (no se verificó la lista de regiones). Se elegiría Virginia u Ohio. *Estimación sin fuente:* 50-80 ms de RTT desde el centro de México, imperceptible para formularios.
- **Lock-in:** **bajo.** Es Node y Postgres estándar en un contenedor; R2 habla S3. Mudarse a un VPS u otro PaaS es directo.
- **Agentes:** bien. MCP oficial que crea servicios y bases Postgres, lee logs y métricas y corre SQL de solo lectura ([MCP](https://render.com/docs/mcp-server)). Infraestructura como código con `render.yaml`. Es un servidor Node normal, sin las restricciones de un runtime edge/serverless para generar Excel o recibir cargas largas.

### C. Cloudflare todo-en-uno: Workers Paid + D1 (SQLite) + R2

- **Costo:** Workers Paid **5 USD/mes**, con 10 M de solicitudes y 30 M de CPU-ms incluidos ([Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/)). D1 incluye 5 GB y luego cuesta 0.75 USD/GB-mes ([D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/)). R2 como en B. **Total ≈ 5-6 USD.**
- **Límites:** cada base D1 tiene un **tope de 10 GB, que no se puede aumentar** ([D1 limits](https://developers.cloudflare.com/d1/platform/limits/)). Es SQLite, no Postgres.
- **Respaldos:** Time Travel siempre activo, con restauración a cualquier minuto de los **últimos 30 días** en Paid, sin costo extra. Se puede exportar a R2 para conservar más tiempo ([Time Travel](https://developers.cloudflare.com/d1/reference/time-travel/)).
- **Auth:** propia (Better Auth no lista D1 en su página de instalación; habría que usarlo vía Drizzle con SQLite, *no verificado*).
- **Lock-in:** **alto** (runtime Workers, API de D1, SQLite).
- **Agentes:** razonable (Wrangler y mucha documentación). Pero el runtime Workers tiene compatibilidad parcial con Node: librerías como ExcelJS o drivers de SQL Server pueden dar guerra (*riesgo, no verificado*).
- **Latencia:** el edge de Cloudflare está cerca, pero la base D1 vive en una sola región.

### D. VPS en Ciudad de México (Vultr) + Docker Compose (Postgres + app + Caddy) + R2

- **Costo:** Vultr `vc2-1c-2gb` (1 vCPU, 2 GB, 55 GB SSD, 2 TB de tráfico) a **10 USD/mes, disponible en `mex` (Mexico City)**, según la API pública ([api.vultr.com/v2/plans](https://api.vultr.com/v2/plans?type=vc2), [regions](https://api.vultr.com/v2/regions)). Los respaldos automáticos suman **20 % del precio** (≈ 2 USD) y solo guardan **los 2 más recientes** ([Vultr docs](https://docs.vultr.com/support/platform/billing/how-much-does-it-cost-to-enable-automatic-backups), [backups](https://docs.vultr.com/vps-automatic-backups)). Con R2 para fotos y dumps, **total ≈ 12-13 USD.**
- **Respaldos:** son tu responsabilidad: `pg_dump` o WAL-G hacia R2 por cron, y probar restauraciones. El snapshot del VPS no es un respaldo consistente de Postgres.
- **Auth:** Better Auth, como en B.
- **Lock-in:** mínimo.
- **Agentes:** pueden operar por SSH, pero tú eres el DBA y el administrador del sistema (parches, firewall, TLS, monitoreo). Es el mayor riesgo operativo para una sola persona.
- **Latencia:** la mejor (en México).

### Descartadas

- **Hetzner:** desde el 2026-06-15, CPX11 en EE. UU. cuesta 20.49 USD/mes. En Alemania/Finlandia sigue barato (CX23 a 6.49 USD), pero queda lejos de México ([ajuste de precios](https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/)).
- **Fly.io Managed Postgres:** desde 38 USD/mes más almacenamiento ([pricing](https://docs.fly.io/about/pricing)). Ya no deja margen.
- **Railway:** Hobby cuesta 5 USD con 5 USD de uso incluidos, cómputo a ~20 USD/vCPU-mes y RAM a ~10 USD/GB-mes ([pricing](https://railway.com/pricing)). La página no documenta respaldos de la base de datos, así que no se puede afirmar que cumpla "respaldos automáticos".
- **Neon como base alternativa** (para B o un Vercel Pro): plan Launch de pago por uso, 0.106 USD/CU-hora y 0.35 USD/GB-mes, con historial de restauración de hasta 7 días ([pricing](https://neon.com/pricing)). Es viable, pero no mejora a Render Postgres en simplicidad.

## Tabla comparativa

| | A. Supabase + app host | **B. Render + R2** | C. Cloudflare | D. VPS CDMX |
|---|---|---|---|---|
| Costo/mes (sin IVA) | 32 (con Render) / 45 (con Vercel Pro) | **14-28** | 5-6 | 12-13 |
| Base de datos | Postgres gestionado | Postgres gestionado | SQLite (D1), tope de 10 GB | Postgres autogestionado |
| Respaldos nativos | Diarios, 7 días | PITR 3 días (Hobby) + exports | Time Travel 30 días | 2 snapshots de VM + lo que tú montes |
| Fotos | Storage (100 GB incl.) | R2 (10 GB gratis, egress 0) | R2 | R2 |
| Login con usuario | Workaround (email sintético) | Better Auth `username` | Propio | Better Auth `username` |
| Pausa / expiración en la capa barata | Free se pausa a los 7 días: usar Pro | Free se duerme / expira: usar pagado | No | No |
| Lock-in | Medio | Bajo | Alto | Mínimo |
| Facilidad para agentes | Muy alta (MCP) | Alta (MCP, Node estándar) | Media (runtime edge) | Media (ops por SSH) |
| Carga operativa | Baja | Baja | Baja | **Alta** |

## Recomendación

**Opción B: app Node/TypeScript en un Render web service + Render Postgres (1 GB) + fotos en Cloudflare R2 + Better Auth, ≈ 28 USD/mes.** Se completa con un **respaldo externo nocturno** (`pg_dump` hacia R2 desde un cron job, con 30-90 días de retención y prueba de restauración mensual).

Razones:
1. "Los datos no pueden perderse" pide **dos capas**: el PITR del proveedor más una copia fuera del proveedor que tú controlas. Con esa copia, los 3 días de PITR de Hobby bastan, y el total queda muy por debajo de 50 USD aun con IVA.
2. El login con usuario sale nativo con Better Auth. Los roles por obra viven en el modelo de la app, no en RLS, y es más fácil de razonar para agentes y para pruebas.
3. Al ser un servidor Node estándar, Excel/ExcelJS y las cargas de archivos no chocan con las limitaciones de serverless o edge.
4. Bajo lock-in: si mañana conviene un VPS en México (opción D), es mover un contenedor y un `pg_dump`.

**Segunda opción:** A con la app en Render (≈ 32 USD), si se prefiere tener Auth y Storage gestionados y los 7 días de respaldo diario de Supabase. El costo es el workaround de usuarios y más acoplamiento. **Evitar** Vercel Hobby (prohíbe uso comercial) y cualquier capa gratuita para la base de datos (todas se pausan, expiran o no tienen respaldos).

## Importación de `.bak` de Opus

SQL Server en Linux/Docker pide **2 GB de RAM como mínimo** y solo corre en x86-64 ([requisitos](https://learn.microsoft.com/en-us/sql/linux/sql-server-linux-setup)). Esto no cabe junto a la app en instancias de 512 MB a 2 GB. Por eso el flujo lógico es:

1. Restaurar el `.bak` en un contenedor SQL Server **local**, en la PC de la oficina con Docker Desktop (edición Developer).
2. Correr un script que extrae el presupuesto.
3. Subir el resultado a la app (endpoint de importación o conexión directa a Postgres).

Así, los `.bak` y los datos crudos de Opus no salen de la máquina local. El detalle queda para el ticket correspondiente.

## Preguntas abiertas

- ¿Better Auth permite registrar usuarios **sin email**, o hay que usar uno sintético? Validarlo en una spike.
- ¿El presupuesto de 50 USD incluye IVA? Cambia el margen de las opciones A con Vercel y B con workspace Pro.
- ¿Basta 1 miembro en el workspace de Render (Hobby), o alguien más necesita acceso al panel? Si sí, el workspace Pro cuesta 25 USD.
- Región exacta de Render y latencia real desde las obras: medir en la spike.
