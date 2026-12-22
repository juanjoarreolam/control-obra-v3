"""El comparativo de una unidad de compra con dos factores (spec #847, ticket #865): entre dos
unidades del mismo nombre gana la del factor de hoy, y la más usada se cuenta por nombre.

Caso base: en una requisición de Arboleda, 100 kilo de «Cemento gris MAT-CEM» en Muros del
Edificio 1 con el kilo a 0.02 bulto («100 kilo = 2 bulto»); el administrador corrige el factor a
0.025 y se capturan otros 100 kilo en Cimentación del Edificio 1 («100 kilo = 2.5 bulto»). Suman
4.5 bulto: al factor de hoy son 180 kilo; al viejo, 225; sumando lo escrito, 200.
"""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from compras import comparativo, cotizaciones, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.tests.utiles import (
    Arboleda,
    arboleda,
    cemento_en_el_kilo_viejo_y_el_de_hoy,
    corregir_el_factor,
    kilo_del_cemento,
    otro_residente,
    tomar_la_unidad_del_archivo,
)
from tests.elementos import elegida, elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g() -> Arboleda:
    return arboleda()


@pytest.fixture
def kilo(g):
    return kilo_del_cemento(g)


def _capturar(g: Arboleda, requisicion, partida, cantidad: str, unidad=None) -> None:
    requisiciones.agregar(
        requisicion,
        [partida],
        g.insumo("MAT-CEM"),
        D(cantidad),
        unidad=unidad,
        motivo="Rebasa la explosión",
    )


def _por_pedir(client, g: Arboleda) -> str:
    """Lo que dice el comparativo del cemento de lo que está por pedir."""
    client.force_login(g.compras)
    url = reverse("compras:comparativo_de_insumo", args=[g.insumo("MAT-CEM").pk])
    return texto(elemento(client.get(url).text, "[data-por-pedir]"))


