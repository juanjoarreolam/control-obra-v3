---
name: Control de Obra
description: La tabla es la pantalla. Renglones compactos con folio, estado y monto alineados, en un panel blanco sobre el cromo gris, con la paleta CIMA.
colors:
  azul-cima: "#2B5B99"
  azul-hondo: "#153F74"
  azul-foco: "#5688CA"
  azul-linea: "#C4DDFE"
  azul-velo: "#F2F7FE"
  azul-punto: "#3B6DAE"
  rojo-cima: "#C00000"
  rojo-texto: "#A30301"
  rojo-velo: "#FFF4F2"
  verde-cima: "#79B34F"
  verde-punto: "#5C9A27"
  verde-estado: "#447D02"
  verde-texto: "#356300"
  verde-velo: "#EBFEE0"
  ambar-punto: "#B87506"
  ambar-estado: "#955E02"
  ambar-texto: "#774A01"
  ambar-linea: "#FED29F"
  ambar-velo: "#FEF5EB"
  cromo: "#F7F7F7"
  cromo-hover: "#ECEEF0"
  hoja: "#FFFFFF"
  hoja-alterna: "#F7FAFE"
  hoja-hover: "#EEF4FC"
  regla: "#E1E7EE"
  regla-fuerte: "#CFD5DC"
  regla-control: "#767B82"
  punto-neutro: "#767B82"
  tinta: "#171B20"
  tinta-tenue: "#595E64"
  noche-cromo: "#0A0E12"
  noche-hoja: "#171B20"
  noche-hoja-alterna: "#1D2127"
  noche-regla: "#2A2E34"
  noche-tinta: "#F7FAFE"
  noche-tenue: "#A0A5AC"
  noche-azul: "#75A4E2"
  noche-ambar-punto: "#DD8E04"
typography:
  titulo:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 650
    lineHeight: 1.2
    letterSpacing: "-0.015em"
    fontFeature: "\"cv05\", \"cv08\""
  titulo-celular:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "1.375rem"
    fontWeight: 650
    lineHeight: 1.2
    letterSpacing: "-0.015em"
  cifra:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 650
    lineHeight: 1.1
    letterSpacing: "-0.015em"
    fontFeature: "\"tnum\""
  total:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "1.0625rem"
    fontWeight: 650
    lineHeight: 1.45
    fontFeature: "\"tnum\""
  seccion:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 650
    lineHeight: 1.3
    letterSpacing: "-0.005em"
  cuerpo:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.45
    fontFeature: "\"cv05\", \"cv08\""
  cuerpo-celular:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 400
    lineHeight: 1.45
  campo-celular:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.45
  chico:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 550
    lineHeight: 1.45
  chico-celular:
    fontFamily: "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 550
    lineHeight: 1.45
rounded:
  control: "6px"
  panel: "10px"
  hoja-menu: "14px"
  pastilla: "999px"
spacing:
  xs: "0.375rem"
  sm: "0.5rem"
  md: "0.75rem"
  base: "1rem"
  lg: "1.5rem"
  xl: "2rem"
  tactil-celular: "2.75rem"
  tactil-escritorio: "2.25rem"
components:
  boton:
    backgroundColor: "{colors.azul-cima}"
    textColor: "{colors.hoja}"
    typography: "{typography.cuerpo}"
    rounded: "{rounded.control}"
    padding: "0.375rem 0.875rem"
    height: "{spacing.tactil-escritorio}"
  boton-hover:
    backgroundColor: "{colors.azul-hondo}"
    textColor: "{colors.hoja}"
  boton-secundario:
    backgroundColor: "{colors.hoja}"
    textColor: "{colors.tinta}"
    rounded: "{rounded.control}"
    padding: "0.375rem 0.875rem"
    height: "{spacing.tactil-escritorio}"
  boton-secundario-hover:
    backgroundColor: "{colors.hoja-alterna}"
    textColor: "{colors.tinta}"
  boton-peligro:
    backgroundColor: "{colors.hoja}"
    textColor: "{colors.rojo-texto}"
    rounded: "{rounded.control}"
    padding: "0.375rem 0.875rem"
  boton-peligro-hover:
    backgroundColor: "{colors.rojo-cima}"
    textColor: "{colors.hoja}"
  campo:
    backgroundColor: "{colors.hoja}"
    textColor: "{colors.tinta}"
    rounded: "{rounded.control}"
    padding: "0.375rem 0.625rem"
    height: "{spacing.tactil-escritorio}"
  etiqueta:
    textColor: "{colors.tinta}"
    typography: "{typography.chico}"
  etiqueta-titulo:
    backgroundColor: "{colors.hoja}"
    textColor: "{colors.tinta}"
    typography: "{typography.chico}"
    rounded: "{rounded.pastilla}"
    padding: "0.0625rem 0.5rem 0.0625rem 0.4375rem"
  paso:
    backgroundColor: "{colors.hoja}"
    textColor: "{colors.tinta}"
    rounded: "{rounded.control}"
    padding: "0 0.25rem"
    height: "{spacing.tactil-celular}"
  paso-elegido:
    backgroundColor: "{colors.azul-velo}"
    textColor: "{colors.azul-cima}"
  envio:
    backgroundColor: "{colors.hoja}"
    rounded: "{rounded.panel}"
    padding: "0.625rem 0.625rem 0.625rem 1rem"
  tabla-cabecera:
    backgroundColor: "{colors.hoja-alterna}"
    textColor: "{colors.tinta-tenue}"
    typography: "{typography.chico}"
    padding: "0.375rem 0.75rem"
  tabla-celda:
    backgroundColor: "{colors.hoja}"
    textColor: "{colors.tinta}"
    typography: "{typography.cuerpo}"
    padding: "0.5rem 0.75rem"
  tabla-renglon-hover:
    backgroundColor: "{colors.hoja-hover}"
  panel:
    backgroundColor: "{colors.hoja}"
    rounded: "{rounded.panel}"
    padding: "0 2rem 2.5rem"
  nav-liga:
    textColor: "{colors.tinta-tenue}"
    typography: "{typography.cuerpo}"
    rounded: "{rounded.control}"
    padding: "0.25rem 0.625rem"
  nav-liga-actual:
    backgroundColor: "{colors.hoja}"
    textColor: "{colors.tinta}"
  espera:
    backgroundColor: "{colors.ambar-velo}"
    textColor: "{colors.ambar-texto}"
    rounded: "{rounded.control}"
    padding: "0.75rem 0.875rem"
  entrada:
    backgroundColor: "{colors.hoja}"
    rounded: "{rounded.panel}"
    padding: "1.5rem 1.25rem 1.25rem"
    width: "23rem"
---

# Design System: Control de Obra

## Overview

**Creative North Star: "La tabla es la pantalla"**

Control de Obra es una herramienta de oficina y de obra para unas diez personas: compras, contabilidad y dirección recorren tablas largas en la PC; residente y almacenista capturan en el celular, a pleno sol. El sistema es denso y profesional en la línea de Linear y Stripe, con la paleta institucional de la app. Cada registro es un renglón compacto con folio, estado y monto alineados; el detalle de un registro es una hoja con la tabla de renglones al centro y su panel de datos (propiedades y línea de vida) a la derecha.

El armazón separa dos materiales. El cromo gris claro es donde viven el menú lateral, la barra y el fondo; el trabajo ocurre en un panel blanco con borde de 1 px y sombra suave, metido 8 px dentro del cromo en el escritorio. En el celular no hay panel: toda la página es la hoja blanca, con barra arriba y navegación inferior al pulgar. El azul CIMA marca lo que se puede hacer y lo elegido; rojo, verde y ámbar solo dicen estado. La jerarquía viene del peso de Inter, no del tamaño: casi todo vive en tres tamaños (chico, base, título).

