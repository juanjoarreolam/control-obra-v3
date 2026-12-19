"""La empresa que le paga al contratista y los días de crédito del contrato (spec #35, ticket
#39): el alta los pide y propone la última empresa usada con el contratista; quien edita contratos
en la obra los cambia en cualquier estado, sin cambio al contrato, y la empresa no se vacía; cada
estimación congela al autorizarse los días de su contrato.

Robledo y CIMA son las empresas; Arboleda y Cumbres, las obras; Eléctricos Sur, el contratista.
Control de obra edita contratos en Arboleda y en Cumbres solo los ve; dirección los ve y los
autoriza, no los edita."""

import datetime
import json
import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from compras.models import Empresa
from cuentas.models import Cambio, Rol
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, crear_obra
from subcontratos import contratos, estimaciones
from subcontratos.models import (
    CambioAlContrato,
    ContratoConContratista,
    EstadoDeContrato,
    EstimacionDeSubcontrato,
)
from subcontratos.tests.utiles import (
    CIMA,
    ROBLEDO,
    autorizada_a_mano,
    autorizado,
    con_alcance,
    contratista,
    contrato,
    empresa,
    en_lotes,
    estimacion_autorizada,
    solo_la_retencion,
)
from tests.elementos import elemento, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

ELECTRICOS = "Eléctricos Sur"


@pytest.fixture
def obra():
    """Arboleda, donde control de obra edita los contratos."""
    return crear_obra("Arboleda")


@pytest.fixture
def cumbres():
    return crear_obra("Cumbres")


@pytest.fixture
def norte():
    return Empresa.objects.create(nombre="Desarrollos Norte", clave="CN", rfc="DNO010101AB1")


@pytest.fixture
def en_cumbres_solo_los_ve(cumbres, control, direccion):
    """Control de obra, en Cumbres, solo ve los contratos con contratistas (y sus costos)."""
    rol = Rol.objects.create(nombre="Ve contratos", permisos=["subcontratos.ver", "costos.ver"])
    asignar_rol(direccion, control, rol, cumbres)


def _el_dia(time_machine, mes: int, dia: int) -> None:
    time_machine.move_to(datetime.datetime(2026, mes, dia, 18, tzinfo=datetime.UTC), tick=False)


def _alta(obra, quien, *, tipo="subcontrato", **datos):
    """El alta de un contrato de Eléctricos Sur con IVA de 16 % y su «Retención» de 5 %."""
    return contratos.dar_de_alta(
        quien,
        obra,
        tipo=tipo,
        contratista=contratista(ELECTRICOS),
        iva=D("16"),
        retenciones=solo_la_retencion(5),
        **datos,
    )


def test_el_subcontrato_queda_con_su_empresa_y_sus_dias_de_credito(obra, control):
    nuevo = _alta(obra, control, empresa=empresa(ROBLEDO), dias_de_credito=30)

    nuevo.refresh_from_db()
    assert (nuevo.empresa, nuevo.dias_de_credito) == (empresa(ROBLEDO), 30)


def test_el_destajo_con_cero_dias_queda_de_contado(obra, control):
    nuevo = _alta(obra, control, tipo="destajo", empresa=empresa(CIMA), dias_de_credito=0)

    nuevo.refresh_from_db()
    assert (nuevo.tipo, nuevo.empresa, nuevo.dias_de_credito) == ("destajo", empresa(CIMA), 0)


@pytest.mark.parametrize(
    ("datos", "rechazo"),
    [
        ({"empresa": None, "dias_de_credito": 30}, "Elige la empresa"),
        ({"dias_de_credito": None}, "días de crédito"),
        ({"dias_de_credito": -1}, "días de crédito"),
        ({"dias_de_credito": D("7.5")}, "días de crédito"),
        ({"dias_de_credito": 7.5}, "días de crédito"),
        ({"dias_de_credito": 1000}, "de 0 a 999"),
    ],
    ids=[
        "sin-empresa",
        "sin-dias",
        "dias-negativos",
        "dias-con-decimales",
        "dias-flotantes",
        "dias-de-mas",
    ],
)
def test_sin_empresa_o_sin_dias_enteros_de_0_a_999_se_rechaza_y_no_se_crea_nada(
    obra, control, datos, rechazo
):
    datos = {"empresa": empresa(ROBLEDO), **datos}

    with pytest.raises(contratos.ContratoRechazado, match=rechazo):
        _alta(obra, control, **datos)

    assert not ContratoConContratista.objects.exists()


