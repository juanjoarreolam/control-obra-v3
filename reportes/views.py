"""Pantallas del reporte de costo (ADR 0016), del reporte de la bolsa, del de ahorro de compra y de
la consulta de la bolsa de indirectos.

    obra     -> la vista de la obra: por tipo de insumo, el cuadre del almacén, el material
                entre obras si comparte almacén, la bolsa, los indirectos, los contratistas y la
                nómina, acumulados al día que se pide (`?al=`, hoy por omisión)
    partidas -> por partida de control, de la obra, de un tipo (`?tipo=vivienda`, si la obra trae
                los dos), de un presupuesto (`?presupuesto=`) o de un lote (`?lote=`, que pone su
                presupuesto; si llega con otro presupuesto, se ve ese presupuesto); un
                presupuesto o un lote elegidos mandan igual sobre un tipo que no es el suyo. Un
                presupuesto o un lote de otra obra, o un tipo que la obra no trae, da 404
    semanas  -> por semana de la obra, con «Antes de la app» primero y los acumulados
    bolsa    -> el reporte de la bolsa (`reportes.de_la_bolsa`), con lo recibido al día que se
                pide; `bolsa_excel` es lo mismo en un libro, para quien abre la pantalla
    ahorro   -> el reporte de ahorro de compra (`reportes.ahorro_de_compra`), de hoy: no se elige
                fecha; `ahorro_excel` es lo mismo en un libro, para quien abre la pantalla
    indirectos -> la bolsa de indirectos de la obra (`pagos.bolsa_de_indirectos`), de hoy: su
                  total, lo cargado, lo disponible, sus gastos y sus artículos, sin Excel. La
                  abre quien abre el reporte de costo de la obra (`acceso.REPORTE_DE_COSTO`);
                  403 si no, o si envía algo

Las tres primeras son vistas hermanas del mismo reporte: comparten ese día y se navegan con las
pestañas de arriba.

El día del acumulado («Acumulado al»; la fecha de corte es otra cosa: la de una obra en curso)
llega como `?al=AAAA-MM-DD`: vacía es hoy, una futura se toma como hoy (lo que no ha pasado no
está registrado) y una que no es fecha da 404. La lee `fecha_pedida`, como la semana de «Por
pagar a contratistas» (`reportes.views_por_pagar`).

Las del costo exigen «ver reportes» y «ver costos» en la obra (`reportes.acceso`): sin montos el
reporte no es nada. Lo que no cubre ninguna partida liga a «Por revisar», en las partidas de
control, solo a quien las abre (`presupuesto.acceso.PARTIDAS`), y su renglón de la bolsa, al reporte
de la bolsa a ese mismo día, solo a quien lo abre: quien ve los montos de la bolsa. Quien no los ve
(`acceso.ve_la_bolsa`) lee la vista de la obra, la de por semana y sus Excel sin ella, y la de por
partida con notas que no la nombran. Si la obra comparte almacén, el cuadre es para quien ve costos
en todas las que surte, y «Material entre obras» lleva solo las obras donde los ve
(`acceso.donde_ve_costos`).
"""

import datetime
from urllib.parse import urlencode

from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from almacen import almacenes
from cuentas import enviados
from obras.models import Obra
from pagos import bolsa_de_indirectos
from presupuesto import vigente
from presupuesto.acceso import PARTIDAS
from presupuesto.hoja_de_excel import descarga
from reportes import acceso, ahorro_de_compra, costo, de_la_bolsa, excel, notas


def obra(request, obra_pk):
    obra = _del_reporte(request, obra_pk)
    al = _acumulado_al(request)
    reporte = _de_la_obra(request, obra, al)
    contexto = {
        "obra": obra,
        "reporte": reporte,
        "notas": notas.de_la_obra(reporte),
        "hoy": timezone.localdate(),
        "vista": "obra",
        "liga_a_los_pendientes": PARTIDAS.abre(request.user, obra),
        "liga_a_la_bolsa": (
            _liga("reportes:bolsa", obra, al=al)
            if acceso.REPORTE_DE_LA_BOLSA.abre(request.user, obra)
            else None
        ),
        "excel": _liga("reportes:obra_excel", obra, al=al),
    }
    return render(request, "reportes/obra.html", contexto)


def obra_excel(request, obra_pk):
    obra = _del_reporte(request, obra_pk)
    reporte = _de_la_obra(request, obra, _acumulado_al(request))
    return _descarga(excel.de_la_obra(reporte), reporte, "obra")


