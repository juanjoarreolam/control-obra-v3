"""Lo que el SAT no encuentra («No Encontrado») no cuenta, no resta, no sustituye y no se liga
hasta que el SAT lo reconozca; cada envío del script lo vuelve a consultar, junto con lo que quedó
sin consultar. Lo que sigue sin consultar cuenta como vigente, para que una caída del SAT no frene
los pagos (ADR 0035).

COD-7, de la Constructora Obra Demo (COD150311QX2) a María Rosales (ROGM750312K45): una varilla a
$1,800.00 más IVA, $2,088.00, con A1 ligada por lo mismo. Las facturas se guardan directo en la
base, con su estatus en el SAT (`ligar_al_pedido.Escenario`); las del script llegan en XML.
"""

import re
from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from cfdi.memoria import NO_ENCONTRADO as RESPUESTA_NO_ENCONTRADO
from cfdi.memoria import VIGENTE as RESPUESTA_VIGENTE
from compras import bandeja, cuadre, empresas, facturas, por_pagar, token_del_script
from compras.models import Comprobante, SituacionDeLaFactura, TipoDeComprobante
from compras.tests.cfdis import EMISOR, RECEPTOR, facturas_distintas
from compras.tests.ligar_al_pedido import LIGADA, SIN_CONSULTAR, VIGENTE, Escenario, dia, validado
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

NO_ENCONTRADO = {
    "estado": "No Encontrado",
    "codigo_estatus": "N - 602: Comprobante no encontrado.",
    "validacion_efos": "",
}
NO_ENCONTRADO_601 = NO_ENCONTRADO | {
    "codigo_estatus": "N - 601: La expresión impresa proporcionada no es válida."
}
EXPIRADO = VIGENTE | {"estado": "Expirado"}


@pytest.fixture
def c():
    """COD-7 con A1 ligada; Renata liga y ve costos en la obra."""
    admin = crear_administrador("admin-del-sat")
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    rosales = validado(admin, "María Rosales Gómez", EMISOR)
    obra = crear_obra("Bosques del Sur")
    c = Escenario(admin, demo, None, obra, None, None, rosales, None)
    c.pedido("COD-7", obra, (("Varilla corrugada 3/8", "1", "1800.00"),))
    c.factura("A-1", "2088.00", dia(11, 2), emisor=EMISOR, pedido=c.cod7, situacion=LIGADA)
    c.renata = con_rol(
        admin, crear_usuario("renata"), obra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS
    )
    return c


def _factura(c, folio, importe, **kw):
    return c.factura(folio, importe, dia(11, 5), emisor=EMISOR, **kw)


def _egreso(c, folio, importe, **kw):
    return c.factura(folio, importe, dia(11, 8), emisor=EMISOR, tipo=TipoDeComprobante.EGRESO, **kw)


def _consultados(sat_en_memoria) -> list[str]:
    """Los UUID que recibió el SAT, en orden."""
    return [e.split("&")[0].removeprefix("?id=") for e in sat_en_memoria.expresiones]


def _de_nuevo(comprobante) -> Comprobante:
    return Comprobante.objects.get(pk=comprobante.pk)


# Lo que no cuenta.


def test_la_ligada_que_pasa_a_no_encontrado_deja_de_contar_y_el_pedido_vuelve_a_faltar(
    c, sat_en_memoria
):
    a1 = c.facturas["A-1"]
    assert cuadre.de(c.cod7).facturado == D("2088.00")  # control: hoy cuenta
    sat_en_memoria.responder(a1.uuid, RESPUESTA_NO_ENCONTRADO)

    facturas.revisar_estatus_del_pedido(c.cod7)

    del_pedido = cuadre.de(c.cod7)
    assert (del_pedido.facturado, del_pedido.falta_por_facturar) == (D("0.00"), D("2088.00"))
    assert del_pedido.facturas == [a1]  # sigue ligada: no se desliga sola
    assert _de_nuevo(a1).situacion == SituacionDeLaFactura.LIGADA


def test_un_egreso_no_encontrado_no_resta_de_lo_por_pagar_y_el_cuadre_dice_por_que(c):
    nc9 = _egreso(c, "NC-9", "1740.00", acredita=("A-1",))
    assert por_pagar.de(c.cod7).por_pagar == D("348.00")  # control: vigente, resta

    Comprobante.objects.filter(pk=nc9.pk).update(**NO_ENCONTRADO)

    assert por_pagar.de(c.cod7).por_pagar == D("2088.00")
    del_pedido = cuadre.de(c.cod7)
    assert del_pedido.facturado == D("2088.00")
    ((egreso, no_resta),) = del_pedido.egresos_y_por_que_no_restan
    assert (egreso, no_resta.label) == (nc9, "no resta: el SAT no lo encuentra")