def test_el_alta_propone_la_ultima_empresa_usada_con_el_contratista_en_cualquier_obra(
    obra, cumbres, control, time_machine
):
    # El de Robledo se da de alta primero en la base, para que el orden de alta no sea el de la
    # fecha: cuenta la fecha.
    _el_dia(time_machine, 10, 1)
    _alta(obra, control, empresa=empresa(ROBLEDO), dias_de_credito=30)
    _el_dia(time_machine, 9, 1)
    _alta(cumbres, control, empresa=empresa(CIMA), dias_de_credito=15)

    assert contratos.empresa_propuesta(contratista(ELECTRICOS)) == empresa(ROBLEDO)


def test_a_un_contratista_sin_contratos_no_le_propone_empresa(obra, control):
    _alta(obra, control, empresa=empresa(ROBLEDO), dias_de_credito=30)  # de otro contratista: no

    assert contratos.empresa_propuesta(contratista("Pisos del Norte")) is None
    assert contratos.empresa_propuesta(contratista(ELECTRICOS)) == empresa(ROBLEDO)


def _de_antes(obra, quien, numero: int = 1, de: str = ELECTRICOS, **campos):
    """Un subcontrato de `de` (Eléctricos Sur) de antes de la spec, hecho directo en la base: sin
    empresa y con cero días."""
    return ContratoConContratista.objects.create(
        obra=obra,
        numero=numero,
        tipo="subcontrato",
        contratista=contratista(de),
        iva=D("16"),
        creado_por=quien,
        **campos,
    )


def _con_robledo_a_30(obra, control, muros, edificio: int) -> ContratoConContratista:
    """Un subcontrato de Eléctricos Sur en borrador, de Robledo a 30 días, con «Muro PB» a 1 000
    en el `edificio`."""
    elegido = contrato(obra, control, ELECTRICOS, empresa=empresa(ROBLEDO), dias_de_credito=30)
    return con_alcance(elegido, muros["Muro PB"], D("1000"), edificio)


def _como_queda(elegido) -> tuple:
    elegido.refresh_from_db()
    return elegido.estado, elegido.empresa, elegido.dias_de_credito


def test_control_de_obra_cambia_empresa_y_dias_en_cualquier_estado_sin_cambio_al_contrato(
    obra, control, direccion, muros
):
    borrador = _con_robledo_a_30(obra, control, muros, 1)
    por_autorizar = _con_robledo_a_30(obra, control, muros, 2)
    contratos.enviar(control, por_autorizar)
    autorizado_ = autorizado(_con_robledo_a_30(obra, control, muros, 3), control, direccion)

    for elegido in (borrador, por_autorizar, autorizado_):
        contratos.cambiar_empresa_y_dias(
            control, elegido, empresa=empresa(CIMA), dias_de_credito=15
        )

    assert [_como_queda(c) for c in (borrador, por_autorizar, autorizado_)] == [
        (EstadoDeContrato.BORRADOR, empresa(CIMA), 15),
        (EstadoDeContrato.POR_AUTORIZAR, empresa(CIMA), 15),
        (EstadoDeContrato.AUTORIZADO, empresa(CIMA), 15),
    ]
    assert not CambioAlContrato.objects.exists()