def _el_caso_base_enviado(g: Arboleda, kilo, **donde) -> None:
    """El caso base (`cemento_en_el_kilo_viejo_y_el_de_hoy`) en una requisición enviada. `donde`:
    las partidas de sus dos renglones, `viejo` (Muros del Edificio 1) y `de_hoy` (Cimentación del
    Edificio 1)."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    cemento_en_el_kilo_viejo_y_el_de_hoy(g, requisicion, kilo, **donde)
    requisiciones.enviar(g.residente, requisicion)


# Entre dos unidades del mismo nombre gana la del factor de hoy.


def test_el_caso_base_pide_en_el_kilo_de_hoy(client, g, kilo):
    _el_caso_base_enviado(g, kilo)

    assert _por_pedir(client, g) == "180 kilo por pedir"


@pytest.mark.parametrize("viejo_en_muros", [True, False])
def test_no_importa_en_que_partida_va_el_renglon_de_factor_viejo(client, g, kilo, viejo_en_muros):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    if viejo_en_muros:
        _el_caso_base_enviado(g, kilo, viejo=muros, de_hoy=cimentacion)
    else:
        _el_caso_base_enviado(g, kilo, viejo=cimentacion, de_hoy=muros)

    assert _por_pedir(client, g) == "180 kilo por pedir"


def test_tampoco_importa_que_el_de_factor_de_hoy_cuente_primero(client, g, kilo):
    # R-1 lleva el de hoy y R-2, de otro residente, el viejo: el comparativo cuenta primero el de
    # R-1.
    otro = otro_residente(g)
    r1 = requisiciones.crear(g.residente, g.obra)
    r2 = requisiciones.crear(otro, g.obra)
    _capturar(g, r2, g.muros(1), "100", kilo)
    corregir_el_factor(kilo, "0.025")
    _capturar(g, r1, g.cimentacion(1), "100", kilo)
    requisiciones.enviar(g.residente, r1)
    requisiciones.enviar(otro, r2)

    assert _por_pedir(client, g) == "180 kilo por pedir"


def test_dos_renglones_de_factor_viejo_y_uno_de_hoy_piden_en_el_de_hoy(client, g, kilo):
    requisicion = requisiciones.crear(g.residente, g.obra)
    _capturar(g, requisicion, g.muros(1), "100", kilo)
    _capturar(g, requisicion, g.muros(2), "100", kilo)
    corregir_el_factor(kilo, "0.025")
    _capturar(g, requisicion, g.cimentacion(1), "100", kilo)
    requisiciones.enviar(g.residente, requisicion)

    # 6.5 bulto entre 0.025; el más usado, a 0.02, daría 325.
    assert _por_pedir(client, g) == "260 kilo por pedir"


def test_si_ningun_renglon_trae_el_factor_de_hoy_usa_igual_el_de_hoy(client, g, kilo):
    _el_caso_base_enviado(g, kilo)
    corregir_el_factor(kilo, "0.03")

    # 4.5 bulto entre 0.03.
    assert _por_pedir(client, g) == "150 kilo por pedir"


def test_control_sin_corregir_el_factor_pide_lo_escrito(client, g, kilo):
    requisicion = requisiciones.crear(g.residente, g.obra)
    _capturar(g, requisicion, g.muros(1), "100", kilo)
    _capturar(g, requisicion, g.cimentacion(1), "100", kilo)
    requisiciones.enviar(g.residente, requisicion)

    assert _por_pedir(client, g) == "200 kilo por pedir"


# El precio dice de qué kilo es, si hay dos.


def _cotizar(g: Arboleda, proveedor: str, precio: str, unidad) -> None:
    quien = proveedores.obtener_o_dar_de_alta(g.compras, proveedor)
    cemento = g.insumo("MAT-CEM")
    cotizaciones.capturar(g.compras, g.obra, quien, [Precio(cemento, D(precio), unidad)])


def _precios_e_importes(client, g: Arboleda) -> list[tuple[str, str, str]]:
    """(proveedor, su precio, lo por pedir) de cada cotización, en el orden de la tabla."""
    client.force_login(g.compras)
    url = reverse("compras:comparativo_de_insumo", args=[g.insumo("MAT-CEM").pk])
    return [
        tuple(
            texto(elemento(oferta, f"[data-{cual}]")) for cual in ("proveedor", "precio", "importe")
        )
        for oferta in elementos(client.get(url).text, "[data-oferta]")
    ]


def test_dos_kilos_de_distinto_factor_se_distinguen_en_el_precio(client, g, kilo):
    _cotizar(g, "Alfa", "4.50", kilo)
    corregir_el_factor(kilo, "0.025")
    _cotizar(g, "Beta", "5.00", kilo)
    requisicion = requisiciones.crear(g.residente, g.obra)
    _capturar(g, requisicion, g.muros(1), "128", kilo)
    requisiciones.enviar(g.residente, requisicion)

    assert _precios_e_importes(client, g) == [
        ("Beta", "$5.00 / kilo 1 kilo = 0.025 bulto", "$640.00 sin IVA"),
        ("Alfa", "$4.50 / kilo 1 kilo = 0.02 bulto", "$720.00 sin IVA"),
    ]


def test_la_unica_cotizacion_en_el_kilo_viejo_tambien_lo_dice(client, g, kilo):
    # Lo por pedir va en el kilo de hoy: otro que el del precio.
    _cotizar(g, "Alfa", "4.50", kilo)
    corregir_el_factor(kilo, "0.025")
    requisicion = requisiciones.crear(g.residente, g.obra)
    _capturar(g, requisicion, g.muros(1), "128", kilo)
    requisiciones.enviar(g.residente, requisicion)

    assert _precios_e_importes(client, g) == [
        ("Alfa", "$4.50 / kilo 1 kilo = 0.02 bulto", "$720.00 sin IVA")
    ]


def test_control_dos_cotizaciones_en_el_mismo_kilo_no_dicen_su_factor(client, g, kilo):
    _cotizar(g, "Alfa", "4.50", kilo)
    _cotizar(g, "Beta", "5.00", kilo)
    requisicion = requisiciones.crear(g.residente, g.obra)
    _capturar(g, requisicion, g.muros(1), "128", kilo)
    requisiciones.enviar(g.residente, requisicion)

    assert _precios_e_importes(client, g) == [
        ("Alfa", "$4.50 / kilo", "$576.00 sin IVA"),
        ("Beta", "$5.00 / kilo", "$640.00 sin IVA"),
    ]


def _selector_del_cemento(pantalla: str, g: Arboleda) -> str:
    """El selector de unidad del cemento en una captura de compras que lista lo por cotizar."""
    cemento = g.insumo("MAT-CEM")
    return elemento(
        elemento(pantalla, f"[data-renglon=i{cemento.pk}]"),
        f"[data-selector-de-unidad={cemento.pk}]",
    )


def test_la_solicitud_de_cotizacion_arranca_en_el_kilo_con_lo_por_pedir_al_factor_de_hoy(
    client, g, kilo
):
    _el_caso_base_enviado(g, kilo)
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk])).text

    # La cantidad va en kilos de hoy: el selector arranca en el kilo, no en la de Opus.
    assert elegida(_selector_del_cemento(pantalla, g)) == str(kilo.pk)
    renglon = elemento(pantalla, f"[data-renglon=i{g.insumo('MAT-CEM').pk}]")
    cantidad = re.search(r'<input type="number" name="cantidad-[^"]*"[^>]*value="([^"]*)"', renglon)
    assert cantidad[1] == "180"


def test_la_cotizacion_propone_el_kilo_en_el_caso_base(client, g, kilo):
    _el_caso_base_enviado(g, kilo)
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:nueva_cotizacion", args=[g.obra.pk])).text

    assert elegida(_selector_del_cemento(pantalla, g)) == str(kilo.pk)


def test_el_factor_de_hoy_no_cuesta_otra_lectura(g, kilo, django_assert_num_queries):
    _el_caso_base_enviado(g, kilo)
    cemento = g.insumo("MAT-CEM")

    with django_assert_num_queries(3):  # lo por pedir, las cotizaciones y las elecciones
        (del_cemento,) = comparativo.de_varios(g.obra, [cemento]).values()

    # Control: es el de un nombre con dos factores, que lee el de hoy de su unidad de compra.
    assert (del_cemento.unidad, del_cemento.factor, del_cemento.cantidad) == (
        "kilo",
        D("0.025"),
        D("180"),
    )


# La unidad más usada se cuenta por nombre.


def test_dos_kilos_de_distinto_factor_le_ganan_a_un_bulto(client, g, kilo):
    requisicion = requisiciones.crear(g.residente, g.obra)
    _capturar(g, requisicion, g.muros(1), "100", kilo)
    corregir_el_factor(kilo, "0.025")
    _capturar(g, requisicion, g.cimentacion(1), "100", kilo)
    _capturar(g, requisicion, g.muros(2), "3")
    requisiciones.enviar(g.residente, requisicion)

    # 7.5 bulto entre 0.025.
    assert _por_pedir(client, g) == "300 kilo por pedir"


def test_dos_kilos_de_distinto_factor_le_ganan_al_bulto_que_se_conto_primero(client, g, kilo):
    # Contando por nombre y factor serían tres unidades de un renglón cada una, y en el empate
    # ganaría la que se contó primero: bulto.
    requisicion = requisiciones.crear(g.residente, g.obra)
    _capturar(g, requisicion, g.muros(2), "3")
    _capturar(g, requisicion, g.muros(1), "120", kilo)
    corregir_el_factor(kilo, "0.025")
    _capturar(g, requisicion, g.cimentacion(1), "100", kilo)
    requisiciones.enviar(g.residente, requisicion)

    # 3 + 2.4 + 2.5 bulto, entre 0.025.
    assert _por_pedir(client, g) == "316 kilo por pedir"


def test_dos_nombres_que_el_catalogo_lee_igual_cuentan_como_uno(client, g, kilo):
    # «kilo» y, tras renombrarla en el catálogo, «Kilo»: sin juntarlas serían tres unidades de un
    # renglón cada una y ganaría la que se contó primero, bulto.
    requisicion = requisiciones.crear(g.residente, g.obra)
    _capturar(g, requisicion, g.muros(2), "3")
    _capturar(g, requisicion, g.muros(1), "100", kilo)
    unidades.renombrar(kilo.del_catalogo, "Kilo")
    kilo.refresh_from_db()
    _capturar(g, requisicion, g.cimentacion(1), "60", kilo)
    requisiciones.enviar(g.residente, requisicion)
    assert sorted(r.unidad for r in requisicion.renglones.all()) == ["Kilo", "bulto", "kilo"]

    # 3 + 2 + 1.2 bulto, entre 0.02; lleva el nombre del renglón que se contó primero.
    assert _por_pedir(client, g) == "310 kilo por pedir"


def test_un_kilo_contra_dos_renglones_en_bulto_gana_bulto(client, g, kilo):
    corregir_el_factor(kilo, "0.025")
    requisicion = requisiciones.crear(g.residente, g.obra)
    _capturar(g, requisicion, g.muros(1), "100", kilo)
    _capturar(g, requisicion, g.muros(2), "3")
    _capturar(g, requisicion, g.muros(3), "4")
    requisiciones.enviar(g.residente, requisicion)

    # 2.5 + 3 + 4 bulto.
    assert _por_pedir(client, g) == "9.5 bulto por pedir"


# Lo que no es de esta regla sigue igual.


def test_sin_nada_por_pedir_usa_la_unidad_del_insumo(client, g, kilo):
    cotizaciones.capturar(
        g.compras,
        g.obra,
        proveedores.dar_de_alta(g.compras, "Cemex"),
        [Precio(g.insumo("MAT-CEM"), D("4.10"), kilo)],
    )

    assert _por_pedir(client, g) == "0 bulto por pedir"


def test_un_nombre_con_un_solo_factor_conserva_el_de_sus_renglones_aunque_hoy_sea_otro(
    client, g, kilo
):
    requisicion = requisiciones.crear(g.residente, g.obra)
    _capturar(g, requisicion, g.muros(1), "100", kilo)
    _capturar(g, requisicion, g.cimentacion(1), "60", kilo)
    requisiciones.enviar(g.residente, requisicion)
    corregir_el_factor(kilo, "0.025")

    # 3.2 bulto entre 0.02, el factor de los dos renglones; al de hoy serían 128.
    assert _por_pedir(client, g) == "160 kilo por pedir"


def test_una_unidad_que_ya_no_aplica_pide_en_la_del_renglon_mas_usado(client, g, kilo):
    requisicion = requisiciones.crear(g.residente, g.obra)
    _capturar(g, requisicion, g.muros(1), "100", kilo)
    _capturar(g, requisicion, g.muros(2), "100", kilo)
    corregir_el_factor(kilo, "0.025")
    _capturar(g, requisicion, g.cimentacion(1), "100", kilo)
    requisiciones.enviar(g.residente, requisicion)

    tomar_la_unidad_del_archivo(g, "KG")
    assert not unidades.aplica(kilo, g.insumo("MAT-CEM"))

    # 6.5 entre 0.02, el factor de los dos renglones que más se usan; el de hoy daría 260.
    assert _por_pedir(client, g) == "325 kilo por pedir"


def test_de_dos_unidades_de_compra_del_mismo_nombre_toma_el_factor_de_hoy_de_la_que_aplica(
    client, g, kilo
):
    """El cemento pasó a KG: el kilo de 0.02 bulto ya no aplica y se dio de alta otro «kilo», de 1
    KG. El nombre trae dos factores, y el de hoy es el del kilo que aplica, aunque el renglón del
    que ya no aplica se cuente primero (R-1)."""
    viejo = requisiciones.crear(g.residente, g.obra)
    _capturar(g, viejo, g.muros(1), "100", kilo)
    requisiciones.enviar(g.residente, viejo)
    tomar_la_unidad_del_archivo(g, "KG")
    kilo_en_kg = unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("1"))
    de_hoy = requisiciones.crear(g.residente, g.obra)
    _capturar(g, de_hoy, g.cimentacion(1), "100", kilo_en_kg)
    requisiciones.enviar(g.residente, de_hoy)

    (del_cemento,) = comparativo.de_varios(g.obra, [g.insumo("MAT-CEM")]).values()

    assert (del_cemento.unidad, del_cemento.factor, del_cemento.unidad_de_compra_id) == (
        "kilo",
        D("1"),
        kilo_en_kg.pk,
    )
    # La solicitud de cotización arranca en él; con el kilo que ya no aplica no tendría opción.
    client.force_login(g.compras)
    pantalla = client.get(reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk])).text
    assert elegida(_selector_del_cemento(pantalla, g)) == str(kilo_en_kg.pk)