def _de_la_obra(request, obra, al) -> costo.DeLaObra:
    """La vista de la obra, para la pantalla y su Excel, con lo que quien la pide puede ver: la
    bolsa y, si comparte almacén, lo de las demás obras donde ve costos."""
    return costo.de_la_obra(
        obra,
        al,
        con_bolsa=acceso.ve_la_bolsa(request.user, obra),
        costos_en=acceso.donde_ve_costos(request.user, almacenes.las_de_su_almacen(obra)),
    )


def partidas(request, obra_pk):
    obra = _del_reporte(request, obra_pk)
    presupuestos = vigente.lista_de_presupuestos(obra).en_orden
    presupuesto, lote, tipo = _filtro(request, presupuestos)
    al = _acumulado_al(request)
    reporte = costo.por_partida(
        obra,
        al,
        lote=lote,
        presupuesto=presupuesto,
        tipo=tipo,
        con_bolsa=acceso.ve_la_bolsa(request.user, obra),
    )
    contexto = {
        "obra": obra,
        "reporte": reporte,
        "notas": notas.por_partida(reporte),
        # El filtro de tipo sale solo si la obra trae los dos.
        "tipos": list(dict.fromkeys(p.tipo for p in presupuestos)),
        "presupuestos": presupuestos,
        "lotes": [
            (p, lote)
            for p in presupuestos
            if presupuesto in (None, p) and tipo in (None, p.tipo)
            for lote in vigente.lotes(p)
        ],
        "hoy": timezone.localdate(),
        "vista": "partidas",
        "liga_a_los_pendientes": PARTIDAS.abre(request.user, obra),
        "excel": _liga(
            "reportes:partidas_excel",
            obra,
            al=al,
            tipo=tipo,
            presupuesto=presupuesto and presupuesto.pk,
            lote=lote and lote.pk,
        ),
    }
    return render(request, "reportes/partidas.html", contexto)


def partidas_excel(request, obra_pk):
    obra = _del_reporte(request, obra_pk)
    presupuesto, lote, tipo = _filtro(request, vigente.lista_de_presupuestos(obra).en_orden)
    reporte = costo.por_partida(
        obra,
        _acumulado_al(request),
        lote=lote,
        presupuesto=presupuesto,
        tipo=tipo,
        con_bolsa=acceso.ve_la_bolsa(request.user, obra),
    )
    return _descarga(excel.por_partida(reporte), reporte, "por-partida")


def semanas_de_la_obra(request, obra_pk):
    obra = _del_reporte(request, obra_pk)
    al = _acumulado_al(request)
    reporte = costo.por_semana(obra, al, con_bolsa=acceso.ve_la_bolsa(request.user, obra))
    contexto = {
        "obra": obra,
        "reporte": reporte,
        "notas": notas.por_semana(reporte),
        "hoy": timezone.localdate(),
        "vista": "semanas",
        "excel": _liga("reportes:semanas_excel", obra, al=al),
    }
    return render(request, "reportes/semanas.html", contexto)


def semanas_excel(request, obra_pk):
    obra = _del_reporte(request, obra_pk)
    reporte = costo.por_semana(
        obra, _acumulado_al(request), con_bolsa=acceso.ve_la_bolsa(request.user, obra)
    )
    return _descarga(excel.por_semana(reporte), reporte, "por-semana")


def bolsa(request, obra_pk):
    obra = _de_la_bolsa(request, obra_pk)
    reporte = de_la_bolsa.reporte(obra, _acumulado_al(request))
    contexto = {
        "obra": obra,
        "reporte": reporte,
        "notas": notas.de_la_bolsa(reporte),
        "hoy": timezone.localdate(),
        "excel": _liga("reportes:bolsa_excel", obra, al=reporte.al),
    }
    return render(request, "reportes/bolsa.html", contexto)


def bolsa_excel(request, obra_pk):
    obra = _de_la_bolsa(request, obra_pk)
    reporte = de_la_bolsa.reporte(obra, _acumulado_al(request))
    nombre = f"bolsa-{slugify(obra.nombre)}-{reporte.al.isoformat()}.xlsx"
    return descarga(excel.de_la_bolsa(reporte), nombre)


def ahorro(request, obra_pk):
    obra = _del_ahorro(request, obra_pk)
    reporte = ahorro_de_compra.reporte(obra)
    contexto = {
        "obra": obra,
        "reporte": reporte,
        "notas": notas.de_ahorro_de_compra(reporte),
        "excel": reverse("reportes:ahorro_excel", args=[obra.pk]),
    }
    return render(request, "reportes/ahorro.html", contexto)


