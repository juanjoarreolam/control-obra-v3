"""Obras con partidas de control listas para requisitar, para las pruebas de compras.

En el sintético con lotes (nivel 2) cada «Entrega de Edificio n» tiene «Muros» (Muro × 40 m2) y
«Cimentación». La explosión de Muros en cada lote, en unidad de Opus: MAT-CEM Cemento gris 4
bulto, MAT-ARE Arena 0.8 m3, EQ-REV Revolvedora 2 hora (requisitables), más mano de obra y
herramienta en `(%)mo` (no requisitables).
"""

import html
import io
import re
from dataclasses import dataclass, replace
from decimal import Decimal as D
from itertools import pairwise

from django.urls import reverse
from pypdf import PdfReader

import archivos
from almacen import unidades
from almacen.models import UnidadDeCompra
from compras import (
    bolsa,
    cotizaciones,
    empresas,
    pedidos,
    proveedores,
    recepciones,
    requisiciones,
)
from compras.cotizaciones import Precio
from compras.models import ArticuloDeLaBolsa, EstadoDePedido, RenglonDeRequisicion
from compras.tests.hojas_del_pdf import hojas
from cuentas.acciones import Accion
from obras.asignaciones import quitar_rol
from obras.models import Asignacion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.models import Insumo, InsumoPorUnidad, PartidaDeControl, Presupuesto
from presupuesto.publicacion import TOMAR_LA_DEL_ARCHIVO, publicar, revisar, subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    de_los_cuatro_presupuestos,
    de_otro_archivo,
    edificio_2_antes_que_el_1,
    elegir_las_de_su_tipo,
    publicar_sintetico,
    recursos_con,
    sin_el_edificio_1,
)
from tests.elementos import elemento, elementos, texto
from tests.envio import lo_que_manda
from tests.imagenes import tamanos_de_imagenes

EDIFICIOS = ("Entrega de Edificio 1", "Entrega de Edificio 2", "Entrega de Edificio 3")

# En las pruebas del costo de Opus y del ahorro de compra, la arena del sintético es varilla.
VARILLA = "MAT-ARE"

# El de los pedidos de prueba que rebasan el umbral de la obra (spec #2), cuando no es lo que se
# prueba.
MOTIVO_DE_AUTORIZACION = "Urgente para el colado"

# El del excedente del pedido (spec #78) en los pedidos de prueba que lo llevan.
MOTIVO_DEL_EXCEDENTE = "Se vende por tonelada entera"


def _partida(presupuesto: Presupuesto, nombre: str, lote: str | None) -> PartidaDeControl:
    """La partida de control vigente `nombre` del presupuesto en el lote de ese nombre (None, sin
    lote: en la urbanización las partidas son los edificios)."""
    return next(
        p
        for p in vigente.partidas(presupuesto)
        if p.renglon.descripcion == nombre and (p.lote.nombre if p.lote else None) == lote
    )


class _ConInsumos:
    """Lo común de las obras de estos ayudantes: sus insumos por clave."""

    obra: object

    def insumo(self, clave: str) -> Insumo:
        return Insumo.objects.get(obra=self.obra, clave=clave)


@dataclass
class Arboleda(_ConInsumos):
    obra: object
    presupuesto: Presupuesto
    residente: object
    compras: object
    direccion: object

    def muros(self, edificio: int) -> PartidaDeControl:
        """La partida «Muros» del lote «Entrega de Edificio n»."""
        return _partida(self.presupuesto, "Muros", EDIFICIOS[edificio - 1])

    def cimentacion(self, edificio: int) -> PartidaDeControl:
        return _partida(self.presupuesto, "Cimentación", EDIFICIOS[edificio - 1])

    def insumo_por_pk(self, pk: int) -> Insumo:
        return Insumo.objects.get(pk=pk)


def arboleda(
    *,
    obra: str = "Bosques Arboleda",
    sufijo: str = "",
    con_partidas: bool = True,
    **opciones_de_publicar,
) -> Arboleda:
    """La obra sintética con lotes, con Muros y Cimentación elegidas como partidas de control,
    y un residente, compras y dirección asignados (`sufijo` en sus nombres de usuario)."""
    return con_el_sintetico(
        crear_obra(obra), sufijo=sufijo, con_partidas=con_partidas, **opciones_de_publicar
    )


def con_el_sintetico(
    obra, *, sufijo: str = "", con_partidas: bool = True, **opciones_de_publicar
) -> Arboleda:
    """`arboleda` en una obra que ya existe: le publica el sintético con lotes, con sus partidas
    de control, y le asigna un residente, compras y dirección (`sufijo` en sus nombres)."""
    opciones_de_publicar.setdefault("nivel_de_lotificacion", 2)
    presupuesto = publicar_sintetico(obra, **opciones_de_publicar).presupuesto
    control = crear_usuario(f"control{sufijo}")
    asignar(control, "control-de-obra", obra)
    if con_partidas:
        elegir_las_de_su_tipo(control, presupuesto)
    usuarios = {}
    for rol in ("residente", "compras", "direccion"):
        usuarios[rol] = crear_usuario(f"{rol}{sufijo}")
        asignar(usuarios[rol], rol, obra)
    return Arboleda(obra, presupuesto, **usuarios)


def con_dos_presupuestos(obra: str = "Cumbres") -> Arboleda:
    """`arboleda` con un segundo presupuesto, el sintético de otro archivo: su bolsa es
    2 × 374.40288 = 748.80576, que da $748.81."""
    g = arboleda(obra=obra)
    publicar_sintetico(g.obra, de_otro_archivo())
    return g


