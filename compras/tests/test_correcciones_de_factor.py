"""Corrección de factor de una unidad de compra compartida (ADR 0019): compras la propone con
motivo, el administrador la autoriza o la rechaza, y lo ya capturado conserva el factor con que se
capturó, también en un borrador.

Arboleda y Fresnos tienen el mismo presupuesto: el kilo del cemento que se da de alta en Arboleda
aplica en Fresnos. El kilo vale 0.02 bulto (bulto de 50 kg) y se propone 0.0222222222 (bulto de
45 kg): 50 kilos son 1 bulto con el primero y 1.11111111 con el segundo.
"""

from decimal import Decimal as D

import pytest

from almacen import unidades
from almacen.models import EstadoDeCorreccion
from compras import requisiciones
from compras.acceso import UNIDADES
from compras.tests.utiles import arboleda
from obras import avisos
from obras.tests.utiles import crear_administrador

pytestmark = pytest.mark.django_db

DE_45_KG = D("0.0222222222")
MOTIVO = "El proveedor ya vende el bulto de 45 kg."


@pytest.fixture
def g():
    return arboleda(obra="Arboleda")


@pytest.fixture
def fresnos():
    return arboleda(obra="Fresnos", sufijo="-f")


@pytest.fixture
def kilo(g, fresnos):
    return unidades.definir(g.residente, g.insumo("MAT-CEM"), "kilo", D("0.02"))


def _captura(obra, kilos, kilo, edificio=1):
    """Un renglón de `kilos` de cemento en kilo, en Muros del `edificio`, en el borrador del
    residente (sin enviar)."""
    requisicion = requisiciones.borrador_de(obra.residente, obra.obra) or requisiciones.crear(
        obra.residente, obra.obra
    )
    (renglon,) = requisiciones.agregar(
        requisicion, [obra.muros(edificio)], obra.insumo("MAT-CEM"), D(kilos), unidad=kilo
    )
    return renglon


def test_proponer_un_factor_deja_el_actual_hasta_que_se_autorice(g, fresnos, kilo):
    propuesta = unidades.proponer(fresnos.compras, kilo, DE_45_KG, MOTIVO, obra=fresnos.obra)

    kilo.refresh_from_db()
    assert kilo.factor == D("0.02")
    assert unidades.pendiente(kilo) == propuesta
    assert (
        propuesta.factor,
        propuesta.motivo,
        propuesta.propuesta_por,
        propuesta.obra,
        propuesta.estado,
    ) == (DE_45_KG, MOTIVO, fresnos.compras, fresnos.obra, EstadoDeCorreccion.PENDIENTE)
    ultimo = kilo.cambios.first()
    assert (ultimo.quien, ultimo.obra, ultimo.descripcion) == (
        fresnos.compras,
        fresnos.obra,
        f"Propuso cambiar 1 kilo de 0.02 a 0.0222222222 bulto: {MOTIVO}",
    )
    # Lo que se captura mientras, en cualquier obra, va con el factor actual.
    renglon = _captura(fresnos, "50", kilo)
    assert (renglon.factor, renglon.cantidad_en_opus) == (D("0.02"), D("1"))


def test_una_propuesta_nueva_reemplaza_a_la_pendiente(g, fresnos, kilo):
    primera = unidades.proponer(
        fresnos.compras, kilo, D("0.025"), "Bulto de 40 kg.", obra=fresnos.obra
    )

    segunda = unidades.proponer(g.compras, kilo, DE_45_KG, MOTIVO, obra=g.obra)

    primera.refresh_from_db()
    assert (primera.estado, primera.resuelta_por) == (EstadoDeCorreccion.REEMPLAZADA, g.compras)
    assert primera.resuelta_en is not None
    assert unidades.pendiente(kilo) == segunda
    assert (segunda.factor, segunda.propuesta_por, segunda.obra) == (DE_45_KG, g.compras, g.obra)
    kilo.refresh_from_db()
    assert kilo.factor == D("0.02")