def ahorro_excel(request, obra_pk):
    obra = _del_ahorro(request, obra_pk)
    libro = excel.de_ahorro_de_compra(ahorro_de_compra.reporte(obra))
    return descarga(libro, f"ahorro-de-compra-{slugify(obra.nombre)}.xlsx")


def indirectos(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    acceso.REPORTE_DE_COSTO.exigir(request.user, obra, envia=request.method == "POST")
    return render(
        request,
        "reportes/indirectos.html",
        {
            "obra": obra,
            "bolsa": bolsa_de_indirectos.de(obra),
            "de_toda_la_obra": notas.BOLSA_DE_INDIRECTOS_DE_TODA_LA_OBRA,
        },
    )


def _liga(nombre: str, obra, **filtros) -> str:
    """La ruta de la obra con el día del acumulado y los filtros que la vista tiene en pantalla."""
    parametros = {clave: valor for clave, valor in filtros.items() if valor is not None}
    return f"{reverse(nombre, args=[obra.pk])}?{urlencode(parametros)}"


def _descarga(libro: bytes, reporte, vista: str) -> HttpResponse:
    """El libro como adjunto: `costo-<obra>-<vista>-<acumulado al>.xlsx`."""
    nombre = f"costo-{slugify(reporte.obra.nombre)}-{vista}-{reporte.al.isoformat()}.xlsx"
    return descarga(libro, nombre)


def _del_reporte(request, obra_pk) -> Obra:
    """La obra, si el usuario ve sus reportes y sus costos; 403 si no."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    acceso.REPORTE_DE_COSTO.exigir(request.user, obra)
    return obra


def _de_la_bolsa(request, obra_pk) -> Obra:
    """La obra, si el usuario ve los montos de su bolsa; 403 si no, o si envía algo."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    acceso.REPORTE_DE_LA_BOLSA.exigir(request.user, obra, envia=request.method == "POST")
    return obra


def _del_ahorro(request, obra_pk) -> Obra:
    """La obra, si el usuario ve costos y además los reportes o los montos de la bolsa; 403 si
    no, o si envía algo."""
    obra = get_object_or_404(Obra, pk=obra_pk)
    acceso.AHORRO_DE_COMPRA.exigir(request.user, obra, envia=request.method == "POST")
    return obra


def _filtro(request, presupuestos) -> tuple:
    """El (presupuesto, lote, tipo) que pide el filtro de la vista por partida; cada uno None
    sin él. El tipo llega por su valor (`?tipo=vivienda`) y sale como `TipoDePresupuesto`. Un
    lote pone su presupuesto, y un presupuesto de otro tipo deja sin efecto el tipo, como un
    presupuesto al lote de otro; 404 si alguno no es de la obra (un tipo, si la obra no trae
    presupuestos de él)."""
    tipo = next((p.tipo for p in presupuestos if p.tipo == request.GET.get("tipo")), None)
    if tipo is None and request.GET.get("tipo"):
        raise Http404
    presupuesto = _elegido(presupuestos, request.GET.get("presupuesto"))
    lote = None
    if pedido := request.GET.get("lote"):
        de_quien = {
            str(lote.pk): (p, lote)
            for p in presupuestos
            for lote in (*vigente.lotes(p), *vigente.lotes_retirados(p))
        }
        if pedido not in de_quien:
            raise Http404
        # Si se cambió el presupuesto, el lote del otro ya no aplica: se ve el presupuesto.
        if presupuesto in (None, de_quien[pedido][0]):
            presupuesto, lote = de_quien[pedido]
    if presupuesto is not None and presupuesto.tipo != tipo:
        tipo = None
    return presupuesto, lote, tipo


def _elegido(presupuestos, pedido):
    """El presupuesto vigente de la obra que pide el filtro (None sin filtro); 404 si no es."""
    if not pedido:
        return None
    elegido = next((p for p in presupuestos if str(p.pk) == pedido), None)
    if elegido is None:
        raise Http404
    return elegido


def fecha_pedida(request, clave: str) -> datetime.date | None:
    """La fecha de `?<clave>=AAAA-MM-DD`: None si va vacía; 404 si no es fecha."""
    pedida = request.GET.get(clave)
    if not pedida:
        return None
    if (leida := enviados.fecha(pedida)) is None:
        raise Http404
    return leida


def _acumulado_al(request) -> datetime.date:
    hoy = timezone.localdate()
    return min(fecha_pedida(request, "al") or hoy, hoy)