def con_dos_presupuestos_que_suman(obra: str = "Cumbres") -> Arboleda:
    """`arboleda` tras quitarle en Opus el Edificio 1 (queda en 2 × 124.80096 = 249.60192), con
    un segundo presupuesto, el sintético de otro archivo (374.40288): 249.60 y 374.40 suman el
    total de su bolsa, $624.00 (de 624.0048)."""
    g = arboleda(obra=obra)
    publicar_sintetico(g.obra, sin_el_edificio_1())
    publicar_sintetico(g.obra, de_otro_archivo())
    return g


def urbanizacion_con_equipo_de_seguridad() -> bytes:
    """El sintético de otro archivo («Urbanización sintética») con la herramienta menor al 5 % en
    lugar del 3 % y equipo de seguridad (HE-SEG) al 2 %: su bolsa son dos insumos, 624.0048 y
    249.60192, que suman 873.60672 ($873.61); al centavo cada uno, 624.00 y 249.60 suman 873.60.
    Lo que el muro gana en porcentajes (3.20) lo pierde en revolvedora, y su precio no cambia."""
    otros_del_muro = [
        c
        for c in opus_sintetico.componentes()
        if not (c["MatrizDeRecursosId"] == 701 and c["RecursoId"] in (301, 501))
    ]
    return de_otro_archivo(
        recursos=[
            *opus_sintetico.recursos(),
            opus_sintetico.recurso(302, "HE-SEG", "Equipo de seguridad", "(%)mo", 3, "0"),
        ],
        componentes=[
            *otros_del_muro,
            opus_sintetico.linea(701, 301, "0.05", "4"),
            opus_sintetico.linea(701, 302, "0.02", "1.60"),
            opus_sintetico.linea(701, 501, "0.018", "1.80"),
        ],
    )


def pedido_de_cemento_en_kilos(
    g: Arboleda,
    proveedor,
    empresa,
    bultos="10",
    precio_por_kilo="4.10",
    *,
    unidad: str = "kilo",
    m3_de_arena: str | None = None,
):
    """Requisita `bultos` de cemento para los muros del Edificio 1 y se los pide a `proveedor` en
    kilos (todo lo que falta), en una unidad de compra que se llama `unidad`. Con `m3_de_arena`,
    la requisición y el pedido llevan además esa arena, a 380 el m3."""
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, unidad, D("0.02"))
    precios = [Precio(cemento, D(precio_por_kilo), kilo)]
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D(bultos), motivo="Prueba")
    if m3_de_arena is not None:
        arena = g.insumo("MAT-ARE")
        requisiciones.agregar(requisicion, [g.muros(1)], arena, D(m3_de_arena), motivo="Prueba")
        precios.append(Precio(arena, D("380")))
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, proveedor, precios)
    return pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        empresa,
        pedidos.propuesta(g.obra, proveedor),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def requisitar(g: Arboleda, *renglones: tuple, por=None):
    """Una requisición enviada con un renglón por cada (partida, clave del insumo, cantidad), en la
    unidad de Opus, o (partida, clave del insumo, cantidad, unidad de compra), capturados en ese
    orden, todos con motivo por si rebasan la explosión. La pide `por`; sin él, el residente."""
    por = por or g.residente
    requisicion = requisiciones.crear(por, g.obra)
    for partida, clave, cantidad, *unidad in renglones:
        requisiciones.agregar(
            requisicion,
            [partida],
            g.insumo(clave),
            D(cantidad),
            unidad=next(iter(unidad), None),
            motivo="Rebasa la explosión",
        )
    requisiciones.enviar(por, requisicion)
    return requisicion


def otro_residente(g: Arboleda):
    """«otro-residente», también residente de la obra: el que envía a las mismas partidas."""
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    return otro


def contabilidad_de_serie(g: Arboleda):
    """Contabilidad, con su rol de serie en la obra: abre pedidos y no requisiciones (#5)."""
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", g.obra)
    return usuario


def ahora_solo_con(usuario, obra, *permisos, admin=None):
    """Le cambia a `usuario` en `obra` sus roles por uno a la medida con solo `permisos`. Los
    cambia `admin`; sin él, un administrador nuevo."""
    admin = admin or crear_administrador("admin-de-los-roles")
    for asignacion in Asignacion.objects.filter(usuario=usuario, obra=obra):
        quitar_rol(admin, asignacion)
    return con_rol(admin, usuario, obra, *permisos)


def por_motivar(requisicion) -> list[int]:
    """Los pk de los renglones sin enviar a los que `enviar` les pediría motivo
    (`requisiciones.lo_que_rebasa`)."""
    rebases = requisiciones.lo_que_rebasa(requisicion)
    return [pk for pk, rebase in rebases.items() if rebase.pide_motivo]


def lecturas_de_la_explosion(consultas) -> int:
    """De las consultas que tomó un `CaptureQueriesContext`, cuántas leen la explosión: el saldo
    por requisitar."""
    return sum(InsumoPorUnidad._meta.db_table in consulta["sql"] for consulta in consultas)


def lo_que_dice_el_renglon(html: str, renglon) -> str:
    """Lo que dice el renglón en la tabla de partidas del lote elegido de la requisición, como se
    lee."""
    return texto(elemento(html, f"#renglon-{renglon.pk}"))


