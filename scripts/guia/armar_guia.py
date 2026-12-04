"""Arma la guía visual para dirección a partir de las capturas de `capturas.py`.

    uv run python scripts/guia/armar_guia.py

Compone cada pantalla (escritorio y celular lado a lado, con marco de navegador y de teléfono)
en `docs/guia/imagenes/`, escribe `docs/guia/guia.json` y construye:

- `docs/guia/Guia_Control_de_Obra.html`: la guía interactiva (árbol de flujos, ← → para avanzar).
- `docs/guia/Guia_Control_de_Obra_impresion.html`: todo en una sola página, para PDF o Word.

Los textos de cada paso viven aquí; las cifras que citan son las de la demo sembrada.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

RAIZ = Path(__file__).resolve().parents[2]
GUIA = RAIZ / "docs" / "guia"
CAPTURAS = GUIA / "capturas"
IMAGENES = GUIA / "imagenes"

FONDO = (221, 225, 230)
# El artifact admite 16 MB: `regenerar.py` baja la calidad si la guía los pasa.
CALIDAD_JPEG = int(os.environ.get("GUIA_CALIDAD_JPEG", "70"))
ANCHO_ESCRITORIO = 1500
ANCHO_CELULAR = 470


# ---------------------------------------------------------------------------------------------
# Composición de imágenes
# ---------------------------------------------------------------------------------------------


def _sombra(lienzo, caja, radio, desenfoque=18, alfa=70):
    capa = Image.new("RGBA", lienzo.size, (0, 0, 0, 0))
    x0, y0, x1, y1 = caja
    ImageDraw.Draw(capa).rounded_rectangle(
        (x0, y0 + 10, x1, y1 + 10), radio, fill=(20, 30, 40, alfa)
    )
    lienzo.alpha_composite(capa.filter(ImageFilter.GaussianBlur(desenfoque)))


def navegador(ruta: Path) -> Image.Image:
    """La captura de escritorio con una barra de navegador encima."""
    im = Image.open(ruta).convert("RGB")
    im = im.resize(
        (ANCHO_ESCRITORIO, round(im.height * ANCHO_ESCRITORIO / im.width)), Image.LANCZOS
    )
    barra = 38
    marco = Image.new("RGBA", (im.width, im.height + barra), (0, 0, 0, 0))
    d = ImageDraw.Draw(marco)
    d.rounded_rectangle((0, 0, im.width, im.height + barra), 12, fill=(246, 247, 249))
    for i, color in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
        d.ellipse((16 + 20 * i, 13, 28 + 20 * i, 25), fill=color)
    d.rounded_rectangle((110, 8, 700, 30), 7, fill=(229, 232, 236))
    marco.paste(im, (0, barra))
    mascara = Image.new("L", marco.size, 0)
    ImageDraw.Draw(mascara).rounded_rectangle((0, 0, *marco.size), 12, fill=255)
    marco.putalpha(mascara)
    return marco


def telefono(ruta: Path) -> Image.Image:
    """La captura de celular dentro de un marco de teléfono."""
    im = Image.open(ruta).convert("RGB")
    im = im.resize((ANCHO_CELULAR, round(im.height * ANCHO_CELULAR / im.width)), Image.LANCZOS)
    bisel, radio = 14, 54
    marco = Image.new("RGBA", (im.width + 2 * bisel, im.height + 2 * bisel), (0, 0, 0, 0))
    ImageDraw.Draw(marco).rounded_rectangle((0, 0, *marco.size), radio, fill=(24, 26, 30))
    mascara = Image.new("L", im.size, 0)
    ImageDraw.Draw(mascara).rounded_rectangle((0, 0, *im.size), radio - bisel, fill=255)
    marco.paste(im, (bisel, bisel), mascara)
    return marco


def documento(ruta: Path) -> Image.Image:
    im = Image.open(ruta).convert("RGB")
    ancho = 1100
    return im.resize((ancho, round(im.height * ancho / im.width)), Image.LANCZOS).convert("RGBA")


def componer(piezas: list[Image.Image], destino: Path, *, margen=56, hueco=56):
    alto = max(p.height for p in piezas) + 2 * margen
    ancho = sum(p.width for p in piezas) + hueco * (len(piezas) - 1) + 2 * margen
    ancho = max(ancho, 1100)
    lienzo = Image.new("RGBA", (ancho, alto), (*FONDO, 255))
    x = (ancho - (sum(p.width for p in piezas) + hueco * (len(piezas) - 1))) // 2
    for pieza in piezas:
        caja = (x, margen, x + pieza.width, margen + pieza.height)
        _sombra(lienzo, caja, 40)
        lienzo.alpha_composite(pieza, (x, margen))
        x += pieza.width + hueco
    destino.parent.mkdir(parents=True, exist_ok=True)
    lienzo.convert("RGB").save(
        destino, "JPEG", quality=CALIDAD_JPEG, optimize=True, progressive=True
    )


def imagen(flujo: str, clave: str, solo: str | None = None) -> str:
    """Compone la pantalla (todas sus versiones, o solo `solo`) y devuelve su nombre."""
    archivos = INDICE[(flujo, clave)]["archivos"]
    piezas = []
    if "escritorio" in archivos and solo in (None, "escritorio"):
        piezas.append(navegador(CAPTURAS / archivos["escritorio"]))
    if "celular" in archivos and solo in (None, "celular"):
        piezas.append(telefono(CAPTURAS / archivos["celular"]))
    if "documento" in archivos:
        piezas.append(documento(CAPTURAS / archivos["documento"]))
    nombre = f"{flujo}-{clave}" + (f"-{solo}" if solo else "")
    componer(piezas, IMAGENES / f"{nombre}.jpg")
    return nombre


def telefonos(nombre: str, *pantallas: tuple[str, str]) -> str:
    """Varias pantallas de celular en fila (los pasos de un asistente)."""
    piezas = [telefono(CAPTURAS / INDICE[p]["archivos"]["celular"]) for p in pantallas]
    componer(piezas, IMAGENES / f"{nombre}.jpg", hueco=48)
    return nombre


# ---------------------------------------------------------------------------------------------
# Diagrama del ciclo (SVG en línea, con los colores del tema)
# ---------------------------------------------------------------------------------------------

CARRILES = [
    ("control", "Control de obra", "#0d7a72"),
    ("residente", "Residente", "#b45309"),
    ("compras", "Compras", "#3f47c4"),
    ("direccion", "Dirección", "#a3266b"),
    ("almacen", "Almacenista", "#2f6f3e"),
    ("conta", "Contabilidad", "#5b5f6b"),
]

# (carril, columna, texto en dos renglones)
CAJAS = {
    "partidas": ("control", 0, ("Elige partidas", "de control")),
    "requisicion": ("residente", 1, ("Requisición a", "partida × lote")),
    "cotiza": ("compras", 2, ("Cotiza y compara", "contra Opus")),
    "pedido": ("compras", 3, ("Emite el pedido", "(PDF con folio)")),
    "autoriza": ("direccion", 3, ("Autoriza lo que", "rebasa el umbral")),
    "recibe": ("almacen", 4, ("Recibe con foto", "de la remisión")),
    "sale": ("almacen", 5, ("Salida a", "partida × lote")),
    "paga": ("conta", 5, ("Pagos y cuadre", "con sus facturas")),
    "avance": ("residente", 6, ("Captura avance", "con foto")),
    "fisico": ("control", 6, ("Avance físico", "por importe")),
}
FLECHAS = [
    ("partidas", "requisicion", ""),
    ("requisicion", "cotiza", ""),
    ("cotiza", "pedido", ""),
    ("pedido", "autoriza", "sobre umbral"),
    ("autoriza", "pedido", ""),
    ("pedido", "recibe", ""),
    ("recibe", "sale", ""),
    ("pedido", "paga", ""),
    ("sale", "avance", ""),
    ("avance", "fisico", ""),
]


def diagrama() -> str:
    x0, ancho_col, alto_carril = 126, 150, 84
    caja_w, caja_h = 140, 58
    columnas = 7
    total_w = x0 + ancho_col * columnas + 10
    total_h = alto_carril * len(CARRILES) + 36
    fila = {c: i for i, (c, _, _) in enumerate(CARRILES)}
    color = {c: col for c, _, col in CARRILES}

    def centro(clave):
        carril, col, _ = CAJAS[clave]
        return x0 + ancho_col * col + ancho_col / 2, 36 + alto_carril * fila[
            carril
        ] + alto_carril / 2

    partes = [
        f'<svg class="ciclo" viewBox="0 0 {total_w} {total_h}" role="img" '
        'aria-label="Ciclo de una compra: de la partida de control al avance">',
        "<defs><marker id='punta' viewBox='0 0 10 10' refX='9' refY='5' markerWidth='7' "
        "markerHeight='7' orient='auto-start-reverse'><path d='M0,0 L10,5 L0,10 z' "
        "class='ci-punta'/></marker></defs>",
    ]
    etapas = [
        "Presupuesto",
        "Requisición",
        "Cotización",
        "Pedido",
        "Recepción",
        "Salida y pago",
        "Avance",
    ]
    for i, etapa in enumerate(etapas):
        partes.append(
            f'<text class="ci-etapa" x="{x0 + ancho_col * i + ancho_col / 2}" y="20" '
            f'text-anchor="middle">{etapa}</text>'
        )
    for i, (_, nombre, col) in enumerate(CARRILES):
        y = 36 + alto_carril * i
        partes.append(
            f'<rect class="ci-carril" x="0" y="{y}" width="{total_w}" height="{alto_carril}"/>'
        )
        partes.append(
            f'<rect x="0" y="{y + 8}" width="5" height="{alto_carril - 16}" rx="2" '
            f'style="fill:{col}"/>'
        )
        partes.append(f'<text class="ci-rol" x="16" y="{y + alto_carril / 2 + 5}">{nombre}</text>')
    for origen, destino, texto in FLECHAS:
        (ax, ay), (bx, by) = centro(origen), centro(destino)
        if ax == bx:  # misma columna: vertical, desplazada para que ida y vuelta no se encimen
            dx = -14 if ay < by else 14
            ay += caja_h / 2 if ay < by else -caja_h / 2
            by -= caja_h / 2 if ay < by else -caja_h / 2
            ax += dx
            bx += dx
        else:
            ax += caja_w / 2
            bx -= caja_w / 2
        medio = (ax + bx) / 2
        trazo = (
            f"M{ax},{ay} L{bx},{by}"
            if ax == bx or ay == by
            else f"M{ax},{ay} C{medio},{ay} {medio},{by} {bx},{by}"
        )
        partes.append(f'<path class="ci-flecha" d="{trazo}" marker-end="url(#punta)"/>')
        if texto:
            partes.append(
                f'<text class="ci-nota" x="{ax - 6}" y="{(ay + by) / 2 + 4}" '
                f'text-anchor="end">{texto}</text>'
            )
    for clave, (carril, _, renglones) in CAJAS.items():
        cx, cy = centro(clave)
        partes.append(
            f'<rect class="ci-caja" x="{cx - caja_w / 2}" y="{cy - caja_h / 2}" '
            f'width="{caja_w}" height="{caja_h}" rx="9" '
            f'style="stroke:{color[carril]}"/>'
        )
        for k, renglon in enumerate(renglones):
            partes.append(
                f'<text class="ci-texto" x="{cx}" y="{cy - 4 + 17 * k}" '
                f'text-anchor="middle">{renglon}</text>'
            )
    partes.append("</svg>")
    estilo = (
        "<style>.ciclo{width:100%;height:auto;margin:10px 0 4px;"
        "font-family:var(--font-body,system-ui,sans-serif)}"
        ".ci-carril{fill:var(--panel,#ffffff);stroke:var(--line,#dbe1ea)}"
        ".ci-rol{fill:var(--ink,#161c2b);font-size:12.5px;font-weight:700}"
        ".ci-etapa{fill:var(--muted,#586074);font-size:12px;letter-spacing:.08em;text-transform:uppercase;"
        "font-weight:700}"
        ".ci-caja{fill:var(--bg,#eef1f5);stroke-width:2}"
        ".ci-texto{fill:var(--ink,#161c2b);font-size:13.5px}"
        ".ci-flecha{fill:none;stroke:var(--muted,#586074);stroke-width:1.6}"
        ".ci-punta{fill:var(--muted,#586074)}"
        ".ci-nota{fill:var(--muted,#586074);font-size:12px;font-style:italic}</style>"
    )
    return estilo + "".join(partes)


# ---------------------------------------------------------------------------------------------
# Contenido
# ---------------------------------------------------------------------------------------------

GRUPOS = [
    {"id": "inicio", "label": "Inicio", "sub": "Qué es y cómo se recorre", "color": "#1f6e4a"},
    {
        "id": "presupuesto",
        "label": "1 · Presupuesto",
        "sub": "Control de obra · oficina",
        "color": "#0d7a72",
    },
    {
        "id": "requisicion",
        "label": "2 · Requisición",
        "sub": "Residente · en obra",
        "color": "#b45309",
    },
    {
        "id": "compras",
        "label": "3 · Compras",
        "sub": "Cotizar, comparar y pedir",
        "color": "#3f47c4",
    },
    {"id": "direccion", "label": "4 · Autorizaciones", "sub": "Dirección", "color": "#a3266b"},
    {"id": "almacen", "label": "5 · Almacén", "sub": "Almacenista · en obra", "color": "#2f6f3e"},
    {"id": "pagos", "label": "6 · Pagos", "sub": "Contabilidad", "color": "#5b5f6b"},
    {
        "id": "facturas",
        "label": "7 · Facturas",
        "sub": "Administrador y compras",
        "color": "#be123c",
    },
    {
        "id": "avance",
        "label": "8 · Avance",
        "sub": "Residente y control de obra",
        "color": "#7a5c12",
    },
    {
        "id": "programa",
        "label": "9 · Programa semanal",
        "sub": "Residente y control de obra",
        "color": "#0e7490",
    },
    {
        "id": "contratistas",
        "label": "10 · Contratistas",
        "sub": "Subcontratos y destajos",
        "color": "#9a3412",
    },
    {
        "id": "nomina",
        "label": "11 · Mano de obra propia",
        "sub": "Recursos humanos",
        "color": "#6d28d9",
    },
    {
        "id": "reportes",
        "label": "12 · Reportes de costo",
        "sub": "Costo real contra lo ganado",
        "color": "#86198f",
    },
    {
        "id": "admin",
        "label": "13 · Administración",
        "sub": "Usuarios, roles, avisos",
        "color": "#454b8a",
    },
    {"id": "ref", "label": "Referencia", "sub": "Alcance y siguientes pasos", "color": "#6b7280"},
]

ROLES_TABLA = """
<h3 class='gb-h'>Quién hace qué</h3>
<table class='gb-table'>
<tr><th>Rol</th><th>Dónde trabaja</th><th>Qué hace en la app</th><th>¿Ve montos?</th></tr>
<tr><td><b>Residente</b></td><td>Obra, celular</td><td>Requisita contra partida × lote, pide a
la bolsa, captura avance con foto, programa la semana, propone contratos</td><td>Costos sí; el
monto de la bolsa no</td></tr>
<tr><td><b>Almacenista</b></td><td>Obra, celular</td><td>Recibe pedidos con foto, hace salidas,
traspasos, conteos y solicita ajustes</td><td>No</td></tr>
<tr><td><b>Compras</b></td><td>Oficina, PC</td><td>Cotiza, compara contra Opus, elige proveedor y
emite pedidos; rechaza renglones; liga cada factura a su pedido</td><td>Sí</td></tr>
<tr><td><b>Dirección</b></td><td>Donde sea</td><td>Ve todas las obras; autoriza pedidos sobre el
umbral, ajustes, conteos, contratos y estimaciones de contratistas</td><td>Sí</td></tr>
<tr><td><b>Contabilidad</b></td><td>Oficina, PC</td><td>Registra pagos de cada pedido y de los
contratos con contratistas; revisa el cuadre de cada pedido contra sus facturas</td><td>Sí</td></tr>
<tr><td><b>Control de obra</b></td><td>Oficina, PC</td><td>Elige partidas de control, completa
lotes, programa y captura avance, prepara los contratos con contratistas</td>
<td>Sí</td></tr>
<tr><td><b>Recursos humanos</b></td><td>Oficina, PC</td><td>Da de alta maistros mayores y captura la
nómina semanal de la mano de obra propia</td><td>Solo la nómina</td></tr>
<tr><td><b>Administrador</b></td><td>Oficina, PC</td><td>Da de alta usuarios y roles; publica
las versiones del presupuesto de Opus; revisa las unidades de compra nuevas y autoriza
correcciones de factor; sube las facturas de los proveedores y registra a quien factura sin ser
proveedor</td><td>—</td></tr>
</table>
<p style='font-size:13.5px;color:var(--muted)'>Son los roles de serie. El administrador puede
cambiar qué permite cada uno o crear roles nuevos, y un usuario puede tener roles distintos en obras
distintas. Los contratistas no entran a la app: su avance lo captura la constructora.</p>
"""

AL_REDEDOR = """
<h3 class='gb-h'>Y alrededor de las compras</h3>
<p>Sobre las mismas partidas de control y los mismos lotes la app lleva también: el <b>programa
semanal</b> (qué se espera cada semana, su cumplimiento y los suministros que pide), las
<b>facturas de los proveedores</b> con el cuadre de cada pedido, los
<b>contratos con contratistas</b> con el avance que captura la constructora, la <b>nómina de la
mano de obra propia</b> contra su valor ganado y el <b>reporte de costo</b> contra lo ganado.</p>
"""

USUARIOS_DEMO = """
<h3 class='gb-h'>Los datos de esta guía</h3>
<p>Todas las capturas salen de la app real, corriendo sobre una <b>base de demostración</b> con
datos inventados: dos obras (<i>Residencial Los Fresnos</i>, 8 viviendas, y <i>Villas del
Mezquital</i>, 4), un presupuesto sintético de Opus con 7 partidas de control por vivienda en Los
Fresnos (6 en Villas del Mezquital, que aún no junta sus pisos) y siete semanas de
movimientos, del 1 de septiembre al 20 de octubre de 2026. Proveedores, personas y montos son
ficticios. El umbral de autorización de las dos obras es de <b>$60,000</b>.</p>
<table class='gb-table'>
<tr><th>Usuario demo</th><th>Persona (ficticia)</th><th>Rol</th></tr>
<tr><td><code>residente</code></td>
<td>Héctor Ramírez Galindo</td><td>Residente en Los Fresnos</td></tr>
<tr><td><code>residente2</code></td>
<td>Ana Sofía Treviño Morales</td><td>Residente en Villas del Mezquital</td></tr>
<tr><td><code>almacen</code></td>
<td>Jesús Solís Herrera</td><td>Almacenista en las dos obras</td></tr>
<tr><td><code>compras</code></td>
<td>Mariana Quiñones Leal</td><td>Compras, todas las obras</td></tr>
<tr><td><code>direccion</code></td>
<td>Ricardo Salazar Ortiz</td><td>Dirección, todas las obras</td></tr>
<tr><td><code>contabilidad</code></td><td>Paola Cárdenas Ibarra</td><td>Contabilidad</td></tr>
<tr><td><code>control</code></td><td>Lucía Bermúdez Rivas</td><td>Control de obra</td></tr>
<tr><td><code>recursoshumanos</code></td><td>Gabriela Mendoza Aranda</td>
<td>Recursos humanos</td></tr>
<tr><td><code>administrador</code></td><td>Laura Robledo</td><td>Administrador</td></tr>
</table>
<p style='font-size:13.5px;color:var(--muted)'>Los dos contratistas de la demo (Albañilería
Hermanos Reyes, con el destajo de muros, e Instalaciones Eléctricas Rocha, con el subcontrato
eléctrico) no tienen usuario.</p>
"""


def paginas() -> list[dict]:
    P = []

    def pag(
        grupo,
        pid,
        titulo,
        quien,
        imgs,
        hago,
        veo,
        *,
        paso=1,
        nota="",
        tipo="info",
        cuerpo="",
        icono=None,
        ficha=None,
    ):
        P.append(
            {
                "id": f"{grupo}-{pid}",
                "group": grupo,
                "step": paso,
                "icon": icono or str(sum(1 for p in P if p["group"] == grupo) + 1),
                "title": titulo,
                "crumb": next(g["label"] for g in GRUPOS if g["id"] == grupo),
                "who": quien,
                "evidence": [{"kind": "image", "src": s, "cap": c} for s, c in imgs],
                "do": hago,
                "see": veo,
                **({"note": nota, "note_kind": tipo} if nota else {}),
                **({"body": cuerpo} if cuerpo else {}),
                **({"spec": ficha} if ficha else {}),
            }
        )

    # Inicio -----------------------------------------------------------------------------------
    pag(
        "inicio",
        "que-es",
        "Control de Obra en una página",
        "Para dirección",
        [],
        "Lee el ciclo de abajo de izquierda a derecha: cada caja es una pantalla de la app y cada "
        "carril, el rol que la usa.",
        "Todo lo que se compra, entra, sale o avanza queda ligado a una <b>partida de control</b> "
        "y a un <b>lote</b> del presupuesto de Opus, sin hojas de cálculo paralelas.",
        paso=0,
        icono="◆",
        cuerpo="<h3 class='gb-h'>El ciclo de una compra</h3>"
        + diagrama()
        + AL_REDEDOR
        + ROLES_TABLA,
        nota="El presupuesto se sigue haciendo en <b>Opus</b>. La app lo recibe en un solo "
        "sentido, como versiones que no se editan: nunca lo modifica.",
        tipo="tip",
    )
    pag(
        "inicio",
        "entrar",
        "Entrar",
        "Cualquier usuario",
        [(imagen("acceso", "entrar"), "La misma pantalla en la PC y en el celular")],
        "Escribe tu usuario y contraseña.",
        "Tus <b>Pendientes</b>: solo lo que espera tu acción, en todas tus obras.",
        paso=0,
        icono="→",
        nota="No hay correo. El administrador da de alta a cada persona y es el único que "
        "restablece contraseñas. Los avisos llegan dentro de la app.",
    )
    pag(
        "inicio",
        "datos",
        "Cómo leer esta guía",
        "Para dirección",
        [],
        "Elige un flujo a la izquierda y avanza con <b>Siguiente</b> o con las flechas ← → del "
        "teclado.",
        "En cada paso, quién lo hace (👤), qué hace y qué ve. Cuando la pantalla se usa en obra, "
        "aparece junto a su versión de celular.",
        paso=0,
        icono="i",
        cuerpo=USUARIOS_DEMO,
    )

    # 1. Presupuesto -----------------------------------------------------------------------------
    pag(
        "presupuesto",
        "presupuestos",
        "Presupuestos publicados desde Opus",
        "Administrador",
        [
            (
                imagen("presupuesto", "presupuestos"),
                "Cuenta <code>administrador</code>: «Publicar versión» en cada obra",
            )
        ],
        "El administrador corre el importador de Opus en su equipo y sube el archivo que genera; "
        "la app lo revisa antes de publicarlo.",
        "Cada obra con sus presupuestos. Cada publicación queda como una <b>versión</b> que ya no "
        "se modifica y se puede seguir consultando.",
    )
    pag(
        "presupuesto",
        "revisar",
        "Antes de publicar una versión nueva",
        "Administrador",
        [
            (
                imagen("presupuesto", "revisar"),
                "Versión 2 de Los Fresnos, subida y sin publicar: el piso del Lote 07 quedaría "
                "retirado y el del Lote 08 pierde la planta alta",
            )
        ],
        "Sube el archivo del importador; antes de pulsar <b>Publicar</b> la app dice a qué "
        "presupuesto va y qué cambia.",
        "Cuántos renglones entran y cuántos salen y, si una partida de varios conceptos pierde "
        "conceptos, cuáles y si queda retirada. Lo que queda sin partida pasa a los pendientes de "
        "control de obra.",
        nota="No impide publicar. Al publicar, quien publica ve además lo que la réplica no pudo "
        "hacer en los lotes nuevos: los conceptos que no casaron o que ya eran de otra partida.",
    )
    pag(
        "presupuesto",
        "presupuesto",
        "El presupuesto, tal como llegó",
        "Control de obra",
        [
            (
                imagen("presupuesto", "presupuesto"),
                "Los Fresnos: 8 lotes en el nivel 2 y 56 partidas de control",
            )
        ],
        "Revisa el árbol, los lotes y las versiones.",
        "Si una versión nueva de Opus cambia algo, la app marca qué quedó <b>pendiente</b> o "
        "<b>retirado</b> antes de seguir.",
    )
    pag(
        "presupuesto",
        "partidas",
        "Partidas de control: el eje de todo",
        "Control de obra",
        [(imagen("presupuesto", "partidas"), "Se eligen en la rama modelo (Lote 01)")],
        "Elige en un lote modelo qué agrupadores o conceptos del presupuesto son partidas de "
        "control.",
        "La app las replica en los demás lotes por su posición. Contra ellas se requisita, se "
        "saca material y se captura avance.",
        nota="Elegir 7 partidas en el Lote 01 da 56 partidas de control en Los Fresnos (7 × 8 "
        "lotes).",
        tipo="tip",
    )
    pag(
        "presupuesto",
        "varios-conceptos",
        "Una partida de varios conceptos",
        "Control de obra",
        [
            (
                imagen("presupuesto", "juntar"),
                "Villas del Mezquital: los dos pisos de «Acabados», marcados para juntarse",
            ),
            (
                imagen("presupuesto", "varios-conceptos"),
                "Los Fresnos: «Acabados › Piso cerámico» junta la planta baja y la alta",
            ),
        ],
        "Marca en la rama modelo los conceptos de un mismo agrupador que se ejecutan y se pagan "
        "juntos, toca <b>Juntar</b> y dale un nombre corto.",
        "Una sola partida, «Acabados › Piso cerámico», replicada en los demás lotes. «Acabados» "
        "queda partido: la pintura es otra partida por sí sola. Contra cada una se requisita, se "
        "saca material y se captura avance.",
        nota="Sus conceptos se cambian, o se quita, mientras ni ella ni sus réplicas tengan algo "
        "cargado. La de Los Fresnos ya tiene una requisición: sus conceptos ya no cambian.",
        tipo="tip",
    )
    pag(
        "presupuesto",
        "explosion",
        "Explosión de insumos",
        "Control de obra",
        [
            (
                imagen("presupuesto", "explosion"),
                "Cimentación del Lote 01: lo que trae de cada insumo",
            )
        ],
        "Abre una partida para ver qué insumos y cuánto trae de cada uno.",
        "Es el tope contra el que se comparan las requisiciones y las salidas. La herramienta "
        "menor (en %) forma la <b>bolsa de la obra</b>.",
    )
    pag(
        "presupuesto",
        "lotes",
        "Lotes de la obra",
        "Control de obra",
        [
            (
                imagen("presupuesto", "lotes"),
                "Agrupados por etapa: Etapa 1 (lotes 01 a 06) y Etapa 2 (07 y 08)",
            )
        ],
        "Completa la manzana y la etapa en la ficha de cada lote (clic en el lote).",
        "Sirven para filtrar el avance y los reportes por manzana o etapa.",
    )

    # 2. Requisición -----------------------------------------------------------------------------
    pag(
        "requisicion",
        "pendientes",
        "El residente abre la app",
        "Residente · celular",
        [
            (
                imagen("requisicion", "pendientes"),
                "Cuenta <code>residente</code>: tiene un borrador sin enviar",
            )
        ],
        "Entra desde el celular, en la obra.",
        "Lo que espera su acción y la barra de abajo: Pendientes, Obra, Requis., Bolsa y Menú.",
    )
    pag(
        "requisicion",
        "agregar",
        "Agregar insumos, paso a paso",
        "Residente · celular",
        [
            (
                telefonos(
                    "requisicion-pasos",
                    ("requisicion", "agregar-partida"),
                    ("requisicion", "agregar-lotes"),
                ),
                "Paso 1: ¿para qué partida? · Paso 2: ¿para qué lotes?",
            )
        ],
        "Elige la partida, luego uno o varios lotes y después los insumos con su cantidad.",
        "Si marca varios lotes, la cantidad se reparte según lo que le falta a cada uno.",
    )
    pag(
        "requisicion",
        "otra-unidad",
        "Si falta la unidad: «Otra unidad…»",
        "Residente · celular",
        [
            (
                imagen("requisicion", "otra-unidad"),
                "Varilla: la pieza (1 pza = 6.72 kg) ya la dio de alta Villas del Mezquital",
            )
        ],
        "Al anotar la cantidad, si el insumo se compra en otra unidad, toca <b>Otra unidad…</b>, "
        "búscala en el catálogo o escríbela y anota la equivalencia en el sentido que sepa.",
        "La unidad queda elegida sin perder lo escrito. Se comparte por clave: la ven todas las "
        "obras que tienen ese insumo.",
        nota="Se usa desde que se da de alta. El administrador la revisa después y un factor "
        "equivocado se corrige con su autorización.",
        tipo="tip",
    )
    pag(
        "requisicion",
        "borrador",
        "El borrador antes de enviar",
        "Residente · celular",
        [
            (
                imagen("requisicion", "borrador"),
                "Los renglones van agrupados por la partida y el lote a los que se cargan",
            )
        ],
        "Revisa, quita lo que sobre y toca <b>Enviar a compras</b>.",
        "Al enviar toma folio (R-1, R-2…) y le llega a compras.",
        nota="Si un renglón rebasa lo que queda por requisitar de la partida, la app pide un "
        "<b>motivo</b>. No lo bloquea: avisa a compras y a dirección.",
        tipo="warn",
    )
    pag(
        "requisicion",
        "requisiciones",
        "Sus requisiciones y en qué van",
        "Residente · celular",
        [(imagen("requisicion", "requisiciones"), "R-1 y R-3 atendidas, R-2 parcialmente pedida")],
        "Consulta el estado de lo que pidió.",
        "Enviada → parcialmente pedida → atendida, renglón por renglón.",
    )
    pag(
        "requisicion",
        "enviada",
        "Una requisición enviada",
        "Residente · celular",
        [(imagen("requisicion", "enviada"), "R-2: 12 renglones, cada uno con su estado")],
        "Abre la requisición.",
        "Qué ya se pidió, qué sigue por pedir, qué rebasó con su motivo (el cable) y qué rechazó "
        "compras con su porqué (el piso).",
    )
    pag(
        "requisicion",
        "bolsa",
        "La bolsa de la obra",
        "Residente · celular",
        [
            (
                imagen("requisicion", "bolsa"),
                "Cinco artículos: B-1 y B-2 por pedir, B-3 y B-4 pedidos, B-5 cancelado",
            )
        ],
        "Pide lo que no viene en el presupuesto como insumo: herramienta, equipo de seguridad, "
        "consumibles.",
        "Lo que pidió y su estado. <b>No ve el monto de la bolsa</b>: eso lo ven compras y "
        "dirección.",
    )

    # 3. Compras ---------------------------------------------------------------------------------
    pag(
        "compras",
        "requisiciones",
        "Compras recibe las requisiciones",
        "Compras · PC",
        [
            (
                imagen("compras", "requisiciones"),
                "R-2 vista por compras: «Rechazar» en lo que sigue por pedir; el piso, ya "
                "rechazado con su motivo",
            )
        ],
        "Abre cada requisición que llega de sus obras.",
        "Puede rechazar un renglón con su motivo; al residente le llega el aviso.",
    )
    pag(
        "compras",
        "cotizaciones",
        "Lo por pedir y sus cotizaciones",
        "Compras · PC",
        [
            (
                imagen("compras", "cotizaciones"),
                "Pintura con dos cotizaciones y los artículos de la bolsa sin cotizar",
            )
        ],
        "Captura los precios de cada proveedor, o genera un PDF para pedir cotización.",
        "Cada insumo por pedir con sus cotizaciones y el proveedor elegido.",
    )
    pag(
        "compras",
        "cotizacion",
        "Una cotización con sus condiciones",
        "Compras · PC",
        [(imagen("compras", "cotizacion"), "Precio por cubeta de 19 l; Opus como referencia")],
        "Captura precio, unidad de compra, vigencia, días de entrega, flete y crédito.",
        "La app convierte la unidad del proveedor (cubeta, rollo, tonelada) a la de Opus.",
    )
    pag(
        "compras",
        "unidades",
        "Las unidades de compra de un insumo",
        "Compras · PC",
        [
            (
                imagen("compras", "unidades"),
                "Varilla en Los Fresnos: la pieza la dio de alta Villas del Mezquital",
            )
        ],
        "Consulta las unidades de una clave; si un factor está mal, propone el correcto con su "
        "motivo.",
        "Cada unidad con su equivalencia y su historial: quién la dio de alta, desde qué obra y "
        "cuándo. Las comparten todas las obras con la misma clave.",
        nota="Una corrección no cambia nada hasta que el administrador la autoriza: mientras, vale "
        "el factor actual.",
    )
    pag(
        "compras",
        "comparativo",
        "Comparativo contra Opus",
        "Compras · PC",
        [
            (
                imagen("compras", "comparativo"),
                "Pinturas Victoria &minus;8.7 % contra Opus; Ferretería &minus;3.3 %",
            )
        ],
        "Compara precios y condiciones y elige proveedor.",
        "Cada oferta contra el costo de Opus en %, el importe de lo por pedir y las condiciones.",
    )
    pag(
        "compras",
        "pedidos",
        "Los pedidos de la obra",
        "Compras · PC",
        [
            (
                imagen("compras", "pedidos"),
                "Uno por autorizar (sin folio) y seis emitidos o cerrados",
            )
        ],
        "Arma el pedido de un proveedor con todo lo que tiene elegido.",
        "Bajo el umbral se emite de una vez con folio (CIMA-1…). Sobre el umbral espera a "
        "dirección.",
    )
    pag(
        "compras",
        "pedido",
        "Un pedido emitido",
        "Compras · PC",
        [
            (
                imagen("compras", "pedido"),
                "CIMA-3: cada renglón ligado a su requisición, partida y lote",
            )
        ],
        "Descarga el PDF para mandarlo al proveedor.",
        "Lo pedido, lo recibido, el saldo por pagar y sus recepciones. Si no llega todo, se "
        "<b>cierra con faltante</b> y lo que faltó regresa a por pedir.",
    )
    pag(
        "compras",
        "pdf",
        "El PDF que recibe el proveedor",
        "Compras · PC",
        [(imagen("compras", "pedido-pdf"), "Generado por la app, a nombre de la empresa")],
        "Lo manda al proveedor.",
        "Folio, obra, renglones con su origen, IVA y total.",
        nota="Pendiente en la app: el logo de la empresa en el PDF.",
        tipo="info",
    )

    # 4. Dirección -------------------------------------------------------------------------------
    pag(
        "direccion",
        "pendientes",
        "Todo lo que espera su visto bueno",
        "Dirección",
        [
            (
                imagen("direccion", "pendientes"),
                "Cuenta <code>direccion</code>: un pedido, un ajuste, un conteo y tres de "
                "contratistas (un contrato, un cambio y una estimación)",
            )
        ],
        "Abre la app en la PC o en el celular.",
        "Una tabla con qué es, quién lo pidió, a quién le toca y cuánto es; todo el renglón "
        "lo abre. Abajo, sus obras y cuántos pendientes tiene cada una.",
        nota="Nadie autoriza lo que creó, salvo dirección. Todo lo autorizado queda en el "
        "historial con quién y cuándo.",
        tipo="tip",
    )
    pag(
        "direccion",
        "pedido",
        "Un pedido sobre el umbral",
        "Dirección",
        [
            (
                imagen("direccion", "pedido"),
                "Block para los lotes 1 a 4: $116,092.80 contra un umbral de $60,000",
            )
        ],
        "Revisa renglones, precios y condiciones; <b>Autorizar y emitir</b> o <b>Rechazar</b> "
        "con motivo.",
        "Al autorizar toma folio y compras ya lo puede mandar. Al rechazar, compras recibe el "
        "aviso.",
    )
    pag(
        "direccion",
        "autorizado",
        "Un pedido ya autorizado",
        "Dirección",
        [
            (
                imagen("direccion", "autorizado"),
                "CIMA-2: autorizó Ricardo Salazar Ortiz el 3 Sep 2026, 17:20",
            )
        ],
        "Consulta cualquier pedido.",
        "Quién lo armó, quién lo autorizó y cuándo. Al lado, su <b>cuadre</b>: lo pedido, lo "
        "recibido, lo facturado y lo pagado; aquí, facturado $510.40 de más.",
    )
    pag(
        "direccion",
        "ajuste",
        "Ajustes de inventario",
        "Dirección",
        [(imagen("direccion", "ajuste"), "Merma de 1.5 m3 de arena por lluvia: $592.50")],
        "Autoriza o rechaza.",
        "Un ajuste no cambia las existencias hasta que se autoriza; el importe sale del costo "
        "promedio.",
    )
    pag(
        "direccion",
        "conteo",
        "Conteo físico con diferencias",
        "Dirección",
        [(imagen("direccion", "conteo"), "Faltan 35 kg de varilla: &minus;$836.50")],
        "Autoriza el conteo completo o lo rechaza.",
        "Lo contado contra lo registrado, insumo por insumo; cada diferencia se vuelve un ajuste.",
    )
    pag(
        "direccion",
        "obras",
        "Todas las obras",
        "Dirección",
        [(imagen("direccion", "obras"), "Dirección ve todas las obras, incluidas las futuras")],
        "Entra a cualquier obra.",
        "Sus pantallas con permiso de solo consulta y autorización.",
    )

    # 5. Almacén ---------------------------------------------------------------------------------
    pag(
        "almacen",
        "pendientes",
        "El almacenista: lo que tiene que recibir",
        "Almacenista · celular",
        [
            (
                imagen("almacen", "pendientes"),
                "Cuenta <code>almacen</code>: un pedido a medias y un traspaso",
            )
        ],
        "Abre la app en la obra.",
        "Pedidos por recibir con su avance y traspasos que vienen de otra obra.",
    )
    pag(
        "almacen",
        "recibir",
        "Recibir con foto de la remisión",
        "Almacenista · celular",
        [(imagen("almacen", "recibir"), "CIMA-3: al cable le faltan 4 rollos, todos de un lote")],
        "Toma la foto de la remisión (obligatoria), anota el número y lo que llegó, o toca "
        "<b>Llegó todo</b>.",
        "Lo que entra al almacén ya convertido a la unidad de Opus.",
        nota="Si llega distinto o de más, se anota y compras recibe el aviso. Lo que llega "
        "directo al frente se carga a su partida sin pasar por el almacén.",
        tipo="tip",
    )
    pag(
        "almacen",
        "recepcion",
        "La recepción registrada",
        "Almacenista · celular",
        [(imagen("almacen", "recepcion"), "Remisión MEC-3302 con su foto (de ejemplo)")],
        "Consulta o devuelve al proveedor.",
        "Quién recibió, cuándo, qué entró y la foto.",
    )
    pag(
        "almacen",
        "existencias",
        "Existencias",
        "Almacenista · celular",
        [(imagen("almacen", "existencias"), "En unidad de Opus y en unidad de compra")],
        "Consulta qué hay.",
        "Cada insumo con su existencia y su equivalencia en la unidad de compra. El almacenista no "
        "ve costos.",
        nota="Si la obra ya iba en curso en su fecha de corte, <b>Hacer el inventario inicial</b> "
        "cuenta una sola vez lo que hay y fija las existencias, sin autorización.",
        tipo="tip",
    )
    pag(
        "almacen",
        "salida",
        "Salida de material",
        "Almacenista · celular",
        [
            (imagen("almacen", "salida"), "Paso 1: ¿qué sale?"),
            (imagen("almacen", "salida-partida"), "Paso 2: primero las partidas de su requisición"),
        ],
        "Elige el insumo, la partida y el lote, la cantidad y quién recibe (usuario, contratista "
        "o nombre).",
        "El material sale del almacén y se carga a esa partida y lote.",
    )
    pag(
        "almacen",
        "salidas",
        "Salidas registradas",
        "Almacenista · celular",
        [(imagen("almacen", "salidas"), "17 salidas, cada una cargada a su partida y lote")],
        "Consulta las salidas.",
        "El consumo real por partida y lote.",
    )
    pag(
        "almacen",
        "fuera",
        "Una salida que rebasa la explosión",
        "Almacenista · celular",
        [
            (
                imagen("almacen", "fuera-de-explosion"),
                "50 bultos a Cimentación · Lote 03, que trae 47.8",
            )
        ],
        "Registra la salida aunque rebase.",
        "Queda marcada <b>fuera de explosión</b> para que control de obra la vea. Lo que sobre "
        "puede regresar al almacén.",
        tipo="warn",
        nota="La app no frena la obra: registra y marca. El control está en que todo queda "
        "visible.",
    )
    pag(
        "almacen",
        "traspaso",
        "Traspaso a otra obra",
        "Almacenista · celular",
        [
            (
                imagen("almacen", "traspaso"),
                "20 bultos de cemento a Villas del Mezquital, en tránsito",
            )
        ],
        "Envía material a otra obra; en el destino lo reciben.",
        "Queda en tránsito hasta que el destino confirma lo que llegó.",
    )

    # 6. Pagos -----------------------------------------------------------------------------------
    pag(
        "pagos",
        "pagos",
        "Saldo por pagar de la obra",
        "Contabilidad · PC",
        [(imagen("pagos", "pagos"), "Cuenta <code>contabilidad</code>: $97,636.52 por pagar")],
        "Revisa qué pedidos y contratos tienen saldo.",
        "Importe, lo pagado y el saldo de cada pedido y de cada contrato con contratista; el "
        "total por pagar de la obra suma los dos. Cada pedido trae también lo recibido, lo "
        "facturado y sus diferencias; el filtro <b>Cuadre</b> deja solo los que no cuadran.",
    )
    pag(
        "pagos",
        "pedido",
        "Pagos de un pedido",
        "Contabilidad · PC",
        [(imagen("pagos", "pagos-del-pedido"), "CIMA-2: pagada la mitad, $56,447.92 por pagar")],
        "Registra fecha, monto con IVA, referencia (SPEI, cheque) y folio de factura.",
        "No deja pagar más del saldo del pedido. Al lado, el <b>cuadre</b> del pedido con sus "
        "facturas: CIMA-2 está facturado $510.40 de más.",
    )

    # 7. Facturas --------------------------------------------------------------------------------
    pag(
        "facturas",
        "llegan",
        "Cómo llegan las facturas",
        "Administrador",
        [
            (
                imagen("facturas", "subir"),
                "Cuenta <code>administrador</code>: el script usó el token por última vez el "
                "19 Oct 2026, 23:30",
            )
        ],
        "Casi nada: cada noche un script en su equipo baja del SAT las facturas de todas las "
        "empresas y las sube solo. Lo que no llegue lo sube a mano: XML sueltos o un ZIP tal cual.",
        "Cada comprobante va a la empresa de su RFC receptor; uno que ya se subió no cambia nada. "
        "Llegan también las notas de crédito y los complementos de pago. A lo más 50 por subida.",
        nota="La e.firma de cada empresa nunca sale del equipo del administrador: el script corre "
        "ahí, en una cuenta de Windows aparte. Su token solo sirve para subir facturas; "
        "<b>Revocar</b> lo apaga.",
        tipo="tip",
    )
    pag(
        "facturas",
        "bandeja",
        "La bandeja de facturas",
        "Compras · PC",
        [
            (
                imagen("facturas", "bandeja"),
                "Cuenta <code>compras</code>: LL-21377 es justo lo que le falta a CIMA-4; a CIMA-1 "
                "lo rebasaría por $2,576.94",
            )
        ],
        "Elige la empresa y una factura por ligar, marca su pedido y toca <b>Ligar al pedido "
        "elegido</b>. Si no es de ningún pedido, <b>No es de pedido</b>; si aún no sabe, "
        "<b>Saltar</b>.",
        "La factura con sus conceptos y, abajo, los pedidos de ese proveedor, que la app reconoce "
        "por el RFC del emisor: cuánto llevan facturado, cuánto les falta y cómo quedaría cada uno "
        "con esta factura.",
        nota="El número junto a <b>Facturas</b> en el menú (2) cuenta solo las que aún se pueden "
        "ligar; la pestaña <b>Por ligar</b> (3) suma también la cancelada, que sigue a la vista.",
    )
    pag(
        "facturas",
        "parcial",
        "Una factura que cubre parte del pedido",
        "Compras · PC",
        [
            (
                imagen("facturas", "parcial"),
                "MEC-4410, por 6 rollos de cable y 16 tramos de tubo: a CIMA-3 le faltarían "
                "$4,477.60 por facturar",
            )
        ],
        "La liga igual: un pedido puede tener varias facturas.",
        "Cuánto le quedaría al pedido por facturar y cuándo se consultó su estatus en el SAT. "
        "<b>Revisar estatus</b> vuelve a preguntar por ella y por las de su cadena de "
        "sustituciones: aquí, la MEC-4398, que ella sustituye.",
        nota="La factura es informativa: ligada o no, nunca impide recibir ni pagar.",
        tipo="tip",
    )
    pag(
        "facturas",
        "canceladas",
        "Canceladas y sustituidas",
        "Compras · PC",
        [
            (
                imagen("facturas", "cancelada"),
                "MEC-4398: cancelada en el SAT y sustituida por MEC-4410; ya no se liga",
            ),
            (
                imagen("facturas", "ligadas"),
                "ACN-8790, ligada a CIMA-5 y sustituida por ACN-8851: su cancelación sigue en "
                "proceso",
            ),
        ],
        "Una cancelada ya no tiene <b>Ligar</b>: se marca <b>No es de pedido</b> o se salta.",
        "La cancelada o sustituida sigue a la vista, marcada, pero deja de contar. Si la "
        "sustituida ya estaba ligada, la nueva se liga sola al mismo pedido al subirla.",
        nota="Cada factura dice cuándo se consultó su estatus en el SAT. Una ligada dice además a "
        "qué pedido, quién la ligó y cuándo; <b>Desligar</b> la regresa a por ligar.",
    )
    pag(
        "facturas",
        "sin-pedido",
        "Lo que no va a un pedido",
        "Compras · PC",
        [
            (
                imagen("facturas", "no-son-de-pedido"),
                "FI-55210: discos, flexómetros y cinta por $2,528.80, comprados sin pedido",
            ),
            (
                imagen("facturas", "egresos-y-pagos"),
                "La nota de crédito NC-214 resta $263.90 de CIMA-1; el complemento CP-301 no entra "
                "al cuadre",
            ),
        ],
        "Marca <b>No es de pedido</b> lo que se compró sin pedido; si se equivocó, <b>Regresar a "
        "por ligar</b>. Los egresos y los complementos de pago no se ligan: solo se consultan.",
        "Quién la marcó y cuándo. Una nota de crédito resta sola del pedido de las facturas que "
        "relaciona; un complemento de pago dice qué facturas se pagaron, pero no entra al cuadre.",
    )
    pag(
        "facturas",
        "emisores",
        "Facturas de quien no es proveedor",
        "Administrador",
        [
            (
                imagen("facturas", "administrador"),
                "Cuenta <code>administrador</code>: dos emisores sin registrar, uno con 2 facturas "
                "y otro con 1",
            )
        ],
        "Revisa abajo los <b>Emisores sin registrar</b> y toca <b>Registrar como proveedor</b> en "
        "los que sí lo son.",
        "Sus facturas ya se guardaron, pero la bandeja no las muestra hasta que el emisor es "
        "proveedor. Arriba, la misma bandeja de compras con sus importes; no liga: sin obras, no "
        "ve los pedidos y solo puede saltar.",
        nota="Solo el administrador ve los emisores sin registrar.",
    )
    pag(
        "facturas",
        "registrar",
        "Registrar un emisor como proveedor",
        "Administrador",
        [
            (
                imagen("facturas", "registrar-emisor"),
                "IANR810522KR3: 2 facturas guardadas sin mostrar; el nombre viene de la más "
                "reciente",
            ),
            (
                imagen("facturas", "ponerle-el-rfc"),
                "«Blockera del Valle del Arboleda» ya era proveedor, sin RFC: la app ofrece "
                "ponérselo",
            ),
        ],
        "Corrige el nombre como se le conoce y toca <b>Dar de alta</b>.",
        "Al darlo de alta, sus facturas aparecen por ligar en la bandeja. Si ya hay un proveedor "
        "con ese nombre y sin RFC, no da de alta otro: ofrece <b>Ponerle el RFC</b>.",
        nota="Si el proveedor que propone es otro, basta corregir el nombre y dar de alta.",
        tipo="tip",
    )
    pag(
        "facturas",
        "cuadre",
        "El cuadre de un pedido",
        "Compras, dirección, control de obra y contabilidad",
        [
            (
                imagen("facturas", "cuadre"),
                "CIMA-2: facturado $113,406.24 contra $112,895.84 pedido y recibido: $510.40 de "
                "más",
            ),
            (
                imagen("facturas", "cuadre-sustituida"),
                "CIMA-5: la ACN-8790 sustituida ya no cuenta; lo facturado es la ACN-8851, "
                "$9,938.88",
            ),
        ],
        "Abre cualquier pedido. <b>Revisar estatus en el SAT</b> vuelve a preguntar por sus "
        "facturas.",
        "Cuatro cifras con IVA: pedido, recibido, facturado y pagado. Debajo, cada diferencia con "
        "su monto y cada factura con su estatus en el SAT.",
        nota="El cuadre solo informa: no manda avisos, no crea pendientes y no frena nada. Lo "
        "facturado suma las facturas que cuentan, menos sus notas de crédito.",
        tipo="tip",
    )
    pag(
        "facturas",
        "pagos",
        "Contabilidad: el cuadre al pagar",
        "Contabilidad · PC",
        [
            (
                imagen("facturas", "cuadre-en-pagos"),
                "CIMA-1: pagados $16,704.00 contra $16,262.93 facturados sin lo retenido: $441.07 "
                "de más",
            ),
            (
                imagen("facturas", "pagos-con-diferencia"),
                "Cuadre «Cualquiera»: solo CIMA-1 y CIMA-2, los pedidos con alguna diferencia",
            ),
        ],
        "Antes de registrar un pago, revisa el cuadre del pedido. En los pagos de la obra, elige "
        "un <b>Cuadre</b> y toca <b>Ver</b>.",
        "Contra los pagos se compara el total de las facturas, que ya descuenta lo retenido y las "
        "notas de crédito. En la lista, las diferencias de cada pedido junto a su saldo.",
        nota="CIMA-1 se pagó por su importe con IVA, sin descontar la retención ni la nota de "
        "crédito NC-214 de $263.90. El cuadre lo marca; no impide pagar.",
        tipo="warn",
    )
    pag(
        "facturas",
        "sin-importes",
        "Quien no ve costos",
        "Almacenista · celular",
        [
            (
                imagen("facturas", "sin-importes"),
                "Cuenta <code>almacen</code>: CIMA-5 con sus dos facturas, sin importes",
            )
        ],
        "Abre el pedido.",
        "Qué facturas tiene, con su fecha y su estatus en el SAT, sin importes ni cuadre. Así lo "
        "ve cualquier rol que no ve costos.",
    )
    pag(
        "facturas",
        "rfc",
        "El RFC del proveedor",
        "Compras · PC",
        [
            (
                imagen("facturas", "rfc-del-proveedor"),
                "Aceros y Cementos del Norte, con su RFC ACN0405128H3",
            )
        ],
        "Captura el RFC en la ficha del proveedor.",
        "Con él, sus facturas llegan a la bandeja; sin él es que no factura.",
        nota="Mientras tenga facturas ligadas a sus pedidos, su RFC no se cambia ni se quita.",
    )

    # de pedidos se sale de su caja: la columna «Saldo» queda cortada («Sa», «$0.», «$56,447.») y
    # «Diferencias» se parte palabra por palabra.
    # filtro», y es «con alguna diferencia».
    # con importes queda «$10,481.76 ○ sustituida ·» partido en dos renglones, y sin importes
    # (almacen, celular) «26 Sep 2026 ○ sustituida ·».

    # 8. Avance ----------------------------------------------------------------------------------
    pag(
        "avance",
        "obra",
        "Avance de la obra",
        "Residente o control de obra",
        [(imagen("avance", "obra"), "14.9 % de $1,276,603.76")],
        "Consulta el avance; filtra o agrupa los lotes por etapa o manzana.",
        "Avance físico ponderado por el importe de Opus de cada partida de control.",
    )
    pag(
        "avance",
        "hoja",
        "Hoja de avance por lote",
        "Control de obra · PC",
        [(imagen("avance", "hoja"), "Los 8 lotes con su avance y su importe")],
        "Elige un lote para capturar.",
        "Cuántas partidas van al 100 % y el % de cada lote.",
    )
    pag(
        "avance",
        "lote",
        "Un lote: el paso de cada partida",
        "Residente · celular",
        [(imagen("avance", "lote"), "Lote 01: cimentación terminada, muros al 75 %")],
        "Toca el paso de una partida: se abre la captura con esa partida marcada. Marca las que "
        "avanzaron igual, sube las fotos y toca <b>Mandar las que marcaste</b>.",
        "Nada se guarda hasta mandar la captura; al guardarla, el avance del lote se recalcula.",
    )
    pag(
        "avance",
        "partida",
        "Captura con foto",
        "Residente · celular",
        [
            (
                imagen("avance", "partida"),
                "Muros · Lote 01: la hace un contratista, así que no pide maistro",
            ),
            (imagen("avance", "historial"), "El historial guarda cada paso con sus fotos"),
        ],
        "Elige el paso, sube de 1 a 5 fotos y un comentario. Si el trabajo es de mano de obra "
        "propia, elige también al <b>maistro mayor</b> que lo hizo.",
        "Subir de paso pide foto; bajar pide motivo. Cuenta desde que se guarda, también lo "
        "de un contratista, que no lleva maistro. Ninguna captura se edita ni se borra: se "
        "corrige con otra.",
    )

    # 8. Programa semanal ------------------------------------------------------------------------
    pag(
        "programa",
        "obra",
        "El programa de la obra",
        "Residente · celular",
        [(imagen("programa", "obra"), "6 actividades del 02/11 al 06/12")],
        "Entra al programa semanal de su obra: elige el presupuesto que quiere programar.",
        "La semana en curso y las 4 siguientes. La semana en curso ya está <b>congelada</b>: "
        "solo se programan las 4 que siguen.",
        nota="Cada obra elige en su ficha qué día empieza su semana (lunes por omisión).",
        tipo="tip",
    )
    pag(
        "programa",
        "lotes",
        "Lotes del programa",
        "Residente · celular",
        [(imagen("programa", "lotes"), "Lote 04: 2 actividades, 1 de contratistas")],
        "Filtra o agrupa por etapa o manzana y elige un lote, o programa una partida en varios "
        "lotes a la vez.",
        "Cuántas actividades tiene cada lote y cuántas son de contratistas.",
    )
    pag(
        "programa",
        "hoja",
        "Hoja del lote: cinco semanas por partida",
        "Residente · celular o PC",
        [(imagen("programa", "hoja"), "Lote 01, con la reprogramación sugerida arriba")],
        "Elige el paso que espera de cada partida al terminar cada semana: 25, 50, 75 o 100 %. "
        "Guarda la hoja completa.",
        "Quién hace cada partida (propia o un contratista), lo esperado y lo real de esta semana, "
        "y arriba lo que no se cumplió la semana pasada, con un botón para <b>reprogramarlo</b> "
        "al mismo paso.",
        nota="El paso esperado es acumulado, no baja de una semana a la siguiente y tiene que "
        "superar el avance ya capturado: lo que está al 100 % no se programa.",
        tipo="tip",
    )
    pag(
        "programa",
        "en-masa",
        "Captura en masa",
        "Residente o control de obra · PC",
        [
            (
                imagen("programa", "en-masa"),
                "Una partida, un paso y una semana, en los lotes que marques",
            )
        ],
        "Elige la partida, el paso y la semana, y marca los lotes a los que se aplica.",
        "Los lotes de esa partida con su avance de hoy y quién la hace (propia o el contratista). "
        "El lote donde una regla no deje programar se avisa y no detiene a los demás.",
    )
    pag(
        "programa",
        "cumplimiento",
        "Cumplimiento semanal de la obra",
        "Dirección · celular o PC",
        [(imagen("programa", "cumplimiento"), "Semana del 12/10: 3 de 5 actividades, 60 %")],
        "Elige una semana ya iniciada y, si quiere, filtra por etapa o manzana.",
        "Qué parte de lo programado se alcanzó con el avance capturado hasta el fin de la "
        "semana, por obra, presupuesto y lote. Es provisional mientras la semana no termina y "
        "queda fijo al terminar.",
        nota="Sin importes: el cumplimiento mide pasos, no dinero.",
    )
    pag(
        "programa",
        "cumplimiento-lote",
        "Cumplimiento de un lote",
        "Residente · celular",
        [
            (
                imagen("programa", "cumplimiento-lote"),
                "Lote 01: muros cumplida; hidrosanitaria y eléctrica, no",
            )
        ],
        "Abre el cumplimiento de un lote para ver cada actividad.",
        "El paso esperado contra el alcanzado, y si cumplió o no.",
    )
    pag(
        "programa",
        "suministros",
        "Programa de suministros",
        "Residente o compras",
        [(imagen("programa", "suministros"), "Semana del 02/11: 8 insumos que pide el programa")],
        "Elige la semana y filtra por insumo.",
        "Por insumo: la necesidad de la semana, la existencia, lo pedido que no ha llegado y el "
        "saldo por requisitar (negativo: ya se requisitó de más), con el desglose por partida y "
        "lote.",
        nota="La necesidad sale de la explosión de insumos de Opus por el avance que espera el "
        "programa. Nadie ve montos en esta pantalla.",
        tipo="tip",
    )
    pag(
        "programa",
        "propuesta",
        "La requisición propuesta",
        "Residente · celular o PC",
        [(imagen("programa", "propuesta"), "Semana del 26/10: 10 renglones por partida y lote")],
        "Pulsa «Generar requisición propuesta»: la revisa, cambia lo que haga falta (pide motivo "
        "si rebasa) y la envía.",
        "Los renglones que propone el programa, ya restadas la existencia y lo pedido, cada uno "
        "ligado a su partida y lote.",
        nota="Una propuesta no cuenta como comprometida hasta que se envía. Si cambia el "
        "programa, la app avisa y se puede generar de nuevo.",
    )

    # 9. Contratos con contratistas --------------------------------------------------------------
    pag(
        "contratistas",
        "contratos",
        "Contratos con contratistas",
        "Residente o control de obra",
        [(imagen("contratistas", "contratos"), "C-1 destajo autorizado y C-2 por autorizar")],
        "Da de alta un subcontrato o un destajo: tipo, contratista, IVA y retención. Queda en "
        "borrador.",
        "Los contratos de la obra con su estado y su monto sin IVA.",
        nota="Una partida de control en un lote está a lo más en un contrato autorizado.",
        tipo="tip",
    )
    pag(
        "contratistas",
        "contrato",
        "Un destajo: alcance, anticipos y cambios",
        "Control de obra · PC",
        [(imagen("contratistas", "contrato"), "C-1: $126,000 sin IVA, muros de 6 lotes")],
        "Elige el alcance, los anticipos y envía el contrato a autorización.",
        "Quién lo capturó, envió y autorizó; el alcance con el paso base de cada lote y, como "
        "referencia, el importe de Opus de esas mismas partidas.",
        nota="El <b>paso base</b> es el avance capturado el día en que se autoriza: lo que ya "
        "estaba hecho no se le paga al contratista.",
    )
    pag(
        "contratistas",
        "alcance",
        "El alcance, por posición",
        "Control de obra · PC",
        [
            (
                imagen("contratistas", "alcance"),
                "Se elige la posición y después su precio y sus lotes",
            )
        ],
        "Elige la posición (la partida de la rama modelo), su precio por lote y los lotes.",
        "Qué posiciones ya están en el contrato y cuántos lotes cubren.",
    )
    pag(
        "contratistas",
        "por-autorizar",
        "Dirección autoriza un contrato",
        "Dirección · celular o PC",
        [(imagen("contratistas", "por-autorizar"), "C-2 espera la autorización de dirección")],
        "Autoriza el contrato o lo rechaza con motivo; el rechazado vuelve a borrador.",
        "El contrato completo y quién lo capturó. Nadie autoriza lo que él mismo creó, salvo "
        "dirección.",
        nota="Al autorizarlo, cada partida × lote de su alcance queda de ese contratista con el "
        "paso capturado de hoy como paso base.",
        tipo="warn",
    )
    pag(
        "contratistas",
        "cambio",
        "Cambios al contrato",
        "Control de obra y dirección",
        [
            (
                imagen("contratistas", "cambio"),
                "Cambio 1 autorizado y cambio 2 de precio por autorizar",
            )
        ],
        "Con el contrato autorizado, cualquier cambio (lotes, precio, anticipo) va como cambio "
        "por autorizar.",
        "Cada cambio con lo que modifica, quién lo propuso y quién lo autorizó. Surte efecto "
        "hasta autorizarse.",
        nota="El importe de Opus que ve dirección es mayor que el de control de obra: dirección "
        "ve la bolsa, y su parte del contrato va incluida.",
    )
    pag(
        "contratistas",
        "estimaciones",
        "Estimaciones del contrato",
        "Residente · PC",
        [(imagen("contratistas", "estimaciones"), "Dos autorizadas y una por autorizar")],
        "Prepara la estimación de la semana terminada y envíala.",
        "Cada estimación paga los incrementos de paso <b>capturados</b> de su alcance, con su "
        "periodo, importe y líquido.",
        nota="En un destajo el periodo es la última semana de la obra terminada. No se envía una "
        "estimación de importe cero.",
    )
    pag(
        "contratistas",
        "estimacion",
        "Una estimación del destajo",
        "Dirección · celular o PC",
        [(imagen("contratistas", "estimacion"), "E-3: $15,750 de importe, $15,307.50 líquido")],
        "Autoriza la estimación o la rechaza con motivo.",
        "La carátula: importe, amortización del anticipo, IVA, retención y líquido a pagar, y los "
        "saldos del contrato.",
        nota="Autorizada, ya no cambia y pasa a pago.",
        tipo="tip",
    )
    pag(
        "contratistas",
        "pagos",
        "Pagos del contrato",
        "Contabilidad · PC",
        [(imagen("contratistas", "pagos"), "Anticipo y E-1 pagados; E-2 por pagar $10,205")],
        "Registra fecha, monto con IVA, referencia y folio de factura, del anticipo o de una "
        "estimación autorizada.",
        "Qué se le debe, lo pagado y el saldo de cada concepto.",
        nota="No deja pagar más del saldo. Cada pago entra al saldo por pagar de la obra.",
    )

    # 10. Mano de obra propia --------------------------------------------------------------------
    pag(
        "nomina",
        "maistros",
        "Maistros mayores",
        "Recursos humanos · PC",
        [(imagen("nomina", "maistros"), "Cuenta <code>recursoshumanos</code>")],
        "Da de alta al maistro mayor, su categoría y las obras donde trabaja.",
        "Quienes encabezan las cuadrillas de mano de obra propia. No entran a la app: el "
        "residente elige uno al capturar avance.",
        nota="La mano de obra de un contratista no lleva maistro; la propia sí.",
    )
    pag(
        "nomina",
        "semanal",
        "Nómina semanal",
        "Recursos humanos · celular o PC",
        [
            (
                imagen("nomina", "semanal"),
                "Un monto por maistro, en la semana en curso o las pasadas",
            )
        ],
        "Captura lo pagado a la cuadrilla de cada maistro en la semana, sin desglose.",
        "La semana elegida con un renglón por maistro. Un monto vacío borra el de esa semana.",
        nota="La app no autoriza ni paga la nómina: solo la registra para compararla con el "
        "avance.",
        tipo="tip",
    )
    pag(
        "nomina",
        "previa",
        "Nómina previa",
        "Recursos humanos · PC",
        [(imagen("nomina", "previa"), "Lo pagado antes de usar la app")],
        "Captura un solo monto con la fecha hasta la que cubre.",
        "Lo pagado antes de la app, que entra solo en el acumulado de la obra.",
    )
    pag(
        "nomina",
        "comparacion",
        "Pagado contra ganado",
        "Dirección o control de obra",
        [(imagen("nomina", "comparacion"), "Acumulado y semana por semana")],
        "Revisa cuánto se pagó contra el valor ganado de mano de obra de Opus.",
        "Por maistro y por semana: lo pagado, el valor ganado por el avance capturado y la "
        "diferencia.",
        nota="El valor ganado es la mano de obra de Opus de lo que avanzó cada maistro; lo de "
        "los contratistas no entra.",
    )

    # 11. Reportes de costo ----------------------------------------------------------------------
    pag(
        "reportes",
        "obra",
        "Lo gastado contra lo ganado",
        "Dirección; control de obra y contabilidad, sin la bolsa",
        [
            (
                imagen("reportes", "obra"),
                "Al 25/10: $183,208.00 de costo real contra $189,602.73 ganados",
            )
        ],
        "Abre <b>Reportes</b> en el menú de la obra. Muestra lo acumulado a hoy; para ver cómo "
        "iba un día pasado, elígelo en <b>Acumulado al</b> y pulsa Ver. Las pestañas Obra, Por "
        "partida y Por semana conservan ese día.",
        "Por tipo de insumo, el <b>presupuesto ganado</b> (lo que vale en Opus lo ya avanzado) "
        "contra el <b>costo real</b>, sin IVA. Compara el <b>Total</b>: lo de un contratista "
        "cuenta como Subcontrato en el real, pero lo ganado de sus partidas queda en el tipo que "
        "trae Opus.",
        nota="El costo real es lo consumido, lo devengado por contratistas y la nómina, no lo "
        "comprado ni lo pagado. El <b>cuadre del almacén</b> lo muestra: lo comprado, con "
        "traspasos y ajustes, menos lo que sigue en el almacén ($30,905.00), es lo consumido "
        "($99,138.00).",
        tipo="tip",
    )
    pag(
        "reportes",
        "partidas",
        "Por partida de control",
        "Dirección · PC",
        [(imagen("reportes", "partidas"), "Las 56 partidas de Los Fresnos, con subtotal por lote")],
        "Pulsa <b>Por partida</b> y busca las desviaciones grandes: <b>Desviación</b> es en qué "
        "porcentaje el costo real se pasa de lo ganado (+) o se queda debajo (&minus;).",
        "Cada <b>partida de control</b> en su lote: su presupuesto, el paso capturado, lo ganado "
        "a ese paso y su costo real (lo que salió del almacén a ella y lo devengado por su "
        "contratista). La nómina y la bolsa no se reparten: están en la vista de la obra.",
        nota="Instalación eléctrica · Lote 01 va al 25 % y ya costó $2,895.00 contra $1,506.45 "
        "ganados (+92.2 %): consumió más de lo que su paso vale en Opus.",
        tipo="warn",
    )
    pag(
        "reportes",
        "lote",
        "El costo de un lote",
        "Dirección · PC",
        [
            (
                imagen("reportes", "lote"),
                "Lote 01: $55,220.50 de costo real contra $79,570.14 ganados",
            )
        ],
        "En <b>Lote</b> elige uno y pulsa Ver. Si la obra tiene más de un presupuesto "
        "(prototipo y urbanización, por ejemplo), aparece también el filtro <b>Presupuesto</b>.",
        "Las siete partidas del lote y su total. <b>Mano de obra ganada</b> es lo que ya vale la "
        "mano de obra propia de cada partida: su costo está en la nómina de toda la obra, así "
        "que se muestra aparte y no se suma.",
        nota="Muros va en blanco en esa columna porque la hace el destajo de Albañilería "
        "Hermanos Reyes: lo que devenga ya está en el real de la partida.",
    )
    pag(
        "reportes",
        "semanas",
        "Semana por semana",
        "Dirección · PC",
        [
            (
                imagen("reportes", "semanas"),
                "Al 27/09, 9.4 % de costo contra 7.0 % físico; al 25/10, 14.2 % contra 14.9 %",
            )
        ],
        "Pulsa <b>Por semana</b>. El botón <b>Excel</b>, arriba a la derecha, descarga lo que "
        "tienes en pantalla, con el mismo día y los mismos filtros; está en las tres vistas.",
        "Cada <b>semana de la obra</b> con lo ganado, lo real y sus acumulados. <b>% físico de la "
        "obra</b> es lo ganado sobre las partidas de control, sin la bolsa: la misma cifra que "
        "Avance. <b>% de costo</b> es lo real sobre el presupuesto total: si va adelante, se "
        "gasta más rápido de lo que se avanza.",
        nota="La primera fila, <b>Antes de la app</b>, junta lo que la obra traía al empezar a "
        "usarla: saldo inicial de avance, compras previas, nómina previa, inventario inicial y "
        "lo que los contratos ya traían estimado. Aquí, $18,500.00 de nómina previa.",
    )
    pag(
        "reportes",
        "bolsa",
        "El reporte de la bolsa",
        "Dirección o compras",
        [
            (
                imagen("reportes", "bolsa"),
                "Al 25/10: $2,220.00 recibidos en dos semanas; $9,904.15 disponibles de $12,124.15",
            ),
            (
                imagen("reportes", "bolsa-a-otra-fecha"),
                "Al 18/10: de los lentes, $462.00 recibidos de $770.00 pedidos",
            ),
        ],
        "Ábrelo en <b>Reportes</b>, desde el botón de la pantalla de la bolsa o desde el renglón "
        "<b>Bolsa de la obra</b> del reporte de costo. Elige el día en <b>Recibido al</b>; el "
        "botón <b>Excel</b> baja lo mismo.",
        "El total de la bolsa por presupuesto, lo recibido de ella semana por semana y cada "
        "artículo que pidió el residente, con lo pedido y lo recibido. Al lado, lo comprometido y "
        "lo disponible.",
        nota="Lo pedido, lo comprometido y lo disponible son de hoy; lo recibido, del día que "
        "elijas. Lo ven quienes ven el monto de la bolsa: dirección y compras. Control de obra y "
        "contabilidad leen el reporte de costo sin ella.",
    )

    # 12. Administración -------------------------------------------------------------------------
    pag(
        "admin",
        "avisos",
        "Avisos dentro de la app",
        "Cualquier usuario",
        [(imagen("admin", "avisos"), "Cuenta <code>compras</code>")],
        "Abre el aviso para ir directo a lo que avisa.",
        "Sustituyen al correo: rebases, rechazos, recepciones distintas, autorizaciones.",
    )
    pag(
        "admin",
        "usuarios",
        "Usuarios",
        "Administrador",
        [(imagen("admin", "usuarios"), "Todos de la constructora")],
        "Da de alta, edita y restablece contraseñas.",
        "Todos los usuarios de la app.",
    )
    pag(
        "admin",
        "ficha",
        "Ficha de la obra",
        "Control de obra · PC",
        [(imagen("admin", "ficha"), "Domicilio y semana de trabajo")],
        "Corrige el domicilio y elige qué día empieza la semana de la obra.",
        "Los datos de la obra que usan el programa, las estimaciones y los reportes.",
        nota="El día de inicio se cambia solo mientras la obra no tenga actividades programadas, "
        "nóminas semanales ni una requisición propuesta sin enviar ni descartar. El domicilio se "
        "cambia siempre.",
        tipo="warn",
    )
    pag(
        "admin",
        "contratistas",
        "Catálogo de contratistas",
        "Administrador",
        [(imagen("admin", "contratistas"), "Dos contratistas, ninguno con usuario")],
        "Da de alta al contratista con su nombre, contacto y teléfono; el RFC es opcional. "
        "Toca un nombre para corregir sus datos.",
        "Un solo catálogo para todas las obras: de aquí se elige al contratista de cada "
        "subcontrato o destajo. <b>No entran a la app</b>: su avance lo captura el residente o "
        "control de obra, con foto.",
        nota="Lo que se le paga lo controla dirección al autorizar cada estimación. Lo que el "
        "contratista necesite ver se le comparte fuera de la app, con la versión para imprimir "
        "de su estimación autorizada.",
        tipo="tip",
    )
    pag(
        "admin",
        "unidades",
        "Unidades nuevas y correcciones de factor",
        "Administrador",
        [
            (
                imagen("admin", "pendientes-de-unidades"),
                "Dos unidades y un nombre por revisar, y una corrección por autorizar",
            ),
            (
                imagen("admin", "correccion-de-factor"),
                "Cemento: compras propone 1 tonelada = 20 bultos en lugar de 25",
            ),
        ],
        "Revisa cada unidad nueva. Autoriza una corrección, la rechaza con motivo o corrige el "
        "factor directo.",
        "Las unidades se usan desde que se dan de alta: la revisión es un control posterior. Todo "
        "queda en los cambios de cada unidad, con quién, cuándo y desde qué obra.",
        nota="Al autorizar o rechazar una corrección, quien la propuso recibe el aviso.",
    )
    pag(
        "admin",
        "catalogo-de-unidades",
        "Catálogo de unidades",
        "Administrador",
        [
            (
                imagen("admin", "catalogo-de-unidades"),
                "15 nombres; «tonelada» se usa en dos claves y «viaje» es nuevo, por revisar",
            )
        ],
        "Marca revisado un nombre nuevo, renombra o borra los que no son de Opus.",
        "Un solo catálogo de nombres para todas las obras: las unidades de Opus y las de compra, "
        "con las claves en que se usa cada una.",
        nota="Compara los nombres sin mayúsculas, acentos, espacios ni puntos: «Pza», «pza.» "
        "y «PZA» son la misma unidad.",
        tipo="tip",
    )
    pag(
        "admin",
        "roles",
        "Roles y permisos",
        "Administrador",
        [(imagen("admin", "roles"), "Los siete roles de serie")],
        "Cambia qué permite cada rol o crea uno nuevo.",
        "Los permisos viven en un solo lugar y una prueba por pantalla verifica que nadie vea "
        "lo que no debe.",
    )
    pag(
        "admin",
        "asignaciones",
        "Roles por usuario",
        "Administrador",
        [(imagen("admin", "asignaciones"), "El almacenista tiene rol en las dos obras")],
        "Asigna a cada usuario sus roles en cada obra, o en todas.",
        "Quién puede qué y dónde.",
    )
    pag(
        "admin",
        "historial",
        "Historial de cambios",
        "Administrador",
        [
            (
                imagen("admin", "historial"),
                "Facturas, autorizaciones y cambios a proveedores, con quién y cuándo",
            )
        ],
        "Consulta quién cambió qué.",
        "Registro permanente de autorizaciones, facturas subidas y ligadas, y cambios a usuarios, "
        "roles, permisos y proveedores.",
    )

    # Referencia ---------------------------------------------------------------------------------
    pag(
        "ref",
        "alcance",
        "Qué hay hoy y qué sigue",
        "Para dirección",
        [],
        "Usa esta página para cerrar la presentación.",
        "Lo construido aparece en esta guía; lo pendiente, abajo.",
        paso=0,
        icono="✓",
        cuerpo="""