def test_una_por_ligar_no_encontrada_no_es_candidata_ni_hace_pedido_por_facturar_y_no_se_liga(c):
    facturas.desligar(c.renata, c.facturas["A-1"], c.cod7)  # COD-7 vuelve a faltar
    a7 = _factura(c, "A-7", "2088.00", sat=NO_ENCONTRADO)
    a8 = _factura(c, "A-8", "1160.00")  # control: vigente

    assert facturas.candidatas(c.renata, c.cod7) == [c.facturas["A-1"], a8]
    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        facturas.ligar(c.renata, a7, c.cod7)

    assert str(rechazo.value) == (
        "La factura A-7 no está en el SAT (No Encontrado): no se liga hasta que el SAT la "
        "reconozca."
    )
    assert _de_nuevo(a7).situacion == SituacionDeLaFactura.POR_LIGAR
    facturas.ligar(c.renata, a8, c.cod7)  # control
    assert cuadre.de(c.cod7).facturado == D("1160.00")


def test_un_pedido_cuya_unica_por_ligar_no_se_encuentra_no_sale_en_pedidos_por_facturar(c):
    facturas.desligar(c.renata, c.facturas["A-1"], c.cod7)
    Comprobante.objects.filter(pk=c.facturas["A-1"].pk).update(
        consultado_en=timezone.now(), **NO_ENCONTRADO
    )

    assert bandeja.pedidos_por_facturar(c.renata, c.promotora) == []

    # Control: la misma, vigente, sí lo hace pedido por facturar.
    Comprobante.objects.filter(pk=c.facturas["A-1"].pk).update(**VIGENTE)
    assert [p.pedido for p in bandeja.pedidos_por_facturar(c.renata, c.promotora)] == [c.cod7]


def test_una_sin_consultar_se_liga_y_cuenta(c):
    facturas.desligar(c.renata, c.facturas["A-1"], c.cod7)
    a5 = _factura(c, "A-5", "1160.00", sat=SIN_CONSULTAR)

    facturas.ligar(c.renata, a5, c.cod7)

    assert cuadre.de(c.cod7).facturado == D("1160.00")


def test_la_sustituta_no_encontrada_no_sustituye_y_la_sustituida_sigue_contando(c):
    _factura(
        c, "S-1", "1700.00", sustituye=("A-1",), sat=NO_ENCONTRADO, pedido=c.cod7, situacion=LIGADA
    )

    del_pedido = cuadre.de(c.cod7)

    assert del_pedido.facturado == D("2088.00")  # A1, sin S
    assert [(f.folio_mostrado, f.sustituida) for f in del_pedido.facturas] == [
        ("A-1", False),
        ("S-1", False),
    ]


def test_el_egreso_no_encontrado_que_sustituye_a_otro_no_le_quita_lo_que_resta(c):
    _egreso(c, "NC-1", "348.00", acredita=("A-1",))
    e2 = _egreso(c, "NC-2", "290.00", sustituye=("NC-1",), sat=NO_ENCONTRADO)

    del_pedido = cuadre.de(c.cod7)

    assert del_pedido.facturado == D("1740.00")  # 2,088.00 - 348.00: NC-1 sigue restando
    assert [e.folio for e in del_pedido.egresos_que_restan] == ["1"]
    assert e2 not in del_pedido.egresos_que_restan


def test_601_y_602_se_tratan_igual_y_expirado_se_muestra_tal_cual_y_cuenta(c):
    facturas.desligar(c.renata, c.facturas["A-1"], c.cod7)
    a2 = _factura(c, "A-2", "100.00", sat=NO_ENCONTRADO)
    a3 = _factura(c, "A-3", "200.00", sat=NO_ENCONTRADO_601)
    a4 = _factura(c, "A-4", "300.00", sat=EXPIRADO)

    assert [f.no_cuenta_en_el_sat for f in (a2, a3, a4)] == [True, True, False]
    assert a4.estatus == "Expirado"
    assert facturas.candidatas(c.renata, c.cod7) == [c.facturas["A-1"], a4]
    facturas.ligar(c.renata, a4, c.cod7)
    assert cuadre.de(c.cod7).facturado == D("300.00")