El tema es claro y oscuro automático: sigue `prefers-color-scheme`, salvo que la página fije `data-theme`. El oscuro no es un invertido: el cromo baja a casi negro azulado, la hoja a gris tinta, el azul sube a su tono 400 con texto azul profundo encima y las sombras se vuelven contorno.

**Key Characteristics:**
- Tablas densas con cabecera pegajosa, renglón ligado completo y cifras tabulares alineadas a la derecha.
- Cromo gris (menú, barra) contra panel blanco (trabajo); en el celular, solo la hoja.
- Azul CIMA solo para acción, selección, liga y foco; estado como punto y texto.
- Inter servida desde `static/fonts`, peso variable 100–900, alternativas `cv05` y `cv08`.
- Esquinas de 6 px en controles y 10 px en el panel; reglas de 1 px como estructura.
- Claro y oscuro automático por el sistema.
- Objetivos táctiles de 44 px en el celular y donde el puntero es el dedo; 36 px en el escritorio con ratón.

## Colors

Una paleta institucional sobria: neutros con un toque de azul, un solo acento azul y tres colores de estado tomados del logo CIMA más un ámbar agregado para advertencias. Las escalas completas (50–950) viven en `paleta-cima.css` y se repiten en `:root` de `static/css/app.css`; los componentes leen siempre los tokens semánticos (`--primary`, `--surface`, `--text-muted`…), nunca la escala directa, salvo los puntos de estado.

### Primary
- **Azul CIMA** (azul-cima): el color exacto de la casa del logo. Botón principal, ligas, borde del campo con foco, icono de la liga actual del menú, barra de avance de un `meter`, sello «CO» de la marca. En oscuro lo sustituye **Azul de noche** (noche-azul) con texto azul 950 encima.
- **Azul hondo** (azul-hondo): hover del botón principal y de las ligas.
- **Azul foco** (azul-foco): anillo de foco de 2 px con 2 px de separación; en los campos, halo de 3 px al 30 %.
- **Velo azul** (azul-velo) y **Línea azul** (azul-linea): fondo y borde de lo elegido (casilla marcada, paso elegido del control segmentado, aviso nuevo, inicial del usuario); la línea azul también subraya las ligas en reposo.

### Secondary
- **Rojo CIMA** (rojo-cima): peligro. Relleno del botón de peligro al pasar el puntero, borde del campo con error. **Rojo texto** (rojo-texto) para texto de error y para el botón de peligro en reposo; **Velo rojo** (rojo-velo) de fondo en el mensaje de error.
- **Verde CIMA** (verde-cima): el verde del pasto del logo. Solo relleno (barras e iconos), nunca texto: contra blanco da 2.5:1. **Verde punto** (verde-punto) es el punto de «hecho» y el paso firmado de la línea de vida; **Verde estado** (verde-estado) el icono de éxito; **Verde texto** (verde-texto) lo recibido completo; **Velo verde** (verde-velo) el mensaje de éxito.

### Tertiary
- **Ámbar** (no está en el logo): lo que espera a alguien o le falta algo. **Ámbar punto** (ambar-punto, el ámbar 500; en oscuro, el 400 de noche-ambar-punto) en el punto de estado, el paso que espera, la firma que falta y la barra a medias de un `meter`; **Ámbar estado** (ambar-estado) en iconos; **Ámbar texto** (ambar-texto) en texto de espera y en lo recibido corto; **Velo ámbar** (ambar-velo) con **Línea ámbar** (ambar-linea) en el aviso «Espera tu acción» y en el renglón de tabla por autorizar (mezclado al 70 % con la hoja).

### Neutral
- **Cromo** (cromo): el fondo del logo. Riel del menú y fondo detrás del panel en el escritorio; fondo de la hoja de menú en el celular.
- **Cromo hover** (cromo-hover): una liga del menú bajo el puntero.
- **Hoja** (hoja): el panel de trabajo, tablas, campos, botón secundario y la liga actual del menú.
- **Hoja alterna** (hoja-alterna): cabecera y pie de tabla, botón deshabilitado, acción desplegada.
- **Hoja hover** (hoja-hover): el renglón de tabla bajo el puntero o con foco.
- **Regla** (regla) y **Regla fuerte** (regla-fuerte): divisores de 1 px, bordes de tabla y de panel; la fuerte para botones secundarios, los pasos, el contorno del estado junto al título y la línea de vida.
- **Regla de control** (regla-control): el borde de un campo, 4.3:1 contra blanco para que se vea al sol.
- **Punto neutro** (punto-neutro, el mismo neutro 500 de la regla de control, en claro y en oscuro): punto de estado «fuera de juego», flechas del menú, separadores «·».
- **Tinta** (tinta) y **Tinta tenue** (tinta-tenue): texto principal y secundario (6.5:1).
- **Noche** (noche-cromo, noche-hoja, noche-hoja-alterna, noche-regla, noche-tinta, noche-tenue): los mismos papeles en oscuro.

### Named Rules
**La regla del azul que se toca.** El azul CIMA aparece solo donde hay algo que hacer o algo elegido: botón principal, liga, foco, selección, la liga actual. Nunca como decoración ni como fondo de sección.

**La regla del estado en punto.** Rojo, verde y ámbar solo dicen estado, y el estado se dice con un punto de 7 px y texto, sin caja, en tablas, listas y paneles por igual. La única excepción es el estado junto al título del registro, que lleva un contorno neutro en pastilla, nunca relleno de color. El único fondo de color es el velo ámbar de lo que espera.

**La regla del tenue legible.** El texto secundario es tinta tenue (neutro 600); el neutro 500 es borde de control, nunca texto.

**La regla del punto que se ve al sol.** Lo que marca sin ser texto (un punto de estado, una flecha, el borde que es todo lo que se ve de un control) mide al menos 3:1 contra su fondo. Por eso en claro el punto ámbar es el 500 y no el 400 (2.6:1 sobre la hoja), y el punto gris, el neutro 500. Los componentes leen `--warning-dot` y `--neutral-dot`, no la escala. El riel de un `meter` queda fuera de la regla: la medida se lee en la cifra que lo acompaña.

## Typography

**Display Font:** Inter (con system-ui, -apple-system, Segoe UI, Roboto, sans-serif)
**Body Font:** Inter (misma pila)

**Character:** Una sola familia, servida desde `static/fonts/inter-latin-wght-normal.woff2` (peso variable 100–900, licencia en `OFL-Inter.txt`), con las alternativas `cv05` y `cv08` activas en todo el documento. La jerarquía se arma con pesos intermedios (450, 550, 650) y no con tamaños.

### Hierarchy
- **Título** (650, 1.25rem escritorio / 1.375rem celular, 1.2, −0.015em): el `h1` de cada pantalla; un solo título por pantalla, con equilibrio de líneas.
- **Cifra** (650, 1.25rem, 1.1, −0.015em, tabular): montos destacados.
- **Total** (650, 1.0625rem, tabular): la cifra que cierra una cuenta, un paso arriba del cuerpo: el total del panel de propiedades y el de la barra de envío, el % de cada captura en el historial de avance, las unidades terminadas de un concepto.
- **Sección** (650, 0.875rem escritorio / 0.9375rem celular, 1.3): el `h2` de cada sección, mismo tamaño que el cuerpo, distinguido solo por peso; lleva su cuenta al lado en chico tenue.
- **Cuerpo** (400, 0.875rem escritorio / 0.9375rem celular, 1.45): texto y celdas. Los campos suben a 1rem en el celular para que iOS no haga zoom.
- **Chico** (500–550, 0.75rem escritorio / 0.8125rem celular): cabeceras de tabla, migas, metadatos, etiquetas de estado, etiquetas de propiedades. En minúsculas de oración, sin tracking.

