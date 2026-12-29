# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Personal de una constructora de vivienda (hoy con Infonavit como cliente); sus contratistas no entran a la app. Cada usuario tiene uno o varios roles por obra, y lo que ve depende de ellos (vocabulario completo en `CONTEXT.md`):

- **En sitio, desde el celular:** el residente origina requisiciones, saca material y captura el avance con foto obligatoria, también el de los contratistas, y el almacenista recibe a proveedores y hace salidas, traspasos y conteos. Trabajan de pie, con prisa y a pleno sol, desde celulares y tablets. Todas las obras tienen señal, así que no hay modo offline.
- **En oficina, desde la PC:** compras cotiza, arma comparativos y emite pedidos, contabilidad registra pagos, control de obra elige partidas de control, captura avance y prepara estimaciones, y dirección autoriza lo que rebasa los límites de los demás. Trabajan con tablas largas y muchos renglones.
- **Administrador:** da de alta usuarios y roles y publica las versiones de los presupuestos que llegan de Opus.

## Product Purpose

Controlar lo que pasa en una obra después de presupuestar: compras, almacén, avance, programa, subcontratos, destajos, mano de obra y estimaciones al cliente. El presupuesto se elabora en Opus y llega en un solo sentido, como versiones inmutables. El éxito es que cada peso comprometido, cada material que entra o sale y cada avance cobrado se pueda rastrear hasta su partida de control y su lote, sin hojas de cálculo paralelas.

## Positioning

Una herramienta interna hecha a la medida de cómo trabaja esta constructora. Por ahora es para una sola empresa; venderla a otras constructoras como SaaS es una posibilidad abierta, no decidida, así que conviene no amarrar el producto a la identidad de una sola empresa. El presupuesto vive en Opus y la app nunca lo edita. Las partidas de control y los lotes que se derivan de él son el eje de todo lo demás.

## Operating Context

- A cada obra la surte un solo almacén, y un almacén puede surtir a varias obras (dos etapas con la misma bodega). Los presupuestos de vivienda son prototipos que se repiten por lote; la urbanización no tiene lotes.
- Flujos principales: requisición → bolsa de la obra → cotización y comparativo → pedido (PDF) → recepción → pago; salidas, traspasos, ajustes y conteos en almacén; captura de avance con foto → estimación al cliente (PDF en el formato que exige Infonavit).
- Varias operaciones esperan una autorización antes de surtir efecto, y nadie autoriza lo que creó, salvo dirección.
- El importador de Opus corre en el equipo del administrador, que sube el archivo resultante a la app.
- Los avisos dentro de la app sustituyen al email, que no se usa.

## Capabilities and Constraints

- Monolito Django 6.1 con plantillas del servidor y HTMX 2.x, en Render, con fotos en Cloudflare R2 ([ADR 0004](docs/adr/0004-stack-hosting-y-autenticacion.md)). Tope de 50 USD al mes con IVA.
- Mobile-first: cada pantalla de sitio tiene que funcionar en un celular, y las de oficina tienen que aprovechar el ancho del escritorio.
- Login con usuario y contraseña, sin email. Solo el administrador restablece contraseñas.
- Los permisos están en un solo lugar. Quien no debe ver montos no los ve (por ejemplo, el residente pide contra la bolsa sin ver su monto). Hay una prueba por pantalla que lo verifica.
- Idioma: español de México (`es-MX`). La interfaz usa el vocabulario de `CONTEXT.md` y evita sus términos marcados como _Avoid_.
- Pendiente: la app aún no tiene obra real en producción (ambiente `obra.example.com`).

## Brand Commitments

- Nombre de la app: «Control de Obra».
- Los documentos que salen de la app (pedidos y estimaciones) llevan el logo de la empresa. La interfaz no tiene compromisos de marca.
- Pendiente: el logo todavía no está en el repo, y falta decidir si cada empresa del grupo, a cuyo nombre se emiten los pedidos, tiene el suyo.

## Evidence on Hand

- Glosario del dominio en `CONTEXT.md` y decisiones en `docs/adr/`.
- Formato de la estimación de Infonavit en `docs/research/formato-estimacion-infonavit.md`, y plantilla de compras previas en `docs/plantillas/plantilla-compras-previas.xlsx`.
- No hay testimonios, clientes externos, métricas de uso ni capturas de producción: no se deben inventar.

## Product Principles

1. **Se puede rastrear.** Cada cifra se puede seguir hasta su origen (partida de control, lote, requisición, versión del presupuesto). Lo ya emitido o capturado no se reescribe.
2. **Cada rol ve lo suyo.** Las pantallas muestran lo que el rol necesita para su trabajo y nada que no deba ver, sobre todo montos.
3. **El sitio y la oficina son dos escenas distintas.** Las capturas de campo son rápidas y táctiles. Las de oficina son densas y fáciles de recorrer.
4. **El dominio manda en el lenguaje.** La interfaz habla con las palabras de `CONTEXT.md`, que son las de la obra.
5. **Las autorizaciones están a la vista.** Lo que espera visto bueno, de quién lo espera y por qué siempre se ve claro.

## Accessibility & Inclusion

- Uso en exteriores, a pleno sol: el contraste tiene que alcanzar al menos WCAG AA.
- Blancos táctiles cómodos y texto de 16 px en los campos para que iOS no haga zoom (ya está en `static/css/app.css`).
