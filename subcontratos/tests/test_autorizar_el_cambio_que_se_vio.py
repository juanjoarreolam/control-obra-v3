"""Autorizar un cambio al contrato solo vale para lo que la pantalla decía que aplicaría (ticket
#196 de la spec #186): si el precio, el avance o el contrato lo movieron desde que se abrió, no se
autoriza y pide revisarlo. Cada caso manda el formulario tal como se pintó al abrir. Los datos
comunes, en `c1_con_dos_cambios` (`conftest.py`)."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles
from subcontratos import contratos
from subcontratos.models import EstadoDeCambio
from subcontratos.tests.utiles import (
    HERRERIA,
    a_mediodia,
    autorizado,
    con_alcance,
    con_rol,
    contrato,
    en_lotes,
    envio_del_cambio,
)
from tests.elementos import elemento, mensajes, texto
from tests.envio import como_datos, lo_que_manda
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

AUTORIZAR = "[data-autorizar-cambio]"
CAMBIO = "El cambio 2 del C-1 cambió desde que abriste la pantalla: revísalo y vuelve a autorizar."
AUTORIZADO = "Cambio 2 al C-1 autorizado."
POR_AUTORIZAR = EstadoDeCambio.POR_AUTORIZAR


@pytest.fixture(autouse=True)
def el_6_de_octubre(time_machine):
    a_mediodia(time_machine, 6)


@pytest.fixture
def presupuesto(obra, control):
    return prototipo_de_cuatro_niveles(obra, control, edificios=4)


@pytest.fixture
def pb(muros):
    return muros["Muro PB"]


@pytest.fixture
def c1(c1_con_dos_cambios):
    return c1_con_dos_cambios


@pytest.fixture
def uno(c1):
    return c1.cambios.get(numero=1)


@pytest.fixture
def dos(c1):
    return c1.cambios.get(numero=2)


@pytest.fixture
def de_direccion(client, direccion):
    """El cliente de dirección: sus pestañas."""
    client.force_login(direccion)
    return client


def _bloque(cliente, cambio) -> str:
    """Lo que la página del contrato dice de ese cambio."""
    respuesta = cliente.get(reverse("subcontratos:contrato", args=[cambio.contrato_id]))
    assert respuesta.status_code == 200
    return elemento(respuesta.text, f"#cambio-{cambio.pk}")


def _dice(cliente, cambio) -> str:
    """Lo que el cambio modifica, como se lee."""
    return texto(elemento(_bloque(cliente, cambio), "[data-modificacion]"))


def _autorizar(cliente, cambio, envio) -> list[str]:
    """Oprime «Autorizar cambio» en la pestaña que manda `envio`; devuelve lo que se lee."""
    url = reverse("subcontratos:autorizar_cambio", args=[cambio.pk])
    respuesta = cliente.post(url, envio, follow=True)
    assert respuesta.status_code == 200
    cambio.refresh_from_db()
    return mensajes(respuesta.text)


# El que se movió no se autoriza desde la pantalla vieja, y sí al recargar.


def test_si_otro_cambio_le_movio_el_precio_no_se_autoriza_y_al_recargar_si(
    de_direccion, direccion, c1, uno, dos
):
    vieja = envio_del_cambio(de_direccion, dos)
    assert _dice(de_direccion, dos).endswith("suman $80,000.00 al monto")
    contratos.autorizar_cambio(direccion, uno)

    assert _autorizar(de_direccion, dos, vieja) == [CAMBIO]
    assert (dos.estado, dos.resuelto_por) == (POR_AUTORIZAR, None)
    assert contratos.monto(c1) == D("90000.00")

    al_dia = envio_del_cambio(de_direccion, dos)
    assert _dice(de_direccion, dos).endswith("suman $90,000.00 al monto")
    assert _autorizar(de_direccion, dos, al_dia) == [AUTORIZADO]
    assert dos.estado == EstadoDeCambio.AUTORIZADO
    assert contratos.monto(c1) == D("180000.00")


def test_un_cambio_que_solo_agrega_un_anticipo_no_lo_frena(
    de_direccion, direccion, control, c1, dos
):
    anticipo = contratos.Anticipo(D("20000"), datetime.date(2026, 10, 5))
    otro = contratos.proponer_cambio(control, c1, "Un anticipo", anticipo)
    vieja = envio_del_cambio(de_direccion, dos)
    contratos.autorizar_cambio(direccion, otro)

    assert _autorizar(de_direccion, dos, vieja) == [AUTORIZADO]
    assert dos.estado == EstadoDeCambio.AUTORIZADO
    assert contratos.monto(c1) == D("160000.00")


# Cuenta el avance de hoy de los lotes que entran y de los que salen.


@pytest.fixture
def capturar(obra, residente, pb, archivos_en_memoria):
    """El residente captura «Muro PB» de un edificio en ese paso."""

    def _capturar(edificio: int, paso: int):
        lote, maistro = en_lotes(pb, edificio), el_maistro(obra)
        capturar_con_foto(archivos_en_memoria, residente, obra, lote, paso, maistro=maistro)

    return _capturar


def test_si_avanzo_un_lote_que_entra_no_se_autoriza(de_direccion, c1, dos, capturar):
    vieja = envio_del_cambio(de_direccion, dos)
    capturar(3, 25)

    assert _autorizar(de_direccion, dos, vieja) == [CAMBIO]
    assert dos.estado == POR_AUTORIZAR

    al_dia = envio_del_cambio(de_direccion, dos)
    assert _dice(de_direccion, dos).endswith("suman $70,000.00 al monto")
    assert _autorizar(de_direccion, dos, al_dia) == [AUTORIZADO]
    assert contratos.monto(c1) == D("150000.00")


@pytest.fixture
def saca_el_lote_2(control, c1, pb, dos):
    """Otro cambio, que saca el Lote 2 (base de 0 %)."""
    return contratos.proponer_cambio(control, c1, "Sale el Lote 2", contratos.Sale(en_lotes(pb, 2)))


CAMBIO_3 = CAMBIO.replace("cambio 2", "cambio 3")
SALE = "Sale «Muro PB» de Entrega de Edificio 2"


def test_si_avanzo_un_lote_que_sale_no_se_autoriza(de_direccion, c1, saca_el_lote_2, capturar):
    vieja = envio_del_cambio(de_direccion, saca_el_lote_2)
    assert _dice(de_direccion, saca_el_lote_2) == SALE
    capturar(2, 25)

    assert _autorizar(de_direccion, saca_el_lote_2, vieja) == [CAMBIO_3]
    assert saca_el_lote_2.estado == POR_AUTORIZAR

    al_dia = envio_del_cambio(de_direccion, saca_el_lote_2)
    assert _dice(de_direccion, saca_el_lote_2) == (
        f"{SALE}: $10,000.00 ya devengados siguen en el monto"
    )
    assert _autorizar(de_direccion, saca_el_lote_2, al_dia) == ["Cambio 3 al C-1 autorizado."]
    assert contratos.monto(c1) == D("50000.00")


def test_el_avance_de_un_lote_que_el_cambio_no_toca_no_lo_frena(de_direccion, c1, dos, capturar):
    vieja = envio_del_cambio(de_direccion, dos)
    capturar(1, 50)

    assert _autorizar(de_direccion, dos, vieja) == [AUTORIZADO]


# Cuenta lo demás que aplicaría: precio, IVA, retenciones y lo devengado que conserva.


def _precio(c1, pb, precio):
    return contratos.Precio(pb.clave, D(precio))


def _retencion(c1, pb, porcentaje):
    return contratos.Retencion(D(porcentaje), c1.retenciones.get())


def _iva(c1, pb, porcentaje):
    return contratos.Iva(D(porcentaje))


@pytest.mark.parametrize(
    ("que", "suyo", "del_otro", "decia", "dice"),
    [
        pytest.param(
            _precio,
            "50000",
            "45000",
            "de $40,000.00 a $50,000.00 por lote, en 2 lotes: el monto pasa de $80,000.00 a "
            "$100,000.00 (+$20,000.00)",
            "de $45,000.00 a $50,000.00 por lote, en 2 lotes: el monto pasa de $90,000.00 a "
            "$100,000.00 (+$10,000.00)",
            id="precio",
        ),
        pytest.param(
            _retencion,
            "3",
            "4",
            "Retención: de 5 % a 3 %",
            "Retención: de 4 % a 3 %",
            id="retencion",
        ),
        # Ya no le cambiaría el IVA al contrato, aunque diga lo mismo.
        pytest.param(_iva, "8", "8", "El IVA pasa a 8 %", "El IVA pasa a 8 %", id="iva"),
    ],
)
def test_si_otro_cambio_movio_lo_mismo_no_se_autoriza(
    que, suyo, del_otro, decia, dice, de_direccion, direccion, control, c1, pb
):
    tres = contratos.proponer_cambio(control, c1, "El que se ve", que(c1, pb, suyo))
    otro = contratos.proponer_cambio(control, c1, "El otro", que(c1, pb, del_otro))
    vieja = envio_del_cambio(de_direccion, tres)
    assert _dice(de_direccion, tres).endswith(decia)
    contratos.autorizar_cambio(direccion, otro)

    assert _autorizar(de_direccion, tres, vieja) == [CAMBIO_3]
    assert tres.estado == POR_AUTORIZAR
    al_dia = envio_del_cambio(de_direccion, tres)
    assert _dice(de_direccion, tres).endswith(dice)
    assert _autorizar(de_direccion, tres, al_dia) == ["Cambio 3 al C-1 autorizado."]


def test_si_otro_cambio_movio_el_precio_del_lote_que_sale_no_se_autoriza(
    de_direccion, direccion, uno, saca_el_lote_2, capturar
):
    capturar(2, 25)
    vieja = envio_del_cambio(de_direccion, saca_el_lote_2)
    assert "$10,000.00 ya devengados" in _dice(de_direccion, saca_el_lote_2)
    contratos.autorizar_cambio(direccion, uno)

    assert _autorizar(de_direccion, saca_el_lote_2, vieja) == [CAMBIO_3]
    assert saca_el_lote_2.estado == POR_AUTORIZAR
    assert "$11,250.00 ya devengados" in _dice(de_direccion, saca_el_lote_2)


def test_si_el_lote_que_sale_volvio_a_entrar_con_otra_base_no_se_autoriza(
    de_direccion, direccion, control, c1, pb, saca_el_lote_2, capturar
):
    """Con el mismo paso y el mismo precio, lo devengado que conservaría ya es otro."""
    capturar(2, 25)
    vieja = envio_del_cambio(de_direccion, saca_el_lote_2)
    assert "$10,000.00 ya devengados" in _dice(de_direccion, saca_el_lote_2)
    lote_2 = en_lotes(pb, 2)
    for modificacion in (contratos.Sale(lote_2), contratos.Entra(pb.clave, lote_2)):
        otro = contratos.proponer_cambio(control, c1, "Sale y vuelve", modificacion)
        contratos.autorizar_cambio(direccion, otro)

    assert _autorizar(de_direccion, saca_el_lote_2, vieja) == [CAMBIO_3]
    assert _dice(de_direccion, saca_el_lote_2) == SALE


# Sin ver costos funciona igual, y no enseña montos.


@pytest.fixture
def de_beto(client, obra, direccion):
    """El cliente de Beto: autoriza contratos en la obra sin ver costos."""
    beto = con_rol(obra, direccion, "Beto", "subcontratos.ver", "subcontratos.autorizar")
    client.force_login(beto)
    return client


def test_a_quien_no_ve_costos_se_le_pide_revisarlo_sin_decirle_montos(de_beto, direccion, uno, dos):
    vieja = envio_del_cambio(de_beto, dos)
    contratos.autorizar_cambio(direccion, uno)

    url = reverse("subcontratos:autorizar_cambio", args=[dos.pk])
    respuesta = de_beto.post(url, vieja, follow=True)
    assert mensajes(respuesta.text) == [CAMBIO]
    assert "$" not in texto(elemento(respuesta.text, "#contenido"))
    dos.refresh_from_db()
    assert dos.estado == POR_AUTORIZAR

    assert _autorizar(de_beto, dos, envio_del_cambio(de_beto, dos)) == [AUTORIZADO]
    assert (dos.estado, dos.resuelto_por.username) == (EstadoDeCambio.AUTORIZADO, "beto")


def test_el_formulario_de_quien_no_ve_costos_no_trae_cifras(de_beto, direccion, dos):
    bloque = _bloque(de_beto, dos)
    envio = como_datos(lo_que_manda(bloque, AUTORIZAR))

    assert set(envio) == {"csrfmiddlewaretoken", "huella"}
    (huella,) = envio["huella"]
    assert re.fullmatch("[0-9a-f]{64}", huella)  # un resumen, no los datos
    formulario = elemento(bloque, AUTORIZAR)
    # Sin lo que es al azar, que puede traer cualquier secuencia de dígitos.
    for al_azar in (huella, *envio["csrfmiddlewaretoken"]):
        formulario = formulario.replace(al_azar, "")
    for cifra in ("80000", "40000"):
        assert cifra not in formulario
    assert "$" not in texto(bloque)

    de_beto.force_login(direccion)  # control: quien ve costos sí lo lee en su página
    assert "$80,000.00" in _dice(de_beto, dos)


# Sin huella, o con la de otro cambio.


def test_sin_huella_no_se_autoriza_y_al_recargar_si(de_direccion, dos):
    de_antes = envio_del_cambio(de_direccion, dos)
    del de_antes["huella"]  # la pantalla abierta antes de instalar esto

    assert _autorizar(de_direccion, dos, de_antes) == [CAMBIO]
    assert dos.estado == POR_AUTORIZAR
    assert _autorizar(de_direccion, dos, envio_del_cambio(de_direccion, dos)) == [AUTORIZADO]


def test_con_la_huella_de_otro_cambio_no_se_autoriza(de_direccion, uno, dos):
    del_uno = envio_del_cambio(de_direccion, uno)

    assert _autorizar(de_direccion, dos, del_uno) == [CAMBIO]
    assert dos.estado == POR_AUTORIZAR
    # Control: es la buena del otro.
    assert _autorizar(de_direccion, uno, del_uno) == ["Cambio 1 al C-1 autorizado."]


def test_la_huella_de_otro_cambio_igual_tampoco_sirve(de_direccion, control, c1, pb, dos):
    igual = contratos.proponer_cambio(
        control, c1, "Lo mismo", contratos.Entra(pb.clave, en_lotes(pb, 3, 4))
    )

    assert _autorizar(de_direccion, dos, envio_del_cambio(de_direccion, igual)) == [CAMBIO]
    assert dos.estado == POR_AUTORIZAR


# Las razones de hoy se dicen antes, y lo que la página decía que no se autorizaría se revisa.


def test_la_segunda_vez_desde_la_misma_pestana_dice_que_no_esta_por_autorizar(de_direccion, dos):
    envio = envio_del_cambio(de_direccion, dos)

    assert _autorizar(de_direccion, dos, envio) == [AUTORIZADO]
    assert _autorizar(de_direccion, dos, envio) == ["El cambio 2 no está por autorizar."]


@pytest.fixture
def c2(obra, control, direccion, pb, dos):
    """El C-2, de otro contratista, tomó el Lote 3 después de que se propuso el cambio 2."""
    return autorizado(
        con_alcance(contrato(obra, control, HERRERIA), pb, D("900"), 3), control, direccion
    )


def _la_razon(cliente, cambio) -> str:
    """Lo que la página dice tras «Hoy no se autorizaría:»."""
    linea = texto(elemento(_bloque(cliente, cambio), "[data-hoy-no-se-autorizaria]"))
    assert linea.startswith("Hoy no se autorizaría: ")
    return linea.removeprefix("Hoy no se autorizaría: ")


def test_si_el_motivo_sigue_en_pie_contesta_esa_razon(de_direccion, dos, c2):
    envio = envio_del_cambio(de_direccion, dos)
    razon = _la_razon(de_direccion, dos)
    assert f"C-2 de {HERRERIA}" in razon

    assert _autorizar(de_direccion, dos, envio) == [razon]
    assert dos.estado == POR_AUTORIZAR


def test_si_el_motivo_se_resolvio_pide_revisarlo_y_al_recargar_se_autoriza(
    de_direccion, direccion, control, c1, pb, dos, c2
):
    vieja = envio_del_cambio(de_direccion, dos)
    assert _la_razon(de_direccion, dos)
    deja_el_lote_3 = contratos.proponer_cambio(
        control, c2, "Deja el Lote 3", contratos.Sale(en_lotes(pb, 3))
    )
    contratos.autorizar_cambio(direccion, deja_el_lote_3)

    assert _autorizar(de_direccion, dos, vieja) == [CAMBIO]
    assert dos.estado == POR_AUTORIZAR
    assert _autorizar(de_direccion, dos, envio_del_cambio(de_direccion, dos)) == [AUTORIZADO]
    assert contratos.monto(c1) == D("160000.00")


# «Rechazar» no lleva huella.


def test_rechazar_funciona_desde_la_pestana_vieja(
    de_direccion, direccion, control, c1, pb, uno, dos
):
    vieja = como_datos(lo_que_manda(_bloque(de_direccion, dos), f"#rechazar-{dos.pk}"))
    contratos.autorizar_cambio(direccion, uno)
    assert "$90,000.00" in _dice(de_direccion, dos)

    assert "huella" not in vieja
    respuesta = de_direccion.post(
        reverse("subcontratos:rechazar_cambio", args=[dos.pk]),
        {**vieja, "motivo": "Aún no"},
        follow=True,
    )

    assert mensajes(respuesta.text) == ["Cambio 2 al C-1 rechazado."]
    dos.refresh_from_db()
    assert (dos.estado, dos.motivo) == (EstadoDeCambio.RECHAZADO, "Aún no")
    otro = contratos.proponer_cambio(
        control, c1, "Otra vez", contratos.Entra(pb.clave, en_lotes(pb, 3, 4))
    )
    assert (otro.numero, otro.estado) == (3, POR_AUTORIZAR)