### Named Rules
**La regla del peso.** Para subir de jerarquía se sube el peso, no el tamaño. Etiqueta 500, dato 550, folio y encabezado 600, título 650.

**La regla de la cifra tabular.** Montos, cantidades, fechas, folios y cuentas llevan `font-variant-numeric: tabular-nums` y, en tablas, van alineados a la derecha.

**La regla del monto negativo.** Un monto negativo lleva el signo menos antes del peso («−$1,250.00»), nunca después («$-1,250.00»), y se escribe con el filtro `pesos`, que también redondea a centavos. Un saldo a favor se dice con palabras y sin signo: «tiene $116.00 a favor».

## Layout

Mobile-first con tres cortes: 40rem (las tablas dejan de ser lista de renglones), 48rem (más aire en el panel, campos en dos columnas) y 64rem (aparece el riel y el panel). Desde 64rem hay además un corte de alto, la ventana baja.

- **Escritorio (≥ 64rem):** rejilla de dos columnas, riel de 240 px pegajoso a todo el alto, en el cromo; el panel blanco ocupa el resto con margen de 8 px arriba, abajo y a la derecha, relleno lateral de 2rem. Arriba del panel, la cabecera pegajosa de 48 px: migas a la izquierda, acciones a la derecha, regla de 1 px abajo. Debajo, el título (con su estado al lado) y sus metadatos separados por «·». Las tablas largas se quedan en 80 % del alto de la ventana y se desplazan dentro, con la cabecera fija, salvo en la ventana baja. El campo que toma el foco dentro de una tabla larga no queda bajo esa cabecera: la tabla, que se desplaza en su propia caja, lleva su propio `scroll-padding-top` (3.5rem).
- **Hoja de un registro:** rejilla `1fr 17rem` con 1.75rem de separación; el lado derecho (propiedades y línea de vida) es pegajoso a 4rem. En el celular el lado baja al final. En una laptop (de 64 a 90rem) baja también el lado del reporte de costo de la obra, con sus bloques en fila: su tabla toma todo el ancho.
- **Celular (< 64rem):** barra blanca pegajosa de 52 px con la marca y el nombre de la obra, que a quien ve más de una lo lleva a «Todas mis obras» y se corta antes que la marca si no caben; navegación inferior fija de 60 px más la zona segura, con hasta cinco accesos; el menú completo se abre como hoja desde abajo (`popover`). Las migas muestran solo la penúltima (la página de arriba; en una pantalla de primer nivel de la obra, la obra misma, que así conserva la liga a su portada) y la actual, en un renglón; las acciones de la cabecera se vuelven una fila desplazable de botones de 44 px sin icono, con la principal primero (en el escritorio cierra la fila, a la derecha) y la orilla por la que quedan acciones desvanecida. Por debajo de 40rem los metadatos del título se apilan uno por línea, sin separadores.
- **Tablas en el celular (< 40rem):** la tabla ligada se vuelve lista de renglones de dos líneas a todo el ancho, sin cajas (título y monto arriba; folio, estado y fecha abajo). En una lista sin folio (mis obras, los lotes de un presupuesto) el estado va bajo el nombre, sin hueco. La tabla apilada pone cada dato con su etiqueta en dos columnas; un dato rotulado que queda solo toma todo el renglón. Si su pie lleva varias cifras (Reporte de pagos, Lo retenido), el nombre del total va a lo ancho y debajo cada cifra con su etiqueta, como un renglón. En una lista para elegir y en una tabla apilada, el nombre que va en una liga de folio se parte en vez de cortarse. En el escritorio, donde la tabla apilada es tabla, el folio y la clave siguen en una línea; solo el detalle de una cotización parte el nombre del insumo, que empujaría el precio fuera de la caja. La tabla de renglones (lo recibido en una recepción, los conceptos de una factura) deja la descripción y su cifra. Las tablas de captura, la de pendientes y el estado de cuenta se vuelven renglones rotulados de orilla a orilla (ver Components). En la salida a varias partidas, el nombre de la partida va entero y a lo ancho, y debajo «Le toca» y el campo «Sale», cada uno con su etiqueta. Ninguna tabla se desplaza de lado en el celular; la rejilla del programa se apila por partida ya por debajo de 64rem.
- **Con el dedo (≥ 64rem y puntero grueso):** una tablet en horizontal mide lo que un escritorio y recibe su acomodo y su texto, pero lo que se toca conserva lo del celular: `--tactil` y `--control` en 44 px y los campos a 16 px. Los componentes leen esos tokens en vez de fijar 36 px; los pasos de la rejilla del programa suben a 40 × 44 px.
- **Piso de escritorio (1280 × 600):** una ventana de 1280 × 600 px al 100 % es la más chica donde ninguna pantalla de escritorio esconde de lado lo que se lee o se captura, ni obliga a capturar entre dos desplazamientos anidados. Una tabla que no cabe se aprieta antes que esconder su última columna: sus celdas bajan a 0.5rem de los lados, y su descripción, sus notas o sus encabezados se parten; los montos, los folios y las fechas siguen en una línea. Lo vigila `tests/test_las_tablas_caben_en_navegador.py` sobre la demo: una pantalla nueva con una tabla ancha se agrega a su lista. Entre 1024 y 1279 px el acomodo de escritorio sigue, sin esa garantía.
- **Ventana baja (≥ 64rem, < 43.75rem de alto, con ratón):** tres condiciones a la vez: 64rem o más de ancho, menos de 700 px (43.75rem) de alto y un puntero que no es grueso. Ahí una tabla con tope dejaría una rendija de renglones y la barra flotante taparía uno de los pocos que caben, así que cambian dos cosas. Las tablas no llevan tope de alto: miden lo que sus renglones y se recorren con la página, y su cabecera ya no queda fija, se va con la página; siguen desplazándose de lado si no caben. La barra de envío y el botón fijo no se pegan al pie: quedan al final de su formulario, alineados como siempre y sin sombra de flota. La barra de comparación de «Pedidos por facturar» sí sigue flotando, fija al pie y con su sombra: no está al final de un formulario largo que se capture, sino sobre las facturas que se recorren mientras se compara, y al final de la página no se vería al marcar (ver Components). La excepción de las tablas es la rejilla del programa, que se recorre de lado por diseño: conserva su tope de 80 % y su cabecera de semanas fija (su botón de guardar sí deja de flotar). El lado de «Programar en varios lotes» sigue la regla: no lleva tope de alto ni se pega arriba, sus lotes se recorren con la página y no en su caja, y la ayuda, la cuenta y el botón quedan al final del lado, con su marco y sin sombra de flota. El margen de foco no cambia. Fuera de la regla quedan el celular, también acostado (menos de 64rem), la tablet (puntero grueso) y la impresión.
- **Margen de foco:** lo que toma el foco (un campo, una liga, un ancla) no queda bajo lo que se pega a las orillas: `html` lleva `scroll-padding`. En el celular cubre arriba la barra (52 px más 0.5rem) y abajo la navegación inferior (60 px más 0.5rem y la zona segura); en el escritorio, arriba la cabecera del panel (4rem) y abajo 1rem. Donde la pantalla lleva barra de envío o botón fijo, el margen de abajo los cubre también: 5.5rem sobre la navegación inferior en el celular y 5.5rem en el escritorio. Con la casilla del ajuste de IVA en la barra del pedido nuevo, la barra del celular crece hasta cuatro renglones y el margen es de 11.5rem sobre la navegación inferior; con la de las cantidades de un insumo que se editan, de 8rem, que el panel también deja abajo. Con la barra de comparación plegada, lo que tapa a lo más, con los botones en dos renglones: 11.25rem sobre la navegación inferior en el celular y 10.75rem en el escritorio, también en la ventana baja, y con avisos el tope de su bloque más (ver Components); el panel deja abajo ese alto para que lo último de la pantalla no quede bajo ella, y en una ventana muy baja (el celular acostado) el margen de foco cede hasta dejar 5.5rem bajo la barra de arriba; desplegada, el 70 % del alto de la ventana más 1.5rem en el escritorio (en el celular la hoja tapa la pantalla y el margen se queda en el 70 % más 0.5rem sobre la navegación inferior). Un ancla pide solo 0.5rem propio (`scroll-margin-top`).
- **Ritmo:** el margen base es 1rem; separaciones de 0.375, 0.5, 0.625, 0.75, 1, 1.25 y 1.5rem. Entre secciones del panel, 1.25rem en el celular y 1.5rem en el escritorio; dentro de una sección, 0.625rem.

