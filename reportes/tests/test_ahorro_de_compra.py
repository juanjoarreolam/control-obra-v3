"""El reporte de ahorro de compra de una obra (spec #2, ticket #9): suma el ahorro de compra de
sus pedidos emitidos o cerrados (`Pedido.ahorro_de_compra`), por pedido y por insumo, y lo
exporta a Excel. Exige ver costos: lo abre quien además ve los reportes (dirección, control de
obra y contabilidad) o los montos de la bolsa (compras); residente, que ve costos sin ninguno de
los dos, no.

En este archivo el sintético trae la arena (MAT-ARE) como **varilla** en TON a 18,000.00 de Opus,
y el cemento (MAT-CEM) en SACO a 250.00. La varilla se pide en PZA (1 PZA = 0.00672 TON): 100 PZA a
110.00 son 0.672 TON, 12,096.00 de Opus contra 11,000.00 pedidos, ahorro 1,096.00. El cemento, 40
SACO a 265.00: 10,000.00 de Opus contra 10,600.00, ahorro -600.00. El pedido A los junta: 496.00.
Los pedidos se arman sin cotización, con su precio.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from compras import bolsa, empresas, pedidos, proveedores, recepciones
from compras.models import EstadoDePedido, Pedido
from compras.tests import test_recepciones as de_recepciones
from compras.tests.utiles import arboleda, requisitar
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario
from presupuesto.tests.utiles import archivo_sintetico, recursos_con
from reportes import ahorro_de_compra
from reportes.tests import accesos
from reportes.tests.test_excel import _bloque, _filas, _libro, _liga_al_excel
from tests.elementos import elemento, elementos, etiqueta, texto

pytestmark = pytest.mark.django_db

almacenista, foto = de_recepciones.almacenista, de_recepciones.foto

VARILLA = "MAT-ARE"
CEMENTO = "MAT-CEM"


def _sintetico() -> bytes:
    """El sintético con la varilla en TON a 18,000 y el cemento en SACO a 250."""
    recursos = recursos_con(
        VARILLA, Descripcion="Varilla corrugada", UnidadMedida="TON", CostoUnitario=D("18000")
    )
    next(r for r in recursos if r["Clave"] == CEMENTO).update(
        UnidadMedida="SACO", CostoUnitario=D("250")
    )
    return archivo_sintetico(recursos=recursos)


def _obra(**opciones):
    g = arboleda(contenido=_sintetico(), **opciones)
    g.obra.umbral_de_autorizacion = D("1000000")
    g.obra.save()
    return g


@pytest.fixture
def g():
    return _obra()


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


def _pedir(
    g, proveedor: str, empresa, *, cemento=None, varilla=False, estado=EstadoDePedido.EMITIDO
) -> Pedido:
    """Requisita y le pide a `proveedor` el cemento en `cemento` (cantidad, precio) y, con
    `varilla`, 100 PZA de varilla a 110.00. Sale emitido (`estado`): el motivo solo cuenta si
    rebasa el umbral de la obra (`_por_autorizar`)."""
    a_quien = proveedores.obtener_o_dar_de_alta(g.compras, proveedor)
    renglones, precios = [], []
    if varilla:
        pza = unidades.definir(g.compras, g.insumo(VARILLA), "PZA", D("0.00672"))
        renglones.append((g.muros(1), VARILLA, "100", pza))
        precios.append((D("110"), pza))
    if cemento:
        cantidad, precio = cemento
        renglones.append((g.muros(1), CEMENTO, cantidad))
        precios.append((D(precio), None))
    requisicion = requisitar(g, *renglones)
    del_pedido = [
        pedidos.Renglon(fila, D(renglon[2]), precio, unidad_de_compra=unidad)
        for fila, renglon, (precio, unidad) in zip(
            requisicion.renglones.order_by("pk"), renglones, precios, strict=True
        )
    ]
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        a_quien,
        empresa,
        del_pedido,
        motivo_de_autorizacion="No hay otro proveedor en la región",
    )
    assert pedido.estado == estado
    return pedido


def _por_autorizar(g, proveedor: str, empresa, **que) -> Pedido:
    """Como `_pedir`, con el umbral de la obra en 1,000.00 mientras se crea: queda por
    autorizar, sin folio ni fecha de emisión."""
    umbral = g.obra.umbral_de_autorizacion
    g.obra.umbral_de_autorizacion = D("1000")
    g.obra.save()
    pedido = _pedir(g, proveedor, empresa, estado=EstadoDePedido.POR_AUTORIZAR, **que)
    g.obra.umbral_de_autorizacion = umbral
    g.obra.save()
    return pedido


# El jueves 3 de diciembre a las 23:30 en Ciudad de México: en UTC ya es el viernes 4.
NOCHE = datetime.datetime(2026, 12, 4, 5, 30, tzinfo=datetime.UTC)


@pytest.fixture
def con_otros(g, robledo, time_machine):
    """El pedido A emitido (496.00) la noche del 3/12 y los que no cuentan: B cancelado (300.00),
    C por autorizar (200.00), D rechazado (500.00) y uno de otra obra (700.00). Devuelve A."""
    time_machine.move_to(NOCHE, tick=False)
    a = _pedir(g, "Aceros del Norte", robledo, cemento=("40", "265"), varilla=True)
    b = _pedir(g, "Materiales Laguna", robledo, cemento=("40", "242.50"))
    pedidos.cancelar(g.compras, b, "Se pidió dos veces")
    _por_autorizar(g, "Cementera del Valle", robledo, cemento=("40", "245"))
    d = _por_autorizar(g, "Concretos del Bajío", robledo, cemento=("40", "237.50"))
    pedidos.rechazar(g.direccion, d, "Pide otra cotización")
    otra = _obra(obra="Bosques Cedros", sufijo="-cedros")
    _pedir(otra, "Aceros del Norte", robledo, cemento=("40", "232.50"))
    return a


def test_solo_cuentan_los_pedidos_emitidos_o_cerrados_de_la_obra(g, con_otros):
    reporte = ahorro_de_compra.reporte(g.obra)

    assert reporte.total == D("496.00")
    assert [(fila.pedido, fila.ahorro) for fila in reporte.pedidos] == [(con_otros, D("496.00"))]


def test_de_un_pedido_cerrado_con_faltante_cuenta_lo_que_sigue_pedido(
    g, robledo, almacenista, foto
):
    pedido = _pedir(g, "Aceros del Norte", robledo, cemento=("40", "265"))
    (cemento,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {cemento: D("30")}, ficha_de_la_foto=foto(pedido))
    recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no hay en la región")

    reporte = ahorro_de_compra.reporte(g.obra)

    # 30 SACO: 7,500.00 de Opus contra 7,950.00, no los 40 que se pidieron (-600.00).
    assert reporte.total == D("-450.00")
    ((del_pedido,),) = [reporte.pedidos]
    assert (del_pedido.pedido.estado, del_pedido.importe, del_pedido.ahorro) == (
        EstadoDePedido.CERRADO,
        D("7950.00"),
        D("-450.00"),
    )
    ((del_cemento,),) = [reporte.insumos]
    assert (del_cemento.cantidad, del_cemento.ahorro) == (D("30"), D("-450.00"))


def _insumos(reporte) -> list[tuple]:
    return [
        (fila.insumo.clave, fila.cantidad, fila.costo_de_opus, fila.precio_promedio, fila.ahorro)
        for fila in reporte.insumos
    ]


def test_la_tabla_por_insumo_junta_los_pedidos(g, robledo):
    _pedir(g, "Aceros del Norte", robledo, cemento=("40", "265"))
    _pedir(g, "Materiales Laguna", robledo, cemento=("20", "240"))

    reporte = ahorro_de_compra.reporte(g.obra)

    # 15,000.00 de Opus contra 15,400.00: el precio promedio, 15,400.00 / 60 = 256.666…
    assert _insumos(reporte) == [(CEMENTO, D("60"), D("250.00"), D("256.67"), D("-400.00"))]
    assert reporte.total == D("-400.00")


def test_la_tabla_por_insumo_va_en_unidad_de_opus(g, con_otros):
    reporte = ahorro_de_compra.reporte(g.obra)

    # La varilla, 100 PZA = 0.672 TON: 11,000.00 / 0.672 = 16,369.047… por TON.
    assert _insumos(reporte) == [
        (VARILLA, D("0.672"), D("18000.00"), D("16369.05"), D("1096.00")),
        (CEMENTO, D("40"), D("250.00"), D("265.00"), D("-600.00")),
    ]


@pytest.fixture
def autorizado_otro_dia(g, robledo, time_machine):
    """El pedido de varilla se crea el jueves 3/12 a las 23:30 y queda por autorizar; diez
    minutos después se crea y se emite el de cemento; dirección autoriza el de varilla el viernes
    4/12 a las 23:40 (en UTC ya es sábado 5). Devuelve (el de cemento, el de varilla)."""
    time_machine.move_to(NOCHE, tick=False)
    de_varilla = _por_autorizar(g, "Aceros del Norte", robledo, varilla=True)
    time_machine.move_to(NOCHE + datetime.timedelta(minutes=10), tick=False)
    de_cemento = _pedir(g, "Materiales Laguna", robledo, cemento=("40", "265"))
    time_machine.move_to(NOCHE + datetime.timedelta(days=1, minutes=10), tick=False)
    pedidos.autorizar(g.direccion, de_varilla)
    return de_cemento, de_varilla


def test_la_fecha_es_la_de_emision_y_van_del_emitido_antes_al_emitido_despues(
    g, autorizado_otro_dia
):
    de_cemento, de_varilla = autorizado_otro_dia

    reporte = ahorro_de_compra.reporte(g.obra)

    # El de varilla se creó primero, pero se emitió al autorizarlo: va después y con esa fecha.
    assert [(fila.pedido, fila.fecha) for fila in reporte.pedidos] == [
        (de_cemento, datetime.date(2026, 12, 3)),
        (de_varilla, datetime.date(2026, 12, 4)),
    ]


def test_la_tabla_por_insumo_va_en_el_orden_de_la_clave(g, autorizado_otro_dia):
    reporte = ahorro_de_compra.reporte(g.obra)

    # El primer pedido del reporte es el de cemento (MAT-CEM); la varilla es MAT-ARE.
    assert reporte.pedidos[0].pedido.proveedor.nombre == "Materiales Laguna"
    assert [fila.insumo.clave for fila in reporte.insumos] == [VARILLA, CEMENTO]


def test_los_articulos_de_la_bolsa_no_cuentan(g, robledo):
    _pedir(g, "Aceros del Norte", robledo, cemento=("40", "265"))
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("10"))
    proveedor = proveedores.obtener_o_dar_de_alta(g.compras, "Ferretería Robles")
    pedidos.crear(
        g.compras, g.obra, proveedor, robledo, [pedidos.Renglon(guantes, D("10"), D("150"))]
    )
    cemento = g.insumo(CEMENTO)
    renglon_de_cemento = requisitar(g, (g.muros(1), CEMENTO, "20")).renglones.get()
    lentes = bolsa.pedir(g.residente, g.obra, "Lentes de seguridad", "pieza", D("4"))
    mixto = pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        robledo,
        [
            pedidos.Renglon(renglon_de_cemento, D("20"), D("240")),
            pedidos.Renglon(lentes, D("4"), D("75")),
        ],
    )

    reporte = ahorro_de_compra.reporte(g.obra)

    # El pedido solo de guantes no sale; el mixto, con su importe completo (4,800.00 + 300.00) y
    # el ahorro solo del cemento (5,000.00 - 4,800.00).
    assert [
        (fila.pedido.proveedor.nombre, fila.importe, fila.ahorro) for fila in reporte.pedidos
    ] == [
        ("Aceros del Norte", D("10600.00"), D("-600.00")),
        ("Ferretería Robles", D("5100.00"), D("200.00")),
    ]
    assert reporte.pedidos[1].pedido == mixto
    assert [fila.insumo for fila in reporte.insumos] == [cemento]
    assert reporte.total == D("-400.00")


# La pantalla y el Excel.


def _url(obra, ruta="reportes:ahorro"):
    return reverse(ruta, args=[obra.pk])


def _url_del_excel(obra):
    return _url(obra, "reportes:ahorro_excel")


def test_la_pantalla_dice_el_total_cada_pedido_y_cada_insumo(client, g, con_otros):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    assert texto(elemento(html, "[data-ahorro-total]")) == "$496.00"
    (del_pedido,) = elementos(html, "[data-ahorro-del-pedido]")
    assert texto(elemento(del_pedido, "[data-folio]")) == "CA-1"
    assert reverse("compras:pedido", args=[con_otros.pk]) in del_pedido
    assert texto(elemento(del_pedido, "[data-etiqueta=Proveedor]")) == "Aceros del Norte"
    assert texto(elemento(del_pedido, "[data-etiqueta=Fecha]")) == "03/12/2026"
    assert texto(elemento(del_pedido, "[data-etiqueta=Importe]")) == "$21,600.00"
    assert texto(elemento(del_pedido, "[data-etiqueta=Ahorro]")) == "$496.00"
    varilla, cemento = elementos(html, "[data-ahorro-del-insumo]")
    assert "Varilla corrugada" in texto(elemento(varilla, "[data-insumo]"))
    assert texto(elemento(varilla, "[data-etiqueta=Cantidad]")) == "0.672 TON"
    assert texto(elemento(varilla, "[data-etiqueta='Costo de Opus']")) == "$18,000.00"
    assert texto(elemento(varilla, "[data-etiqueta='Precio promedio']")) == "$16,369.05"
    assert texto(elemento(varilla, "[data-etiqueta=Ahorro]")) == "$1,096.00"
    assert texto(elemento(cemento, "[data-etiqueta=Cantidad]")) == "40 SACO"
    assert texto(elemento(cemento, "[data-etiqueta=Ahorro]")) == "\N{MINUS SIGN}$600.00"
    # El pie de cada tabla repite el total del lado.
    assert texto(elemento(html, "[data-total-por-pedido]")) == "$496.00"
    assert texto(elemento(html, "[data-total-por-insumo]")) == "$496.00"
    # La nota nombra los que cuentan con las palabras de sus estados, no «recibidos».
    nota = texto(elemento(html, "[data-nota-del-ahorro]"))
    assert all(e.label.lower() in nota for e in (EstadoDePedido.EMITIDO, EstadoDePedido.CERRADO))
    assert "recibidos" not in nota
    # Lo que no cuenta no sale: ni el cancelado, ni el por autorizar ni el rechazado.
    assert "Materiales Laguna" not in html
    assert "Cementera del Valle" not in html
    assert "Concretos del Bajío" not in html


def test_en_el_celular_el_folio_y_el_insumo_titulan_su_renglon(client, g, con_otros):
    """Como en el reporte de la bolsa: la celda de lo que es (`costo__que`) no lleva rótulo, así
    que en el celular va arriba, a lo ancho, y no en chico con «Folio» encima; las cifras sí."""
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    (del_pedido,) = elementos(html, "[data-ahorro-del-pedido]")
    assert "data-etiqueta" not in etiqueta(del_pedido, "[data-folio]")
    assert "data-etiqueta" not in etiqueta(
        elementos(html, "[data-ahorro-del-insumo]")[0], "[data-insumo]"
    )
    assert 'data-etiqueta="Ahorro"' in etiqueta(del_pedido, "[data-etiqueta=Ahorro]")  # control


def test_el_renglon_completo_de_cada_pedido_abre_el_pedido(client, g, con_otros):
    """DESIGN.md, «La regla de la tabla primero»: la tabla por pedido es ligada (`tabla--ligada`),
    y su liga es la del folio, que cubre el renglón."""
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    assert "tabla--ligada" in etiqueta(html, "[data-por-pedido]")
    (del_pedido,) = elementos(html, "[data-ahorro-del-pedido]")
    liga = reverse("compras:pedido", args=[con_otros.pk])
    assert f'<a class="folio" href="{liga}">' in elemento(del_pedido, "[data-folio]")


def test_sin_pedidos_lo_dice_en_lugar_de_las_tablas(client, g):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    assert "Aún no hay pedidos" in elemento(html, "[data-sin-pedidos]")
    assert elementos(html, "[data-ahorro-del-pedido]") == []
    assert texto(elemento(html, "[data-ahorro-total]")) == "$0.00"  # control: sí se pinta


def test_lo_abren_direccion_control_de_obra_contabilidad_y_compras(client, g):
    """Decisión del dueño (5/12/2026). Una sola obra para toda la matriz rol × pantalla: los 200
    y los 403 son control uno del otro, y el menú de Reportes lo ofrece a los mismos."""
    codigos = {
        "direccion": 200,
        "control-de-obra": 200,  # ve los reportes y costos, no la bolsa
        "contabilidad": 200,  # ve los reportes y costos, no la bolsa
        "compras": 200,  # ve la bolsa y costos, no los reportes
        "residente": 403,  # ve costos, pero ni los reportes ni la bolsa
        "almacenista": 403,
        "recursos-humanos": 403,
        None: 403,
    }
    quienes = {c: (accesos.con_el_rol(c, g.obra), codigo) for c, codigo in codigos.items()}

    pantallas = {"pantalla": _url(g.obra), "excel": _url_del_excel(g.obra)}
    fallas = accesos.fallas(client, quienes, pantallas)
    assert not fallas, "\n".join(fallas)
    con_rol_en_la_obra = {c: u for c, (u, _) in quienes.items() if c}
    en_el_menu = {
        c
        for c, usuario in con_rol_en_la_obra.items()
        if "reportes:ahorro" in _reportes_del_menu(client, usuario, g.obra)
    }
    assert en_el_menu == {"direccion", "control-de-obra", "contabilidad", "compras"}


def test_abrirlo_no_abre_el_reporte_de_la_bolsa(client, g):
    """Control de obra y contabilidad lo abren sin ver la bolsa: el reporte de la bolsa sigue
    siendo de quien ve sus montos, como compras (el control)."""
    bolsa = reverse("reportes:bolsa", args=[g.obra.pk])
    codigos = {}
    for clave in ("control-de-obra", "contabilidad", "compras"):
        client.force_login(accesos.con_el_rol(clave, g.obra))
        codigos[clave] = (client.get(_url(g.obra)).status_code, client.get(bolsa).status_code)

    assert codigos == {
        "control-de-obra": (200, 403),
        "contabilidad": (200, 403),
        "compras": (200, 200),
    }


def _reportes_del_menu(client, usuario, obra) -> list[str]:
    client.force_login(usuario)
    modulos = client.get(reverse("obras:obra", args=[obra.pk])).context["nav_modulos"]
    return [ir.ruta for grupo in modulos if grupo.titulo == "Reportes" for ir in grupo.ligas]


@pytest.mark.parametrize("url", [_url, _url_del_excel], ids=["pantalla", "excel"])
@pytest.mark.parametrize("ver", [Accion.VER_REPORTES, Accion.VER_BOLSA], ids=["reportes", "bolsa"])
def test_ver_los_reportes_o_la_bolsa_lo_abre_solo_con_ver_costos(client, g, url, ver):
    admin = crear_administrador("admin-de-roles")
    sin_costos = con_rol(admin, crear_usuario("sin-costos"), g.obra, ver)
    con_costos = con_rol(admin, crear_usuario("con-costos"), g.obra, ver, Accion.VER_COSTOS)

    assert "reportes:ahorro" not in _reportes_del_menu(client, sin_costos, g.obra)
    assert client.get(url(g.obra)).status_code == 403
    assert "reportes:ahorro" in _reportes_del_menu(client, con_costos, g.obra)
    assert client.get(url(g.obra)).status_code == 200


@pytest.mark.parametrize("url", [_url, _url_del_excel], ids=["pantalla", "excel"])
def test_ver_costos_y_los_pedidos_sin_los_reportes_ni_la_bolsa_no_lo_abre(client, g, url):
    admin = crear_administrador("admin-de-roles")
    sin_ellos = con_rol(
        admin, crear_usuario("sin-ellos"), g.obra, Accion.VER_PEDIDOS, Accion.VER_COSTOS
    )
    con_los_reportes = con_rol(
        admin,
        crear_usuario("con-los-reportes"),
        g.obra,
        Accion.VER_PEDIDOS,
        Accion.VER_COSTOS,
        Accion.VER_REPORTES,
    )

    assert "reportes:ahorro" not in _reportes_del_menu(client, sin_ellos, g.obra)
    assert client.get(url(g.obra)).status_code == 403
    assert "reportes:ahorro" in _reportes_del_menu(client, con_los_reportes, g.obra)
    assert client.get(url(g.obra)).status_code == 200


# ADR 0004: quien no lo abre no ve ningún monto, y nadie edita el reporte.


def test_quien_no_lo_abre_no_ve_ningun_monto(client, g, con_otros):
    client.force_login(g.direccion)
    con_permiso = client.get(_url(g.obra))
    assert muestra_monto(con_permiso, D("496.00"))

    client.force_login(accesos.con_el_rol("residente", g.obra))  # ve costos, no los reportes
    sin_permiso = client.get(_url(g.obra))
    assert sin_permiso.status_code == 403
    assert not muestra_monto(sin_permiso, D("496.00"))


def test_no_tiene_controles_y_enviarle_algo_da_403(client, g):
    client.force_login(g.direccion)

    contenido = elemento(client.get(_url(g.obra)).text, "#contenido")

    assert "Ahorro de compra" in contenido  # control: la pantalla sí se pinta
    assert 'method="post"' not in contenido
    assert client.post(_url(g.obra)).status_code == 403
    assert client.post(_url_del_excel(g.obra)).status_code == 403


def _con_decimales(fila) -> tuple:
    return tuple(D(str(celda)) if isinstance(celda, int | float) else celda for celda in fila)


def _tabla(filas, *encabezado: str) -> list[tuple]:
    return [_con_decimales(f[: len(encabezado)]) for f in _bloque(filas, *encabezado)]


PEDIDOS = "Folio", "Proveedor", "Fecha", "Importe", "Ahorro"
INSUMOS = "Insumo", "Unidad", "Cantidad", "Costo de Opus", "Precio promedio", "Ahorro"


def test_el_excel_trae_lo_mismo_que_la_pantalla(client, g, con_otros):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text
    respuesta = client.get(_url_del_excel(g.obra))

    assert _liga_al_excel(html, _url_del_excel(g.obra))
    hoja = _libro(respuesta)
    assert hoja.title == "Ahorro de compra"
    assert 'filename="ahorro-de-compra-bosques-arboleda.xlsx"' in respuesta["Content-Disposition"]
    filas = _filas(hoja)
    assert filas[0][: len(PEDIDOS)] == PEDIDOS
    assert _tabla(filas, *PEDIDOS) == [
        ("CA-1", "Aceros del Norte", datetime.datetime(2026, 12, 3), D("21600.00"), D("496.00")),
        ("Total", None, None, None, D("496.00")),
    ]
    assert _tabla(filas, *INSUMOS) == [
        (
            "MAT-ARE Varilla corrugada",
            "TON",
            D("0.672"),
            D("18000.00"),
            D("16369.05"),
            D("1096.00"),
        ),
        (
            "MAT-CEM " + g.insumo(CEMENTO).descripcion,
            "SACO",
            D("40"),
            D("250.00"),
            D("265.00"),
            D("-600.00"),
        ),
        ("Total", None, None, None, None, D("496.00")),
    ]
    # Las mismas filas que la pantalla, con sus mismas cifras.
    (del_pedido,) = elementos(html, "[data-ahorro-del-pedido]")
    assert muestra_monto(elemento(del_pedido, "[data-etiqueta=Ahorro]"), D("496.00"))
    assert len(elementos(html, "[data-ahorro-del-insumo]")) == 2
    datos = {fila[0]: fila[1] for fila in _bloque(filas, "Reporte de ahorro de compra")}
    # El subtítulo de la pantalla es el que el Excel pone junto al nombre del reporte.
    ((_, contra, *_),) = [fila for fila in filas if fila[0] == "Reporte de ahorro de compra"]
    assert texto(elemento(html, "[data-contra]")) == f"{contra}, sin IVA"
    assert datos["Obra"] == "Bosques Arboleda"
    assert datos["Importes"] == "Sin IVA"
    assert datos["Nota"] in html


def test_sin_pedidos_el_excel_lo_dice_como_la_pantalla(client, g):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text
    filas = _filas(_libro(client.get(_url_del_excel(g.obra))))

    ((nota, *demas),) = _bloque(filas, *PEDIDOS)
    assert nota in elemento(html, "[data-sin-pedidos]")
    assert not any(demas)