def test_revisar_las_marcadas_dice_que_cambiaron_las_cifras_si_una_pasa_a_no_encontrado(
    c, sat_en_memoria
):
    facturas.desligar(c.renata, c.facturas["A-1"], c.cod7)
    a6 = _factura(c, "A-6", "1160.00")
    a8 = _factura(c, "A-8", "580.00")

    sin_cambio = facturas.revisar_estatus_de_las_marcadas(c.cod7, [a8])
    sat_en_memoria.responder(a6.uuid, RESPUESTA_NO_ENCONTRADO)
    con_cambio = facturas.revisar_estatus_de_las_marcadas(c.cod7, [a6])

    assert (sin_cambio.cambiaron_las_cifras, con_cambio.cambiaron_las_cifras) == (False, True)


# La reconsulta de cada envío del script.


def _no_encontradas(c, cuantas: int):
    """`cuantas` facturas por ligar que el SAT no encontró, consultadas una cada día a partir del
    1 nov: la primera, la de hace más."""
    hechas = []
    for n in range(cuantas):
        f = _factura(c, f"N-{n + 1}", "116.00", sat=NO_ENCONTRADO)
        Comprobante.objects.filter(pk=f.pk).update(
            consultado_en=timezone.make_aware(timezone.datetime(2026, 11, 1 + n, 9))
        )
        hechas.append(_de_nuevo(f))
    return hechas


def test_un_envio_del_script_consulta_lo_nuevo_lo_sin_consultar_y_lo_no_encontrado_hasta_20(
    c, sat_en_memoria, archivos_en_memoria
):
    sin_consultar = [
        _factura(c, f"S-{n}", "116.00", sat=SIN_CONSULTAR, subida=dia(11, 10 - n)) for n in (1, 2)
    ]
    no_encontradas = _no_encontradas(c, 25)
    ligada = no_encontradas[3]
    Comprobante.objects.filter(pk=ligada.pk).update(situacion=LIGADA, pedido=c.cod7)
    Comprobante.objects.filter(pk=c.facturas["A-1"].pk).update(situacion="por_ligar", pedido=None)

    resultados = facturas.subir(c.admin, facturas_distintas(1, 4), por_el_script=True)

    nuevas = [r.comprobante.uuid for r in resultados]
    assert [r.que_paso for r in resultados] == [facturas.QuePaso.NUEVA] * 3
    assert _consultados(sat_en_memoria) == [
        *nuevas,
        # las 5 no encontradas de sus lugares, la que se consultó hace más primero
        *(f.uuid for f in no_encontradas[:5]),
        # las dos sin consultar, la que se subió primero antes (S-2 el 8 nov, S-1 el 9)
        sin_consultar[1].uuid,
        sin_consultar[0].uuid,
        # y 10 no encontradas más, hasta 20
        *(f.uuid for f in no_encontradas[5:15]),
    ]
    assert len(sat_en_memoria.expresiones) == 20
    assert [_de_nuevo(f).estado for f in no_encontradas] == ["Vigente"] * 15 + [
        "No Encontrado"
    ] * 10
    # La ligada que el SAT ya reconoce vuelve a contar.
    assert cuadre.de(c.cod7).facturado == D("116.00")


@pytest.mark.parametrize(
    ("sin_consultar", "no_encontradas", "orden"),
    [
        (30, 10, (("no encontradas", 5), ("sin consultar", 15))),
        (30, 2, (("no encontradas", 2), ("sin consultar", 18))),
        (3, 30, (("no encontradas", 5), ("sin consultar", 3), ("no encontradas", 12))),
        (0, 0, ()),
    ],
    ids=["30-y-10", "30-y-2", "3-y-30", "ninguna"],
)
def test_de_las_20_consultas_de_un_envio_hasta_5_son_para_lo_no_encontrado_y_van_primero(
    c, sat_en_memoria, archivos_en_memoria, sin_consultar, no_encontradas, orden
):
    """Lo que trae el envío ya se consultó (repetido): sus 20 lugares son de la reconsulta. Primero
    hasta 5 no encontradas; luego lo sin consultar, en los lugares que ellas no usen, y al final, en
    los que lo sin consultar no llene, más no encontradas. En cada grupo, el orden de siempre."""
    facturas.subir(c.admin, facturas_distintas(1, 2))  # a mano: se consulta al subirla
    pendientes = [
        _factura(c, f"S-{n + 1}", "116.00", sat=SIN_CONSULTAR) for n in range(sin_consultar)
    ]
    no_encontradas_ = _no_encontradas(c, no_encontradas)
    antes = len(sat_en_memoria.expresiones)

    (repetida,) = facturas.subir(c.admin, facturas_distintas(1, 2), por_el_script=True)

    assert repetida.que_paso == facturas.QuePaso.REPETIDA
    grupos = {"sin consultar": iter(pendientes), "no encontradas": iter(no_encontradas_)}
    assert _consultados(sat_en_memoria)[antes:] == [
        next(grupos[grupo]).uuid for grupo, cuantas in orden for _ in range(cuantas)
    ]


