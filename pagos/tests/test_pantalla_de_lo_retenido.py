"""La pantalla de lo retenido en Pagos (#43): lo que la consulta no ve. Quién la abre y desde
dónde, los renglones y los totales como se leen, los filtros que manda la dirección, el menú de la
obra sin «Lo retenido» y las retenciones que el contrato sigue mostrando.

Los datos están en `pagos.tests.casos_de_lo_retenido`.
"""

from decimal import Decimal as D

import pytest
from django.urls import NoReverseMatch, reverse

from pagos.tests.casos_de_lo_retenido import ALBANILERIA, ELECTRICOS, PINTORES, Casos
from subcontratos.caratula import SE_LE_DEVOLVIO_DE_MAS
from subcontratos.models import DevolucionDeRetencion
from subcontratos.tests.utiles import FONDO, VICIOS, autorizada_a_mano
from tests.elementos import columnas, elemento, elementos, texto

pytestmark = pytest.mark.django_db

URL = reverse("pagos:lo_retenido")
PAGOS = reverse("pagos:lo_por_pagar")


@pytest.fixture
def c():
    return Casos()


def _abrir(client, usuario, **filtros):
    client.force_login(usuario)
    return client.get(URL, filtros)


def _pantalla(client, usuario, **filtros) -> str:
    respuesta = _abrir(client, usuario, **filtros)
    assert respuesta.status_code == 200
    return respuesta.text


def _celdas(renglon: str) -> tuple[str, ...]:
    return tuple(
        texto(elemento(renglon, f"[data-{que}]"))
        for que in ("retenido", "devuelto", "por-devolver")
    )


def _obra(html: str, nombre: str) -> str:
    return elemento(html, f'[data-obra="{nombre}"]')


def _renglon(de_la_obra: str, cual: str) -> tuple[str, ...]:
    return _celdas(elemento(de_la_obra, f'[data-renglon="{cual}"]'))


def _del_contratista(de_la_obra: str, nombre: str) -> tuple[str, ...]:
    return _celdas(elemento(de_la_obra, f'[data-total-del-contratista="{nombre}"]'))


def _general(html: str) -> tuple[str, ...]:
    return _celdas(elemento(html, "[data-total-general]"))


def _obras(html: str) -> list[str]:
    return [o for o in ("Arboleda", "Cumbres") if f'data-obra="{o}"' in html]


def _opciones(html: str) -> list[str]:
    return [
        texto(o) for o in elementos(elemento(html, "[data-filtro-de-empresa]"), "[data-opcion]")
    ]


# Junta todas las obras, con totales por contratista, por obra y general.


def test_las_columnas_nombran_la_retencion_al_contratista(client, c):
    arboleda = _obra(_pantalla(client, c.contabilidad), "Arboleda")

    assert columnas(arboleda) == [
        "Contratista",
        "Contrato",
        "Retención al contratista",
        "Retenido",
        "Devuelto",
        "Por devolver",
    ]


def test_contabilidad_ve_arboleda_con_el_fondo_del_c1_y_su_total(client, c):
    arboleda = _obra(_pantalla(client, c.contabilidad), "Arboleda")

    assert len(elementos(arboleda, "[data-renglon]")) == 1
    assert texto(elemento(arboleda, f'[data-renglon="C-1 · {FONDO}"]')).startswith(
        f"{ELECTRICOS} C-1 {FONDO}"
    )
    assert _renglon(arboleda, f"C-1 · {FONDO}") == ("$3,000.00", "$1,000.00", "$2,000.00")
    assert _celdas(elemento(arboleda, "[data-total-de-la-obra]")) == (
        "$3,000.00",
        "$1,000.00",
        "$2,000.00",
    )


