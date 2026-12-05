"""Un cambio al contrato agrega una retención al contratista, le cambia el % a una o quita una
(spec #3, ticket #13). Antes de autorizarlo dice lo que hará con cada retención, y surte efecto al
autorizarlo dirección, como los demás cambios. Solo se quita la que no tiene nada retenido a la
fecha de alta, no está en ninguna estimación enviada ni tiene devoluciones: a las demás se les baja
el % a cero. Por el servicio y por la pantalla del cambio («Cambiar IVA o retenciones»), que
nombra cada retención del contrato.

Datos comunes de la spec: subcontrato con IVA 16 %, retenciones «Fondo de garantía» 5 % y «Vicios
ocultos» 2 %; importe del periodo $12,345.67, amortización $1,234.57 (subtotal $11,111.10, IVA
$1,777.78) y una deducción de $150.00. Fondo retiene $617.28, Vicios $246.91 y el líquido es
$11,874.69."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from subcontratos import contratos, estimaciones
from subcontratos.models import (
    CambioAlContrato,
    DevolucionDeRetencion,
    EstimacionDeSubcontrato,
    QueCambia,
    RetencionDelContrato,
)
from subcontratos.tests.utiles import autorizado, con_alcance, contrato, en_lotes
from tests.elementos import elemento, elementos, texto
from tests.envio import como_datos, lo_que_manda
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

FONDO, VICIOS = "Fondo de garantía", "Vicios ocultos"


@pytest.fixture
def subcontrato(obra, control, residente, direccion, muros, time_machine, archivos_en_memoria):
    """El subcontrato de los datos comunes, autorizado el 6 oct, con las `retenciones` que se le
    pidan ((nombre, %, retenido a la fecha de alta)), «Muro PB» del Edificio 1 a $12,345.67
    capturado a 100 % (el importe del periodo), un anticipo de $1,234.57 (su amortización) y la
    deducción de $150.00. Las retenciones se le ponen directo en la lista: el alta con varias es de
    otro ticket."""

    def hacer(*retenciones):
        time_machine.move_to(datetime.datetime(2026, 10, 6, 18, tzinfo=datetime.UTC), tick=False)
        elegido = contrato(obra, control, retencion=D("0"))
        for nombre, porcentaje, al_alta in retenciones:
            RetencionDelContrato.objects.create(
                contrato=elegido, nombre=nombre, porcentaje=porcentaje, retenido_al_alta=al_alta
            )
        con_alcance(elegido, muros["Muro PB"], D("12345.67"), 1)
        contratos.editar(elegido, contratos.Anticipo(D("1234.57"), datetime.date(2026, 10, 5)))
        autorizado(elegido, control, direccion)
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(muros["Muro PB"], 1),
            100,
            maistro=el_maistro(obra),
        )
        estimaciones.agregar_deduccion(elegido, texto="Material surtido", monto=D("150"))
        return elegido

    return hacer


def _del_borrador(elegido) -> list[tuple[str, D]]:
    """Lo que retiene cada retención en el borrador de la estimación del contrato."""
    fila = estimaciones.borrador(elegido).caratula.actual
    return [(r.retencion.nombre, r.aplicada) for r in fila.retenciones]


def _lineas(client, quien, cambio) -> list[str]:
    """Lo que el cambio dice que hará, una línea por modificación, en la pantalla del contrato."""
    client.force_login(quien)
    pantalla = client.get(reverse("subcontratos:contrato", args=[cambio.contrato_id])).text
    del_cambio = elemento(pantalla, f"#cambio-{cambio.pk}")
    return [texto(m) for m in elementos(del_cambio, "[data-modificacion]")]


def _de_la(enviada) -> list[tuple[str, D]]:
    """Lo que retuvo cada retención en una estimación enviada, como lo congeló."""
    fila = estimaciones.de(enviada).caratula.actual
    return [(r.retencion.nombre, r.aplicada) for r in fila.retenciones]


def _la(elegido, nombre: str) -> RetencionDelContrato:
    """La retención del contrato que se llama `nombre`."""
    return elegido.retenciones.get(nombre=nombre)


def _retenciones(elegido) -> list[tuple[str, D, D]]:
    return [(r.nombre, r.porcentaje, r.retenido_al_alta) for r in elegido.retenciones.all()]


# Un cambio agrega una retención.


def test_un_cambio_agrega_una_retencion_y_autorizado_el_borrador_la_retiene(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"))

    cambio = contratos.proponer_cambio(
        control, elegido, "Se pacta vicios ocultos", contratos.RetencionNueva(VICIOS, D("2"))
    )

    assert _lineas(client, direccion, cambio) == ["Vicios ocultos: retención nueva de 2 %"]
    assert _del_borrador(elegido) == [(FONDO, D("617.28"))]
    contratos.autorizar_cambio(direccion, cambio)
    assert _retenciones(elegido) == [
        (FONDO, D("5.00"), D("0.00")),
        (VICIOS, D("2.00"), D("0.00")),
    ]
    assert _del_borrador(elegido) == [(FONDO, D("617.28")), (VICIOS, D("246.91"))]
    assert estimaciones.borrador(elegido).caratula.actual.liquido == D("11874.69")


def test_el_nombre_va_sin_espacios_de_mas_y_no_vacio(subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"))

    with pytest.raises(contratos.ContratoRechazado, match="Escribe el nombre"):
        contratos.proponer_cambio(control, elegido, "Sin nombre", contratos.RetencionNueva(" ", 2))
    cambio = contratos.proponer_cambio(
        control, elegido, "Se pacta vicios", contratos.RetencionNueva(f"  {VICIOS} ", D("2"))
    )
    assert [r.nombre for r in contratos.plan_del_cambio(cambio).retenciones] == [VICIOS]


# Un cambio mueve el % de una.


def test_un_cambio_mueve_el_porcentaje_de_una_y_dice_de_cual_a_cual(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))

    cambio = contratos.proponer_cambio(
        control, elegido, "Convenio del fondo", contratos.Retencion(D("3"), _la(elegido, FONDO))
    )

    assert _lineas(client, direccion, cambio) == ["Fondo de garantía: de 5 % a 3 %"]
    contratos.autorizar_cambio(direccion, cambio)
    assert _del_borrador(elegido) == [(FONDO, D("370.37")), (VICIOS, D("246.91"))]
    # Autorizado, sigue diciendo de cuál a cuál pasó.
    assert _lineas(client, direccion, cambio) == ["Fondo de garantía: de 5 % a 3 %"]


def test_el_cambio_dice_el_porcentaje_de_hoy_aunque_otro_lo_haya_movido_despues(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"))
    cambio = contratos.proponer_cambio(
        control, elegido, "Convenio del fondo", contratos.Retencion(D("3"), _la(elegido, FONDO))
    )
    otro = contratos.proponer_cambio(
        control, elegido, "Sube", contratos.Retencion(D("4"), _la(elegido, FONDO))
    )
    contratos.autorizar_cambio(direccion, otro)

    assert _lineas(client, direccion, cambio) == ["Fondo de garantía: de 4 % a 3 %"]
    contratos.autorizar_cambio(direccion, cambio)
    assert _lineas(client, direccion, cambio) == ["Fondo de garantía: de 4 % a 3 %"]
    assert _del_borrador(elegido) == [(FONDO, D("370.37"))]


def test_si_otro_cambio_ya_lo_dejo_en_ese_porcentaje_lo_dice(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"))
    cambio, otro = (
        contratos.proponer_cambio(
            control, elegido, "Convenio", contratos.Retencion(D("3"), _la(elegido, FONDO))
        )
        for _ in range(2)
    )
    contratos.autorizar_cambio(direccion, otro)

    assert _lineas(client, direccion, cambio) == ["Fondo de garantía: ya está en 3 %"]
    # Control: el autorizado dice de cuál a cuál pasó.
    assert _lineas(client, direccion, otro) == ["Fondo de garantía: de 5 % a 3 %"]


# El nombre nuevo no repite uno del contrato, sin distinguir mayúsculas.


def test_el_nombre_nuevo_no_repite_uno_del_contrato_sin_distinguir_mayusculas(subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"))

    with pytest.raises(contratos.ContratoRechazado, match="ya lleva una retención"):
        contratos.proponer_cambio(
            control, elegido, "Otro fondo", contratos.RetencionNueva("fondo de garantía", D("2"))
        )
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()
    # Control: otro nombre sí.
    contratos.proponer_cambio(
        control, elegido, "Se pacta vicios", contratos.RetencionNueva(VICIOS, D("2"))
    )
    assert CambioAlContrato.objects.filter(contrato=elegido).count() == 1


def test_al_autorizar_se_revisa_otra_vez_que_el_nombre_no_se_repita(
    subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"))
    primero, segundo = (
        contratos.proponer_cambio(
            control, elegido, "Se pacta vicios", contratos.RetencionNueva(nombre, D("2"))
        )
        for nombre in (VICIOS, "VICIOS OCULTOS")
    )
    contratos.autorizar_cambio(direccion, primero)

    with pytest.raises(contratos.ContratoRechazado, match="ya lleva una retención"):
        contratos.autorizar_cambio(direccion, segundo)
    assert _retenciones(elegido) == [(FONDO, D("5.00"), D("0.00")), (VICIOS, D("2.00"), D("0.00"))]


def test_dos_retenciones_nuevas_de_un_mismo_cambio_no_se_llaman_igual(subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"))

    with pytest.raises(
        contratos.ContratoRechazado, match="ya lleva una retención «VICIOS OCULTOS»"
    ):
        contratos.proponer_cambio(
            control,
            elegido,
            "Dos veces vicios",
            contratos.RetencionNueva(VICIOS, D("2")),
            contratos.RetencionNueva("VICIOS OCULTOS", D("1")),
        )
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()
    # Control: con otro nombre, el mismo cambio agrega las dos.
    cambio = contratos.proponer_cambio(
        control,
        elegido,
        "Vicios y calidad",
        contratos.RetencionNueva(VICIOS, D("2")),
        contratos.RetencionNueva("Calidad", D("1")),
    )
    assert [(r.nombre, r.porcentaje) for r in contratos.plan_del_cambio(cambio).retenciones] == [
        (VICIOS, D("2.00")),
        ("Calidad", D("1.00")),
    ]


def test_el_porcentaje_de_una_de_otro_contrato_no_se_cambia_ni_se_agrega(
    obra, subcontrato, control
):
    elegido = subcontrato((FONDO, "5", "0"))
    ajena = contrato(obra, control, retencion=D("2")).retenciones.get()

    with pytest.raises(contratos.ContratoRechazado, match="no es de este contrato"):
        contratos.proponer_cambio(control, elegido, "Retiene", contratos.Retencion(D("3"), ajena))
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()
    assert ajena.porcentaje == D("2.00")
    # Control: la que sí lleva.
    contratos.proponer_cambio(
        control, elegido, "Convenio", contratos.Retencion(D("3"), _la(elegido, FONDO))
    )
    assert CambioAlContrato.objects.filter(contrato=elegido).count() == 1


# De cada retención, un cambio dice una sola cosa.


@pytest.mark.parametrize(
    "dos",
    [
        lambda fondo, vicios: (
            contratos.Retencion(D("3"), fondo),
            contratos.Retencion(D("4"), fondo),
        ),
        lambda fondo, vicios: (contratos.Retencion(D("1"), vicios), contratos.SinRetencion(vicios)),
        lambda fondo, vicios: (
            contratos.Retencion(D("3"), fondo.pk),
            contratos.Retencion(D("4"), fondo),
        ),
        # Aunque la primera no la cambie: el 5 % que ya tiene.
        lambda fondo, vicios: (contratos.Retencion(D("5"), fondo), contratos.SinRetencion(fondo)),
    ],
    ids=["dos-porcentajes", "otro-porcentaje-y-quitarla", "por-su-pk-y-por-ella", "el-de-hoy"],
)
def test_un_cambio_no_modifica_dos_veces_la_misma_retencion(subcontrato, control, dos):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))
    fondo, vicios = elegido.retenciones.order_by("pk")

    with pytest.raises(contratos.ContratoRechazado, match="modifica dos veces"):
        contratos.proponer_cambio(control, elegido, "Dos veces", *dos(fondo, vicios))
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()
    # Control: una modificación de cada retención sí.
    cambio = contratos.proponer_cambio(
        control,
        elegido,
        "Una de cada una",
        contratos.Retencion(D("3"), fondo),
        contratos.SinRetencion(vicios),
    )
    assert [(r.nombre, r.que) for r in contratos.plan_del_cambio(cambio).retenciones] == [
        (FONDO, QueCambia.RETENCION),
        (VICIOS, QueCambia.SIN_RETENCION),
    ]


# Solo se quita una retención sin nada retenido a la fecha de alta, que no está en ninguna
# estimación enviada (lo emitido no se reescribe) ni tiene devoluciones; si no, se le baja el % a
# cero.


def test_sin_acumulado_y_sin_estimaciones_enviadas_se_quita(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))
    vicios = elegido.retenciones.get(nombre=VICIOS)
    # Lo que el borrador le sobrescribió se va con ella.
    estimaciones.sobrescribir_retencion(elegido, vicios, monto=D("100"), motivo="Revisión")

    cambio = contratos.proponer_cambio(
        control, elegido, "Sin vicios ocultos", contratos.SinRetencion(vicios)
    )

    assert _lineas(client, direccion, cambio) == ["Vicios ocultos: se quita"]
    contratos.autorizar_cambio(direccion, cambio)
    assert _retenciones(elegido) == [(FONDO, D("5.00"), D("0.00"))]
    assert _del_borrador(elegido) == [(FONDO, D("617.28"))]
    assert _lineas(client, direccion, cambio) == ["Vicios ocultos: se quita"]


def test_con_acumulado_a_la_fecha_de_alta_no_se_quita_y_dice_que_se_le_baje_a_cero(
    subcontrato, control
):
    elegido = subcontrato((FONDO, "5", "3000"))

    with pytest.raises(contratos.ContratoRechazado, match="Bájale el % a cero"):
        contratos.proponer_cambio(
            control,
            elegido,
            "Sin fondo",
            contratos.SinRetencion(elegido.retenciones.get(nombre=FONDO)),
        )
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()


def test_con_lo_retenido_en_una_estimacion_por_autorizar_no_se_quita(subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"))
    enviada = estimaciones.enviar(control, elegido)
    assert _de_la(enviada) == [(FONDO, D("617.28"))]

    with pytest.raises(contratos.ContratoRechazado, match="Bájale el % a cero"):
        contratos.proponer_cambio(
            control,
            elegido,
            "Sin fondo",
            contratos.SinRetencion(elegido.retenciones.get(nombre=FONDO)),
        )


def test_con_lo_retenido_en_una_estimacion_autorizada_no_se_quita(subcontrato, control, direccion):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))
    enviada = estimaciones.enviar(control, elegido)
    estimaciones.autorizar(direccion, enviada)
    assert _de_la(enviada) == [(FONDO, D("617.28")), (VICIOS, D("246.91"))]

    with pytest.raises(contratos.ContratoRechazado, match="Bájale el % a cero"):
        contratos.proponer_cambio(
            control,
            elegido,
            "Sin vicios",
            contratos.SinRetencion(elegido.retenciones.get(nombre=VICIOS)),
        )
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()


@pytest.mark.parametrize("autorizada", [False, True], ids=["por-autorizar", "autorizada"])
@pytest.mark.parametrize(
    ("porcentaje", "sobrescrita", "congelada"),
    [
        # (calculada, aplicada) de Vicios en la enviada.
        ("0", None, (D("0.00"), D("0.00"))),
        ("2", ("0", "Sin vicios este mes"), (D("246.91"), D("0.00"))),
        ("0", ("500", "Ajuste convenido"), (D("0.00"), D("500.00"))),
    ],
    ids=["de-0-por-ciento", "sobrescrita-en-cero", "sobrescrita-con-calculada-en-cero"],
)
def test_la_que_esta_en_una_estimacion_enviada_no_se_quita_aunque_ahi_retuviera_cero(
    subcontrato, control, direccion, autorizada, porcentaje, sobrescrita, congelada
):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, porcentaje, "0"))
    vicios = elegido.retenciones.get(nombre=VICIOS)
    if sobrescrita:
        monto, motivo = sobrescrita
        estimaciones.sobrescribir_retencion(elegido, vicios, monto=D(monto), motivo=motivo)
    enviada = estimaciones.enviar(control, elegido)
    if autorizada:
        estimaciones.autorizar(direccion, enviada)
    (_, de_vicios) = estimaciones.de(enviada).caratula.actual.retenciones
    assert (de_vicios.calculada, de_vicios.aplicada) == congelada

    # Lo emitido no se reescribe: la enviada ya dice lo que Vicios retuvo, aunque sea cero.
    with pytest.raises(contratos.ContratoRechazado, match="Bájale el % a cero"):
        contratos.proponer_cambio(control, elegido, "Sin vicios", contratos.SinRetencion(vicios))
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()


def test_la_que_tiene_una_devolucion_no_se_quita(subcontrato, control):
    """Una devolución de una retención sin nada por devolver no se captura (su tope), pero la
    migración de las liberaciones pudo dejarla: aquí va directo a la tabla."""
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))
    fondo, vicios = elegido.retenciones.order_by("pk")
    borrador = EstimacionDeSubcontrato.objects.get(contrato=elegido)
    DevolucionDeRetencion.objects.create(estimacion=borrador, retencion=vicios, monto=D("2000"))

    with pytest.raises(contratos.ContratoRechazado, match="Bájale el % a cero"):
        contratos.proponer_cambio(control, elegido, "Sin vicios", contratos.SinRetencion(vicios))
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()
    # Control: Fondo, sin devoluciones, sí se propone quitar.
    contratos.proponer_cambio(control, elegido, "Sin fondo", contratos.SinRetencion(fondo))
    assert CambioAlContrato.objects.filter(contrato=elegido).count() == 1


def test_bajar_a_cero_la_que_tiene_acumulado_se_acepta(subcontrato, control, direccion):
    elegido = subcontrato((FONDO, "5", "3000"))

    cambio = contratos.proponer_cambio(
        control, elegido, "Ya no retiene", contratos.Retencion(D("0"), _la(elegido, FONDO))
    )
    contratos.autorizar_cambio(direccion, cambio)

    assert _retenciones(elegido) == [(FONDO, D("0.00"), D("3000.00"))]
    assert _del_borrador(elegido) == [(FONDO, D("0.00"))]


def test_la_que_retuvo_mientras_el_cambio_esperaba_ya_no_se_quita_al_autorizar(
    subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"))
    cambio = contratos.proponer_cambio(
        control,
        elegido,
        "Sin fondo",
        contratos.SinRetencion(elegido.retenciones.get(nombre=FONDO)),
    )
    estimaciones.enviar(control, elegido)

    with pytest.raises(contratos.ContratoRechazado, match="Bájale el % a cero"):
        contratos.autorizar_cambio(direccion, cambio)
    assert _retenciones(elegido) == [(FONDO, D("5.00"), D("0.00"))]


def test_la_que_solo_retuvo_cero_en_una_enviada_tampoco_se_quita_y_la_enviada_la_conserva(
    subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "0", "0"))
    # Se propone quitarla cuando aún no está en ninguna enviada; mientras espera, se envía una.
    cambio = contratos.proponer_cambio(
        control,
        elegido,
        "Sin vicios",
        contratos.SinRetencion(elegido.retenciones.get(nombre=VICIOS)),
    )
    enviada = estimaciones.enviar(control, elegido)
    estimaciones.autorizar(direccion, enviada)
    assert _de_la(enviada) == [(FONDO, D("617.28")), (VICIOS, D("0.00"))]

    with pytest.raises(contratos.ContratoRechazado, match="Bájale el % a cero"):
        contratos.autorizar_cambio(direccion, cambio)

    assert _retenciones(elegido) == [(FONDO, D("5.00"), D("0.00")), (VICIOS, D("0.00"), D("0.00"))]
    assert _de_la(enviada) == [(FONDO, D("617.28")), (VICIOS, D("0.00"))]
    enviada.refresh_from_db()
    assert enviada.liquido == D("12121.60")


def test_no_se_quita_la_retencion_de_otro_contrato(obra, subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"))
    otro = contrato(obra, control, retencion=D("5"))

    with pytest.raises(contratos.ContratoRechazado, match="no es de este contrato"):
        contratos.proponer_cambio(
            control, elegido, "Por error", contratos.SinRetencion(otro.retenciones.get())
        )


# El cambio surte efecto al autorizarlo dirección, como los demás.


def test_por_autorizar_el_borrador_sigue_en_5(subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"))

    contratos.proponer_cambio(
        control, elegido, "Convenio", contratos.Retencion(D("3"), _la(elegido, FONDO))
    )

    assert _del_borrador(elegido) == [(FONDO, D("617.28"))]


def test_autorizado_por_direccion_el_borrador_pasa_a_3(subcontrato, control, direccion):
    elegido = subcontrato((FONDO, "5", "0"))
    cambio = contratos.proponer_cambio(
        control, elegido, "Convenio", contratos.Retencion(D("3"), _la(elegido, FONDO))
    )

    contratos.autorizar_cambio(direccion, cambio)

    assert _del_borrador(elegido) == [(FONDO, D("370.37"))]


def test_quien_lo_propuso_sin_ser_direccion_no_lo_autoriza(subcontrato, gerente, direccion):
    elegido = subcontrato((FONDO, "5", "0"))
    cambio = contratos.proponer_cambio(
        gerente, elegido, "Convenio", contratos.Retencion(D("3"), _la(elegido, FONDO))
    )

    with pytest.raises(contratos.ContratoRechazado, match="No puedes autorizar"):
        contratos.autorizar_cambio(gerente, cambio)
    assert _del_borrador(elegido) == [(FONDO, D("617.28"))]
    # Control: dirección sí.
    contratos.autorizar_cambio(direccion, cambio)
    assert _del_borrador(elegido) == [(FONDO, D("370.37"))]


# La pantalla del cambio: de cada retención del contrato, otro % o quitarla; y una nueva.

EL_CAMBIO = "[data-cambio-de-condiciones]"


def _campo(elegido, que: str, nombre: str) -> str:
    """El campo de la pantalla del cambio con el % de la retención `nombre` (`porcentaje`) o el
    de quitarla (`quitar`)."""
    return f"{que}_{elegido.retenciones.get(nombre=nombre).pk}"


def _enviar_el_cambio(client, quien, elegido, descripcion: str, **campos):
    """`quien` abre la pantalla del cambio y envía lo que pinta (el IVA y el % de hoy de cada
    retención), con la descripción y `campos` encima."""
    client.force_login(quien)
    url = reverse("subcontratos:datos", args=[elegido.pk])
    pintado = como_datos(lo_que_manda(client.get(url).text, EL_CAMBIO))
    return client.post(url, pintado | {"descripcion": descripcion} | campos)


def test_la_pantalla_del_cambio_nombra_cada_retencion_con_su_porcentaje_de_hoy(
    client, subcontrato, control
):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))
    client.force_login(control)

    pantalla = client.get(reverse("subcontratos:datos", args=[elegido.pk])).text

    de_cada_una = elementos(pantalla, "[data-retencion-del-cambio]")
    assert [texto(elemento(una, "[data-nombre-de-la-retencion]")) for una in de_cada_una] == [
        FONDO,
        VICIOS,
    ]
    pintado = como_datos(lo_que_manda(pantalla, EL_CAMBIO))
    assert pintado[_campo(elegido, "porcentaje", FONDO)] == ["5.00"]
    assert pintado[_campo(elegido, "porcentaje", VICIOS)] == ["2.00"]
    # Ninguna sale marcada para quitarse, y la nueva va vacía.
    assert not [campo for campo in pintado if campo.startswith("quitar_")]
    assert (pintado["nombre_de_la_nueva"], pintado["porcentaje_de_la_nueva"]) == ([""], [""])


def test_en_la_pantalla_se_propone_otro_porcentaje_para_una_retencion_por_su_nombre(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))

    respuesta = _enviar_el_cambio(
        client,
        control,
        elegido,
        "Convenio del fondo",
        **{_campo(elegido, "porcentaje", FONDO): "3"},
    )

    assert respuesta.status_code == 302
    cambio = CambioAlContrato.objects.get(contrato=elegido)
    assert _lineas(client, direccion, cambio) == ["Fondo de garantía: de 5 % a 3 %"]
    contratos.autorizar_cambio(direccion, cambio)
    # Siguen siendo sus dos retenciones: ninguna «Retención» de más.
    assert _retenciones(elegido) == [(FONDO, D("3.00"), D("0.00")), (VICIOS, D("2.00"), D("0.00"))]
    assert _del_borrador(elegido) == [(FONDO, D("370.37")), (VICIOS, D("246.91"))]


def test_en_la_pantalla_se_agrega_una_retencion_nueva_con_nombre_y_porcentaje(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"))

    _enviar_el_cambio(
        client,
        control,
        elegido,
        "Se pacta vicios ocultos",
        nombre_de_la_nueva=VICIOS,
        porcentaje_de_la_nueva="2",
    )

    cambio = CambioAlContrato.objects.get(contrato=elegido)
    assert _lineas(client, direccion, cambio) == ["Vicios ocultos: retención nueva de 2 %"]
    contratos.autorizar_cambio(direccion, cambio)
    assert _del_borrador(elegido) == [(FONDO, D("617.28")), (VICIOS, D("246.91"))]
    assert estimaciones.borrador(elegido).caratula.actual.liquido == D("11874.69")


@pytest.mark.parametrize(
    ("nueva", "aviso"),
    [
        ({"nombre_de_la_nueva": VICIOS}, "Escribe su %"),
        ({"porcentaje_de_la_nueva": "2"}, "Escribe su nombre"),
        ({"nombre_de_la_nueva": "fondo de garantía", "porcentaje_de_la_nueva": "2"}, "ya lleva"),
        ({"nombre_de_la_nueva": VICIOS, "porcentaje_de_la_nueva": "100.01"}, "menor o igual a 100"),
    ],
)
def test_en_la_pantalla_la_retencion_nueva_va_con_nombre_que_no_repite_y_porcentaje(
    client, subcontrato, control, nueva, aviso
):
    elegido = subcontrato((FONDO, "5", "0"))

    respuesta = _enviar_el_cambio(client, control, elegido, "Se pacta vicios", **nueva)

    assert respuesta.status_code == 200
    assert aviso in texto(elemento(respuesta.text, EL_CAMBIO))
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()
    # Control: con su nombre y su %, la misma pantalla sí la propone.
    completa = {"nombre_de_la_nueva": VICIOS, "porcentaje_de_la_nueva": "2"}
    assert _enviar_el_cambio(client, control, elegido, "Se pacta", **completa).status_code == 302
    assert CambioAlContrato.objects.filter(contrato=elegido).count() == 1


def test_en_la_pantalla_se_quita_la_que_nunca_retuvo(client, subcontrato, control, direccion):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))

    # Marcada para quitarse, su % ya no cuenta: puede ir vacío.
    _enviar_el_cambio(
        client,
        control,
        elegido,
        "Sin vicios ocultos",
        **{_campo(elegido, "quitar", VICIOS): "on", _campo(elegido, "porcentaje", VICIOS): ""},
    )

    cambio = CambioAlContrato.objects.get(contrato=elegido)
    assert _lineas(client, direccion, cambio) == ["Vicios ocultos: se quita"]
    contratos.autorizar_cambio(direccion, cambio)
    assert _retenciones(elegido) == [(FONDO, D("5.00"), D("0.00"))]
    assert _del_borrador(elegido) == [(FONDO, D("617.28"))]


def test_en_la_pantalla_la_que_ya_retuvo_no_se_quita_y_si_se_le_baja_a_cero(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "3000"), (VICIOS, "2", "0"))

    rechazo = _enviar_el_cambio(
        client, control, elegido, "Sin fondo", **{_campo(elegido, "quitar", FONDO): "on"}
    )

    assert rechazo.status_code == 200
    assert "Bájale el % a cero" in texto(elemento(rechazo.text, EL_CAMBIO))
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()
    # Control: bajarle el % a cero, en la misma pantalla, sí se propone.
    _enviar_el_cambio(
        client, control, elegido, "Ya no retiene", **{_campo(elegido, "porcentaje", FONDO): "0"}
    )
    cambio = CambioAlContrato.objects.get(contrato=elegido)
    assert _lineas(client, direccion, cambio) == ["Fondo de garantía: de 5 % a 0 %"]
    contratos.autorizar_cambio(direccion, cambio)
    assert _retenciones(elegido) == [
        (FONDO, D("0.00"), D("3000.00")),
        (VICIOS, D("2.00"), D("0.00")),
    ]
    assert _del_borrador(elegido) == [(FONDO, D("0.00")), (VICIOS, D("246.91"))]


def test_en_la_pantalla_el_porcentaje_de_la_que_se_queda_no_va_vacio(client, subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))

    respuesta = _enviar_el_cambio(
        client, control, elegido, "Convenio", **{_campo(elegido, "porcentaje", VICIOS): ""}
    )

    assert respuesta.status_code == 200
    de_vicios = elemento(respuesta.text, f'[data-retencion-del-cambio="{VICIOS}"]')
    assert "Escribe su %" in texto(de_vicios)
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()


def test_un_envio_de_la_pantalla_cambia_el_iva_y_cada_retencion_a_la_vez(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))

    _enviar_el_cambio(
        client,
        control,
        elegido,
        "Otras condiciones",
        iva="8",
        nombre_de_la_nueva="Calidad",
        porcentaje_de_la_nueva="1.5",
        **{_campo(elegido, "porcentaje", FONDO): "3", _campo(elegido, "quitar", VICIOS): "on"},
    )

    cambio = CambioAlContrato.objects.get(contrato=elegido)
    del_iva, *de_las_retenciones = _lineas(client, direccion, cambio)
    assert del_iva.startswith("El IVA pasa a 8 %")
    assert de_las_retenciones == [
        "Fondo de garantía: de 5 % a 3 %",
        "Vicios ocultos: se quita",
        "Calidad: retención nueva de 1.50 %",
    ]
    contratos.autorizar_cambio(direccion, cambio)
    assert _retenciones(elegido) == [
        (FONDO, D("3.00"), D("0.00")),
        ("Calidad", D("1.50"), D("0.00")),
    ]
    assert _del_borrador(elegido) == [(FONDO, D("370.37")), ("Calidad", D("185.19"))]


def test_la_pantalla_enviada_como_esta_no_propone_nada(client, subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))

    respuesta = _enviar_el_cambio(client, control, elegido, "Sin cambios")

    assert respuesta.status_code == 200
    assert "no modifica nada" in texto(elemento(respuesta.text, EL_CAMBIO))
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()