def test_autorizada_vale_en_todas_las_obras_para_lo_que_se_capture_despues(g, fresnos, kilo):
    admin = crear_administrador()
    antes = _captura(g, "50", kilo)  # borrador de Arboleda, sin enviar
    propuesta = unidades.proponer(fresnos.compras, kilo, DE_45_KG, MOTIVO, obra=fresnos.obra)

    unidades.autorizar(
        admin, propuesta, obra=g.obra, enlace="/unidades-del-cemento/", abre=UNIDADES.abre
    )

    kilo.refresh_from_db()
    propuesta.refresh_from_db()
    assert kilo.factor == DE_45_KG
    assert (propuesta.estado, propuesta.resuelta_por) == (EstadoDeCorreccion.AUTORIZADA, admin)
    assert unidades.pendiente(kilo) is None
    ultimo = kilo.cambios.first()
    assert (ultimo.quien, ultimo.obra, ultimo.descripcion) == (
        admin,
        g.obra,
        "Autorizó cambiar 1 kilo de 0.02 a 0.0222222222 bulto, que propuso compras-f.",
    )
    # Lo ya capturado, también en el borrador, conserva su factor; lo nuevo, en las dos obras,
    # va con el autorizado.
    antes.refresh_from_db()
    assert (antes.factor, antes.cantidad_en_opus) == (D("0.02"), D("1"))
    for obra in (g, fresnos):
        despues = _captura(obra, "50", kilo, edificio=2)
        assert (despues.factor, despues.cantidad_en_opus) == (DE_45_KG, D("1.11111111"))
    # Quien la propuso recibe el resultado, con liga a la página; nadie más.
    (aviso,) = [r.aviso for r in avisos.bandeja(fresnos.compras)]
    assert (aviso.obra, aviso.texto, aviso.enlace) == (
        fresnos.obra,
        "admin autorizó tu corrección de 1 kilo: de 0.02 a 0.0222222222 bulto.",
        "/unidades-del-cemento/",
    )
    assert not avisos.bandeja(g.compras).exists()


def test_rechazada_con_motivo_deja_el_factor_y_se_lo_avisa_a_quien_la_propuso(g, fresnos, kilo):
    admin = crear_administrador()
    propuesta = unidades.proponer(fresnos.compras, kilo, DE_45_KG, MOTIVO, obra=fresnos.obra)
    with pytest.raises(unidades.UnidadRechazada, match="motivo"):
        unidades.rechazar(admin, propuesta, "  ", obra=g.obra)

    unidades.rechazar(
        admin,
        propuesta,
        "El de 45 kg es otra clave.",
        obra=g.obra,
        enlace="/u/",
        abre=UNIDADES.abre,
    )

    kilo.refresh_from_db()
    propuesta.refresh_from_db()
    assert kilo.factor == D("0.02")
    assert (propuesta.estado, propuesta.resuelta_por, propuesta.motivo_de_rechazo) == (
        EstadoDeCorreccion.RECHAZADA,
        admin,
        "El de 45 kg es otra clave.",
    )
    assert unidades.pendiente(kilo) is None
    assert kilo.cambios.first().descripcion == (
        "Rechazó cambiar 1 kilo de 0.02 a 0.0222222222 bulto, que propuso compras-f: "
        "El de 45 kg es otra clave."
    )
    (aviso,) = [r.aviso for r in avisos.bandeja(fresnos.compras)]
    assert (aviso.obra, aviso.texto, aviso.enlace) == (
        fresnos.obra,
        "admin rechazó tu corrección de 1 kilo: de 0.02 a 0.0222222222 bulto. "
        "El de 45 kg es otra clave.",
        "/u/",
    )
    # Ya resuelta, no se autoriza; control: sí la rechazó.
    with pytest.raises(unidades.UnidadRechazada, match="rechazada"):
        unidades.autorizar(admin, propuesta, obra=g.obra)
    kilo.refresh_from_db()
    assert kilo.factor == D("0.02")