@pytest.mark.parametrize(
    ("contesta", "preguntadas"), [(False, 10), (True, 20)], ids=["no-contesta", "control"]
)
def test_si_el_sat_no_contesta_lo_sin_consultar_lo_no_encontrado_ya_se_pregunto(
    c, sat_en_memoria, archivos_en_memoria, contesta, preguntadas
):
    """30 sin consultar por las que el SAT nunca contesta (cada una agota sus 5 s, y a las 5 se
    acaba el tiempo) y 10 no encontradas: las 5 no encontradas de sus lugares se preguntan antes.
    Control: con el SAT contestando, se preguntan las 20."""
    facturas.subir(c.admin, facturas_distintas(1, 2))  # a mano: se consulta al subirla
    pendientes = [_factura(c, f"S-{n + 1}", "116.00", sat=SIN_CONSULTAR) for n in range(30)]
    no_encontradas = _no_encontradas(c, 10)
    if not contesta:
        sat_en_memoria.sin_respuesta = {f.uuid.upper() for f in pendientes}
    antes = len(sat_en_memoria.expresiones)

    facturas.subir(c.admin, facturas_distintas(1, 2), por_el_script=True)

    del_envio = _consultados(sat_en_memoria)[antes:]
    assert del_envio[:5] == [f.uuid for f in no_encontradas[:5]]
    assert len(del_envio) == preguntadas
    assert [_de_nuevo(f).estado for f in no_encontradas] == ["Vigente"] * 5 + ["No Encontrado"] * 5


@pytest.mark.parametrize(
    ("nuevas", "consultadas"), [(12, (3, 5)), (17, (0, 3))], ids=["12-nuevas", "17-nuevas"]
)
def test_lo_que_sube_el_envio_va_primero_y_lo_no_encontrado_conserva_sus_lugares_en_lo_que_queda(
    c, sat_en_memoria, archivos_en_memoria, nuevas, consultadas
):
    """Con 30 sin consultar y 10 no encontradas: lo nuevo se consulta todo, y de lo que queda de los
    20, hasta 5 son para lo no encontrado, que va antes que lo sin consultar."""
    pendientes = [_factura(c, f"S-{n + 1}", "116.00", sat=SIN_CONSULTAR) for n in range(30)]
    no_encontradas = _no_encontradas(c, 10)

    resultados = facturas.subir(c.admin, facturas_distintas(1, nuevas + 1), por_el_script=True)

    de_lo_sin_consultar, de_lo_no_encontrado = consultadas
    assert _consultados(sat_en_memoria) == [
        *(r.comprobante.uuid for r in resultados),
        *(f.uuid for f in no_encontradas[:de_lo_no_encontrado]),
        *(f.uuid for f in pendientes[:de_lo_sin_consultar]),
    ]
    assert len(sat_en_memoria.expresiones) == 20


def test_la_reconsulta_que_reconoce_a_una_sustituta_por_ligar_la_liga_sola(
    c, sat_en_memoria, archivos_en_memoria
):
    s = _factura(c, "S-1", "1700.00", sustituye=("A-1",), sat=NO_ENCONTRADO)
    assert cuadre.de(c.cod7).facturado == D("2088.00")  # control: A1 cuenta, S no
    sat_en_memoria.responder(s.uuid, RESPUESTA_VIGENTE)

    facturas.subir(c.admin, facturas_distintas(1, 2), por_el_script=True)

    s = _de_nuevo(s)
    assert (s.situacion, s.pedido) == (SituacionDeLaFactura.LIGADA, c.cod7)
    assert cuadre.de(c.cod7).facturado == D("1700.00")