def editar_el_insumo(client, requisicion, insumo, lote=None) -> tuple[str, str]:
    """Abre la requisición en el insumo (y el lote) y sigue su «Editar cantidades»: la dirección
    de la edición y lo que pinta."""
    url = reverse("compras:requisicion", args=[requisicion.pk])
    lugar = {"insumo": insumo.pk, **({"lote": lote} if lote is not None else {})}
    enlace = elemento(client.get(url, lugar).text, "[data-editar-insumo]")
    edicion = f"{url}{html.unescape(re.search(r'href="([^"]+)"', enlace).group(1))}"
    respuesta = client.get(edicion)
    assert respuesta.status_code == 200
    return edicion, respuesta.text


def selector_del_insumo(pantalla: str, insumo) -> str:
    """El selector de unidad del encabezado del insumo que se edita («Editar cantidades»)."""
    encabezado = elemento(pantalla, "[data-insumo-elegido]")
    return elemento(encabezado, f"[data-selector-de-unidad={insumo.pk}]")


def envio_de_la_edicion(pantalla: str, **cambios) -> dict[str, str]:
    """Lo que manda «Guardar este insumo» sin JavaScript (`tests.envio`): cada campo de la edición
    con lo que trae, la unidad elegida en el selector, con `cambios` encima."""
    return {**dict(lo_que_manda(pantalla, "[data-edicion]")), **cambios}


def cantidad_en_su_lote(client, requisicion, renglon) -> str:
    """Lo que dice la cantidad de `renglon`, con la requisición abierta en su insumo y su lote."""
    respuesta = client.get(
        reverse("compras:requisicion", args=[requisicion.pk]),
        {"insumo": renglon.insumo_id, "lote": renglon.lote_id},
    )
    assert respuesta.status_code == 200
    return texto(elemento(elemento(respuesta.text, f"#renglon-{renglon.pk}"), "[data-cantidad]"))


def kilo_del_cemento(g: Arboleda) -> UnidadDeCompra:
    """«1 kilo = 0.02 bulto», unidad de compra del cemento gris."""
    return unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.02"))


def corregir_el_factor(unidad: UnidadDeCompra, factor: str) -> None:
    """El administrador corrige directo el factor de `unidad`, que queda con el de hoy: así la lee
    la captura siguiente."""
    admin = crear_administrador(f"admin-a-{factor}")
    unidades.cambiar_factor(admin, unidad, D(factor), obra=unidad.obra)
    unidad.refresh_from_db()


def cemento_en_el_kilo_viejo_y_el_de_hoy(
    g: Arboleda,
    requisicion,
    kilo: UnidadDeCompra,
    *,
    viejo: PartidaDeControl | None = None,
    de_hoy: PartidaDeControl | None = None,
    cantidades: tuple[str, str] = ("100", "100"),
    corregir: bool = True,
) -> tuple[RenglonDeRequisicion, RenglonDeRequisicion]:
    """El caso base de la spec #847, el escenario de sus tres lectores, armado como pasa de verdad
    en `requisicion` (sin enviar): con el kilo del cemento (`kilo_del_cemento`) a 0.02 bulto, 100
    kilo en `viejo` (Muros del Edificio 1); el administrador corrige el factor a 0.025 (sin
    `corregir`, no); 100 kilo en `de_hoy` (Cimentación del Edificio 1). Los dos renglones dicen
    «100 kilo = 2 bulto» y «100 kilo = 2.5 bulto». `cantidades`: otras que 100 y 100. Da (el
    renglón del kilo viejo, el del kilo de hoy)."""
    cemento = g.insumo("MAT-CEM")
    en_viejo, en_el_de_hoy = cantidades
    (del_viejo,) = requisiciones.agregar(
        requisicion, [viejo or g.muros(1)], cemento, D(en_viejo), unidad=kilo
    )
    if corregir:
        corregir_el_factor(kilo, "0.025")
    (del_de_hoy,) = requisiciones.agregar(
        requisicion, [de_hoy or g.cimentacion(1)], cemento, D(en_el_de_hoy), unidad=kilo
    )
    return del_viejo, del_de_hoy


def cemento_en_tres_lotes(g: Arboleda, proveedor) -> None:
    """El caso base de la spec #667: R-1, la más antigua, se capturó con el E2 primero (cemento 6
    bultos en Muros E2 y 4 en Muros E1); R-2 pide cemento 5 bultos en Muros E3 y arena 0.8 m3 en
    Muros E1. `proveedor` cotiza el cemento a 195 el bulto y la arena a 380 el m3. El orden del
    reparto del cemento es R-1 E1 (4), R-1 E2 (6), R-2 E3 (5)."""
    requisitar(g, (g.muros(2), "MAT-CEM", "6"), (g.muros(1), "MAT-CEM", "4"))
    requisitar(g, (g.muros(3), "MAT-CEM", "5"), (g.muros(1), "MAT-ARE", "0.8"))
    cotizaciones.capturar(
        g.compras,
        g.obra,
        proveedor,
        [Precio(g.insumo("MAT-CEM"), D("195")), Precio(g.insumo("MAT-ARE"), D("380"))],
    )


def cemento_en_dos_requisiciones(g: Arboleda, proveedor, *, r2_por=None):
    """El caso base de la spec #745, donde un lugar viene en dos requisiciones. R-1, la más
    antigua: cemento 4 bultos en Muros E1 y 6 en Muros E2, y arena 0.8 m3 en Muros E1. R-2:
    cemento 2 bultos en Cimentación E1, 1 en Muros E1, 2 en Muros E2 y 3 en Muros E3. `proveedor`
    cotiza el cemento a 195 el bulto, la arena a 380 el m3 y los guantes de carnaza de la bolsa
    de la obra (2 par, B-1) a 85. Devuelve los guantes. R-1 la pide el residente; R-2, `r2_por`
    (sin él, también el residente).

    Por lote y partida, el cemento es Cimentación E1 2 (R-2), Muros E1 5 (R-1 4 y R-2 1), Muros
    E2 8 (R-1 6 y R-2 2) y Muros E3 3 (R-2); los lotes suman 7, 8 y 3. El orden del reparto es
    R-1 Muros E1 (4), R-1 Muros E2 (6), R-2 Cimentación E1 (2), R-2 Muros E1 (1), R-2 Muros E2
    (2) y R-2 Muros E3 (3)."""
    requisitar(
        g,
        (g.muros(1), "MAT-CEM", "4"),
        (g.muros(2), "MAT-CEM", "6"),
        (g.muros(1), "MAT-ARE", "0.8"),
    )
    requisitar(
        g,
        (g.cimentacion(1), "MAT-CEM", "2"),
        (g.muros(1), "MAT-CEM", "1"),
        (g.muros(2), "MAT-CEM", "2"),
        (g.muros(3), "MAT-CEM", "3"),
        por=r2_por,
    )
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(
        g.compras,
        g.obra,
        proveedor,
        [
            Precio(g.insumo("MAT-CEM"), D("195")),
            Precio(g.insumo("MAT-ARE"), D("380")),
            Precio(guantes, D("85")),
        ],
    )
    return guantes


def cemento_en_dos_lotes(g: Arboleda, proveedor, *, e2_primero: bool = False) -> None:
    """El caso base de la spec #842: R-1 pide cemento 4 bultos en Muros E1 y 6 en Muros E2, y
    arena 0.8 m3 en Muros E1, capturados en ese orden (con `e2_primero`, el cemento de E2 antes
    que el de E1). `proveedor` cotiza el cemento a 195 el bulto y la arena a 380 el m3: en su
    pedido, el cemento es un solo insumo del pedido de 10 bultos."""
    cemento = [(g.muros(1), "MAT-CEM", "4"), (g.muros(2), "MAT-CEM", "6")]
    if e2_primero:
        cemento.reverse()
    requisitar(g, *cemento, (g.muros(1), "MAT-ARE", "0.8"))
    cotizaciones.capturar(
        g.compras,
        g.obra,
        proveedor,
        [Precio(g.insumo("MAT-CEM"), D("195")), Precio(g.insumo("MAT-ARE"), D("380"))],
    )


# Las dos versiones del caso base de la spec #842 (`cemento_en_dos_lotes`), que se publican con
# Recibir o Devolver abierto: «la versión» quita la Entrega de Edificio 1 (lo requisitado ahí
# sigue en su lote, ya retirado, que va al final del orden del reparto: ADR 0027); «la que
# reordena» pone el Edificio 2 antes que el 1 sin quitar nada. Con las dos, el cemento de E1 se
# reparte después del de E2. Cada una da el archivo que se publica.
VERSIONES_CON_EL_1_DESPUES_DEL_2 = {
    "la-version": sin_el_edificio_1,
    "la-que-reordena": edificio_2_antes_que_el_1,
}


def cemento_en_a_y_b(
    g: Arboleda,
    proveedor,
    a: str = "3",
    b: str | None = "1",
    *,
    precio: str = "195",
    unidad: UnidadDeCompra | None = None,
    en_ton: bool = True,
    con_a: tuple = (),
    con_b: tuple = (),
    precios: dict[str, str] | None = None,
) -> tuple[RenglonDeRequisicion, RenglonDeRequisicion | None]:
    """El caso del excedente del pedido (spec #78): el cemento en dos requisiciones, **A** (R-1, la
    más antigua) con `a` por pedir en Muros E1 y **B** (R-2) con `b` en Muros E2; sin `b`, solo
    A. Con `en_ton`, el cemento en TON (en el sintético va en bulto). `con_a` y `con_b`: más
    renglones (partida, clave, cantidad) en R-1 y en R-2. `proveedor` cotiza el cemento a
    `precio` por `unidad` (sin ella, por la de Opus) y lo de `precios` ({clave: precio}). Da
    (A, B) como renglones de requisición (B, None sin él)."""
    if en_ton:
        Insumo.objects.filter(obra=g.obra, clave="MAT-CEM").update(unidad="TON")
    requisitar(g, (g.muros(1), "MAT-CEM", a), *con_a)
    if b is not None:
        requisitar(g, (g.muros(2), "MAT-CEM", b), *con_b)
    cotizaciones.capturar(
        g.compras,
        g.obra,
        proveedor,
        [
            Precio(g.insumo("MAT-CEM"), D(precio), unidad),
            *(Precio(g.insumo(clave), D(p)) for clave, p in (precios or {}).items()),
        ],
    )

    def cemento(edificio: int) -> RenglonDeRequisicion:
        return RenglonDeRequisicion.objects.get(
            partida=g.muros(edificio), insumo=g.insumo("MAT-CEM")
        )

    return cemento(1), cemento(2) if b is not None else None


def clave_en_el_pedido_nuevo(de: Insumo | ArticuloDeLaBolsa) -> str:
    """La clave de un insumo de Opus (`i<pk>`) o de un artículo de la bolsa (`b<pk>`) en el
    formulario del pedido nuevo (spec #765): la de su IVA (`iva-<clave>`), su «Quitar del pedido»,
    su «Total» y su sección (`data-de-insumo`)."""
    return f"{'b' if isinstance(de, ArticuloDeLaBolsa) else 'i'}{de.pk}"


def cantidad_en_el_pedido_nuevo(
    de: Insumo | RenglonDeRequisicion | ArticuloDeLaBolsa, partida: PartidaDeControl | None = None
) -> str:
    """El nombre del campo de cantidad de un lugar en el pedido nuevo (spec #765): el insumo `de`
    en `partida` (vigente, en su lote), el lugar del renglón de requisición `de` (su insumo, su
    lote y su partida) o, en la bolsa, el artículo `de`. El lugar es el insumo, el lote (o lo sin
    lote del presupuesto) y la posición de la partida: no cambia con lo por pedir."""
    if isinstance(de, ArticuloDeLaBolsa):
        return f"cantidad-{clave_en_el_pedido_nuevo(de)}"
    if isinstance(de, RenglonDeRequisicion):
        de, partida, lote_id = de.insumo, de.partida, de.lote_id
    else:
        lote_id = partida.lote_id
    lote = f"l{lote_id}" if lote_id else f"s{partida.presupuesto_id}"
    posicion = vigente.clave_de_posicion(partida)
    return f"cantidad-{clave_en_el_pedido_nuevo(de)}-{lote}-p{posicion}"


def requisita(g: Arboleda):
    """«requisita»: un rol a la medida en Arboleda que abre los pedidos (`pedidos.ver`) y edita
    sus requisiciones (`requisiciones.editar`) sin ver las de los demás. Abre las que pidió y no
    las del residente (spec #753)."""
    return con_rol(
        crear_administrador("admin-de-requisita"),
        crear_usuario("requisita"),
        g.obra,
        Accion.VER_PEDIDOS,
        Accion.EDITAR_REQUISICIONES,
    )


def propuesta_del_caso_base(g: Arboleda, proveedor, *, solo_cemento: bool = False) -> list:
    """Arma el caso base (`cemento_en_tres_lotes`) y da la propuesta a `proveedor`: el cemento en
    tres renglones y la arena; con `solo_cemento`, sin la arena."""
    cemento_en_tres_lotes(g, proveedor)
    propuesta = pedidos.propuesta(g.obra, proveedor)
    if solo_cemento:
        propuesta = [r for r in propuesta if r.fila.insumo.clave == "MAT-CEM"]
    return propuesta


def emitido(g: Arboleda, proveedor, empresa, renglones):
    """El pedido de `renglones` que compras le hace a `proveedor`, emitido sin pasar por
    autorización: antes, la obra sube su umbral a 100,000."""
    g.obra.umbral_de_autorizacion = D("100000")
    g.obra.save()
    pedido = pedidos.crear(g.compras, g.obra, proveedor, empresa, renglones)
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido


def del_cemento(g: Arboleda, pedido, edificio: int):
    """El renglón de `pedido` del cemento de «Muros» del Edificio `edificio`."""
    return pedido.renglones.get(
        renglon_de_requisicion__insumo__clave="MAT-CEM",
        renglon_de_requisicion__partida=g.muros(edificio),
    )


def con_el_cemento_de_e3_en_kilos(g: Arboleda, propuesta) -> list:
    """`propuesta` con el cemento de Muros E3 pedido en kilos: 250 kilo (1 kilo = 0.02 bulto), al
    mismo precio. Solo la unidad lo separa del cemento de E1 y E2, así que el cemento son dos
    insumos del pedido."""
    kilo = unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    return [
        replace(r, unidad_de_compra=kilo, factor=D("0.02"), cantidad=D("250"))
        if getattr(r.fila, "partida_id", None) == g.muros(3).pk
        else r
        for r in propuesta
    ]


def renglon_repetido(requisicion, partida: PartidaDeControl, insumo: Insumo, cantidad: D):
    """Otro renglón de `insumo` en `partida`, en la unidad de Opus, aunque ya tenga uno: como los
    que se capturaron antes del ADR 0026, que `requisiciones.agregar` ya no deja."""
    return RenglonDeRequisicion.objects.create(
        requisicion=requisicion,
        insumo=insumo,
        partida=partida,
        lote_id=partida.lote_id,
        unidad=insumo.unidad,
        factor=D(1),
        cantidad=cantidad,
    )


def tomar_la_unidad_del_archivo(g: Arboleda, unidad: str) -> None:
    """Arboleda publica el cemento en `unidad` y el administrador toma la del archivo: las
    unidades de compra de la unidad anterior dejan de aplicar (ADR 0019)."""
    admin = crear_administrador("admin-de-arboleda")
    contenido = archivo_sintetico(recursos=recursos_con("MAT-CEM", UnidadMedida=unidad))
    archivo = subir(admin, g.obra, "v2.json.gz", contenido)
    [conflicto] = revisar(archivo).conflictos  # tiene unidades de compra que le aplican
    assert conflicto.clave == "MAT-CEM"
    publicar(admin, archivo, resoluciones={"MAT-CEM": TOMAR_LA_DEL_ARCHIVO})


def cemento_en_ton_con_pza(g: Arboleda) -> UnidadDeCompra:
    """Pasa el cemento de Arboleda a TON y da de alta «1 PZA = 0.00672 TON»: se captura en ella y
    luego `pza_deja_de_aplicar`."""
    Insumo.objects.filter(obra=g.obra, clave="MAT-CEM").update(unidad="TON")
    return unidades.definir(g.compras, g.insumo("MAT-CEM"), "PZA", D("0.00672"))


def varilla_y_cemento_del_sku(g: Arboleda) -> tuple[Insumo, Insumo]:
    """Los insumos de las pruebas del SKU (spec #86): la arena del sintético pasa a ser «Varilla
    corrugada», con la clave ACE-038, y el cemento gris toma la clave CEM-50. Da (la varilla, el
    cemento)."""
    Insumo.objects.filter(obra=g.obra, clave="MAT-ARE").update(
        clave="ACE-038", descripcion="Varilla corrugada"
    )
    Insumo.objects.filter(obra=g.obra, clave="MAT-CEM").update(clave="CEM-50")
    return g.insumo("ACE-038"), g.insumo("CEM-50")


def varilla_en_ton_con_pza(g: Arboleda) -> tuple[Insumo, Insumo, UnidadDeCompra]:
    """Los de `varilla_y_cemento_del_sku`, con la varilla en TON y «1 PZA = 0.00672 TON» dada de
    alta (spec #86): la ven todas las obras cuya varilla es ACE-038 en TON. Da (la varilla, el
    cemento, PZA)."""
    varilla, cemento = varilla_y_cemento_del_sku(g)
    Insumo.objects.filter(pk=varilla.pk).update(unidad="TON")
    varilla.refresh_from_db()
    return varilla, cemento, unidades.definir(g.compras, varilla, "PZA", D("0.00672"))


def con_sku(pedido, insumo: Insumo, sku: str) -> None:
    """Los renglones de `insumo` en `pedido` llevan `sku`, escrito directo: como si se hubiera
    capturado al crearlo (spec #86)."""
    pedido.renglones.filter(renglon_de_requisicion__insumo=insumo).update(sku=sku)


def pza_deja_de_aplicar(g: Arboleda, pza: UnidadDeCompra) -> UnidadDeCompra:
    """Toma KG del archivo, así que PZA deja de aplicar; el administrador le corrige el factor a
    0.007, para que «con el factor guardado» dé otra cifra si se reescribe con el de hoy. Devuelve
    la unidad que aplica en KG, «1 COSTAL = 50 KG», para el control positivo."""
    tomar_la_unidad_del_archivo(g, "KG")
    unidades.cambiar_factor(crear_administrador("admin-de-pza"), pza, D("0.007"), obra=g.obra)
    return unidades.definir(g.compras, g.insumo("MAT-CEM"), "COSTAL", D("50"))


@dataclass
class TresPresupuestos(_ConInsumos):
    """Una obra con «Prototipo 10» (vivienda), «Accesos» (urbanización) y «Prototipo 2»
    (vivienda), dados de alta en ese orden (`de_los_cuatro_presupuestos`), con sus partidas de
    control, y un residente, compras y control de obra asignados. El alfabético, el de alta y el
    común (Prototipo 2, Prototipo 10, Accesos) dan tres órdenes distintos (spec #572)."""

    obra: object
    presupuestos: dict[str, Presupuesto]
    residente: object
    compras: object
    control: object

    def partida(self, presupuesto: str, nombre: str, lote: str | None = None) -> PartidaDeControl:
        """La partida vigente `nombre` de `presupuesto`, en `lote` (en la urbanización, sin lote:
        las partidas son los edificios)."""
        return _partida(self.presupuestos[presupuesto], nombre, lote)


def tres_presupuestos() -> TresPresupuestos:
    obra = crear_obra("Los Fresnos")
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    publicados = de_los_cuatro_presupuestos(
        obra, "Prototipo 10", "Accesos", "Prototipo 2", control=control
    )
    usuarios = {}
    for rol in ("residente", "compras"):
        usuarios[rol] = crear_usuario(rol)
        asignar(usuarios[rol], rol, obra)
    return TresPresupuestos(obra, publicados, control=control, **usuarios)


def recursos_con_varilla(costo: str) -> list[dict]:
    """Los recursos del sintético con la arena (`VARILLA`) como varilla corrugada, en TON, a
    `costo`."""
    return recursos_con(
        VARILLA, Descripcion="Varilla corrugada", UnidadMedida="TON", CostoUnitario=D(costo)
    )


def constructora_robledo():
    """La empresa del grupo «Constructora Robledo SA de CV», clave CA."""
    return empresas.dar_de_alta(
        crear_administrador("admin-de-robledo"),
        "Constructora Robledo SA de CV",
        clave="CA",
        rfc="CAA010101AB1",
    )


@dataclass
class LosEncinos(_ConInsumos):
    """Una obra con dos presupuestos que traen la varilla a costos distintos: «Edificios»
    (vivienda: 18,000.00 en su versión 1 y 20,000.00 en la 2) y «Urbanización sintética»
    (15,000.00 en su versión 1 y 22,000.00 en la 2), publicados en ese orden, con sus partidas de
    control, y un residente, compras y dirección asignados. La varilla de la obra
    (`Insumo.costo`) queda en 22,000.00, el de la última versión publicada. Umbral de
    $1,000,000.00."""

    obra: object
    vivienda: Presupuesto
    urbanizacion: Presupuesto
    residente: object
    compras: object
    direccion: object

    def muros(self, edificio: int) -> PartidaDeControl:
        """«Muros» del lote «Entrega de Edificio n» de la vivienda."""
        return _partida(self.vivienda, "Muros", EDIFICIOS[edificio - 1])

    def entrega(self, edificio: int) -> PartidaDeControl:
        """«Entrega de Edificio n» de la urbanización, sin lote."""
        return _partida(self.urbanizacion, EDIFICIOS[edificio - 1], None)


def los_encinos() -> LosEncinos:
    obra = crear_obra("Los Encinos")
    obra.umbral_de_autorizacion = D("1000000")
    obra.save()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    vivienda = publicar_sintetico(
        obra,
        archivo_sintetico(recursos=recursos_con_varilla("18000")),
        nivel_de_lotificacion=2,
        nombre="Edificios",
    ).presupuesto
    urbanizacion = publicar_sintetico(
        obra, de_otro_archivo(recursos=recursos_con_varilla("15000"))
    ).presupuesto
    for presupuesto in (vivienda, urbanizacion):
        elegir_las_de_su_tipo(control, presupuesto)
    publicar_sintetico(obra, archivo_sintetico(recursos=recursos_con_varilla("20000")))
    publicar_sintetico(obra, de_otro_archivo(recursos=recursos_con_varilla("22000")))
    usuarios = {}
    for rol in ("residente", "compras", "direccion"):
        usuarios[rol] = crear_usuario(rol)
        asignar(usuarios[rol], rol, obra)
    return LosEncinos(obra, vivienda, urbanizacion, **usuarios)


def varilla_en_los_dos(e: LosEncinos, empresa, precio: str = "17000", **opciones):
    """Requisita media TON de varilla para los muros del Edificio 1 de la vivienda y media para
    la entrega del Edificio 1 de la urbanización, y se la pide toda a Aceros del Norte a `precio`
    la TON: un solo insumo del pedido con dos renglones, uno de cada presupuesto. `opciones` van
    a `pedidos.crear`."""
    varilla = e.insumo(VARILLA)
    requisicion = requisiciones.crear(e.residente, e.obra)
    for partida in (e.muros(1), e.entrega(1)):
        requisiciones.agregar(requisicion, [partida], varilla, D("0.5"), motivo="Prueba")
    requisiciones.enviar(e.residente, requisicion)
    aceros = proveedores.obtener_o_dar_de_alta(e.compras, "Aceros del Norte")
    cotizaciones.capturar(e.compras, e.obra, aceros, [Precio(varilla, D(precio))])
    return pedidos.crear(
        e.compras, e.obra, aceros, empresa, pedidos.propuesta(e.obra, aceros), **opciones
    )


def costo_de_opus_por_presupuesto(pedido) -> dict[str, D | None]:
    """El costo de Opus que guardó cada renglón del pedido, por el nombre del presupuesto de su
    partida."""
    return {
        r.renglon_de_requisicion.partida.presupuesto.nombre: r.costo_de_opus
        for r in pedido.renglones.select_related("renglon_de_requisicion__partida__presupuesto")
    }


def formulario_de_devolver(client, recepcion) -> tuple[str, str]:
    """Devolver de `recepcion` recién abierto, como lo recibe el navegador: su pantalla y el token
    de un solo uso de su formulario, que el envío lleva (spec #765)."""
    respuesta = client.get(reverse("compras:devolver", args=[recepcion.pk]))
    assert respuesta.status_code == 200
    return respuesta.content.decode(), str(respuesta.context["form"]["token"].value())


def campos_por_insumo(pantalla: str) -> dict[str, str]:
    """El nombre del campo de la cantidad de cada insumo en la pantalla de Recibir o de Devolver,
    por su descripción: una fila de captura por insumo del pedido."""
    campos = {}
    for fila in elementos(pantalla, "[data-captura]"):
        (nombre,) = re.findall(r'<input[^>]* name="(cantidad-[^"]+)"', fila)
        campos[texto(elemento(fila, "[data-insumo]"))] = nombre
    return campos


def casillas_de_directo(pantalla: str) -> dict[str, str]:
    """El nombre de la casilla «Llegó directo al frente» de cada insumo de Recibir que la trae, por
    su descripción."""
    casillas = {}
    for fila in elementos(pantalla, "[data-captura]"):
        for casilla in elementos(fila, "[data-directo-al-frente]"):
            (nombre,) = re.findall(r'name="(directo-[^"]+)"', casilla)
            casillas[texto(elemento(fila, "[data-insumo]"))] = nombre
    return casillas


def envio_de_la_pantalla(
    pantalla: str, formulario: str, cantidades: dict[str, str], **otros: str
) -> dict[str, str]:
    """Lo que manda el `formulario` de `pantalla` (Recibir o Devolver) tal como se pintó
    (`tests.envio`), con `cantidades` ({descripción del insumo: cantidad}) en los campos que
    la pantalla trae para cada insumo y `otros` en los demás campos. Cada campo lleva un solo
    valor."""
    pares = lo_que_manda(pantalla, formulario)
    datos = dict(pares)
    assert len(datos) == len(pares), "un campo con varios valores: usa `tests.envio.como_datos`"
    campos = campos_por_insumo(pantalla)
    return datos | {campos[d]: cantidad for d, cantidad in cantidades.items()} | otros


def envio_de_devolver(
    client, recepcion, cantidades: dict[str, str], *, motivo: str
) -> dict[str, str]:
    """Lo que manda Devolver de `recepcion` recién abierto con `cantidades` ({descripción del
    insumo: cantidad}) y `motivo`: lo que pintó su pantalla, con su token."""
    pantalla, _ = formulario_de_devolver(client, recepcion)
    return envio_de_la_pantalla(pantalla, "[data-enviar-una-vez]", cantidades, motivo=motivo)


def claves_recibidas(detalle: str) -> dict[str, str]:
    """La clave de cada insumo del detalle de una recepción (`data-insumo-recibido`), la de su
    insumo del pedido, por su descripción."""
    return {
        texto(elemento(fila, "[data-insumo]")): re.search(
            r'data-insumo-recibido="([^"]+)"', fila
        ).group(1)
        for fila in elementos(detalle, "[data-insumo-recibido]")
    }


def pedido_a_cemex(g: Arboleda, caso=cemento_en_tres_lotes):
    """El pedido a Cemex, a nombre de Constructora Robledo, de todo lo que `caso` (`g`, Cemex)
    requisita y le cotiza, emitido."""
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    caso(g, cemex)
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido


def recibido_entero(almacenista, pedido, archivos_en_memoria, foto: bytes, *, directo_al_frente=()):
    """`pedido` recibido entero por `almacenista`, con `foto` de remisión: todo al almacén,
    salvo sus renglones en `directo_al_frente`. Devuelve la recepción."""
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(foto))
    archivos_en_memoria.subir(subida.url, foto, subida.cabeceras)
    return recepciones.recibir(
        almacenista,
        pedido,
        {r: r.cantidad for r in pedido.renglones.all()},
        ficha_de_la_foto=subida.ficha,
        directo_al_frente=set(directo_al_frente),
    )


def recibir_el_caso_base(
    g: Arboleda, almacenista, archivos_en_memoria, foto: bytes, *, arena_directo_al_frente=False
):
    """El pedido a Cemex del caso base (`pedido_a_cemex`, de `cemento_en_tres_lotes`) recibido
    entero por `almacenista`, con `foto` de remisión (`recibido_entero`): todo al almacén o,
    con `arena_directo_al_frente`, la arena directo al frente. Devuelve la recepción."""
    pedido = pedido_a_cemex(g)
    arena = [r for r in pedido.renglones.all() if r.insumo.clave == "MAT-ARE"]
    return recibido_entero(
        almacenista,
        pedido,
        archivos_en_memoria,
        foto,
        directo_al_frente=arena if arena_directo_al_frente else (),
    )


# Los pedidos de cemento a 195 el bulto de la firma de la obra y del PDF del pedido (spec #28), con
# el umbral de 500 que les pone cada prueba: 2 bultos son 452.40 con IVA, bajo el umbral; 3 son
# 678.60 y los autoriza dirección. Y lo que dice su PDF.


def pedido_de_cemento(g: Arboleda, empresa, bultos: str, proveedor=None):
    """El pedido de `bultos` de cemento a 195 de la obra de `g` a `proveedor` (Cemex si no se
    dice), a nombre de `empresa`: emitido si no rebasa el umbral de la obra, si no por autorizar."""
    proveedor = proveedor or proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D(bultos), motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, proveedor, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        empresa,
        pedidos.propuesta(g.obra, proveedor),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def bajo_el_umbral(g: Arboleda, empresa, proveedor=None):
    """2 bultos (452.40 con IVA): se emite al crearlo."""
    return pedido_de_cemento(g, empresa, "2", proveedor)


def autorizado(g: Arboleda, empresa, proveedor=None):
    """3 bultos (678.60 con IVA), autorizado por dirección y releído."""
    pedido = pedido_de_cemento(g, empresa, "3", proveedor)
    pedidos.autorizar(g.direccion, pedido)
    pedido.refresh_from_db()
    return pedido


def texto_del_pdf(pdf: bytes) -> str:
    """El texto de todas sus hojas."""
    return "\n".join(pagina.extract_text() for pagina in PdfReader(io.BytesIO(pdf)).pages)


# El encabezado de la tabla de insumos del PDF del pedido (`compras.pdf`), de izquierda a derecha.
_ENCABEZADO_DEL_PDF = [
    "#",
    "SKU",
    "Descripción",
    "Cantidad",
    "Unidad",
    "P. unitario",
    "IVA",
    "Importe",
]


def tabla_del_pdf(pdf: bytes) -> list[tuple[str, ...]]:
    """Los renglones de la tabla de insumos del PDF del pedido, entre su encabezado y el subtotal,
    cada uno con sus celdas de izquierda a derecha, leídas por su lugar en la hoja: el número, el
    SKU (spec #86), la descripción (un texto por renglón suyo), lo que va bajo ella (los folios),
    la cantidad, la unidad, el precio, la tasa de IVA y el importe. Un renglón va de la altura de
    su número a la del siguiente. Una celda vacía no da texto: un renglón sin SKU lleva una celda
    menos."""
    [(hoja, izquierda, arriba)] = [
        (hoja, x, y)
        for hoja in hojas(pdf)
        for x, y, texto in hoja.textos
        if texto == "#" and hoja.a_la_altura(y) == _ENCABEZADO_DEL_PDF
    ]
    _, abajo = hoja.donde("Subtotal")
    celdas = hoja.en_la_franja(abajo + 1, arriba - 1)
    alturas = sorted((y for x, y, _ in celdas if abs(x - izquierda) < 0.1), reverse=True)
    renglones = [
        tuple(texto for _x, _y, texto in hoja.en_la_franja(siguiente + 1, y))
        for y, siguiente in pairwise([*alturas, abajo])
    ]
    assert sum(map(len, renglones)) == len(celdas), f"celdas fuera de un renglón: {celdas}"
    return renglones


def totales_del_pdf(pdf: bytes) -> list[tuple[str, ...]]:
    """El cierre del PDF del pedido, de arriba abajo: el subtotal, el IVA y el total, cada rótulo
    con la cifra a su derecha."""
    [hoja] = [h for h in hojas(pdf) if any(texto == "Subtotal" for *_, texto in h.textos)]
    izquierda, arriba = hoja.donde("Subtotal")
    # Lo de su izquierda, a la misma altura, son las condiciones y la firma.
    cierre = [(y, texto) for x, y, texto in hoja.en_la_franja(0, arriba) if x >= izquierda]
    alturas = sorted({y for y, _ in cierre}, reverse=True)
    return [tuple(texto for suya, texto in cierre if suya == y) for y in alturas]


def imagenes_del_pdf(pdf: bytes) -> list[tuple[int, int]]:
    """El tamaño en píxeles de las imágenes de todas sus hojas, ordenadas."""
    return sorted(t for hoja in tamanos_de_imagenes(pdf) for t in hoja)