def test_el_cambio_de_empresa_y_dias_queda_en_el_historial_de_cambios(
    obra, control, direccion, muros
):
    elegido = autorizado(_con_robledo_a_30(obra, control, muros, 1), control, direccion)
    de_antes = _de_antes(obra, control, numero=2)

    contratos.cambiar_empresa_y_dias(control, elegido, empresa=empresa(CIMA), dias_de_credito=15)
    contratos.cambiar_empresa_y_dias(control, de_antes, empresa=empresa(ROBLEDO), dias_de_credito=0)

    del_cambio = Cambio.objects.filter(descripcion__startswith="Cambió la empresa").order_by("pk")
    assert [(c.quien, c.descripcion, c.detalle) for c in del_cambio] == [
        (
            control,
            f"Cambió la empresa y los días de crédito del contrato {elegido} en Arboleda: de "
            f"{empresa(ROBLEDO)}, 30 días de crédito a {empresa(CIMA)}, 15 días de crédito.",
            {"contrato_con_contratista": elegido.pk},
        ),
        (
            control,
            f"Cambió la empresa y los días de crédito del contrato {de_antes} en Arboleda: de sin "
            f"empresa, de contado a {empresa(ROBLEDO)}, de contado.",
            {"contrato_con_contratista": de_antes.pk},
        ),
    ]


def test_un_cambio_de_empresa_rechazado_no_deja_nada_en_el_historial_de_cambios(
    obra, control, direccion, muros
):
    elegido = autorizado(_con_robledo_a_30(obra, control, muros, 1), control, direccion)

    with pytest.raises(contratos.ContratoRechazado):
        contratos.cambiar_empresa_y_dias(
            direccion, elegido, empresa=empresa(CIMA), dias_de_credito=30
        )
    with pytest.raises(contratos.ContratoRechazado):
        contratos.cambiar_empresa_y_dias(control, elegido, empresa=None, dias_de_credito=15)

    assert not Cambio.objects.filter(descripcion__startswith="Cambió la empresa").exists()
    # Control: el que sí pasa queda.
    contratos.cambiar_empresa_y_dias(control, elegido, empresa=empresa(CIMA), dias_de_credito=30)
    assert Cambio.objects.filter(descripcion__startswith="Cambió la empresa").count() == 1


def test_al_contrato_autorizado_de_antes_sin_empresa_control_de_obra_le_pone_la_suya(
    obra, control, direccion
):
    de_antes = _de_antes(
        obra,
        control,
        estado=EstadoDeContrato.AUTORIZADO,
        autorizado_por=direccion,
        autorizado_en=timezone.now(),
    )

    contratos.cambiar_empresa_y_dias(control, de_antes, empresa=empresa(ROBLEDO), dias_de_credito=0)

    assert _como_queda(de_antes) == (EstadoDeContrato.AUTORIZADO, empresa(ROBLEDO), 0)


def test_la_empresa_puesta_no_se_vacia(obra, control, direccion, muros):
    elegido = autorizado(_con_robledo_a_30(obra, control, muros, 1), control, direccion)

    with pytest.raises(contratos.ContratoRechazado, match="no se vacía"):
        contratos.cambiar_empresa_y_dias(control, elegido, empresa=None, dias_de_credito=15)

    assert _como_queda(elegido) == (EstadoDeContrato.AUTORIZADO, empresa(ROBLEDO), 30)


def test_direccion_no_cambia_la_empresa_y_control_de_obra_si(obra, control, direccion, muros):
    elegido = autorizado(_con_robledo_a_30(obra, control, muros, 1), control, direccion)

    with pytest.raises(contratos.ContratoRechazado, match="No puedes cambiar"):
        contratos.cambiar_empresa_y_dias(
            direccion, elegido, empresa=empresa(CIMA), dias_de_credito=30
        )
    assert _como_queda(elegido) == (EstadoDeContrato.AUTORIZADO, empresa(ROBLEDO), 30)

    contratos.cambiar_empresa_y_dias(control, elegido, empresa=empresa(CIMA), dias_de_credito=30)
    assert _como_queda(elegido) == (EstadoDeContrato.AUTORIZADO, empresa(CIMA), 30)