def test_corregir_directo_reemplaza_la_pendiente_y_se_lo_avisa_a_quien_la_propuso(g, fresnos, kilo):
    admin = crear_administrador()
    propuesta = unidades.proponer(fresnos.compras, kilo, DE_45_KG, MOTIVO, obra=fresnos.obra)

    unidades.cambiar_factor(admin, kilo, D("0.025"), obra=g.obra, enlace="/u/", abre=UNIDADES.abre)

    kilo.refresh_from_db()
    propuesta.refresh_from_db()
    assert kilo.factor == D("0.025")
    assert (propuesta.estado, propuesta.resuelta_por) == (EstadoDeCorreccion.REEMPLAZADA, admin)
    assert unidades.pendiente(kilo) is None
    assert kilo.cambios.first().descripcion == (
        "Cambió 1 kilo de 0.02 a 0.025 bulto, en lugar de la corrección que propuso compras-f."
    )
    (aviso,) = [r.aviso for r in avisos.bandeja(fresnos.compras)]
    assert (aviso.obra, aviso.texto, aviso.enlace) == (
        fresnos.obra,
        "admin reemplazó tu corrección de 1 kilo: de 0.02 a 0.0222222222 bulto. "
        "Lo corrigió directo a 0.025 bulto.",
        "/u/",
    )
    # Ya reemplazada, no se autoriza: el factor sigue en el que corrigió.
    with pytest.raises(unidades.UnidadRechazada, match="reemplazada"):
        unidades.autorizar(admin, propuesta, obra=g.obra)
    kilo.refresh_from_db()
    assert kilo.factor == D("0.025")


def test_corregir_directo_sin_pendiente_no_avisa_a_nadie(g, fresnos, kilo):
    admin = crear_administrador()
    unidades.proponer(fresnos.compras, kilo, DE_45_KG, MOTIVO, obra=fresnos.obra)
    unidades.cambiar_factor(admin, kilo, D("0.025"), obra=g.obra)
    assert avisos.bandeja(fresnos.compras).count() == 1  # control: la reemplazada sí avisó

    unidades.cambiar_factor(admin, kilo, D("0.03"), obra=g.obra)

    assert avisos.bandeja(fresnos.compras).count() == 1
    assert kilo.cambios.first().descripcion == "Cambió 1 kilo de 0.025 a 0.03 bulto."


def test_corregir_directo_parte_del_factor_que_tiene_la_unidad_al_corregir(g, fresnos, kilo):
    """La página del administrador se abrió con 0.02; mientras, se autorizó 0.0222222222. Corregir
    directo a 0.02 lo regresa (no lo da por hecho) y el historial dice de cuál partió."""
    admin = crear_administrador()
    propuesta = unidades.proponer(fresnos.compras, kilo, DE_45_KG, MOTIVO, obra=fresnos.obra)
    unidades.autorizar(admin, propuesta, obra=g.obra)

    unidades.cambiar_factor(admin, kilo, D("0.02"), obra=g.obra)  # `kilo` aún dice 0.02

    kilo.refresh_from_db()
    assert kilo.factor == D("0.02")
    assert kilo.cambios.first().descripcion == "Cambió 1 kilo de 0.0222222222 a 0.02 bulto."


# Una liga sin pregunta no se emite (#823), tampoco en la corrección de factor: el error sale al
# entrar, antes de cambiar nada. El kilo vale 0.02 bulto y compras de Fresnos propone 0.025.

LIGA = "/unidades-del-cemento/"


@pytest.fixture
def a_0_025(fresnos, kilo):
    return unidades.proponer(
        fresnos.compras, kilo, D("0.025"), "Bulto de 40 kg.", obra=fresnos.obra
    )


CON_LIGA_Y_SIN_PREGUNTA = {
    "autorizar": lambda admin, kilo, propuesta, obra: unidades.autorizar(
        admin, propuesta, obra=obra, enlace=LIGA
    ),
    "rechazar": lambda admin, kilo, propuesta, obra: unidades.rechazar(
        admin, propuesta, "El de 40 kg es otra clave.", obra=obra, enlace=LIGA
    ),
    "corregir directo": lambda admin, kilo, propuesta, obra: unidades.cambiar_factor(
        admin, kilo, D("0.03"), obra=obra, enlace=LIGA
    ),
}