def test_contabilidad_ve_cumbres_con_sus_renglones_el_total_del_destajo_y_el_de_la_obra(client, c):
    cumbres = _obra(_pantalla(client, c.contabilidad), "Cumbres")

    assert len(elementos(cumbres, "[data-renglon]")) == 3
    assert _renglon(cumbres, f"C-2 · {FONDO}") == ("$1,500.00", "$0.00", "$1,500.00")
    assert _renglon(cumbres, f"C-1 · {FONDO}") == ("$400.00", "$0.00", "$400.00")
    assert _renglon(cumbres, f"C-1 · {VICIOS}") == ("$200.00", "$0.00", "$200.00")
    assert _del_contratista(cumbres, ALBANILERIA) == ("$600.00", "$0.00", "$600.00")
    assert _celdas(elemento(cumbres, "[data-total-de-la-obra]")) == (
        "$2,100.00",
        "$0.00",
        "$2,100.00",
    )


def test_el_total_general_junta_las_dos_obras(client, c):
    html = _pantalla(client, c.contabilidad)

    assert _general(html) == ("$5,100.00", "$1,000.00", "$4,100.00")


def test_electricos_sur_sale_en_cada_obra_con_su_propio_total(client, c):
    html = _pantalla(client, c.contabilidad)

    assert _del_contratista(_obra(html, "Arboleda"), ELECTRICOS)[2] == "$2,000.00"
    assert _del_contratista(_obra(html, "Cumbres"), ELECTRICOS)[2] == "$1,500.00"


# Los filtros.


def test_con_robledo_sale_solo_arboleda(client, c):
    html = _pantalla(client, c.contabilidad, empresa=c.robledo.pk)

    assert _obras(html) == ["Arboleda"]
    assert _general(html) == ("$3,000.00", "$1,000.00", "$2,000.00")


def test_sin_empresa_sale_solo_el_destajo_de_albanileria(client, c):
    html = _pantalla(client, c.contabilidad, empresa="sin")

    cumbres = _obra(html, "Cumbres")
    assert len(elementos(html, "[data-renglon]")) == 2
    assert _del_contratista(cumbres, ALBANILERIA) == ("$600.00", "$0.00", "$600.00")
    assert _general(html) == ("$600.00", "$0.00", "$600.00")
    assert "selected" in elemento(elemento(html, "[data-filtro-de-empresa]"), "[data-opcion=sin]")


def test_con_la_obra_cumbres_el_total_general_es_el_de_cumbres(client, c):
    html = _pantalla(client, c.contabilidad, obra=c.cumbres.pk)

    assert _general(html) == ("$2,100.00", "$0.00", "$2,100.00")
    assert 'data-obra="Arboleda"' not in html


def test_el_filtro_de_empresa_ofrece_robledo_cima_y_sin_empresa(client, c):
    html = _pantalla(client, c.contabilidad)

    assert _opciones(html) == ["Todas", "Constructora Robledo", "Inmobiliaria CIMA", "Sin empresa"]


def test_lo_por_pagar_acepta_sin_empresa_y_no_trae_pedidos(client, c):
    client.force_login(c.contabilidad)

    respuesta = client.get(PAGOS, {"empresa": "sin"})

    assert respuesta.status_code == 200
    assert not elementos(respuesta.text, "[data-renglon]")
    assert "Sin empresa" in _opciones(respuesta.text)


def test_con_un_filtro_sin_nada_retenido_lo_dice(client, c):
    html = _pantalla(client, c.contabilidad, empresa=c.cima.pk, obra=c.arboleda.pk)

    assert "Sin retenciones" in texto(elemento(html, "[data-sin-retenciones]"))
    assert not elementos(html, "[data-renglon]")


@pytest.mark.parametrize("filtro", ["empresa", "obra"])
def test_un_filtro_que_no_existe_responde_404(client, c, filtro):
    client.force_login(c.contabilidad)

    assert client.get(URL, {filtro: "999999"}).status_code == 404
    assert client.get(URL, {filtro: "abc"}).status_code == 404
    assert client.get(URL, {filtro: ""}).status_code == 200  # control: vacío es todas


