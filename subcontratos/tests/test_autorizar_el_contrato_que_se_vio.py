"""Autorizar un contrato con contratista solo vale para lo que la pantalla mostraba (ticket #195 de
la spec #186): si cambió desde que se abrió, o cambió el avance de lo que cubre, no se autoriza y
pide revisarlo. Cada caso manda el formulario tal como se pintó al abrir. Los datos comunes, en
`c1_por_autorizar` (`conftest.py`): el C-1 de «Torre Arce», por $82,000.00."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from obras.tests.utiles import crear_obra
from presupuesto.tests.utiles import (
    NIVELES_DE_CUATRO,
    con_edificios,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)
from subcontratos import contratos
from subcontratos.models import EstadoDeContrato
from subcontratos.tests.utiles import (
    CIMA,
    FONDO,
    HERRERIA,
    a_mediodia,
    con_alcance,
    con_rol,
    contratista,
    empresa,
    en_lotes,
)
from tests.elementos import elemento, elementos, mensajes, texto
from tests.envio import como_datos, envio_al_abrir, lo_que_manda
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

AUTORIZAR = "[data-autorizar-contrato]"
CAMBIO = "El C-1 cambió desde que abriste la pantalla: revísalo y vuelve a autorizar."
AUTORIZADO = "C-1 autorizado."
POR_AUTORIZAR = EstadoDeContrato.POR_AUTORIZAR


@pytest.fixture(autouse=True)
def el_6_de_octubre(time_machine):
    a_mediodia(time_machine, 6)


@pytest.fixture
def obra():
    return crear_obra("Torre Arce")


@pytest.fixture
def presupuesto(obra, control):
    """Con cinco edificios: el Lote 5 no está en el contrato."""
    return prototipo_de_cuatro_niveles(obra, control, edificios=5)


@pytest.fixture
def pb(muros):
    return muros["Muro PB"]


@pytest.fixture
def c1(c1_por_autorizar):
    assert contratos.monto(c1_por_autorizar) == D("82000.00")
    return c1_por_autorizar


@pytest.fixture
def de_direccion(client, direccion):
    """El cliente de dirección: sus pestañas."""
    client.force_login(direccion)
    return client


@pytest.fixture
def capturar(obra, residente, pb, archivos_en_memoria):
    """El residente captura «Muro PB» de un edificio en ese paso."""

    def _capturar(edificio: int, paso: int):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(pb, edificio),
            paso,
            maistro=el_maistro(obra),
        )

    return _capturar


def _url(nombre, elegido):
    return reverse(f"subcontratos:{nombre}", args=[elegido.pk])


def _abrir(cliente, elegido) -> dict:
    """Abre la página del contrato; devuelve lo que manda su formulario de autorizar."""
    return envio_al_abrir(cliente, _url("contrato", elegido), AUTORIZAR)


def _autorizar(cliente, elegido, envio) -> list[str]:
    """Oprime «Autorizar contrato» en la pestaña que manda `envio`; devuelve lo que se lee."""
    respuesta = cliente.post(_url("autorizar", elegido), envio, follow=True)
    assert respuesta.status_code == 200
    elegido.refresh_from_db()
    return mensajes(respuesta.text)


def _monto_del_titulo(cliente, elegido) -> str:
    html = cliente.get(_url("contrato", elegido)).text
    return texto(elemento(html, "[data-monto-del-titulo]"))


def _lotes(cliente, elegido) -> list[str]:
    html = cliente.get(_url("contrato", elegido)).text
    return [texto(lote) for lote in elementos(html, "[data-lote-del-alcance]")]


def _corregido(elegido, gerente, control, corregir) -> None:
    """Otra persona lo rechaza, control de obra lo corrige y lo reenvía."""
    contratos.rechazar(gerente, elegido, "Revísalo")
    elegido.refresh_from_db()
    corregir()
    contratos.enviar(control, elegido)
    elegido.refresh_from_db()


def _sube_a_45000(control, elegido, pb) -> None:
    contratos.editar(control, elegido, contratos.Precio(pb.clave, D("45000")))


# El que se corrigió no se autoriza desde la pantalla vieja, y sí al recargar.


def test_el_que_cambio_de_precio_no_se_autoriza_desde_la_pestana_vieja_y_si_al_recargar(
    de_direccion, gerente, control, c1, pb
):
    vieja = _abrir(de_direccion, c1)
    assert _monto_del_titulo(de_direccion, c1) == "$82,000.00 monto sin IVA"
    _corregido(c1, gerente, control, lambda: _sube_a_45000(control, c1, pb))

    assert _autorizar(de_direccion, c1, vieja) == [CAMBIO]
    assert (c1.estado, c1.autorizado_por) == (POR_AUTORIZAR, None)

    al_dia = _abrir(de_direccion, c1)
    assert _monto_del_titulo(de_direccion, c1) == "$90,750.00 monto sin IVA"
    assert _autorizar(de_direccion, c1, al_dia) == [AUTORIZADO]
    assert c1.estado == EstadoDeContrato.AUTORIZADO


# Reenviado idéntico, sí: los renglones que se vuelven a crear no cuentan.


def _guarda_los_mismos_datos(c1, control, **_):
    antes = {r.pk for r in c1.retenciones.all()}
    contratos.cambiar_datos(control, c1, **contratos.datos_de(c1))
    assert antes.isdisjoint(r.pk for r in c1.retenciones.all())  # se volvieron a crear


def _saca_el_lote_1_y_lo_vuelve_a_meter(c1, control, pb, **_):
    contratos.editar(control, c1, contratos.Sale(en_lotes(pb, 1)))
    contratos.editar(control, c1, contratos.Entra(pb.clave, en_lotes(pb, 1)))


@pytest.mark.parametrize("guardar", [_guarda_los_mismos_datos, _saca_el_lote_1_y_lo_vuelve_a_meter])
def test_reenviado_identico_se_autoriza_desde_la_pestana_vieja(
    guardar, de_direccion, gerente, control, c1, pb
):
    vieja = _abrir(de_direccion, c1)
    _corregido(c1, gerente, control, lambda: guardar(c1, control=control, pb=pb))

    assert _autorizar(de_direccion, c1, vieja) == [AUTORIZADO]
    assert (c1.estado, contratos.monto(c1)) == (EstadoDeContrato.AUTORIZADO, D("82000.00"))


# El avance de lo que cubre también cuenta; lo que no cubre y la referencia de Opus, no.


def test_si_solo_cambio_el_avance_de_lo_que_cubre_no_se_autoriza(de_direccion, c1, capturar):
    vieja = _abrir(de_direccion, c1)
    capturar(1, 50)

    assert _autorizar(de_direccion, c1, vieja) == [CAMBIO]
    assert c1.estado == POR_AUTORIZAR

    al_dia = _abrir(de_direccion, c1)
    assert _monto_del_titulo(de_direccion, c1) == "$72,000.00 monto sin IVA"
    assert _autorizar(de_direccion, c1, al_dia) == [AUTORIZADO]
    assert _lotes(de_direccion, c1) == [
        "Entrega de Edificio 1 · base 50 % desde el 6 Oct 2026",
        "Entrega de Edificio 2 · base 0 % desde el 6 Oct 2026",
    ]


def test_el_avance_de_un_lote_que_no_cubre_no_lo_frena(de_direccion, c1, capturar):
    vieja = _abrir(de_direccion, c1)
    capturar(5, 50)

    assert _autorizar(de_direccion, c1, vieja) == [AUTORIZADO]
    assert c1.estado == EstadoDeContrato.AUTORIZADO


def test_una_version_nueva_que_solo_mueve_la_referencia_de_opus_no_lo_frena(de_direccion, obra, c1):
    vieja = _abrir(de_direccion, c1)
    antes = contratos.importes_de_opus(c1, sin_porcentaje=False)
    # En la versión nueva, el «Muro PB» del Edificio 1 trae además una escalera.
    formas = {5: (*NIVELES_DE_CUATRO, "Escalera")}
    publicar_sintetico(obra, con_edificios(5, formas=formas, movidos={5050: 1010}))
    assert contratos.importes_de_opus(c1, sin_porcentaje=False) != antes

    assert _autorizar(de_direccion, c1, vieja) == [AUTORIZADO]
    assert c1.estado == EstadoDeContrato.AUTORIZADO


# Cuenta cada dato del contrato, aunque el monto no se mueva.


def _45_dias(c1, control):
    contratos.cambiar_empresa_y_dias(control, c1, empresa=c1.empresa, dias_de_credito=45)


def _otra_empresa(c1, control):
    contratos.cambiar_empresa_y_dias(control, c1, empresa=empresa(CIMA), dias_de_credito=30)


@pytest.mark.parametrize("cambiar", [_45_dias, _otra_empresa])
def test_si_cambian_la_empresa_o_los_dias_sin_rechazarlo_no_se_autoriza(
    cambiar, de_direccion, control, c1
):
    vieja = _abrir(de_direccion, c1)
    cambiar(c1, control)

    assert _autorizar(de_direccion, c1, vieja) == [CAMBIO]
    assert (c1.estado, contratos.monto(c1)) == (POR_AUTORIZAR, D("82000.00"))
    assert _autorizar(de_direccion, c1, _abrir(de_direccion, c1)) == [AUTORIZADO]


def _datos(**datos):
    """Control de obra le cambia al borrador solo esos datos."""

    def cambiar(c1, control, muros):
        contratos.cambiar_datos(control, c1, **datos)

    return cambiar


def _el_fondo(nombre=FONDO, porcentaje="5", retenido="3000"):
    fondo = contratos.RetencionDelAlta(nombre, D(porcentaje), D(retenido))
    return _datos(retenciones=[fondo])


def _el_anticipo(monto: str, dia: int):
    """El anticipo de $20,000.00 del 5 oct se quita y se agrega otro."""

    def cambiar(c1, control, muros):
        contratos.editar(
            control,
            c1,
            contratos.SinAnticipo(c1.anticipos.get()),
            contratos.Anticipo(D(monto), datetime.date(2026, 10, dia)),
        )

    return cambiar


def _el_lote_3_en_lugar_del_2(c1, control, muros):
    pb = muros["Muro PB"]
    contratos.editar(
        control,
        c1,
        contratos.Sale(en_lotes(pb, 2)),
        contratos.Entra(pb.clave, en_lotes(pb, 3)),
    )


def _el_muro_n1_en_lugar_del_pb_en_el_lote_2(c1, control, muros):
    """Otra partida del mismo lote, al mismo precio y también en 0 %."""
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    contratos.editar(
        control,
        c1,
        contratos.Sale(en_lotes(pb, 2)),
        contratos.Entra(n1.clave, en_lotes(n1, 2), D("40000")),
    )


def _otro_contratista(c1, control, muros):
    contratos.cambiar_datos(control, c1, contratista=contratista(HERRERIA))


@pytest.mark.parametrize(
    "cambiar",
    [
        pytest.param(_datos(iva=D("8")), id="iva-de-8"),
        pytest.param(_el_fondo(porcentaje="6"), id="fondo-de-6"),
        pytest.param(_el_fondo(nombre="Garantía"), id="la-retencion-con-otro-nombre"),
        pytest.param(_el_anticipo("20000", 4), id="el-anticipo-con-otra-fecha"),
        pytest.param(_el_anticipo("25000", 5), id="el-anticipo-de-25000"),
        pytest.param(_el_fondo(retenido="3500"), id="3500-retenidos-al-alta"),
        pytest.param(_datos(anticipo_por_amortizar=D("5000")), id="5000-por-amortizar"),
        pytest.param(_el_lote_3_en_lugar_del_2, id="el-lote-3-en-lugar-del-2"),
        pytest.param(_el_muro_n1_en_lugar_del_pb_en_el_lote_2, id="el-muro-n1-en-lugar-del-pb"),
        pytest.param(_otro_contratista, id="otro-contratista"),
        pytest.param(_datos(tipo="destajo"), id="como-destajo"),
    ],
)
def test_con_el_mismo_monto_y_otro_dato_distinto_no_se_autoriza(
    cambiar, de_direccion, gerente, control, c1, muros
):
    vieja = _abrir(de_direccion, c1)
    _corregido(c1, gerente, control, lambda: cambiar(c1, control, muros))

    assert _autorizar(de_direccion, c1, vieja) == [CAMBIO]
    assert c1.estado == POR_AUTORIZAR
    assert _monto_del_titulo(de_direccion, c1) == "$82,000.00 monto sin IVA"
    assert _autorizar(de_direccion, c1, _abrir(de_direccion, c1)) == [AUTORIZADO]


def test_si_solo_cambia_lo_ya_estimado_no_se_autoriza(de_direccion, gerente, control, c1):
    vieja = _abrir(de_direccion, c1)
    datos = {"ya_estimado": D("13000")}
    _corregido(c1, gerente, control, lambda: contratos.cambiar_datos(control, c1, **datos))

    assert _autorizar(de_direccion, c1, vieja) == [CAMBIO]
    assert _monto_del_titulo(de_direccion, c1) == "$83,000.00 monto sin IVA"


# Sin ver costos funciona igual, y no enseña montos.


@pytest.fixture
def de_beto(client, obra, direccion):
    """El cliente de Beto: autoriza contratos en la obra sin ver costos."""
    beto = con_rol(obra, direccion, "Beto", "subcontratos.ver", "subcontratos.autorizar")
    client.force_login(beto)
    return client


def test_quien_no_ve_costos_lo_autoriza_si_nada_cambio(de_beto, c1):
    assert _autorizar(de_beto, c1, _abrir(de_beto, c1)) == [AUTORIZADO]
    assert (c1.estado, c1.autorizado_por.username) == (EstadoDeContrato.AUTORIZADO, "beto")


def test_a_quien_no_ve_costos_se_le_pide_revisarlo_sin_decirle_montos(
    de_beto, gerente, control, c1, pb
):
    vieja = _abrir(de_beto, c1)
    _corregido(c1, gerente, control, lambda: _sube_a_45000(control, c1, pb))

    respuesta = de_beto.post(_url("autorizar", c1), vieja, follow=True)

    assert mensajes(respuesta.text) == [CAMBIO]
    assert "$" not in texto(elemento(respuesta.text, "#contenido"))
    c1.refresh_from_db()
    assert c1.estado == POR_AUTORIZAR


def _sin_lo_que_es_al_azar(html: str, envio: dict) -> str:
    """El HTML sin la huella ni el token del formulario, que pueden traer cualquier secuencia de
    dígitos."""
    for al_azar in (*envio["huella"], *envio["csrfmiddlewaretoken"]):
        html = html.replace(al_azar, "")
    return html


def test_el_formulario_de_quien_no_ve_costos_no_trae_cifras(de_beto, direccion, c1):
    pagina = de_beto.get(_url("contrato", c1)).text
    envio = como_datos(lo_que_manda(pagina, AUTORIZAR))

    assert set(envio) == {"csrfmiddlewaretoken", "huella"}
    (huella,) = envio["huella"]
    assert re.fullmatch("[0-9a-f]{64}", huella)  # un resumen, no los datos
    formulario = _sin_lo_que_es_al_azar(elemento(pagina, AUTORIZAR), envio)
    for cifra in ("82000", "12000", "40000"):
        assert cifra not in formulario
    assert "$" not in texto(elemento(pagina, "#contenido"))

    de_beto.force_login(direccion)  # control: quien ve costos sí lo lee en su página
    assert _monto_del_titulo(de_beto, c1) == "$82,000.00 monto sin IVA"


# Sin huella, o con la de otro; las reglas de hoy se dicen antes.


def test_sin_huella_no_se_autoriza_y_al_recargar_si(de_direccion, c1):
    de_antes = _abrir(de_direccion, c1)
    del de_antes["huella"]  # la pantalla abierta antes de instalar esto

    assert _autorizar(de_direccion, c1, de_antes) == [CAMBIO]
    assert c1.estado == POR_AUTORIZAR
    assert _autorizar(de_direccion, c1, _abrir(de_direccion, c1)) == [AUTORIZADO]


def test_con_la_huella_de_otro_contrato_igual_no_se_autoriza(de_direccion, obra, control, pb, c1):
    c2 = contratos.dar_de_alta(control, obra, **contratos.datos_de(c1))
    con_alcance(c2, pb, D("40000"), 1, 2)
    contratos.editar(control, c2, contratos.Anticipo(D("20000"), datetime.date(2026, 10, 5)))
    contratos.enviar(control, c2)
    del_otro = _abrir(de_direccion, c2)

    assert _autorizar(de_direccion, c1, del_otro) == [CAMBIO]
    assert c1.estado == POR_AUTORIZAR
    # Control: es la buena del otro.
    assert _autorizar(de_direccion, c2, del_otro) == ["C-2 autorizado."]


def test_la_segunda_vez_desde_la_misma_pestana_dice_que_ya_no_esta_por_autorizar(de_direccion, c1):
    envio = _abrir(de_direccion, c1)

    assert _autorizar(de_direccion, c1, envio) == [AUTORIZADO]
    assert _autorizar(de_direccion, c1, envio) == ["El contrato C-1 no está por autorizar."]


# «Rechazar» no lleva huella.


def test_rechazar_funciona_desde_la_pestana_vieja(de_direccion, gerente, control, c1, pb):
    vieja = como_datos(lo_que_manda(de_direccion.get(_url("contrato", c1)).text, "#rechazar"))
    _corregido(c1, gerente, control, lambda: _sube_a_45000(control, c1, pb))

    assert "huella" not in vieja
    respuesta = de_direccion.post(
        _url("rechazar", c1), {**vieja, "motivo": "Revisa el precio"}, follow=True
    )

    assert mensajes(respuesta.text) == ["C-1 rechazado: vuelve a borrador."]
    c1.refresh_from_db()
    assert (c1.estado, c1.motivo_del_rechazo) == (EstadoDeContrato.BORRADOR, "Revisa el precio")