@pytest.mark.parametrize("paso", CON_LIGA_Y_SIN_PREGUNTA)
def test_con_liga_y_sin_pregunta_la_correccion_no_cambia_nada(g, fresnos, kilo, a_0_025, paso):
    admin = crear_administrador()
    historial = list(kilo.cambios.values_list("descripcion", flat=True))

    with pytest.raises(ValueError, match="pregunta"):
        CON_LIGA_Y_SIN_PREGUNTA[paso](admin, kilo, a_0_025, g.obra)

    kilo.refresh_from_db()
    a_0_025.refresh_from_db()
    assert kilo.factor == D("0.02")
    assert (a_0_025.estado, a_0_025.resuelta_por) == (EstadoDeCorreccion.PENDIENTE, None)
    assert unidades.pendiente(kilo) == a_0_025
    assert list(kilo.cambios.values_list("descripcion", flat=True)) == historial
    assert not avisos.bandeja(fresnos.compras).exists()


@pytest.mark.parametrize("paso", ["autorizar", "rechazar"])
def test_con_liga_y_sin_pregunta_el_error_sale_antes_de_mirar_la_correccion(
    g, fresnos, kilo, a_0_025, paso
):
    """«Al entrar»: una corrección ya resuelta se rechaza sin llegar al aviso, y aun así la liga
    sin pregunta es el error que sale, no el rechazo."""
    admin = crear_administrador()
    unidades.autorizar(admin, a_0_025, obra=g.obra)

    with pytest.raises(ValueError, match="pregunta"):
        CON_LIGA_Y_SIN_PREGUNTA[paso](admin, kilo, a_0_025, g.obra)

    # Control: con su pregunta, la misma llamada llega al rechazo de la corrección ya resuelta.
    con_pregunta = {
        "autorizar": lambda: unidades.autorizar(
            admin, a_0_025, obra=g.obra, enlace=LIGA, abre=UNIDADES.abre
        ),
        "rechazar": lambda: unidades.rechazar(
            admin,
            a_0_025,
            "El de 40 kg es otra clave.",
            obra=g.obra,
            enlace=LIGA,
            abre=UNIDADES.abre,
        ),
    }
    with pytest.raises(unidades.UnidadRechazada, match="ya está autorizada"):
        con_pregunta[paso]()


def test_sin_pendiente_corregir_directo_con_liga_y_sin_pregunta_tampoco(g, kilo):
    """Sin propuesta pendiente no se avisa a nadie, y aun así la liga sin pregunta es un error."""
    admin = crear_administrador()

    with pytest.raises(ValueError, match="pregunta"):
        unidades.cambiar_factor(admin, kilo, D("0.03"), obra=g.obra, enlace=LIGA)

    kilo.refresh_from_db()
    assert kilo.factor == D("0.02")
    # Control: con su pregunta, la misma corrección sí se hace.
    unidades.cambiar_factor(admin, kilo, D("0.03"), obra=g.obra, enlace=LIGA, abre=UNIDADES.abre)
    kilo.refresh_from_db()
    assert kilo.factor == D("0.03")


def test_sin_liga_ni_pregunta_se_autoriza_y_el_aviso_llega_sin_liga(g, fresnos, kilo, a_0_025):
    admin = crear_administrador()

    unidades.autorizar(admin, a_0_025, obra=g.obra)

    kilo.refresh_from_db()
    a_0_025.refresh_from_db()
    assert kilo.factor == D("0.025")
    assert a_0_025.estado == EstadoDeCorreccion.AUTORIZADA
    assert [(r.aviso.texto, r.aviso.enlace) for r in avisos.bandeja(fresnos.compras)] == [
        ("admin autorizó tu corrección de 1 kilo: de 0.02 a 0.025 bulto.", "")
    ]