def test_con_el_tiempo_agotado_lo_que_no_alcanzo_se_queda_como_estaba(
    c, sat_en_memoria, archivos_en_memoria, monkeypatch
):
    monkeypatch.setattr(facturas, "SEGUNDOS_PARA_CONSULTAR", 5)
    sat_en_memoria.tarda = 2  # la nueva acaba a los 2 s y la primera no encontrada, a los 4
    primera, segunda, tercera = _no_encontradas(c, 3)

    facturas.subir(c.admin, facturas_distintas(1, 2), por_el_script=True)

    assert [
        (_de_nuevo(f).estado, _de_nuevo(f).consultado_en) for f in (primera, segunda, tercera)
    ] == [
        ("Vigente", _de_nuevo(primera).consultado_en),
        ("No Encontrado", segunda.consultado_en),
        ("No Encontrado", tercera.consultado_en),
    ]
    assert _de_nuevo(primera).consultado_en > segunda.consultado_en


def test_la_subida_a_mano_y_la_pregunta_del_script_no_reconsultan(
    c, sat_en_memoria, archivos_en_memoria
):
    (no_encontrada,) = _no_encontradas(c, 1)
    _factura(c, "S-1", "116.00", sat=SIN_CONSULTAR)
    token = token_del_script.generar(c.admin)

    (a_mano,) = facturas.subir(c.admin, facturas_distintas(1, 2))
    pregunta = Client().post(
        reverse("compras:entrada_del_script"), headers={"Authorization": f"Bearer {token}"}
    )

    assert pregunta.status_code == 400
    assert _consultados(sat_en_memoria) == [a_mano.comprobante.uuid]  # solo la nueva
    assert _de_nuevo(no_encontrada).estado == "No Encontrado"


# Lo que dicen las pantallas.


def test_el_detalle_de_la_por_ligar_no_encontrada_dice_que_no_cuenta_y_su_estatus_va_en_gris(
    client, c
):
    a7 = _factura(c, "A-7", "2088.00", sat=NO_ENCONTRADO)
    a8 = _factura(c, "A-8", "1160.00", sat=EXPIRADO)

    def detalle(factura) -> str:
        client.force_login(c.renata)
        html = client.get(
            reverse("compras:facturas"),
            {"empresa": c.promotora.pk, "pestana": "por_ligar", "factura": factura.pk},
        ).text
        return elemento(html, "#detalle")

    con_a7, con_a8 = detalle(a7), detalle(a8)
    assert texto(elemento(con_a7, "[data-no-encontrada]")) == (
        "El SAT no la encuentra: no cuenta ni se liga hasta que la reconozca. Se vuelve a "
        "consultar cada vez que sube el script."
    )
    assert 'etiqueta--cancelado">No Encontrado<' in elemento(con_a7, "[data-dato=estatus]")
    # Control: la expirada cuenta; su estatus va tal cual, en ámbar, y sin el aviso.
    assert "data-no-encontrada" not in con_a8
    assert 'etiqueta--pendiente">Expirado<' in elemento(con_a8, "[data-dato=estatus]")


def _etiquetas_del_estatus(html: str) -> list[tuple[str, str]]:
    """La clase y el texto de cada etiqueta de estatus en el SAT de `html`, en su orden."""
    return re.findall(r'class="etiqueta (etiqueta--\w+)">([^<]*)<', html)


GRIS = ("etiqueta--cancelado", "No Encontrado")
AMBAR = ("etiqueta--pendiente", "Expirado")


def _no_encontrado(comprobante) -> None:
    Comprobante.objects.filter(pk=comprobante.pk).update(
        consultado_en=timezone.now(), **NO_ENCONTRADO
    )


def test_en_pedidos_por_facturar_la_ligada_y_la_marcada_no_encontradas_van_en_gris(client, c):
    a1 = c.facturas["A-1"]
    _no_encontrado(a1)
    a4 = _factura(c, "A-4", "300.00", sat=EXPIRADO, pedido=c.cod7, situacion=LIGADA)
    a7 = _factura(c, "A-7", "1160.00")
    a8 = _factura(c, "A-8", "580.00", sat=EXPIRADO)
    _no_encontrado(a7)  # marcada: sigue en pantalla aunque ya no cuente
    client.force_login(c.renata)

    html = client.get(
        reverse("compras:facturas"),
        {
            "empresa": c.promotora.pk,
            "pestana": "pedidos_por_facturar",
            "pedido": c.cod7.pk,
            "marcada": [a7.pk],
        },
    ).text

    def estatus(marca: str) -> list[tuple[str, str]]:
        return _etiquetas_del_estatus(elemento(elemento(html, marca), "[data-estatus]"))

    assert estatus(f"[data-ligada={a1.pk}]") == [GRIS]
    assert estatus(f"[data-candidata={a7.pk}]") == [GRIS]
    # Control: las expiradas cuentan y van en ámbar.
    assert estatus(f"[data-ligada={a4.pk}]") == [AMBAR]
    assert estatus(f"[data-candidata={a8.pk}]") == [AMBAR]