def test_control_de_obra_no_cambia_los_dias_en_cumbres_donde_solo_ve_y_en_arboleda_si(
    obra, cumbres, control, en_cumbres_solo_los_ve
):
    de_cumbres = contrato(
        cumbres, control, ELECTRICOS, empresa=empresa(ROBLEDO), dias_de_credito=30
    )
    de_arboleda = contrato(obra, control, ELECTRICOS, empresa=empresa(ROBLEDO), dias_de_credito=30)

    with pytest.raises(contratos.ContratoRechazado, match="No puedes cambiar"):
        contratos.cambiar_empresa_y_dias(
            control, de_cumbres, empresa=empresa(ROBLEDO), dias_de_credito=15
        )
    contratos.cambiar_empresa_y_dias(
        control, de_arboleda, empresa=empresa(ROBLEDO), dias_de_credito=15
    )

    assert _como_queda(de_cumbres)[1:] == (empresa(ROBLEDO), 30)
    assert _como_queda(de_arboleda)[1:] == (empresa(ROBLEDO), 15)


def test_el_contrato_lleva_hasta_999_dias_de_credito_en_el_alta_y_al_cambiarlos(
    obra, control, norte
):
    nuevo = _alta(obra, control, empresa=empresa(ROBLEDO), dias_de_credito=999)
    cambiado = contrato(obra, control, ELECTRICOS, empresa=empresa(ROBLEDO), dias_de_credito=30)

    contratos.cambiar_empresa_y_dias(control, cambiado, empresa=norte, dias_de_credito=999)

    assert _como_queda(nuevo)[1:] == (empresa(ROBLEDO), 999)
    assert _como_queda(cambiado)[1:] == (norte, 999)


@pytest.mark.parametrize("dias", [-1, D("7.5"), None, 1000, 20261218])
def test_los_dias_del_cambio_son_un_entero_de_0_a_999(obra, control, dias):
    elegido = contrato(obra, control, ELECTRICOS, empresa=empresa(ROBLEDO), dias_de_credito=30)

    with pytest.raises(contratos.ContratoRechazado, match="días de crédito"):
        contratos.cambiar_empresa_y_dias(
            control, elegido, empresa=empresa(CIMA), dias_de_credito=dias
        )

    assert _como_queda(elegido)[1:] == (empresa(ROBLEDO), 30)


def test_la_base_guarda_de_0_a_999_dias_en_el_contrato_y_en_su_estimacion(obra, control):
    elegido = contrato(obra, control, ELECTRICOS, empresa=empresa(ROBLEDO), dias_de_credito=30)
    estimacion = autorizada_a_mano(elegido, control, 1, "1160.00")

    for uno in (elegido, estimacion):
        filas = type(uno).objects.filter(pk=uno.pk)
        for dias in (0, 999):
            filas.update(dias_de_credito=dias)
            assert filas.get().dias_de_credito == dias
        with pytest.raises(IntegrityError, match="de_0_a_999"), transaction.atomic():
            filas.update(dias_de_credito=1000)
        assert filas.get().dias_de_credito == 999


@pytest.fixture
def a_30_dias(obra, control, direccion, muros, time_machine):
    """El subcontrato de Robledo a 30 días con «Muro PB» del Edificio 1, autorizado el 6 oct."""
    _el_dia(time_machine, 10, 6)
    return autorizado(_con_robledo_a_30(obra, control, muros, 1), control, direccion)


def _avanza(archivos, control, obra, muros, paso: int) -> None:
    """Control de obra captura «Muro PB» del Edificio 1 en `paso`."""
    capturar_con_foto(archivos, control, obra, en_lotes(muros["Muro PB"], 1), paso)


def _dias(estimacion) -> int:
    return EstimacionDeSubcontrato.objects.get(pk=estimacion.pk).dias_de_credito


def test_cada_estimacion_congela_al_autorizarse_los_dias_que_tiene_entonces_su_contrato(
    obra, control, direccion, muros, a_30_dias, time_machine, archivos_en_memoria
):
    _el_dia(time_machine, 10, 8)
    _avanza(archivos_en_memoria, control, obra, muros, 50)
    _el_dia(time_machine, 10, 9)
    primera = estimacion_autorizada(a_30_dias, control, direccion)
    assert _dias(primera) == 30

    contratos.cambiar_empresa_y_dias(
        control, a_30_dias, empresa=empresa(ROBLEDO), dias_de_credito=15
    )
    _el_dia(time_machine, 10, 12)
    _avanza(archivos_en_memoria, control, obra, muros, 75)
    _el_dia(time_machine, 10, 13)
    segunda = estimacion_autorizada(a_30_dias, control, direccion)

    assert (_dias(primera), _dias(segunda)) == (30, 15)


