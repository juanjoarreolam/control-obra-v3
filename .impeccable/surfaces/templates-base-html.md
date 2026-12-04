---
version: 1
slug: "templates-base-html"
primary_target: "templates/base.html"
related_targets: ["static/css/app.css","templates/inicio.html","compras/templates/compras/pedidos.html","compras/templates/compras/pedido.html"]
---

# Control de Obra: toda la app

## Alcance y modo

Operate. Rediseño completo (no refinamiento) de toda la interfaz: el armazón (menú lateral, barra y navegación inferior del celular), los componentes compartidos y, módulo por módulo, la estructura de cada pantalla. Primera entrega: el armazón y los componentes en toda la app, y las pantallas de pedidos (lista, detalle, nuevo pedido, pagos del pedido) reestructuradas a fondo. El usuario revisa pedidos antes de seguir con los demás módulos.

## Audiencia y tarea

~10 personas. En oficina, desde la PC: compras, contabilidad, control de obra y dirección recorren tablas largas. En sitio, desde el celular y a pleno sol: residente y almacenista. Al entrar a una lista hay que encontrar el registro y su estado de un vistazo; en el detalle, qué se pidió, cuánto, qué falta y quién debe actuar.

## Restricciones

- Fijado por el usuario: denso y profesional tipo Linear/Stripe; tablas compactas en lugar de tarjetas y figuras rectangulares; alto contraste y legible al sol en celular; paleta `paleta-cima.css`; menú agrupado por módulo, cada grupo se despliega al elegirlo; Inter servida desde `static/`; claro y oscuro automático según el sistema.
- No cambiar views, URLs, nombres de campos ni atributos `hx-*`.
- CSP `self`: sin estilos en línea ni recursos de terceros.
- Pruebas por pantalla (`--fail-on-template-vars`, quién ve montos): ninguna debe romperse.
- El DESIGN.md anterior (la bitácora verde) queda descartado como autoridad.

## Direction contract

THESIS: La tabla es la pantalla. Cada registro es un renglón compacto con folio, estado y monto alineados; el detalle es una hoja con su panel de datos a la derecha y la tabla de renglones al centro. Rechaza el panel de tarjetas apiladas y el riel lleno de ligas sueltas.

OWN-WORLD: Paleta CIMA. Cromo gris claro (#F7F7F7) donde viven el menú y la barra; el trabajo en un panel blanco con borde fino y sombra suave, inset del cromo. Azul CIMA (#2B5B99) solo en acciones, selección y ligas; rojo, verde y ámbar solo como estado. Inter, cifras tabulares, 13–14 px en tablas de escritorio y 15–16 px en el celular; jerarquía por peso, no por tamaño. Esquinas de 6 px en controles, 8 px en el panel; reglas de 1 px; sin insignias de colores ni mayúsculas tracking.

STORY: Quien entra ve el menú con solo los módulos de su obra, uno abierto: el de la pantalla actual. En la lista recorre renglones de 40 px y abre el que busca tocando cualquier parte del renglón. En el detalle lee el título, el estado y la línea de vida del pedido; la acción que le toca está arriba a la derecha.

FIRST VIEWPORT: Escritorio 1440: menú de 240 px en el cromo (Pendientes y Avisos arriba porque son de todas las obras; debajo, la obra actual con sus grupos plegables con icono; usuario al pie); panel blanco con barra de migas y acciones de 48 px, título de 20 px, y la tabla a todo el ancho del panel. Los contadores del menú son cifras neutras; el estado es punto y texto, nunca caja de color. Celular 390: barra blanca con la obra, título, tabla en renglones de dos líneas sin cajas, navegación inferior al pulgar.

FORM: Canon pedido por el usuario (Linear/Stripe con la paleta CIMA). No se corrió concept-seed: el usuario fijó la dirección con sus palabras, «Quiero que se sienta: denso y profesional tipo Linear/Stripe, tablas compactas, alto contraste, legible al sol en celular. Usa la paleta de colores en el archivo paleta-cima.css.» Movimiento distintivo: la línea de vida del pedido (armó → autoriza → emitió → recibe → cerró), con quién y cuándo en cada paso y el paso que espera marcado en ámbar con quién lo debe. seed: none (sin tirada: dirección fijada por el usuario)

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

## Pendiente

- El logo de la empresa para los PDF todavía no existe en el repo (fuera de este trabajo).
- Módulos por reestructurar después de la revisión de pedidos: el resto de compras, almacén, presupuesto, avance, programa, cobro, subcontratos, nómina, cuentas y obras.
