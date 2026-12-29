"""«Cumbres», el almacén que surte a varias etapas, ya trabajando, para probar su reporte de costo
(#220) por el camino de siempre: pedidos que se reciben, salidas a una partida, traspasos y ajustes.

`cumbres_de_siempre` es el almacén del ticket: Etapa 1 recibió 100 bulto de cemento a $200.00 y usó
60; Etapa 2 recibió 20 a $230.00 y usó 50. Promedio, $205.00."""

import datetime
from decimal import Decimal as D

from django.contrib.auth import get_user_model

from almacen import ajustes, salidas, traspasos
from almacen.models import MotivoDeAjuste
from almacen.tests.inventario_inicial import direccion_de
from compras import pagos
from compras.models import Pedido
from compras.tests.cumbres import CEMENTO, Etapa, cumbres
from obras.models import Obra
from obras.tests.utiles import asignar, crear_usuario
from reportes import costo

HOY = datetime.date(2026, 10, 20)


def cumbres_de_siempre(bucket, etapas: int = 2) -> list[Etapa]:
    una, otra, *mas = cumbres(etapas)
    una.recibe("100", "200", CEMENTO, bucket=bucket)
    otra.recibe("20", "230", CEMENTO, bucket=bucket)
    usa(una, "60")
    usa(otra, "50")
    return [una, otra, *mas]


def usa(e: Etapa, cantidad: str, clave: str = CEMENTO, edificio: int = 1):
    """Una salida a «Muros» de la obra; la salida."""
    cabo = get_user_model().objects.filter(username="cabo").first() or crear_usuario("cabo")
    return salidas.registrar(
        e.almacenista, e.insumo(clave), e.muros(edificio), D(cantidad), recibe=cabo
    )


def ajusta(e: Etapa, cantidad: str, clave: str = CEMENTO, *, en_mas: bool = False) -> None:
    """Un ajuste solicitado desde la obra y ya autorizado."""
    ajuste = ajustes.solicitar(
        e.almacenista, e.insumo(clave), D(cantidad), en_mas=en_mas, motivo=MotivoDeAjuste.MERMA
    )
    ajustes.autorizar(direccion_de(e.obra), ajuste)


def manda(de: Etapa, a: Etapa, cantidad: str, clave: str = CEMENTO) -> None:
    """Un traspaso del almacén de `de` al de `a`, que llega completo."""
    traspaso = traspasos.enviar(
        de.almacenista, de.obra, a.obra, [traspasos.PorEnviar(de.insumo(clave), D(cantidad))]
    )
    (renglon,) = traspaso.renglones.all()
    traspasos.recibir(a.almacenista, traspaso, {renglon: D(cantidad)})


def paga(e: Etapa, monto: str) -> None:
    """Un pago sin factura, con IVA, del primer pedido de la obra."""
    contabilidad = crear_usuario(f"contabilidad-{e.obra.pk}")
    asignar(contabilidad, "contabilidad", e.obra)
    pedido = Pedido.objects.filter(obra=e.obra).earliest("pk")
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D(monto), referencia="SPEI")


def reporte(e: Etapa, al: datetime.date = HOY) -> costo.DeLaObra:
    """El que lee quien ve costos en todas las obras."""
    return costo.de_la_obra(e.obra, al, con_bolsa=True, ve_costos_en=Obra.objects.all())


def movido(suyo: costo.DeLaObra, clave: str = CEMENTO) -> dict[str, tuple]:
    """{obra: (entró, usó, tomó, importe de lo que tomó)} de esa clave en Material entre obras."""
    return {
        r.obra.nombre: (r.entro, r.uso, r.tomo, r.importe_de_lo_que_tomo)
        for del_insumo in suyo.entre_obras
        if del_insumo.insumo.clave == clave
        for r in del_insumo.renglones
    }


def material(suyo: costo.DeLaObra) -> D:
    """Lo que cuesta el material en el reporte de una obra: Materiales y equipo y lo que no cubre
    ninguna partida. Solo sirve sin nómina, gastos ni contratos."""
    return suyo.por_tipo[0].real + suyo.sin_partida.real


def cierra(cuadre: costo.Cuadre) -> bool:
    entro = cuadre.comprado + cuadre.compras_previas + cuadre.traspasos + cuadre.ajustes
    return entro - cuadre.en_almacen == cuadre.consumido