**La regla de la tabla primero.** Toda colección de registros es una tabla densa, no una pila de tarjetas. El renglón completo abre el registro.

## Elevation & Depth

Sistema plano con tonos. La profundidad la dan el contraste cromo/hoja y las reglas de 1 px; las sombras son mínimas y solo hay tres.

### Shadow Vocabulary
- **Panel** (`box-shadow: 0 1px 2px rgb(23 27 32 / 0.05), 0 2px 8px -2px rgb(23 27 32 / 0.06)`): el panel de trabajo del escritorio y la tarjeta de entrada. En oscuro, un contorno `0 0 0 1px rgb(0 0 0 / 0.2)`.
- **Flota** (`box-shadow: 0 12px 32px -8px rgb(23 27 32 / 0.22), 0 2px 6px rgb(23 27 32 / 0.08)`): lo que flota sobre la pantalla: la hoja del menú, la ventana emergente, la barra de envío y el botón fijo al pie (salvo en la ventana baja, donde no se pegan y no la llevan), la barra de comparación (también en la ventana baja), el enlace «Saltar al contenido».
- **Botón** (`box-shadow: 0 1px 1px rgb(23 27 32 / 0.06)`): botones, campos y la liga actual del menú. El botón principal suma un brillo interior `inset 0 1px 0 rgb(255 255 255 / 0.12)`; al presionarse, `inset 0 1px 2px rgb(0 0 0 / 0.2)`. En oscuro, sin sombra.

### Named Rules
**La regla de lo que flota.** Solo lleva sombra de flota lo que está encima de otra cosa (menú, emergente, barra de envío, botón fijo). Tablas, propiedades y secciones se separan con reglas, no con sombras.

## Shapes

Esquinas de 6 px en todo control y contenedor del trabajo (botones, campos, tablas, propiedades, avisos); 10 px en el panel y la ventana emergente; 14 px solo arriba en las hojas que suben del pie en el celular, la del menú y el panel inferior de la hoja de avance; pastilla completa en el contorno del estado junto al título, la cuenta y la inicial del usuario. Los controles segmentados pegan sus piezas con la regla de 1 px compartida y solo redondean los extremos. Bordes de 1 px siempre; el punteado se reserva para zonas de carga de fotos y para lo que falta (el paso pendiente del pasador). En el celular las tablas-lista y las de captura pierden borde lateral y esquinas: van de orilla a orilla. Iconos de trazo de 1.75 (2 en botones) con extremos redondeados, en caja de 24.

## Components

### Buttons
Firmes y planos, del mismo alto que un campo.
- **Shape:** esquinas suaves (6 px), alto mínimo de 44 px en el celular y con el dedo, y 36 px en el escritorio con ratón, peso 550, icono opcional de 16 px a 7 px del texto.
- **Primary:** fondo azul CIMA, texto blanco, borde del mismo azul, relleno 0.375rem 0.875rem. Uno por pantalla, para la acción que le toca a quien mira.
- **Hover / Focus:** hover a azul hondo en 120 ms ease-out; foco con anillo azul de 2 px separado 2 px; presionado con sombra interior.
- **Secundario:** hoja blanca, texto tinta, borde regla fuerte; hover a hoja alterna. Es el botón por defecto de la cabecera (Pagos, Descargar PDF, Cerrar con faltante).
- **Peligro:** en reposo igual que el secundario pero con texto rojo; al pasar el puntero se rellena de rojo CIMA con texto blanco.
- **Deshabilitado:** hoja alterna, texto tenue, sin sombra.
- **Fijo:** el botón de enviar de una captura se pega al pie, sobre la navegación inferior en el celular y a la derecha (mín. 12rem) en el escritorio, con sombra de flota. En la ventana baja no se pega: queda al final de su formulario, a la derecha, con la sombra de un botón.
- **Barra de envío:** en una captura larga con total en vivo (pedido nuevo), una barra de hoja blanca con borde regla, esquinas de 10 px y sombra de flota se pega al pie: el total tabular (1.0625rem a 650) con su rótulo tenue a la izquierda y el botón (mín. 10rem) a la derecha. Con el ajuste de IVA (pedido nuevo, quien ve costos), entre ellos va su casilla de 6rem, con su etiqueta al lado, a 550 como las de los campos, y su ayuda detrás, en chico tenue. Por debajo de 64rem la barra se parte: arriba el total, en una línea con su rótulo; en el segundo renglón la etiqueta, la casilla y el botón, que pierde su mínimo; y en el tercero la ayuda (y el error de la casilla). Más angosto que unos 380 px, el botón baja a un renglón propio. Sin total, la caja desaparece y queda solo el botón flotante, a todo el ancho y de 48 px en el celular. En la ventana baja no se pega: queda al final de su formulario, con la caja o el botón alineados igual y sin sombra de flota. Al editar las cantidades de un insumo en la requisición, por debajo de 64rem lleva esa caja, fija a 0.5rem de las orillas, el resumen de lo que cambia (a 650) arriba y, debajo, «Guardar este insumo», que toma el ancho, con «Cancelar» al lado; en el escritorio van en el encabezado del insumo.
- **Barra de comparación** («Pedidos por facturar», con un pedido elegido): sale con la primera factura marcada y se va con la última. Hoja blanca con borde regla, esquinas de 10 px y sombra de flota, fija al pie del ancho del panel: en el escritorio de la orilla del riel más 1.25rem a 1.25rem de la derecha, a 1rem del pie; en el celular a 0.5rem de las orillas, sobre la navegación inferior. Plegada ocupa un renglón: a la izquierda la falta por facturar con lo marcado, a 600 de la tinta, y debajo, en chico tenue, cuántas van marcadas con su suma con IVA, los egresos que empezarían a restar y contra lo recibido; después, en chico tenue, el egreso que empezaría a restar si se liga también otra y, como avisos (chico a 550 en ámbar texto), un renglón por cada ligada que dejaría de contar porque una marcada la sustituye, «A-1 deja de contar: la sustituye S-1» (la ligada a otro pedido, «A-1, del COD-7, deja de contar: la sustituye S-1», y solo si tiene algo pagado sigue «; lo pagado de A-1 se queda en el COD-7»; la que ya se desligó de otro pedido con pagos, «A-1, por ligar, tiene pagos en el COD-7: la sustituye S-1 y lo pagado se queda en el COD-7»; la que sigue ligada a otro con pagos y ya no contaba, lo mismo con «cancelada en el SAT» o «que el SAT no encuentra» en lugar de «por ligar»); esos egresos y los avisos van juntos en un bloque de a lo más cuatro renglones y pico, que se recorre por dentro si no caben, también con el teclado: con los que sean, la barra no crece más; entre ellos, en chico tenue, el resumen por veredicto de los conceptos de las marcadas («10 conceptos: 2 coinciden en todo · 3 sin asegurar · 4 con diferencias · 1 no está en el pedido», sin las cuentas en cero); a la derecha «Ver comparación ▲» y, a quien liga, Revisar estatus (los dos secundarios) y Ligar (principal, con el texto de lo marcado). Quien solo compara la ve sin Revisar estatus ni Ligar, con «Ver comparación» como principal y «Solo lectura: comparas, no ligas», y sin los montos del pedido solo con cuántas marcó. Por debajo de 64rem ocupa dos renglones: arriba la falta y abajo «Ver comparación» y Ligar, a todo el ancho (Ligar baja al suyo si no cabe, como cuando dice por cuánto rebasa, y ahí su texto se parte en los renglones que pida); lo tenue, el resumen y Revisar estatus no salen, y los avisos sí, entre los dos renglones. Desplegada («Ver comparación» es un `<details>` que abre solo, también sin JavaScript, y pasa a «Ocultar comparación ▼»), su cuerpo sube desde la barra, de su mismo ancho, con la misma hoja y su sombra; las esquinas de arriba pasan al cuerpo, y los dos juntos miden hasta el 70 % del alto de la ventana: arriba siguen a la vista las facturas, y el panel deja abajo ese alto para que suban sobre ella. El cuerpo se recorre por dentro: el título «Comparación por línea · folios» a 600, la cabecera de las columnas en chico tenue pegada arriba (Línea del pedido | Cómo se emparejan | Concepto de la factura, `1fr 15rem 1fr`), y un par por renglón entre reglas: la línea (número y descripción a 600; en chico tenue su SKU, lo que sigue pedido con su precio, lo recibido, lo ya facturado y «con estas N · queda N»), el veredicto en chico a 600 en su color (verde éxito, azul información, ámbar aviso) con sus casillas (✓ en verde, ✗ en ámbar, ◐ y — en tenue) y la regla en chico tenue (a quien no ve costos, solo «por SKU»), y el concepto (folio a 600 y descripción; en chico tenue su número, su cantidad y su importe). Los conceptos de una misma línea van uno debajo de otro, con una regla punteada y «misma línea, otro concepto» en lugar de la línea; el empate, el anticipo y el concepto sin desglose, en cursiva tenue y sin casillas. A quien liga, el concepto de una línea sin SKU que se emparejó por otra regla lleva «Tomar <número> como SKU», liga en azul y chica; el que no está en el pedido, la lista de las líneas sin SKU y el botón secundario. Su confirmación sale dentro del mismo par, en una cajita gris con borde regla y esquinas de 6 px: el título a 600, el aviso y Confirmar y Cancelar, los dos secundarios (Ligar sigue siendo el único principal).  Después, «No están en el pedido» con su suma, «Ver las N líneas que no vienen en estas facturas» (liga en azul que despliega en su lugar) y el pie del pedido en chico tenue. A quien no ve costos, que solo empareja por SKU y cantidad (ADR 0034), el resumen cuenta «N sin pareja» en lugar de «N no está en el pedido», el bloque se titula «Sin pareja por SKU ni cantidad», el que despliega dice «Ver las N líneas sin pareja en estas facturas» (o «Ver la línea sin pareja en estas facturas») y cada línea, «sin pareja en esta factura». Por debajo de 64rem la barra desplegada es una hoja: su cuerpo va desde 0.5rem bajo la barra de arriba hasta la barra, que sigue sobre la navegación inferior, y la barra suma un renglón con el resumen. Cada par se apila a todo el ancho, sin la cabecera: la línea, cómo se emparejan y el concepto; nada se recorre de lado. Lo que dice lo pinta el servidor (htmx la pide al marcar); el navegador no calcula nada. Es la excepción de la ventana baja: ahí sigue flotando, fija al pie y con su sombra, porque las facturas se recorren debajo de ella mientras se compara.