def test_la_que_estaba_por_autorizar_cuando_cambiaron_los_dias_toma_los_nuevos(
    obra, control, direccion, muros, a_30_dias, time_machine, archivos_en_memoria
):
    _el_dia(time_machine, 10, 8)
    _avanza(archivos_en_memoria, control, obra, muros, 50)
    _el_dia(time_machine, 10, 9)
    enviada = estimaciones.enviar(control, a_30_dias)
    assert _dias(enviada) == 0  # por autorizar aún no congela nada

    contratos.cambiar_empresa_y_dias(
        control, a_30_dias, empresa=empresa(ROBLEDO), dias_de_credito=15
    )
    estimaciones.autorizar(direccion, enviada)

    assert _dias(enviada) == 15


def test_a_un_contratista_con_solo_contratos_de_antes_sin_empresa_no_le_propone_empresa(
    obra, cumbres, control
):
    _de_antes(obra, control)
    _de_antes(cumbres, control)

    assert contratos.empresa_propuesta(contratista(ELECTRICOS)) is None


# Las pantallas.


def _url(nombre: str, *args) -> str:
    return reverse(f"subcontratos:{nombre}", args=args)


def _alta_en_pantalla(**datos) -> dict:
    """Lo que manda el formulario del alta: un subcontrato de Eléctricos Sur sin retenciones."""
    return {
        "tipo": "subcontrato",
        "contratista": contratista(ELECTRICOS).pk,
        "iva": "16",
        "ya_estimado": "0",
        "anticipo_por_amortizar": "0",
        "retenciones-TOTAL_FORMS": "1",
        "retenciones-INITIAL_FORMS": "0",
        "retenciones-0-nombre": "",
        "retenciones-0-porcentaje": "",
        "retenciones-0-retenido": "0",
        **datos,
    }


def test_el_alta_en_pantalla_guarda_la_empresa_y_los_dias(client, obra, control):
    client.force_login(control)

    alta = client.post(
        _url("contratos", obra.pk),
        _alta_en_pantalla(empresa=empresa(CIMA).pk, dias_de_credito="0"),
    )

    nuevo = ContratoConContratista.objects.get()
    assert alta.url == _url("contrato", nuevo.pk)
    assert (nuevo.empresa, nuevo.dias_de_credito) == (empresa(CIMA), 0)


@pytest.mark.parametrize(
    "datos",
    [{"dias_de_credito": "30"}, {"empresa": "robledo", "dias_de_credito": ""}],
    ids=["sin-empresa", "sin-dias"],
)
def test_el_alta_en_pantalla_sin_empresa_o_sin_dias_no_crea_nada(client, obra, control, datos):
    client.force_login(control)
    datos = {k: empresa(ROBLEDO).pk if v == "robledo" else v for k, v in datos.items()}

    respuesta = client.post(_url("contratos", obra.pk), _alta_en_pantalla(**datos))

    assert respuesta.status_code == 200
    assert not ContratoConContratista.objects.exists()


def _campo_de_los_dias(html) -> tuple[str, str]:
    """El campo de los días de crédito y lo que dice de ellos."""
    return (
        elemento(html, "#id_dias_de_credito"),
        texto(elemento(html, "#id_dias_de_credito_error")),
    )


def test_el_campo_de_los_dias_de_credito_rechaza_1000_en_el_alta_y_al_cambiarlos(
    client, obra, control, norte
):
    elegido = contrato(obra, control, ELECTRICOS, empresa=empresa(ROBLEDO), dias_de_credito=30)
    client.force_login(control)
    envios = (
        (_url("contratos", obra.pk), _alta_en_pantalla(empresa=norte.pk)),
        (_url("empresa", elegido.pk), {"empresa": norte.pk}),
    )

    for url, datos in envios:
        respuesta = client.post(url, {**datos, "dias_de_credito": "1000"})

        assert respuesta.status_code == 200
        campo, error = _campo_de_los_dias(respuesta.text)
        assert 'max="999"' in campo
        assert "999" in error

    assert ContratoConContratista.objects.get() == elegido
    assert _como_queda(elegido)[1:] == (empresa(ROBLEDO), 30)
    # Control: con 999 los dos se guardan.
    for url, datos in envios:
        assert client.post(url, {**datos, "dias_de_credito": "999"}).status_code == 302
    assert [c.dias_de_credito for c in ContratoConContratista.objects.all()] == [999, 999]