def test_dice_que_las_deducciones_no_se_devuelven(client, c):
    html = _pantalla(client, c.contabilidad)

    assert "descuentos que no se le devuelven" in texto(
        elemento(html, "[data-deducciones-no-se-devuelven]")
    )


# Lo por devolver no baja de cero.


def test_lo_devuelto_de_mas_dice_cero_avisa_y_no_resta_del_total_de_arboleda(client, c):
    c.devuelto_de_mas()

    html = _pantalla(client, c.contabilidad)

    arboleda = _obra(html, "Arboleda")
    de_mas = elemento(arboleda, f'[data-renglon="C-2 · {FONDO}"]')
    assert _celdas(de_mas) == ("$0.00", "$300.00", "$0.00")
    assert texto(elemento(de_mas, "[data-devuelto-de-mas]")) == SE_LE_DEVOLVIO_DE_MAS
    # Lo devuelto de más de Fondo no resta de lo de Vicios ocultos, del mismo contrato, ni de lo
    # del C-3, del mismo contratista: restando saldrían $50.00 de Pintores del Centro, $2,050.00
    # de Arboleda y $4,150.00 en el general.
    assert _renglon(arboleda, f"C-2 · {VICIOS}") == ("$200.00", "$0.00", "$200.00")
    assert _renglon(arboleda, f"C-3 · {FONDO}") == ("$150.00", "$0.00", "$150.00")
    assert _del_contratista(arboleda, PINTORES) == ("$350.00", "$300.00", "$350.00")
    assert _celdas(elemento(arboleda, "[data-total-de-la-obra]")) == (
        "$3,350.00",
        "$1,300.00",
        "$2,350.00",
    )
    assert _general(html) == ("$5,450.00", "$1,300.00", "$4,450.00")
    # Control: los renglones que no se devolvieron de más no llevan el aviso.
    assert "data-devuelto-de-mas" not in elemento(arboleda, f'[data-renglon="C-2 · {VICIOS}"]')
    assert "data-devuelto-de-mas" not in elemento(arboleda, f'[data-renglon="C-1 · {FONDO}"]')


def test_lo_devuelto_justo_lo_retenido_dice_cero_sin_aviso(client, c):
    justo = c.con_el_fondo(c.robledo, "250", muro="Muro N1")
    DevolucionDeRetencion.objects.create(
        estimacion=autorizada_a_mano(justo, c.control, 1, "250"),
        retencion=justo.retenciones.get(),
        monto=D("250"),
    )

    arboleda = _obra(_pantalla(client, c.contabilidad), "Arboleda")

    # La cifra en cero sí está: el aviso no falta porque el renglón saliera vacío.
    justo_en_cero = elemento(arboleda, f'[data-renglon="{justo.folio} · {FONDO}"]')
    assert _celdas(justo_en_cero) == ("$250.00", "$250.00", "$0.00")
    assert "data-devuelto-de-mas" not in justo_en_cero


# Lo abre quien entra a Pagos en esa obra.


@pytest.mark.parametrize("quien", ["contabilidad", "direccion"])
def test_contabilidad_y_direccion_lo_abren_desde_pagos(client, c, quien):
    client.force_login(getattr(c, quien))

    pagos = client.get(PAGOS)

    assert pagos.status_code == 200
    assert f'href="{URL}"' in elemento(pagos.text, "#contenido")
    assert client.get(URL).status_code == 200


def _contratos(obra) -> str:
    """La liga a los contratos de la obra, la que queda en el menú de Contratistas."""
    return f'href="{reverse("subcontratos:contratos", args=[obra.pk])}"'


def _menus(client, usuario, c) -> list[str]:
    """El menú de su inicio y el de la casa de cada obra."""
    client.force_login(usuario)
    casas = [reverse("obras:obra", args=[obra.pk]) for obra in (c.arboleda, c.cumbres)]
    return [elemento(client.get(url).text, "#menu") for url in [reverse("inicio"), *casas]]


