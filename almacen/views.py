"""Pantallas del almacén. Ver: `VER_ALMACEN` o `EDITAR_ALMACEN` en la obra. Los costos solo
con `VER_COSTOS`. «Otra unidad…» para dar de alta una unidad de compra desde aquí: la regla
única (`almacen.acceso.da_de_alta_unidades`, en `almacen.otra_unidad.enlaces`). Abrir el
inventario inicial: quien edita su familia (`almacen.acceso.INVENTARIO_INICIAL`). Existencias dice
en qué va el de la obra: sin hacer, en captura, esperando autorización o hecho, con su fecha.
En un almacén que surte a varias obras, Existencias es la misma desde cualquiera de ellas y dice a
cuáles surte; el permiso, el de ver los costos y el de editar son los de la obra de la dirección.
«Buscar» (`q=`) es la de toda captura (`presupuesto.buscar_insumos`)."""

from dataclasses import dataclass
from decimal import Decimal

from django.forms import BoundField
from django.shortcuts import get_object_or_404, render

from almacen import almacenes, conteos, libro, otra_unidad, unidades
from almacen.acceso import INVENTARIO_INICIAL, exigir_ver_almacen
from almacen.cifras import cifra
from almacen.forms import VER_EN, FormularioDeVerEn
from almacen.models import INVENTARIO_INICIAL_HECHO, UnidadDeCompra
from cuentas import enviados
from cuentas.acciones import Accion
from cuentas.listas import en_lista
from cuentas.permisos import puede
from obras.models import Obra
from presupuesto.buscar_insumos import que_casan
from presupuesto.models import Insumo


@dataclass
class _Existencia:
    insumo: Insumo
    cantidad: str  # en unidad de Opus, ya formateada
    unidad: UnidadDeCompra | None = None  # la unidad de compra en que se ve al lado
    en_unidad: str = ""  # la existencia en esa unidad, ya formateada
    ver_en: BoundField | None = None  # el selector «Ver en», si hay en qué más verla
    otra_unidad: str = ""  # «Otra unidad…» sin JavaScript; vacío: no da de alta unidades
    costo_promedio: Decimal | None = None  # por unidad de Opus; solo si ve costos
    costo_en_unidad: Decimal | None = None
    importe: Decimal | None = None


def existencias(request, obra_pk):
    """Cada insumo con existencia, en unidad de Opus y en la unidad que se eligió en «Ver en»
    (`?u-<pk>=`, una por insumo; vacía, solo en la de Opus) o, sin elegir, en la última con que
    se movió en el almacén (`unidades.por_omision_del_almacen`). Con `?q=`, solo los que casan;
    buscar no olvida las unidades elegidas, ni elegir una, lo buscado.

    Es un renglón por clave de todo el almacén, con el insumo que la representa ante la obra
    (`almacenes.representante`): el de otra, si ella no tiene la clave. En qué unidad arranca es de
    cada obra: la de una clave que no tiene, en la de Opus, aunque la otra la mueva en otra."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    exigir_ver_almacen(request.user, obra)
    ve_costos = puede(request.user, Accion.VER_COSTOS, obra)
    cantidades = libro.existencias(obra)
    buscado = enviados.texto(request.GET.get("q")).strip()
    casan = que_casan(Insumo.objects.filter(pk__in=cantidades), buscado)
    insumos = list(casan.order_by("descripcion", "clave"))
    de_compra = unidades.por_insumo(insumos)
    ver_en = FormularioDeVerEn(
        request.GET,
        insumos=insumos,
        unidades=de_compra,
        por_omision=unidades.por_omision_del_almacen([i for i in insumos if i.obra_id == obra.pk]),
    )
    enlaces = otra_unidad.enlaces(request, insumos)
    costos = libro.costos_promedio(obra) if ve_costos else {}
    inicial = conteos.inventario_inicial(obra)
    filas = []
    for insumo in insumos:
        cantidad = cantidades[insumo.pk]
        unidad = ver_en.elegida(insumo)
        en_ella = unidades.Unidad.de(unidad)
        # Sin unidades de compra ni «Otra unidad…», no hay en qué más verla.
        hay_otra = bool(de_compra.get(insumo.pk) or enlaces[insumo.pk])
        fila = _Existencia(
            insumo,
            cifra(cantidad),
            unidad=unidad,
            en_unidad=cifra(en_ella.desde_opus(cantidad)) if unidad else "",
            ver_en=ver_en.campo(insumo) if hay_otra else None,
            otra_unidad=enlaces[insumo.pk],
        )
        if ve_costos and insumo.pk in costos:
            fila.costo_promedio = costos[insumo.pk]
            fila.costo_en_unidad = en_ella.costo_desde_opus(costos[insumo.pk]) if unidad else None
            fila.importe = cantidad * costos[insumo.pk]
        filas.append(fila)
    comun = almacenes.comun(obra)
    inicial_hecho = inicial is not None and inicial.estado in INVENTARIO_INICIAL_HECHO
    abre_inventario = INVENTARIO_INICIAL.edita(request.user, obra)
    # Solo a un almacén común le puede llegar otra obra en curso después de hacer el suyo.
    ofrece_otro = comun and inicial_hecho and abre_inventario
    contexto = {
        "obra": obra,
        "almacen_comun": comun,
        "surte_a": en_lista([o.nombre for o in almacenes.obras(comun)]) if comun else "",
        "existencias": filas,
        "hay_existencias": bool(cantidades),
        "buscado": buscado,
        "unidades_elegidas": [(k, v) for k, v in request.GET.items() if k.startswith("u-")],
        "ver_en": VER_EN,
        "da_de_alta": any(enlaces.values()),
        "ve_costos": ve_costos,
        "inicial": inicial,
        "inicial_hecho": inicial_hecho,
        "abre_inventario": abre_inventario,
        "otro_inventario_para": en_lista(
            [o.nombre for o in conteos.por_las_que_se_hace_otro(obra)] if ofrece_otro else []
        ),
    }
    return render(request, "almacen/existencias.html", contexto)