### Chips
- **Etiqueta de estado:** punto de 7 px y texto chico 550, sin caja, en todas partes: azul en curso, verde hecho (cerrado con texto tenue), ámbar espera (con texto ámbar), gris fuera de juego; cancelado y rechazado llevan el punto hueco. Solo junto al título del registro se encierra en una pastilla de hoja blanca con borde regla fuerte.
- **Pasos (control segmentado):** el selector de pocos valores de la app (los atajos del avance, semanas del programa, elección en masa); ya no es la única forma de capturar el avance, que se elige con el valor del avance (Inputs): piezas pegadas con reglas de 1 px compartidas y esquinas de 6 px solo en los extremos, texto 550 sobre hoja blanca con borde regla fuerte; la elegida en velo azul con borde y texto azul CIMA a 650, encima de sus vecinas. 44 px de alto en el celular y con el dedo; con ratón, 36 px en el escritorio y 32 px dentro de la rejilla del programa. Foco con el anillo azul de 2 px.
- **Cuenta:** cifra en pastilla tinta sobre hoja en la navegación inferior; en el menú es solo la cifra en chico tenue.
- **Aviso sin leer:** en la lista de avisos, el nuevo lleva velo azul, punto azul de 7 px y el texto a 600. Eso solo se ve: junto a su botón va «Sin leer» en texto oculto (`solo-lector`), que el botón toma como descripción, y la cifra junto al título se calla para decir en su lugar «N sin leer».

### Cards / Containers
- **Panel:** el contenedor del trabajo en el escritorio: hoja blanca, borde regla, esquinas de 10 px, sombra de panel.
- **Propiedades:** etiqueta y valor en renglones de 1 px, etiqueta tenue a la izquierda en chico, valor tabular a la derecha; el total en 1.0625rem a 650. Esquinas de 6 px. Un valor largo que no es cifra (la empresa del contrato) se parte, y ahí las dos columnas miden lo mismo, para que la etiqueta no quede a una palabra por renglón.
- **Sumas de la lista** (Pagos): cuánto hay en cada proximidad, con su punto y su nombre, y el total al final a 650: en una fila de columnas separadas por reglas desde 40rem y, en el celular, un renglón cada una.
- **Espera:** banda de velo ámbar con línea ámbar, icono ámbar, quién debe actuar en negritas y la acción a la derecha. La del pedido por autorizar lleva además, bajo su texto, una caja de propiedades con el motivo y lo que rebasa el umbral, y debajo la lista de señales, cada una a 0.625rem de lo de arriba.
- **Mensajes:** banda de 6 px con velo del estado (verde, rojo, ámbar, azul) y su icono: la palomita en círculo del éxito, el «!» en círculo del error, el triángulo de la advertencia y la «i» en círculo del aviso informativo, que no es éxito ni error.
- **Ventana emergente:** una acción con motivo, o una que no se deshace y se confirma, que se abre sobre la pantalla (`popover`: cerrar con faltante, cambiar o cancelar un renglón, juntar conceptos o quitar una partida de la rama, rechazar lo que espera autorización, descartar, cerrar el saldo inicial con lotes por guardar) o la pregunta antes de dejar algo escrito sin registrar (irse a otra partida desde la salida): hoja blanca con borde regla, esquinas de 10 px, sombra de flota y relleno de 1.25rem, de 28rem a lo más; su título, un `h2` a 1rem. Se anuncia como diálogo con el nombre de ese título (`role="dialog"` y `aria-labelledby`); la que se repite por renglón (requisición, bolsa, ajustes, cambios al contrato, juntar y quitar en la rama) lleva además `aria-describedby` a la línea que dice de cuál. Al abrirse, el foco cae en su primer campo o, si no pide nada, en «Volver» (`autofocus`, sin JavaScript): se escribe el motivo sin tocar el campo, y Enter no confirma lo que se borra.
- **Alcance del título:** en las pantallas que son de toda la obra (compras, almacén, nómina, reporte de costo), si la obra trae vivienda y urbanización, una línea bajo el `h1` y antes de sus metadatos: chico a 500 en tinta tenue, sin caja ni icono. Con un solo tipo no sale.
- **Encabezado de tipo:** donde las secciones de varios presupuestos se agrupan por tipo (los pasos de elegir partida, el alcance de un contrato), cada tipo abre con un `h2` del mismo tamaño y peso que los de sus presupuestos, separado de lo anterior por una regla fuerte de 1 px con 1rem de aire arriba. El envoltorio guarda entre sus secciones el ritmo del panel (1.25rem en el celular, 1.5rem en el escritorio), así que con un solo tipo, sin encabezado, no se nota.
- **Entrada:** la pantalla de entrar no lleva barra: sobre el cromo, centrados en una columna de 23rem, el sello «CO» con el nombre, y debajo el formulario en una hoja blanca con borde regla, esquinas de 10 px y sombra de panel; el botón de 44 px.