def _propuestas(html) -> dict:
    """Las empresas que el campo de la empresa del alta propone, por contratista."""
    (propuestas,) = re.findall(
        r'<select name="empresa"[^>]*data-empresas-propuestas="([^"]*)"', html
    )
    return json.loads(unescape(propuestas))


def test_el_formulario_del_alta_propone_la_ultima_empresa_del_contratista_en_las_dos_obras(
    client, obra, cumbres, control, time_machine
):
    asignar(control, "control-de-obra", cumbres)
    _el_dia(time_machine, 10, 1)  # el de Robledo, primero en la base y después por su fecha
    _alta(obra, control, empresa=empresa(ROBLEDO), dias_de_credito=30)
    _el_dia(time_machine, 9, 1)
    _alta(cumbres, control, empresa=empresa(CIMA), dias_de_credito=15)
    _de_antes(cumbres, control, numero=2, de="Pisos del Norte")
    client.force_login(control)

    for una in (obra, cumbres):
        assert _propuestas(client.get(_url("contratos", una.pk)).text) == {
            str(contratista(ELECTRICOS).pk): empresa(ROBLEDO).pk
        }


def _lado(html) -> tuple[str, str]:
    return texto(elemento(html, "[data-empresa-del-contrato]")), texto(
        elemento(html, "[data-credito-del-contrato]")
    )


def test_el_contrato_de_antes_dice_sin_empresa_y_de_contado_y_el_nuevo_su_empresa_y_dias(
    client, obra, control, direccion
):
    de_antes = _de_antes(
        obra,
        control,
        estado=EstadoDeContrato.AUTORIZADO,
        autorizado_por=direccion,
        autorizado_en=timezone.now(),
    )
    nuevo = _alta(obra, control, empresa=empresa(ROBLEDO), dias_de_credito=30)
    client.force_login(control)

    assert _lado(client.get(_url("contrato", de_antes.pk)).text) == ("Sin empresa", "De contado")
    assert _lado(client.get(_url("contrato", nuevo.pk)).text) == (
        "Constructora Robledo",
        "30 días",
    )


def test_control_de_obra_cambia_en_pantalla_la_empresa_del_contrato_por_autorizar(
    client, obra, control, muros
):
    por_autorizar = _con_robledo_a_30(obra, control, muros, 1)
    contratos.enviar(control, por_autorizar)
    client.force_login(control)

    detalle = client.get(_url("contrato", por_autorizar.pk)).text
    assert _url("empresa", por_autorizar.pk) in elemento(detalle, "[data-acciones-del-contrato]")
    assert client.get(_url("empresa", por_autorizar.pk)).status_code == 200
    respuesta = client.post(
        _url("empresa", por_autorizar.pk), {"empresa": empresa(CIMA).pk, "dias_de_credito": "15"}
    )

    assert respuesta.url == _url("contrato", por_autorizar.pk)
    assert _como_queda(por_autorizar) == (EstadoDeContrato.POR_AUTORIZAR, empresa(CIMA), 15)


def test_direccion_no_abre_la_pantalla_de_la_empresa_ni_ve_su_liga(
    client, obra, control, direccion, muros
):
    elegido = autorizado(_con_robledo_a_30(obra, control, muros, 1), control, direccion)
    client.force_login(direccion)

    assert _url("empresa", elegido.pk) not in client.get(_url("contrato", elegido.pk)).text
    assert client.get(_url("empresa", elegido.pk)).status_code == 403
    assert (
        client.post(
            _url("empresa", elegido.pk), {"empresa": empresa(CIMA).pk, "dias_de_credito": "15"}
        ).status_code
        == 403
    )
    assert _como_queda(elegido)[1:] == (empresa(ROBLEDO), 30)
