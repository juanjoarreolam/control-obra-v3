"""Pantallas de los pagos de los contratos con contratistas (#228), por `client`: lo de los
contratos en la pantalla de pagos de la obra, la de pagos del contrato con el alta en
parcialidades y los pagos en la estimación imprimible; y sus permisos (ADR 0002, 0004 y 0017).

El contrato es de 100 000 con anticipo de 30 000 (34 800 con IVA), IVA de 16 % y retención de
5 %; su estimación 1 tiene 7 620 de líquido.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, crear_usuario
from subcontratos import contratos, pagos
from subcontratos.tests.utiles import (
    CAMBIA_EL_IVA,
    HERRERIA,
    PAGA,
    anticipo_por_cambio,
    autorizado,
    con_alcance,
    con_anticipo,
    con_los_pasos,
    contrato,
    del_c2,
    del_caso_base,
    en_lotes,
    estimacion_autorizada,
    pago_del_anticipo,
    pago_del_anticipo_de_antes_del_alta,
    por_cada_caso_del_iva_del_anticipo,
    sin_anticipo_por_cambio,
)
from tests.elementos import elemento, elementos, mensajes, opciones, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


def _url(nombre, *args):
    return reverse(f"subcontratos:{nombre}", args=args)


@pytest.fixture
def contabilidad(obra):
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", obra)
    return usuario


@pytest.fixture
def del_block(obra, control, direccion, muros, time_machine):
    _hoy(time_machine, 6)
    elegido = contrato(obra, control)
    con_alcance(elegido, muros["Muro PB"], D("40000"), 1)
    con_alcance(elegido, muros["Muro N1"], D("60000"), 1)
    contratos.editar(elegido, contratos.Anticipo(D("30000"), datetime.date(2026, 10, 5)))
    return autorizado(elegido, control, direccion)


@pytest.fixture
def estimacion(
    obra, control, residente, direccion, muros, del_block, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 8)
    capturar_con_foto(archivos_en_memoria, residente, obra, en_lotes(muros["Muro PB"], 1), 25)
    _hoy(time_machine, 9)
    return estimacion_autorizada(del_block, control, direccion)


def _con_permisos(obra, direccion, nombre, *permisos):
    usuario = crear_usuario(nombre)
    rol = Rol.objects.create(nombre=nombre.capitalize(), permisos=list(permisos))
    asignar_rol(direccion, usuario, rol, obra)
    return usuario


def _pago(documento, monto, referencia="SPEI 1", fecha="2026-10-09"):
    return {"documento": documento, "fecha": fecha, "monto": monto, "referencia": referencia}


def test_contabilidad_ve_el_contrato_en_los_pagos_de_la_obra_y_paga_en_parcialidades(
    client, obra, contabilidad, del_block, estimacion
):
    client.force_login(contabilidad)

    de_la_obra = client.get(reverse("compras:pagos", args=[obra.pk])).text
    assert "Contratos con contratistas" in de_la_obra
    assert _url("pagos", del_block.pk) in de_la_obra
    # 34 800 del anticipo + 7 620 de la estimación, en el renglón del contrato: sin pedidos ni
    # pagos, «Por pagar en la obra» también es $42,420.00.
    renglon = elemento(de_la_obra, f"[data-otra-cuenta={del_block.folio}]")
    assert "total $42,420.00 · pagado $0.00" in renglon

    pantalla = client.get(_url("pagos", del_block.pk)).text
    assert "Registrar pago" in pantalla
    assert "$34,800.00" in pantalla and "$7,620.00" in pantalla
    assert _url("estimacion", estimacion.pk) in pantalla

    respuesta = client.post(_url("pagos", del_block.pk), _pago(str(estimacion.pk), "5000"))
    assert respuesta.status_code == 302
    client.post(_url("pagos", del_block.pk), _pago(str(estimacion.pk), "2620", "SPEI 2"))
    rechazo = client.post(_url("pagos", del_block.pk), _pago(str(estimacion.pk), "1", "SPEI 3"))
    assert "rebasa el saldo por pagar de la Estimación 1" in rechazo.text
    client.post(_url("pagos", del_block.pk), _pago("anticipo", "34800", "SPEI 4"))

    assert [(p.concepto, p.monto) for p in pagos.de(del_block)] == [
        ("Estimación 1", D("5000.00")),
        ("Estimación 1", D("2620.00")),
        ("Anticipo", D("34800.00")),
    ]
    assert pagos.cuenta(del_block).por_pagar == D("0.00")
    impresa = client.get(_url("estimacion", estimacion.pk)).text
    assert "SPEI 2" in impresa and "Pagada." in impresa


def test_registrar_pago_explica_las_parcialidades_sin_prometer_un_aviso(
    client, contabilidad, del_block
):
    """ADR 0017: el contratista no entra a la app; registrar un pago no le avisa de nada."""
    client.force_login(contabilidad)

    pantalla = client.get(_url("pagos", del_block.pk)).text

    registrar = elemento(pantalla, "[data-registrar-pago]")
    assert "En parcialidades: el anticipo o una estimación autorizada, hasta su saldo." in registrar
    # Control positivo: la negativa se pregunta en la pantalla que sí trae el formulario.
    assert 'name="referencia"' in registrar
    assert "recibe un aviso" not in pantalla


def test_el_contrato_interno_liga_a_sus_pagos(client, control, del_block):
    client.force_login(control)

    assert _url("pagos", del_block.pk) in client.get(_url("contrato", del_block.pk)).text


def test_sin_registrar_pagos_no_hay_formulario_y_sin_ver_pagos_no_se_entra(
    client, obra, direccion, control, del_block
):
    """ADR 0004: ver pagos (o contratos) deja ver; registrar pide «registrar pagos»."""
    client.force_login(control)  # ve contratos, no registra pagos
    pantalla = client.get(_url("pagos", del_block.pk))
    assert pantalla.status_code == 200
    assert "Registrar pago" not in pantalla.text
    assert client.post(_url("pagos", del_block.pk), _pago("anticipo", "100")).status_code == 403

    ve_pagos = _con_permisos(obra, direccion, "auditora", "pagos.ver")
    client.force_login(ve_pagos)
    assert client.get(_url("pagos", del_block.pk)).status_code == 200

    nada = _con_permisos(obra, direccion, "almacen", "obra.ver", "costos.ver")
    client.force_login(nada)
    assert client.get(_url("pagos", del_block.pk)).status_code == 403
    assert pagos.de(del_block) == []


def test_sin_ver_costos_registra_pero_no_ve_montos(
    client, obra, direccion, contabilidad, del_block, estimacion
):
    paga = _con_permisos(obra, direccion, "paga", "pagos.registrar")
    client.force_login(paga)

    # Con cualquier formato: «34800.00» en el valor de un campo también es mostrarlo.
    pantalla = client.get(_url("pagos", del_block.pk)).text
    assert "Registrar pago" in pantalla and "Estimación 1" in pantalla
    assert not muestra_monto(pantalla, D("34800")) and not muestra_monto(pantalla, D("7620"))
    de_la_obra = client.get(reverse("compras:pagos", args=[obra.pk])).text
    assert "C-1" in de_la_obra and not muestra_monto(de_la_obra, D("42420"))

    client.post(_url("pagos", del_block.pk), _pago("anticipo", "123.45"))
    con_pago = client.get(_url("pagos", del_block.pk)).text
    assert "SPEI 1" in con_pago and not muestra_monto(con_pago, D("123.45"))
    assert [p.monto for p in pagos.de(del_block)] == [D("123.45")]

    # Control positivo: a quien ve costos, las mismas pantallas sí le muestran esos montos.
    client.force_login(contabilidad)
    ve = client.get(_url("pagos", del_block.pk)).text
    assert all(muestra_monto(ve, monto) for monto in (D("34800"), D("7620"), D("123.45")))
    assert muestra_monto(client.get(reverse("compras:pagos", args=[obra.pk])).text, D("42420"))


def test_el_contratista_ya_no_tiene_pantallas_y_la_imprimible_es_de_control_de_obra(
    client, obra, control, muros, del_block, estimacion
):
    """ADR 0017: las direcciones que fueron del externo ya no existen; control de obra sigue
    abriendo la estimación autorizada imprimible."""
    partida = en_lotes(muros["Muro PB"], 1)[0]
    contrato = f"/subcontratos/mis-contratos/{del_block.pk}/"
    direcciones = [
        "/subcontratos/mis-contratos/",
        contrato,
        f"{contrato}lote/{partida.lote_id}/",
        f"{contrato}presupuesto/{partida.presupuesto.pk}/",
        f"{contrato}partida/{partida.pk}/",
        f"{contrato}partida/{partida.pk}/subida/",
    ]

    client.force_login(control)
    impresa = client.get(_url("estimacion", estimacion.pk))
    assert impresa.status_code == 200
    assert "$7,620.00" in elemento(impresa.text, "#contenido")
    for direccion in direcciones:
        assert client.get(direccion).status_code == 404, direccion


def test_las_pantallas_del_contrato_saben_su_obra_aunque_la_ultima_fuera_otra(
    client, obra, control, otra_obra, del_block, estimacion
):
    otra, _, _ = otra_obra
    asignar(control, "control-de-obra", otra)
    client.force_login(control)

    for url in (
        _url("contrato", del_block.pk),
        _url("estimaciones", del_block.pk),
        _url("borrador", del_block.pk),
        _url("estimacion", estimacion.pk),
        _url("pagos", del_block.pk),
    ):
        client.get(reverse("obras:obra", args=[otra.pk]))
        assert client.get(url).context["nav_obra"] == obra, url


# El anticipo de un contrato que ya iba (spec #805, F1). El C-1 es nuevo y el C-2 ya iba (`el_c1` y
# `el_c2` de `conftest`); los dos con un anticipo de 30 000 del 5 oct.

NOTA = (
    "Los anticipos de antes del alta ya van en el saldo del anticipo por amortizar a la fecha de "
    "alta: no se pagan aquí."
)
SIN_NADA = "Sin anticipo ni estimaciones autorizadas."


@pytest.fixture
def estimacion_1(obra, control, residente, direccion, muros, time_machine, archivos_en_memoria):
    """`estimacion_1(elegido, edificio)`: «Muro PB» al 25 % en el `edificio` el 8 oct y la
    Estimación 1 del contrato, que control de obra envía y dirección autoriza el 9: $7,620.00."""

    def autorizada(elegido, edificio):
        _hoy(time_machine, 8)
        pb = en_lotes(muros["Muro PB"], edificio)
        capturar_con_foto(archivos_en_memoria, residente, obra, pb, 25)
        _hoy(time_machine, 9)
        return estimacion_autorizada(elegido, control, direccion)

    return autorizada


def _pagos_del_contrato(client, quien, elegido) -> str:
    client.force_login(quien)
    respuesta = client.get(_url("pagos", elegido.pk))
    assert respuesta.status_code == 200
    return respuesta.text


def _que_se_le_debe(pantalla) -> str:
    return elemento(pantalla, "[data-que-se-le-debe]")


def _documentos(pantalla) -> list[str]:
    """Cada documento de «Qué se le debe», como se lee."""
    return [texto(d) for d in elementos(_que_se_le_debe(pantalla), "[data-documento]")]


def _saldo_por_pagar(pantalla) -> str:
    return texto(elemento(pantalla, "[data-cuenta-del-contrato]"))


def test_pagos_del_contrato_que_ya_iba_no_cobra_el_anticipo_de_antes_del_alta(
    client, contabilidad, el_c1, el_c2
):
    pagos_del_c2 = _pagos_del_contrato(client, contabilidad, el_c2)
    assert _documentos(pagos_del_c2) == []
    assert "Saldo por pagar $0.00" in _saldo_por_pagar(pagos_del_c2)

    # Control: el C-1, nuevo, con el mismo anticipo del 5 oct.
    pagos_del_c1 = _pagos_del_contrato(client, contabilidad, el_c1)
    assert _documentos(pagos_del_c1) == ["Anticipo con IVA $34,800.00 pagado $0.00 $34,800.00"]
    assert "Saldo por pagar $34,800.00" in _saldo_por_pagar(pagos_del_c1)


def test_el_anticipo_del_7_si_se_cobra_y_el_de_antes_sigue_fuera(
    client, control, direccion, contabilidad, el_c2
):
    anticipo_por_cambio(el_c2, control, direccion, 5000, 7)

    pantalla = _pagos_del_contrato(client, contabilidad, el_c2)
    assert _documentos(pantalla) == ["Anticipo con IVA $5,800.00 pagado $0.00 $5,800.00"]
    assert "Saldo por pagar $5,800.00" in _saldo_por_pagar(pantalla)
    assert NOTA in texto(elemento(_que_se_le_debe(pantalla), "[data-nota-del-anticipo]"))


def test_el_anticipo_del_dia_del_alta_no_se_cobra(client, control, direccion, contabilidad, el_c2):
    anticipo_por_cambio(el_c2, control, direccion, 5000, 6)

    pantalla = _pagos_del_contrato(client, contabilidad, el_c2)
    assert _documentos(pantalla) == []
    assert "Saldo por pagar $0.00" in _saldo_por_pagar(pantalla)


def test_el_dia_del_alta_en_pagos_del_contrato_es_el_de_la_app(
    client, obra, control, direccion, contabilidad, muros, time_machine
):
    # El 6 oct a las 23:30 en la app son las 05:30 del 7 en UTC.
    time_machine.move_to(datetime.datetime(2026, 10, 7, 5, 30, tzinfo=datetime.UTC), tick=False)
    elegido = del_c2(obra, control, direccion, muros, anticipos=((30000, 5), (5000, 7)))

    pantalla = _pagos_del_contrato(client, contabilidad, elegido)
    assert _documentos(pantalla) == ["Anticipo con IVA $5,800.00 pagado $0.00 $5,800.00"]


def test_pagos_de_la_obra_cuenta_el_anticipo_como_pagos_del_contrato(
    client, obra, contabilidad, el_c1, el_c2
):
    client.force_login(contabilidad)

    de_la_obra = client.get(reverse("compras:pagos", args=[obra.pk])).text

    assert "total $34,800.00 · pagado $0.00" in elemento(de_la_obra, "[data-otra-cuenta=C-1]")
    assert "total $0.00 · pagado $0.00" in elemento(de_la_obra, "[data-otra-cuenta=C-2]")
    assert texto(elemento(de_la_obra, "[data-por-pagar-en-la-obra]")) == (
        "Por pagar en la obra $34,800.00"
    )


def test_el_c2_sin_estimaciones_no_ofrece_registrar_pago(client, contabilidad, el_c1, el_c2):
    pantalla = _pagos_del_contrato(client, contabilidad, el_c2)
    assert "Registrar pago" not in pantalla

    respuesta = client.post(_url("pagos", el_c2.pk), _pago("anticipo", "0.01"), follow=True)
    assert mensajes(respuesta.text) == ["El C-2 no tiene qué pagar."]
    assert pagos.de(el_c2) == []

    # Control: el C-1, nuevo, sí ofrece el anticipo.
    del_c1 = _pagos_del_contrato(client, contabilidad, el_c1)
    assert opciones(elemento(del_c1, "[data-registrar-pago]")) == [("anticipo", "Anticipo")]


def test_con_su_estimacion_1_el_c2_solo_ofrece_pagar_la_estimacion(
    client, contabilidad, el_c1, el_c2, estimacion_1
):
    del_c2_1 = estimacion_1(el_c2, 2)
    del_c1_1 = estimacion_1(el_c1, 1)

    pantalla = _pagos_del_contrato(client, contabilidad, el_c2)
    assert opciones(elemento(pantalla, "[data-registrar-pago]")) == [
        (str(del_c2_1.pk), "Estimación 1")
    ]
    assert opciones(
        elemento(_pagos_del_contrato(client, contabilidad, el_c1), "[data-registrar-pago]")
    ) == [
        ("anticipo", "Anticipo"),
        (str(del_c1_1.pk), "Estimación 1"),
    ]


def test_el_pago_ya_registrado_del_anticipo_de_antes_del_alta_sigue_a_la_vista_a_favor(
    client, obra, contabilidad, el_c2
):
    pago_del_anticipo_de_antes_del_alta(el_c2, contabilidad, "SPEI viejo")

    pantalla = _pagos_del_contrato(client, contabilidad, el_c2)
    assert _documentos(pantalla) == ["Anticipo con IVA $0.00 pagado $34,800.00 a favor $34,800.00"]
    assert NOTA in texto(_que_se_le_debe(pantalla))
    assert "Saldo por pagar $0.00" in _saldo_por_pagar(pantalla)
    assert "SPEI viejo" in elemento(pantalla, "[data-pagos-registrados]")

    de_la_obra = client.get(reverse("compras:pagos", args=[obra.pk])).text
    assert "total $0.00 · pagado $34,800.00" in elemento(de_la_obra, "[data-otra-cuenta=C-2]")


def test_pagos_del_contrato_dice_por_que_no_esta_el_anticipo_de_antes_del_alta(
    client, contabilidad, el_c1, el_c2
):
    pantalla = _que_se_le_debe(_pagos_del_contrato(client, contabilidad, el_c2))
    assert texto(elemento(pantalla, "[data-nota-del-anticipo]")) == NOTA
    assert SIN_NADA not in pantalla

    # Control: el C-1, nuevo, cobra su anticipo y no lleva la nota.
    del_c1 = _que_se_le_debe(_pagos_del_contrato(client, contabilidad, el_c1))
    assert "Anticipo" in del_c1 and "data-nota-del-anticipo" not in del_c1


def test_la_nota_va_antes_de_la_estimacion_del_que_ya_iba(
    client, contabilidad, el_c2, estimacion_1
):
    estimacion_1(el_c2, 2)

    pantalla = _que_se_le_debe(_pagos_del_contrato(client, contabilidad, el_c2))
    assert _documentos(pantalla) == [
        "Estimación 1 · del 6 Oct al 9 Oct 2026 líquido $7,620.00 pagado $0.00 $7,620.00"
    ]
    assert pantalla.index("data-nota-del-anticipo") < pantalla.index("data-documento")


@pytest.mark.parametrize(
    ("anticipos", "documentos", "con_nota"),
    [
        # Borde: su único anticipo es del día del alta.
        (((5000, 6),), [], True),
        # Control: su único anticipo es posterior al alta.
        (((5000, 7),), ["Anticipo con IVA $5,800.00 pagado $0.00 $5,800.00"], False),
    ],
)
def test_la_nota_sale_solo_si_hay_anticipos_hasta_el_alta(
    client,
    obra,
    control,
    direccion,
    contabilidad,
    muros,
    time_machine,
    anticipos,
    documentos,
    con_nota,
):
    _hoy(time_machine, 6)
    elegido = del_c2(obra, control, direccion, muros, anticipos=anticipos)

    pantalla = _que_se_le_debe(_pagos_del_contrato(client, contabilidad, elegido))
    assert _documentos(pantalla) == documentos
    assert ("data-nota-del-anticipo" in pantalla) is con_nota
    assert SIN_NADA not in pantalla


@pytest.mark.parametrize(
    "saldos",
    [
        {"retencion_acumulada": D("2000")},
        {"ya_estimado": D("40000")},
        {"anticipo_por_amortizar": D("30000")},
    ],
    ids=["retencion-acumulada", "ya-estimado", "anticipo-por-amortizar"],
)
def test_basta_un_saldo_a_la_fecha_de_alta_para_que_pagos_del_contrato_deje_fuera_el_anticipo(
    client, obra, control, direccion, contabilidad, muros, el_c1, saldos
):
    """Con el anticipo de 30 000 del 5 oct y uno solo de sus saldos a la fecha de alta, el contrato
    ya iba: su anticipo no se cobra y la nota dice por qué."""
    elegido = del_caso_base(obra, control, direccion, muros, HERRERIA, 3, **saldos)

    pantalla = _que_se_le_debe(_pagos_del_contrato(client, contabilidad, elegido))
    assert _documentos(pantalla) == []
    assert texto(elemento(pantalla, "[data-nota-del-anticipo]")) == NOTA
    assert SIN_NADA not in pantalla

    # Control: el C-1, nuevo, cobra el mismo anticipo.
    pagos_del_c1 = _pagos_del_contrato(client, contabilidad, el_c1)
    assert _documentos(pagos_del_c1) == ["Anticipo con IVA $34,800.00 pagado $0.00 $34,800.00"]


def test_un_contrato_nuevo_sin_anticipos_ni_estimaciones_no_lleva_la_nota(
    client, obra, control, direccion, contabilidad, muros, time_machine
):
    _hoy(time_machine, 6)
    elegido = del_caso_base(obra, control, direccion, muros, anticipos=())

    pantalla = _que_se_le_debe(_pagos_del_contrato(client, contabilidad, elegido))
    assert SIN_NADA in pantalla
    assert "data-nota-del-anticipo" not in pantalla


def test_el_c2_por_autorizar_no_lleva_la_nota(
    client, obra, control, direccion, contabilidad, muros, time_machine
):
    _hoy(time_machine, 6)
    elegido = del_c2(obra, control, direccion, muros, autorizar=False)

    pantalla = _que_se_le_debe(_pagos_del_contrato(client, contabilidad, elegido))
    assert "El contrato aún no está autorizado: no hay qué pagar." in pantalla
    assert "data-nota-del-anticipo" not in pantalla


def test_quien_no_ve_costos_lee_la_nota_sin_montos(client, obra, direccion, el_c2, estimacion_1):
    estimacion_1(el_c2, 2)
    ve_pagos = _con_permisos(obra, direccion, "auditora", "pagos.ver")

    pantalla = _que_se_le_debe(_pagos_del_contrato(client, ve_pagos, el_c2))
    assert texto(elemento(pantalla, "[data-nota-del-anticipo]")) == NOTA
    assert _documentos(pantalla) == ["Estimación 1 · del 6 Oct al 9 Oct 2026"]
    assert "$" not in pantalla


# Lo ya pagado del anticipo conserva el IVA con que se pagó y lo que falta lleva el de hoy (spec
# #846, ADR 0028). El C-1 del caso base y los casos, en `utiles` (`con_anticipo`,
# `CASOS_DEL_IVA_DEL_ANTICIPO`).


def _pesos(cifra: str) -> str:
    return f"${D(cifra):,.2f}"


@por_cada_caso_del_iva_del_anticipo
def test_pagos_del_contrato_dice_lo_que_falta_del_anticipo_con_el_iva_de_hoy(
    client, obra, control, direccion, contabilidad, muros, anticipo, iva, pasos, documento
):
    elegido = con_anticipo(obra, control, direccion, muros, anticipo, iva=iva)
    con_los_pasos(elegido, control, direccion, contabilidad, pasos)

    pantalla = _pagos_del_contrato(client, contabilidad, elegido)

    total, pagado, saldo = (_pesos(cifra) for cifra in documento)
    assert _documentos(pantalla) == [f"Anticipo con IVA {total} pagado {pagado} {saldo}"]
    assert f"Saldo por pagar {saldo}" in _saldo_por_pagar(pantalla)


@pytest.mark.parametrize(
    ("pasos", "total"),
    [
        ([(PAGA, "108000"), (CAMBIA_EL_IVA, "16")], "$108,000.00"),
        ([(CAMBIA_EL_IVA, "16"), (PAGA, "116000"), (CAMBIA_EL_IVA, "8")], "$116,000.00"),
    ],
    ids=["1-todo-pagado-y-cambia", "4-todo-pagado-y-baja"],
)
def test_el_anticipo_pagado_completo_sigue_en_cero_sin_saldo_a_favor(
    client, obra, control, direccion, contabilidad, muros, pasos, total
):
    elegido = con_anticipo(obra, control, direccion, muros)
    con_los_pasos(elegido, control, direccion, contabilidad, pasos)

    (anticipo,) = _documentos(_pagos_del_contrato(client, contabilidad, elegido))

    assert anticipo == f"Anticipo con IVA {total} pagado {total} $0.00"
    assert "a favor" not in anticipo


def test_sin_cambio_de_iva_el_anticipo_de_pagos_del_contrato_va_a_centavos(
    client, obra, control, direccion, contabilidad, muros
):
    elegido = con_anticipo(obra, control, direccion, muros, "100.01", iva="16")
    pago_del_anticipo(contabilidad, elegido, "50")

    pantalla = _pagos_del_contrato(client, contabilidad, elegido)

    # Redondear a centavos lo que cubre el pago daría $66.02.
    assert _documentos(pantalla) == ["Anticipo con IVA $116.01 pagado $50.00 $66.01"]


def test_el_anticipo_quitado_despues_del_cambio_queda_a_favor_por_lo_que_se_pago(
    client, obra, control, direccion, contabilidad, muros
):
    elegido = con_anticipo(obra, control, direccion, muros)
    con_los_pasos(
        elegido, control, direccion, contabilidad, [(PAGA, "108000"), (CAMBIA_EL_IVA, "16")]
    )
    sin_anticipo_por_cambio(elegido, control, direccion, elegido.anticipos.get())

    pantalla = _pagos_del_contrato(client, contabilidad, elegido)

    # No $116,000.00: lo pagado no se vuelve a medir con el IVA de hoy.
    assert _documentos(pantalla) == [
        "Anticipo con IVA $0.00 pagado $108,000.00 a favor $108,000.00"
    ]


def test_pagos_de_la_obra_cuenta_lo_que_falta_del_anticipo_con_el_iva_de_hoy(
    client, obra, control, direccion, contabilidad, muros
):
    elegido = con_anticipo(obra, control, direccion, muros)
    con_los_pasos(
        elegido, control, direccion, contabilidad, [(PAGA, "54000"), (CAMBIA_EL_IVA, "16")]
    )
    client.force_login(contabilidad)

    de_la_obra = client.get(reverse("compras:pagos", args=[obra.pk])).text

    renglon = elemento(de_la_obra, f"[data-otra-cuenta={elegido.folio}]")
    assert "total $112,000.00 · pagado $54,000.00" in renglon
    assert texto(elemento(de_la_obra, "[data-por-pagar-en-la-obra]")) == (
        "Por pagar en la obra $58,000.00"
    )