### Inputs / Fields
- **Style:** hoja blanca, borde regla de control (4.3:1), esquinas de 6 px, relleno 0.375rem 0.625rem, alto igual al botón. Etiqueta arriba a 550. El `select` lleva su propio chevrón SVG, en la tinta tenue de cada tema (`--flecha-select`).
- **Focus:** borde azul CIMA y halo de 3 px del azul foco al 30 %; contorno transparente para alto contraste forzado.
- **Error / Disabled:** borde rojo CIMA; lista de errores en chico 550 rojo texto, y el error general en banda de velo rojo.
- **Opciones como tarjeta:** una elección de pocas opciones en la que cada una necesita decir lo que implica (el tipo de un presupuesto al publicar): radios apilados a 0.5rem, cada uno en su caja de borde regla y esquinas de 6 px con relleno 0.75rem 0.875rem, el nombre a 650 y debajo su explicación en texto de ayuda. La marcada, en velo azul con borde azul CIMA; el foco, con el anillo azul de 2 px en la caja. No sustituye al control segmentado, que es para valores que se explican solos.
- **Valor del avance:** el valor del avance se elige con un solo control: los atajos 0, 25, 50, 75 y 100 en control segmentado, más un campo en cantidad o en %. En cantidad, junto al campo va el total y la unidad de la medida del avance («de 40 M2») y, en vivo, el % que le corresponde, idéntico al que registra el servidor; una partida sin medida solo lleva el campo en %. Es el mismo control en la hoja de avance, en la partida en un lote y en el saldo inicial.
- **Selectores que recargan.** Un selector que solo cambia lo que la pantalla muestra (un filtro, una semana, un lote, «Agrupar por») se envía solo al cambiar y no lleva botón; en la página nueva el foco regresa a él. Lo que escribe en la base siempre lleva su botón. Un formulario con texto o fecha conserva su «Ver». Cambiar un selector no borra lo capturado en la pantalla: se conserva o, si no se puede mostrar, la pantalla pregunta antes. Hay dos excepciones, y su formulario lleva `data-no-recordar`: lo marcado para el registro que la pantalla muestra (las facturas marcadas para el pedido elegido), que se suelta si el selector puede abrir otro, y lo escrito en una búsqueda que aún no se envía (la búsqueda por folio de «Ligadas» y «No son de pedido», al cambiar de proveedor), que se pierde porque la lista no lo sigue. Una captura que volvió con su error trae lo que se mandó y lleva `data-trae-lo-mandado`: cambiar un selector conserva todo eso, aunque no se haya tocado. Lo conservado sigue tras un rechazo: si la captura vuelve otra vez con su error, lo que su último envío no llevó (lo que esa página no muestra) sigue del anterior, y lo que llevó gana. Se olvida como siempre: al guardar, al salir de la pantalla, al abrirla otra vez, al recargarla y con «Atrás».

### Navigation
- **Riel (escritorio):** 240 px en el cromo. Marca con sello azul «CO» arriba; Pendientes y Avisos (de todas las obras) con su cuenta neutra; regla y el nombre de la obra en chico tenue; los módulos de la obra como grupos plegables con icono y chevrón que gira 90° en 160 ms; las ligas de un grupo cuelgan de una regla vertical tipo árbol. Una liga puede ser un submenú («Ver presupuesto», con un presupuesto por liga): otro plegable dentro del grupo, sin icono, con su chevrón y su propia regla del árbol, sangrado 0.875rem; es el único tercer nivel y abrirlo no cierra el grupo. La cuenta del usuario al pie.
- **Estados:** liga en tinta tenue 500; hover sobre cromo hover; la actual en hoja blanca con contorno regla y sombra de botón, texto tinta 600 e icono azul. El grupo que contiene la pantalla actual pinta su icono de azul.
- **Celular:** navegación inferior con icono de 22 px y texto de 12 px; la actual en azul con una raya de 2 px arriba. «Menú» abre la misma navegación como hoja desde abajo.
- **Nombres:** cada navegación se anuncia con el suyo (`aria-label`): el riel es «Principal»; la navegación inferior, «Accesos»; la hoja del menú, que es un `nav` y no un grupo suelto, «Menú».
- **Índice de la obra:** la portada de una obra lista sus módulos como renglones entre reglas: el nombre del módulo a 600 y sus pantallas como ligas del alto táctil (`--tactil`) a 500, sin subrayado hasta el puntero; desde 48rem el nombre ocupa una columna de 9.5rem a la izquierda.

### Tabla densa (componente distintivo)
Cabecera pegajosa en hoja alterna con texto chico 550 tenue; celdas de 0.5rem × 0.75rem (1rem en las orillas del escritorio) separadas por reglas de 1 px; hover a hoja hover. En la tabla ligada el folio cubre todo el renglón con su liga y el foco dibuja un contorno azul de 2 px dentro del renglón. El renglón por autorizar o vencido se tiñe de ámbar; el cancelado se apaga a tenue. Columnas numéricas a la derecha y tabulares. Cada celda va en una línea, salvo donde la tabla se aprieta para caber en una laptop (ver Layout, el piso de escritorio) y en la lista «Por pedir» de Cotizaciones donde es tabla (desde 40rem): la descripción y cada oferta se parten dentro de su celda, con 0.375rem de aire entre una oferta y la siguiente, y la clave, el folio y la cantidad siguen en una línea.