<h3 class='gb-h'>Ya funciona (lo que muestra esta guía)</h3>
<table class='gb-table'>
<tr><th>Área</th><th>Incluye</th></tr>
<tr><td>Presupuesto</td><td>Importador de Opus, versiones revisadas antes de publicar, partidas
de control (un agrupador, un concepto o varios conceptos juntos) replicadas por lote, explosión
de insumos, lotes con manzana y etapa</td></tr>
<tr><td>Compras</td><td>Requisiciones por partida × lote con aviso de rebase, bolsa de la obra
con su reporte, cotizaciones, comparativo contra Opus, pedidos con PDF, autorización sobre
umbral, compras previas, unidades de compra compartidas entre obras con su catálogo</td></tr>
<tr><td>Almacén</td><td>Recepciones con foto, existencias en dos unidades, salidas por partida ×
lote, devoluciones, traspasos, ajustes, conteo físico, inventario inicial</td></tr>
<tr><td>Pagos</td><td>Pagos por pedido con referencia y factura, saldo por pagar</td></tr>
<tr><td>Facturas</td><td>Bandeja de facturas de los proveedores por empresa, que el script baja del
SAT cada noche o el administrador sube a mano; se ligan a su pedido, se revisa su estatus en el SAT
y cada pedido cuadra lo pedido, lo recibido, lo facturado y lo pagado</td></tr>
<tr><td>Avance</td><td>Captura por pasos con fotos, avance físico ponderado, saldo inicial de
avance, maistro mayor; subir de paso pide foto y todo cuenta desde que se captura</td></tr>
<tr><td>Programa semanal</td><td>Actividades por partida y lote en 4 semanas editables,
cumplimiento semanal, reprogramación sugerida, programa de suministros y requisición
propuesta</td></tr>
<tr><td>Contratistas</td><td>Subcontratos y destajos con alcance por posición, anticipos,
autorización y cambios, estimaciones semanales y pagos; catálogo de contratistas sin acceso a
la app</td></tr>
<tr><td>Mano de obra propia</td><td>Maistros mayores, nómina semanal y previa, y su comparación
contra el valor ganado de Opus</td></tr>
<tr><td>Reportes de costo</td><td>Costo real de la obra por tipo de insumo, por partida de control
o lote y por semana, contra el presupuesto ganado, con exportación a Excel</td></tr>
</table>
<h3 class='gb-h'>Siguiente</h3>
<p>El <b>cobro al cliente</b> (contratos, estimaciones y su PDF) y el <b>programa de entregas</b>
ya están hechos, pero quedan apagados para el lanzamiento: no salen en el menú ni en esta guía. Al
encenderlos seguirá el saldo inicial de lo ya estimado al cliente. También siguen los avisos por
WhatsApp, además de los de dentro de la app. La app todavía no tiene una obra real en
producción.</p>
""",
    )
    pag(
        "ref",
        "regenerar",
        "Cómo regenerar esta guía",
        "Quien mantiene la app",
        [],
        "Corre el comando de abajo después de cambiar pantallas (unos 6 minutos).",
        "Capturas nuevas con los mismos datos de demostración, y la guía reconstruida.",
        paso=0,
        icono="↻",
        cuerpo="""
<div class='gb-fx'>uv run python scripts/guia/regenerar.py</div>
<p>Detalle en <code>scripts/guia/README.md</code>.</p>""",
    )
    return P


INDICE = {}


def main():
    global INDICE
    INDICE = {
        (i["flujo"], i["clave"]): i
        for i in json.loads((CAPTURAS / "indice.json").read_text(encoding="utf-8"))
    }
    IMAGENES.mkdir(parents=True, exist_ok=True)
    for viejo in IMAGENES.glob("*.jpg"):
        viejo.unlink()
    guia = {"title": "Control de Obra — Guía para dirección", "groups": GRUPOS, "pages": paginas()}
    (GUIA / "guia.json").write_text(
        json.dumps(guia, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    constructor = Path(__file__).with_name("construir_guia.py")
    for extra, salida in (
        ([], "Guia_Control_de_Obra.html"),
        (["--flat"], "Guia_Control_de_Obra_impresion.html"),
    ):
        subprocess.run(
            [
                sys.executable,
                str(constructor),
                str(GUIA / "guia.json"),
                "--shots",
                str(IMAGENES),
                "--out",
                str(GUIA / salida),
                *extra,
            ],
            check=True,
        )


if __name__ == "__main__":
    main()