def test_en_pedidos_por_facturar_la_ligada_no_encontrada_dice_que_no_cuenta(client, c):
    a1 = c.facturas["A-1"]
    _no_encontrado(a1)
    a4 = _factura(c, "A-4", "300.00", sat=EXPIRADO, pedido=c.cod7, situacion=LIGADA)
    client.force_login(c.renata)

    html = client.get(
        reverse("compras:facturas"),
        {"empresa": c.promotora.pk, "pestana": "pedidos_por_facturar", "pedido": c.cod7.pk},
    ).text

    def marcas(factura) -> list[str]:
        ligada = elemento(html, f"[data-ligada={factura.pk}]")
        return [texto(marca) for marca in elementos(ligada, "[data-marca]")]

    assert marcas(a1) == ["El SAT no la encuentra: no cuenta"]
    # Control: la expirada cuenta y no lo dice.
    assert marcas(a4) == []


def test_el_cuadre_pinta_en_gris_la_factura_y_el_egreso_que_el_sat_no_encuentra(client, c):
    _no_encontrado(c.facturas["A-1"])
    _factura(c, "A-4", "300.00", sat=EXPIRADO, pedido=c.cod7, situacion=LIGADA)
    _egreso(c, "NC-9", "116.00", acredita=("A-4",), sat=NO_ENCONTRADO)
    _egreso(c, "NC-10", "58.00", acredita=("A-4",), sat=EXPIRADO)
    client.force_login(c.renata)

    del_pedido = elemento(
        client.get(reverse("compras:pedido", args=[c.cod7.pk])).text, "[data-cuadre]"
    )

    assert [_etiquetas_del_estatus(f) for f in elementos(del_pedido, "[data-factura]")] == [
        [GRIS],
        [AMBAR],  # control: la expirada cuenta
    ]
    assert [_etiquetas_del_estatus(e) for e in elementos(del_pedido, "[data-egreso]")] == [
        [GRIS],
        [AMBAR],
    ]
    assert texto(elemento(del_pedido, "[data-cifra=facturado]")) == "$242.00"  # 300.00 - 58.00


def test_sin_ver_costos_la_factura_que_el_sat_no_encuentra_va_en_gris(client, c):
    _no_encontrado(c.facturas["A-1"])
    _factura(c, "A-4", "300.00", sat=EXPIRADO, pedido=c.cod7, situacion=LIGADA)
    sin_costos = con_rol(c.admin, crear_usuario("almacen"), c.cod7.obra, Accion.VER_PEDIDOS)
    client.force_login(sin_costos)

    html = client.get(reverse("compras:pedido", args=[c.cod7.pk])).text

    del_pedido = elemento(html, "[data-facturas-del-pedido]")
    assert [_etiquetas_del_estatus(f) for f in elementos(del_pedido, "[data-factura]")] == [
        [GRIS],
        [AMBAR],  # control
    ]
    assert "data-cuadre" not in html


def test_en_egresos_y_pagos_el_egreso_que_el_sat_no_encuentra_va_en_gris(client, c):
    _egreso(c, "NC-9", "116.00", acredita=("A-1",), sat=NO_ENCONTRADO)
    _egreso(c, "NC-10", "58.00", acredita=("A-1",), sat=EXPIRADO)
    client.force_login(c.admin)

    html = client.get(
        reverse("compras:facturas"), {"empresa": c.promotora.pk, "pestana": "egresos_y_pagos"}
    ).text

    por_folio = {
        texto(elemento(r, "[data-folio]")): _etiquetas_del_estatus(elemento(r, "[data-estatus]"))
        for r in elementos(html, "[data-egreso-o-pago]")
    }
    assert por_folio == {"NC-9": [GRIS], "NC-10": [AMBAR]}