def test_quien_ve_contratos_y_costos_sin_pagos_no_lo_ve_en_ningun_menu_y_le_responde_403(client, c):
    menus = _menus(client, c.ve_contratos, c)
    for menu in menus:
        assert URL not in menu
        assert f'href="{PAGOS}"' not in menu
        assert "Lo retenido" not in menu
    # Control: el menú de cada obra sí le da sus contratos.
    for obra, menu in zip((c.arboleda, c.cumbres), menus[1:], strict=True):
        assert _contratos(obra) in menu
    assert _abrir(client, c.ve_contratos).status_code == 403
    # Control: contabilidad lo abre.
    assert _abrir(client, c.contabilidad).status_code == 200


def test_con_ver_pagos_en_las_dos_y_ver_costos_solo_en_arboleda_ve_el_c1_y_no_cumbres(client, c):
    html = _pantalla(client, c.repartido)

    assert _obras(html) == ["Arboleda"]
    assert _renglon(_obra(html, "Arboleda"), f"C-1 · {FONDO}") == (
        "$3,000.00",
        "$1,000.00",
        "$2,000.00",
    )
    assert "Cumbres" not in html
    assert ALBANILERIA not in html


def test_es_de_consulta_enviar_da_403(client, c):
    client.force_login(c.contabilidad)

    assert client.post(URL).status_code == 403
    assert client.get(URL).status_code == 200  # control


# Sale del menú de Contratistas; el contrato sigue mostrando sus retenciones.


def test_el_menu_de_la_obra_ya_no_lleva_lo_retenido_para_nadie(client, c):
    for usuario in (c.contabilidad, c.direccion, c.control):
        for menu in _menus(client, usuario, c)[1:]:
            assert "Lo retenido" not in menu
        for obra, menu in zip((c.arboleda, c.cumbres), _menus(client, usuario, c)[1:], strict=True):
            assert _contratos(obra) in menu  # control: el menú de Contratistas sí sale
    with pytest.raises(NoReverseMatch):
        reverse("subcontratos:retenido", args=[c.arboleda.pk])
    # Control: contabilidad lo encuentra en Pagos.
    client.force_login(c.contabilidad)
    assert f'href="{URL}"' in elemento(client.get(PAGOS).text, "#contenido")


def test_control_de_obra_abre_el_c1_y_sigue_viendo_su_fondo_con_lo_retenido_y_lo_devuelto(
    client, c
):
    client.force_login(c.control)

    contrato = client.get(reverse("subcontratos:contrato", args=[c.c1.pk]))

    assert contrato.status_code == 200
    assert "5 %" in texto(elemento(contrato.text, f'[data-retencion-del-contrato="{FONDO}"]'))
    assert texto(elemento(contrato.text, f'[data-saldo-retencion-acumulada="{FONDO}"]')) == (
        "$3,000.00"
    )
    estimaciones = reverse("subcontratos:estimaciones", args=[c.c1.pk])
    assert f'href="{estimaciones}"' in elemento(contrato.text, "[data-acciones-del-contrato]")
    (estimacion,) = c.c1.estimaciones.all()
    lista = client.get(estimaciones)
    assert lista.status_code == 200
    de_la_estimacion = reverse("subcontratos:estimacion", args=[estimacion.pk])
    assert f'href="{de_la_estimacion}"' in elemento(lista.text, "#contenido")
    html = client.get(de_la_estimacion).text
    assert texto(elemento(html, f'[data-retenido-de-la-retencion="{FONDO}"]')) == "$3,000.00"
    assert texto(elemento(html, f'[data-devuelto-de-la-retencion="{FONDO}"]')) == "$1,000.00"
    assert texto(elemento(html, f'[data-por-devolver-de-la-retencion="{FONDO}"]')) == "$2,000.00"