Variantes del mismo componente, no componentes aparte:
- **Tabla de captura** (insumos del almacén; recibir y devolver un pedido): en el escritorio, tabla densa con el campo en su celda y su etiqueta oculta. En el celular cada renglón es un bloque sin caja entre reglas: el insumo a 600 y su cifra a 650 arriba, debajo cada dato en chico con su rótulo tenue y el campo a todo el ancho con su etiqueta visible. La de recibir y devolver se apila por el ancho de su caja, no por el de la ventana: es tabla densa, con «Máx» junto a su campo y la casilla «Llegó directo al frente» debajo, donde su caja mide 40rem o más, y se apila, dentro de su caja, donde mide menos. Recibir lleva el lado de la hoja a la derecha desde 64rem, así que se apila también en el escritorio angosto (a 1024 px) y vuelve a ser tabla desde unos 78rem de ventana (a 1280 y a 1440 px). En recibir y devolver cada renglón es un insumo del pedido (spec #667); en recibir, junto al nombre del insumo va su SKU del proveedor si lo lleva (spec #86), como en la pantalla de una recepción, y bajo el nombre del insumo va su detalle plegable «Por lote y partida», en chico y tenue, con lo pedido, lo recibido y lo que falta de cada lote, y la casilla «Llegó directo al frente» sale solo si al insumo le queda algo por recibir. La de precios de una cotización (Capturar cotización y «Corregir») también se acomoda por el ancho de su caja: es tabla con el precio y su unidad en una línea donde su caja mide 64rem o más, tabla con la unidad bajo el precio donde mide de 54 a 64rem, y se apila como en el celular donde mide menos, con la clave en una línea y el campo y el selector a todo el ancho (también entre 40 y 64rem de ventana y en la tablet). Los dos cortes salen de lo más ancho que mide la tabla: con la clave más ancha del catálogo real (16 letras) y la opción «1 kilogramo = 0.02 bulto», 995 px en línea y 836 con la unidad bajo el precio. «Corregir» es una captura entera (`accion--captura`), no una acción con motivo: no lleva el tope de 32rem y toma el ancho de la columna de la hoja, así que junto al lado se apila a 1280, a 1366 y a 1440 px, vuelve a ser tabla desde 1536 y lleva la unidad junto al precio a 1920; Capturar cotización, sin lado, lleva la unidad bajo el precio a 1280 y a 1300 px y en línea desde 1366. La de la solicitud de cotización se apila, como la del almacén, por el ancho de la ventana: en el escritorio es tabla, con la casilla y el insumo (y en tenue lo por pedir) a la izquierda y, a la derecha, la cantidad con su unidad en una línea: en un insumo, el campo, «Unidad», el selector y «Otra unidad…»; en un artículo de la bolsa, el campo y su unidad. En el celular la etiqueta «Cantidad» va sobre el campo, el campo a todo el ancho (también el de la bolsa) y bajo él «Unidad» con el selector y, bajo ella, «Otra unidad…»; ahí el selector no pasa de su renglón, y una opción más larga se corta. Un error de la unidad va antes del campo, a todo lo ancho de la cantidad con su unidad.
- **Tabla de pendientes** (inicio y portada de la obra): qué es con su folio y obra, el asunto, una línea de vida corta (las firmas hechas y, en ámbar con su punto, la que le toca a quien mira), la cifra y la acción; todo el renglón abre el pendiente. En el celular, qué y cifra arriba, el asunto, y abajo las firmas y la acción al pulgar.
- **Rejilla del programa:** partidas por semanas; en el escritorio la partida queda fija a la izquierda y cada semana es una columna con regla vertical, con su control segmentado al capturar; los grupos de ubicación son bandas de hoja alterna. Por debajo de 64rem cada partida se apila: nombre y avance arriba y una línea por semana con su rótulo de 3rem.
- **Rejilla de captura** (la hoja de avance de un lote o de un presupuesto sin lotes): en el escritorio, tabla densa con las columnas, en orden, Partida, Unidad, Total, Llevaba, Hoy, Nuevo % y Δ. Arriba, el interruptor «Capturar en: Cantidad | %» (control segmentado) y la acción en bloque; Enter o ↓ pasan al «Hoy» del siguiente renglón capturable (↑, al anterior) sin mandar el formulario. No lleva el tope de 80 % de las tablas largas: se recorre con la página, para que el panel pegado al pie no tape renglones de una caja que se desplaza aparte.
  - El interruptor elige qué se escribe en «Hoy» de las partidas con medida; las demás van siempre en %. Lo ya escrito se queda como se escribió: cambiar de modo no cambia lo que se va a registrar. Al escribir, «Nuevo %» y «Δ» (con su signo: +20, −25) dicen lo que guardará el servidor; un valor que deja el mismo % dice «sigue en 75 %: no hay cambio que registrar», y la cantidad que pasa del total y sube el %, la etiqueta «más de lo presupuestado».
  - El campo «Hoy» empieza vacío, y vacío quiere decir sin cambio: una partida en 33 % de 51.80 M3 que no se toca no se registra. Si el campo trajera 17.09 (33 % de 51.80 es 17.094), daría 32 % y bajaría.
  - Total y Llevaba se pintan con el formato común de cantidades y con los decimales que traen: escribir el Total, 51.80, da 100 %.
  - «Llevaba» se ve de tres maneras: la cantidad de la última captura, si su total y su unidad son los vigentes («18 de 40 M2 · 45 %»); si el total o la unidad cambió, el % por el total vigente, marcado como derivado (con el total en 36, 45 % de 36 = 16.2; 18.5 M2 con la unidad cambiada a ML, 46 % de 40 = 18.4); sin medida, solo el %.
  - Casillas por renglón y por grupo, con la acción en bloque «Completas» y «a … %», que solo sube y avisa antes cuántas de las marcadas dejaría igual o bajaría. «Completas» deja 40 de 40 M2 en una partida con medida y 100 % en una sin medida. N1 con partidas en 30, 50 y 80 % puesto «a 50 %» sube solo la de 30: avisa que 1 queda igual y que 1 bajaría, y esa se queda en 80.
  - Los grupos por etiqueta (PB, N1, …) son encabezados de la rejilla con el % del grupo y cuántas partidas tiene; quien tiene «Ver costos e importes» ve además su importe, y quien no, el % y la cuenta sin el importe.
  - El panel «Registrar avance (N)», con el resumen en vivo: con una partida que sube de 45 a 50, otra de 40 a 46, otra que baja de 75 a 60 y una cuarta vacía, dice «3 cambian · 1 baja, pide motivo». Se pega al pie con sombra de flota; en la ventana baja (el piso de 1280 × 600) sigue la regla de la barra de envío: queda al final del formulario, sin sombra, y se alcanza bajando la página. El motivo y las fotos van plegados y se abren solos cuando faltan al registrar; el renglón enfocado nunca queda bajo el panel. La casilla de cada renglón y la de cada grupo, cada opción del interruptor y «Registrar avance» miden `--tactil`: 44 px con el dedo.
  - Sin «Capturar avance», la rejilla sale en solo lectura, sin campos, casillas ni panel; con ese permiso salen. Sin «Completar la ficha de los lotes…», el saldo inicial también sale en solo lectura.
  - **En el celular**, una lista de una línea por partida, con el nombre abreviado, «Llevaba X de Y» y su %: «Llevaba 18 de 40 · 45 %»; una partida sin medida muestra solo su %. Al tocar una partida se abre un panel inferior con los atajos, el campo con su rótulo a la vista («Cantidad acumulada hecha, en M2», nunca la de hoy) y «Siguiente partida ›», con la forma de la hoja del menú: esquinas de 14 px solo arriba, sombra de flota y el mismo velo de fondo; es modal, y el tabulador da la vuelta dentro de él sin llegar a la página de atrás; el teclado no se abre hasta tocar el campo, y los atajos quedan por encima del teclado. Los controles del panel miden al menos 44 px de alto a 390 px de ancho, y la página no se desplaza de lado. También en el celular se pone un grupo «completo» o a un %, con la misma regla de solo subir: «Seleccionar varias» enseña las casillas, y la acción se aplica sin confirmar y dice cuántas se quedaron como iban. El resumen y «Registrar avance (N)» van fijos al pie, arriba de la navegación inferior; el motivo y las fotos se pliegan tras «Motivo y fotos» y se abren solos si el envío los pide. Sin JavaScript, la lista enseña el campo «Hoy» de cada partida y el formulario se manda igual.
  - **Nombre abreviado de la hoja:** el agrupador va como subtítulo tenue y lo propio en tipo oración, a una o dos líneas, con el nombre completo a la mano. «MURO N1» con «CONCRETO PREMEZCLADO F´C=250 KG/CM2 TMA 3/4"» lleva el subtítulo «MURO N1» y «Concreto premezclado F´C=250 KG/CM2 TMA 3/4"». Las siglas y especificaciones no cambian: F´C, TMA, KG/CM2 y HIT-RE 500 («ANCLAJE CON HIT-RE 500» → «Anclaje con HIT-RE 500»). Un nombre corto puesto por control de obra («MURO N1 › Fierro») se usa tal cual, sin pasar a tipo oración.
- **Estado de cuenta** (cobro): una fila por estimación con importe, descuentos y líquido (separado por una regla vertical), encabezados partidos en dos líneas y el acumulado al pie entre reglas fuertes a 650. En el celular cada estimación es un bloque de renglones «concepto … cifra» entre reglas, como un estado de cuenta impreso.
- **Lista con detalle** (la bandeja de facturas): para despachar una colección registro por registro sin salir de ella. A la izquierda, una lista entre reglas de 1 px en hoja blanca con borde regla: cada renglón es una liga de dos líneas (proveedor y monto tabular a 600 arriba; folio y fecha en chico tenue abajo); la elegida en velo azul con una raya azul de 2 px a la izquierda (`aria-current`). A la derecha, el detalle de la elegida: propiedades, conceptos y acciones. Desde 64rem la rejilla es `20rem 1fr` con 1.5rem de separación y la lista es pegajosa a 4rem, con su propio desplazamiento; por debajo, la lista va primero, de orilla a orilla, y el detalle debajo (`#detalle`). La que va en páginas («Ligadas», «No son de pedido») lleva su pie de páginas bajo la lista, dentro de la misma columna: desde 64rem, el pie queda a la vista mientras la lista se desplaza. Es la excepción a «el renglón completo abre el registro»: el renglón no abre otra pantalla, elige el que se ve al lado. Los conceptos de una factura por ligar se acomodan por el ancho de su columna: tabla de cinco columnas donde mide 48rem o más, y apilados donde mide menos, cada uno con su descripción y su importe arriba y, debajo, su cantidad, su valor unitario y su número de identificación. En «Pedidos por facturar», el pedido elegido lleva debajo de su encabezado lo que tiene el pedido (cada línea: número y descripción a 550, y en chico tenue su SKU, lo que sigue pedido con su precio, lo recibido, lo ya facturado y lo que queda) junto a las facturas por ligar: desde 64rem lado a lado (`0.9fr 1.1fr`), con lo que tiene el pedido pegajoso a 4rem y su propio desplazamiento, abierto y sin plegarse; por debajo, plegado arriba de las facturas, «Lo que tiene el pedido (N líneas)», que se despliega al tocarlo. La requisición, leída por insumo, es otra lista con detalle: cada insumo con su descripción y su total a 600 arriba, su clave y en cuántos lotes y partidas está abajo; a la derecha, los lotes del elegido (el renglón completo elige el lote, del alto de un control) y debajo sus partidas. Como su detalle lleva dos tablas, desde 64rem la rejilla es `2fr 3fr` (la del prototipo de la spec #621) y la lista no es pegajosa; por debajo, sin insumo elegido sale la lista y, al tocar uno, su detalle, con «Insumos» de vuelta. Enviada, cada insumo lleva una tercera línea, «N de M por pedir» (chico a 550), la tabla de lotes una columna «Estado» con cuántos renglones hay en cada uno («1 por pedir · 2 cancelados», sin apagar el lote), y con un lote elegido cada renglón trae su estado y, a la derecha, el botón de texto que le toca («Rechazar», «Cancelar renglón»), cuya ventana parte sus líneas aunque su celda no lo haga. Esa tabla se acomoda por el ancho de su caja: en cuatro columnas donde mide 32rem o más (a 1920 px), y apilada donde mide menos (el celular, y junto al lado de la hoja a 1280, 1366 y 1440 px): la partida y lo que dice a la izquierda; a la derecha, uno debajo del otro, su cantidad, su estado y su botón. El pedido, también por insumo (spec #667), la usa de solo lectura: cada insumo de la lista con lo pedido, lo recibido y lo devuelto, y a la derecha el detalle de todos sus insumos a la vez, uno tras otro; por debajo de 64rem, la lista arriba y los detalles abajo. Como en la requisición (spec #745), el encabezado de cada insumo dice junto a su nombre los folios de sus requisiciones, en chico tenue; cada uno liga a la suya para quien abre esa requisición, y a los demás les sale como texto, como el de la bolsa (spec #753). Después de los folios va el SKU del proveedor, si lo lleva («SKU VAR-38», spec #86), que se parte donde haga falta antes que ensanchar la pantalla del celular y, para quien edita pedidos en un pedido por autorizar, emitido o cerrado, «Corregir SKU» («Agregar SKU» si no lleva): un botón secundario, porque sale en cada insumo, que abre su campo con «Guardar SKU». Debajo van dos tablas: la de lotes («Todos los lotes» y cada lote, con lo pedido, lo recibido y lo devuelto, lo recibido en verde o ámbar texto, completo o corto, como en la de partidas) y la de partidas, agrupada por lote con su banda, una partida de control en un lote por renglón aunque venga de varias requisiciones. Abre en «Todos los lotes»; tocar un lote deja solo sus partidas, sin recargar, y el encabezado de la tabla dice «Partida · {lote}», que se parte en dos líneas antes que llevar la tabla más allá del celular. El pedido nuevo la usa para capturar: cada insumo de la lista con lo que suman sus partidas y, para quien ve costos, su precio y su importe; su detalle lleva los folios junto al nombre, el IVA del insumo, «Quitar del pedido», el SKU del proveedor (un campo con su etiqueta arriba, que abre con el recordado de ese proveedor para el insumo en su unidad), el total del insumo con su «Máx» (y, si viene de más de una requisición, una línea tenue: primero se surte la más antigua), la tabla de lotes («Lote | Cantidad | Por pedir», de solo lectura, que sigue lo escrito) y la de partidas, con un campo por partida de control en un lote; el lote se elige como en el pedido creado. Sin JavaScript se ven todos los detalles, uno tras otro con 2rem entre ellos; con él, uno a la vez y, por debajo de 64rem, la lista o el detalle, como la requisición. Su total con IVA va en la barra de envío, para que se vea con el detalle abierto en el celular, y junto a él la casilla del ajuste de IVA de todo el pedido.

### Línea de vida (componente distintivo)
Los pasos de un registro (armó, autoriza, emitió, recibe, cerró) en una columna con punto de 10 px y regla vertical de 1.5 px: verde lo firmado con quién y cuándo, punto hueco ámbar y nombre en ámbar el paso que espera, punto hueco gris el que sigue sin dueño. El paso recién firmado anima de ámbar a verde en 700 ms.

## Do's and Don'ts

### Do:
- **Do** poner cada colección de registros en una tabla densa con folio, estado y monto alineados, y ligar el renglón completo.
- **Do** usar el azul CIMA solo para acción, liga, selección y foco; un solo botón principal por pantalla.
- **Do** decir el estado con punto y texto, sin caja; solo junto al título del registro lleva su contorno neutro.
- **Do** leer siempre los tokens semánticos (`--primary`, `--surface`, `--text-muted`, `--border-control`) para que el oscuro automático funcione.
- **Do** usar cifras tabulares y alineación a la derecha en montos, cantidades y fechas.
- **Do** mantener 44 px de objetivo táctil y 16 px en los campos en el celular y donde el puntero es el dedo: la altura de un control sale de `--tactil` o `--control`, no de una cifra fija.
- **Do** subir la jerarquía con peso (500, 550, 600, 650) antes que con tamaño.
- **Do** elegir entre pocos valores con el control segmentado de pasos, el mismo en toda la app; el avance se captura con el valor del avance (atajos más campo en cantidad o en %).
- **Do** volver renglones rotulados de orilla a orilla las tablas de captura en el celular, sin desplazamiento de lado.

### Don't:
- **Don't** apilar tarjetas para listas nuevas: la tabla es la pantalla.
- **Don't** usar insignias rellenas de color para el estado, ni encerrarlo en pastilla fuera del título del registro.
- **Don't** usar etiquetas en mayúsculas con tracking.
- **Don't** usar el verde CIMA (#79B34F) para texto ni como fondo de texto blanco.
- **Don't** usar el neutro 500 para texto.
- **Don't** dar sombra de flota a contenedores que no flotan.
- **Don't** traer fuentes o recursos de terceros: Inter se sirve desde `static/fonts` (la CSP es `self`).
