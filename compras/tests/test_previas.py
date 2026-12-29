"""Compras previas a la fecha de corte: plantilla, validación del archivo, carga y precio."""

import datetime
import io
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from openpyxl import Workbook, load_workbook

from almacen import unidades
from compras import (
    comprometido,
    empresas,
    libro_de_previas,
    pedidos,
    previas,
    proveedores,
    requisiciones,
    saldo,
)
from compras.models import EstadoDeRenglon
from compras.tests.libros import llenar, renglones
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import lotificacion, partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    edificio_4_en_lugar_del_3,
    muros_del_edificio_1_al_2,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.muro_partido import muro_partido

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def test_la_plantilla_trae_los_insumos_que_se_compran_y_las_partidas_de_la_obra(g):
    plantilla = previas.plantilla(g.obra)

    # Solo lo que se requisita: ni mano de obra ni herramienta en (%)mo.
    assert [r[:3] for r in renglones(plantilla, "Insumos")] == [
        ("EQ-REV", "Revolvedora", "hora"),
        ("MAT-ARE", "Arena", "m3"),
        ("MAT-CEM", "Cemento gris", "bulto"),
    ]
    assert renglones(plantilla, "Partidas") == [
        ("Arboleda sintético", "Entrega de Edificio 1", "Cimentación"),
        ("Arboleda sintético", "Entrega de Edificio 1", "Muros"),
        ("Arboleda sintético", "Entrega de Edificio 2", "Cimentación"),
        ("Arboleda sintético", "Entrega de Edificio 2", "Muros"),
        ("Arboleda sintético", "Entrega de Edificio 3", "Cimentación"),
        ("Arboleda sintético", "Entrega de Edificio 3", "Muros"),
    ]
    assert renglones(plantilla, "Compras previas") == []


def test_en_la_plantilla_un_texto_que_empieza_con_igual_sale_como_texto():
    insumos = [("=1+1", "=2+2", "=3", ""), ("MAT-CEM", "Cemento gris", "bulto", "TON")]
    partidas_de_la_obra = [("=1+1", "", "Muros")]

    plantilla = libro_de_previas.escribir(
        "=Arboleda", datetime.date(2026, 9, 1), insumos, partidas_de_la_obra
    )

    libro = load_workbook(io.BytesIO(plantilla))
    for hoja, filas in (("Insumos", insumos), ("Partidas", partidas_de_la_obra)):
        celdas = [c for fila in libro[hoja].iter_rows(min_row=2) for c in fila]
        assert [c.value for c in celdas] == [texto or None for fila in filas for texto in fila]
        assert {c.data_type for c in celdas if c.value} == {"s"}


@pytest.mark.parametrize("codigo", [0x02, 0x0B, 0xFFFE])
def test_en_la_plantilla_un_texto_sale_sin_el_caracter_que_excel_no_admite(codigo):
    invisible = chr(codigo)

    plantilla = libro_de_previas.escribir(
        f"Bosques{invisible} Arboleda",
        datetime.date(2026, 9, 1),
        [("MAT-VAR", f"Var{invisible}illa", "ton", ""), ("MAT-CEM", "Cemento gris", "bulto", "")],
        [("Arboleda", f"Edificio{invisible} 1", "Muros")],
    )

    assert [r[:3] for r in renglones(plantilla, "Insumos")] == [
        ("MAT-VAR", "Varilla", "ton"),
        ("MAT-CEM", "Cemento gris", "bulto"),
    ]
    assert renglones(plantilla, "Partidas") == [("Arboleda", "Edificio 1", "Muros")]
    leeme = load_workbook(io.BytesIO(plantilla))["LEEME"]
    assert leeme["A1"].value == (
        "Compras previas de Bosques Arboleda: una fila por compra de un insumo."
    )


CEMENTO = {
    "clave": "MAT-CEM",
    "cantidad": 10,
    "unidad": "bulto",
    "precio": 210.5,
    "fecha": datetime.date(2026, 8, 14),
    "proveedor": "Materiales del Valle",
    "referencia": "F-1234",
}


def _archivo(g, *filas) -> io.BytesIO:
    return io.BytesIO(llenar(previas.plantilla(g.obra), *filas))


def test_un_archivo_con_una_clave_inexistente_se_rechaza_senalando_la_fila_y_no_carga_nada(g):
    archivo = _archivo(g, CEMENTO, {**CEMENTO, "clave": "MAT-XYZ"}, CEMENTO)

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, archivo)

    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [
        (3, "La clave «MAT-XYZ» no existe en los presupuestos vigentes de la obra.")
    ]
    assert not previas.de(g.obra).exists()


def test_lo_que_se_cita_de_una_celda_en_un_error_se_recorta_a_100_caracteres(g):
    # Un mismo texto largo puede venir en miles de filas: cada error cita solo su principio.
    cien, de_mas = "A" * 100, "A" * 100 + "B" * 50
    largas = {
        "clave": de_mas,
        "cantidad": de_mas,
        "fecha": de_mas,
        "partida": de_mas,
        "presupuesto": de_mas,
        "lote": de_mas,
    }
    archivo = _archivo(g, {**CEMENTO, **largas}, {**CEMENTO, "clave": cien}, CEMENTO)

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, archivo)

    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [
        (2, f"La clave «{cien}…» no existe en los presupuestos vigentes de la obra."),
        (2, f"La cantidad «{cien}…» no es un número."),
        (2, f"La fecha «{cien}…» no es válida (usa año-mes-día)."),
        (
            2,
            f"No hay partida de control «{cien}…» en «{cien}…», lote «{cien}…» (ver la hoja "
            "Partidas).",
        ),
        # Justo 100 se citan completos.
        (3, f"La clave «{cien}» no existe en los presupuestos vigentes de la obra."),
    ]


def test_el_nombre_largo_de_una_unidad_tambien_se_cita_recortado(g):
    # Más largo que su columna: se rechaza antes de compararlo, con o sin factor.
    cien = "U" * 100
    larga = cien + "V" * 50
    archivo = _archivo(g, {**CEMENTO, "unidad": larga}, {**CEMENTO, "unidad": larga, "factor": 2})

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, archivo)

    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [
        (2, f"La unidad «{cien}…» es muy larga (más de 40 letras)."),
        (3, f"La unidad «{cien}…» es muy larga (más de 40 letras)."),
    ]


def test_una_compra_previa_con_partida_y_lote_baja_el_saldo_de_esa_partida_y_lote(g):
    muros_1 = {
        "presupuesto": "Arboleda sintético",
        "lote": "Entrega de Edificio 1",
        "partida": "Muros",
    }
    previas.cargar(g.compras, g.obra, _archivo(g, {**CEMENTO, "cantidad": 3, **muros_1}))

    cemento = g.insumo("MAT-CEM")
    en_muros_1 = saldo.de(g.muros(1), cemento)
    assert en_muros_1.por_requisitar == D("1")
    assert en_muros_1.descuentos == {"compras previas": D("3")}
    assert saldo.de(g.muros(2), cemento).por_requisitar == D("4")


def test_una_compra_previa_sin_partida_baja_el_saldo_de_la_obra_y_no_el_de_las_partidas(g):
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("1.5"))
    requisiciones.enviar(g.residente, requisicion)

    previas.cargar(g.compras, g.obra, _archivo(g, {**CEMENTO, "cantidad": 3}))

    de_la_obra = saldo.de_la_obra(g.obra)[cemento.pk]
    assert de_la_obra.explosion == D("195.60612")  # la de todo el presupuesto
    assert de_la_obra.descuentos == {"requisiciones": D("1.5"), "compras previas": D("3")}
    assert de_la_obra.por_requisitar == D("191.10612")
    assert saldo.de(g.muros(1), cemento).por_requisitar == D("2.5")


def test_pedir_en_parte_lo_requisitado_no_cambia_el_saldo_de_la_obra_junto_a_una_compra_previa(g):
    """Lo requisitado descuenta completo esté por pedir, pedido en parte o devuelto a por pedir."""
    cemento = g.insumo("MAT-CEM")
    previas.cargar(g.compras, g.obra, _archivo(g, {**CEMENTO, "cantidad": 3}))
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("4"))
    requisiciones.enviar(g.residente, requisicion)
    esperado = {"requisiciones": D("4"), "compras previas": D("3")}
    assert saldo.de_la_obra(g.obra)[cemento.pk].descuentos == esperado

    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    pedido = pedidos.crear(
        g.compras, g.obra, cemex, robledo, [pedidos.Renglon(renglon, D("1.5"), D("195"))]
    )
    renglon.refresh_from_db()
    assert (renglon.estado, renglon.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("2.5"))
    assert saldo.de_la_obra(g.obra)[cemento.pk].descuentos == esperado
    assert saldo.de(g.muros(1), cemento).por_requisitar == D(0)

    comprometido.regresar([(pedido.renglones.get(), D("0.5"))])
    renglon.refresh_from_db()
    assert renglon.por_pedir == D("3")
    assert saldo.de_la_obra(g.obra)[cemento.pk].descuentos == esperado
    assert saldo.de_la_obra(g.obra)[cemento.pk].por_requisitar == D("188.60612")


@pytest.mark.parametrize(
    ("cambios", "mensaje"),
    [
        (
            {"fecha": datetime.date(2026, 10, 1)},
            "La fecha 2026-10-01 no es anterior a la fecha de corte de la obra (2026-10-01).",
        ),
        ({"fecha": "ayer"}, "La fecha «ayer» no es válida (usa año-mes-día)."),
        ({"cantidad": "diez"}, "La cantidad «diez» no es un número."),
        # La coma se lee con la regla de la app: solo la de miles se quita.
        ({"cantidad": "1,5"}, "La cantidad «1,5» no es un número."),
        ({"precio": "1,5"}, "El precio «1,5» no es un número."),
        ({"unidad": "saco", "factor": "0,15"}, "El factor «0,15» no es un número."),
        ({"cantidad": 0}, "La cantidad debe ser mayor que cero."),
        ({"precio": None}, "Falta el precio."),
        ({"unidad": None}, "Falta la unidad."),
        # De puros puntos no queda nombre que comparar, con factor o sin él.
        ({"unidad": "...", "factor": 2}, "Falta la unidad."),
        ({"unidad": ". ."}, "Falta la unidad."),
        (
            {"unidad": "saco"},
            "«saco» es una unidad nueva para MAT-CEM: falta su factor a bulto.",
        ),
        ({"factor": 2}, "«bulto» es la unidad de Opus de MAT-CEM: su factor es 1."),
        (
            {"clave": "MO-ALB"},
            "«MO-ALB» no es un insumo que se compre (mano de obra o en porcentaje).",
        ),
        (
            {"presupuesto": "Arboleda sintético", "lote": "Entrega de Edificio 1"},
            "Falta la partida de control (o deja vacíos el presupuesto y el lote).",
        ),
        (
            {
                "presupuesto": "Arboleda sintético",
                "lote": "Entrega de Edificio 9",
                "partida": "Muros",
            },
            "No hay partida de control «Muros» en «Arboleda sintético», lote «Entrega de "
            "Edificio 9» (ver la hoja Partidas).",
        ),
    ],
)
def test_cada_regla_del_archivo_senala_su_fila(g, cambios, mensaje):
    archivo = _archivo(g, CEMENTO, {**CEMENTO, **cambios})

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, archivo)

    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [(3, mensaje)]


def test_la_coma_de_miles_de_un_texto_se_quita_y_las_celdas_numericas_se_leen_como_vienen(g):
    filas = (
        {**CEMENTO, "cantidad": "1,500", "precio": "$1,000.5"},
        {**CEMENTO, "cantidad": "1,000.5", "precio": "$ 200"},
        {**CEMENTO, "cantidad": 1.5, "precio": 1500},
    )

    previas.cargar(g.compras, g.obra, _archivo(g, *filas))

    cargadas = previas.de(g.obra).order_by("pk")
    assert [(c.cantidad, c.precio) for c in cargadas] == [
        (D("1500"), D("1000.5")),
        (D("1000.5"), D("200")),
        (D("1.5"), D("1500")),
    ]


def test_una_unidad_nueva_se_da_de_alta_con_su_factor_y_las_filas_siguientes_la_usan(g):
    filas = (
        {**CEMENTO, "cantidad": 10, "unidad": "SACO", "factor": 0.5, "precio": 100},
        {**CEMENTO, "cantidad": 4, "unidad": "saco", "precio": 120},
        {**CEMENTO, "cantidad": 3, "unidad": "BULTO", "precio": 210},
    )
    cargadas = previas.cargar(g.compras, g.obra, _archivo(g, *filas))

    cemento = g.insumo("MAT-CEM")
    assert [str(u) for u in unidades.de(cemento)] == ["1 SACO = 0.5 bulto"]
    assert [(c.cantidad, c.unidad, c.fila) for c in cargadas] == [
        (D(10), "SACO", 2),
        (D(4), "SACO", 3),
        (D(3), "bulto", 4),
    ]
    assert saldo.de_la_obra(g.obra)[cemento.pk].descuentos["compras previas"] == D(10)
    # 5 + 2 + 3 bulto por 1,000 + 480 + 630
    assert previas.por_obra_y_clave([g.obra]) == {(g.obra.pk, "MAT-CEM"): (10, 2110)}


def test_una_unidad_de_compra_que_ya_existe_no_pide_factor_y_no_se_puede_contradecir(g):
    unidades.definir(g.compras, g.insumo("MAT-CEM"), "SACO", D("0.5"))

    cargadas = previas.cargar(g.compras, g.obra, _archivo(g, {**CEMENTO, "unidad": "Saco"}))
    assert cargadas[0].cantidad_en_opus == D(5)

    # Otra obra con la clave ya tiene el saco: se comparte (ADR 0019).
    otra = arboleda(obra="Otra", sufijo="-otra")
    archivo = _archivo(otra, {**CEMENTO, "unidad": "SACO", "factor": 0.4})
    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(otra.compras, otra.obra, archivo)
    assert [e.mensaje for e in rechazo.value.errores] == [
        "La unidad «SACO» de MAT-CEM ya existe con factor 0.5: deja vacío el factor o, si está "
        "mal, propón la corrección en la página de unidades de MAT-CEM."
    ]


ARENA = {**CEMENTO, "clave": "MAT-ARE"}


def test_un_nombre_del_catalogo_se_usa_tal_cual_aunque_difiera_en_mayusculas_acentos_o_puntos(g):
    arena, cemento = g.insumo("MAT-ARE"), g.insumo("MAT-CEM")
    camion = unidades.definir(g.compras, arena, "CAMIÓN", D("7"))
    filas = (
        {**ARENA, "cantidad": 2, "unidad": "camion."},  # el camión de la arena: su factor
        {**CEMENTO, "cantidad": 3, "unidad": "BULTO."},  # la de Opus del cemento
        {**ARENA, "cantidad": 5, "unidad": "M 3"},  # la de Opus de la arena
        {**CEMENTO, "cantidad": 1, "unidad": "Camión", "factor": 300},  # del catálogo, nueva aquí
    )

    cargadas = previas.cargar(g.compras, g.obra, _archivo(g, *filas))

    assert [(c.unidad, c.factor, c.cantidad_en_opus) for c in cargadas] == [
        ("CAMIÓN", D(7), D(14)),
        ("bulto", D(1), D(3)),
        ("m3", D(1), D(5)),
        ("CAMIÓN", D(300), D(300)),
    ]
    assert cargadas[0].unidad_de_compra == camion
    assert [str(u) for u in unidades.de(arena)] == ["1 CAMIÓN = 7 m3"]
    assert [str(u) for u in unidades.de(cemento)] == ["1 CAMIÓN = 300 bulto"]


def test_un_nombre_sin_parecidos_entra_al_catalogo_y_da_de_alta_la_unidad_de_la_clave(g):
    assert "Cubeta" not in unidades.catalogo()
    filas = (
        {**ARENA, "cantidad": 10, "unidad": "Cubeta", "factor": 0.019},
        {**ARENA, "cantidad": 20, "unidad": "CUBETA."},  # la misma, de la fila anterior
    )

    cargadas = previas.cargar(g.compras, g.obra, _archivo(g, *filas))

    assert [(c.unidad, c.factor, c.cantidad_en_opus) for c in cargadas] == [
        ("Cubeta", D("0.019"), D("0.19")),
        ("Cubeta", D("0.019"), D("0.38")),
    ]
    assert "Cubeta" in unidades.catalogo()
    # La unidad es de la clave: la ve otra obra con la misma arena.
    otra = arboleda(obra="Otra", sufijo="-otra")
    assert [str(u) for u in unidades.de(otra.insumo("MAT-ARE"))] == ["1 Cubeta = 0.019 m3"]


def test_el_factor_de_una_unidad_nueva_es_de_su_clave_y_otra_clave_pide_el_suyo(g):
    filas = (
        {**CEMENTO, "unidad": "Saco", "factor": 2},
        {**ARENA, "unidad": "Saco"},  # nueva también para la arena: no trae su factor
        {**CEMENTO, "unidad": "saco"},  # el cemento ya lo trae de la fila 2
    )

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, _archivo(g, *filas))

    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [
        (3, "«Saco» es una unidad nueva para MAT-ARE: falta su factor a m3.")
    ]
    assert not previas.de(g.obra).exists()


def test_la_misma_unidad_nueva_lleva_en_cada_clave_su_factor(g):
    filas = (
        {**CEMENTO, "cantidad": 10, "unidad": "Saco", "factor": 2},
        {**ARENA, "cantidad": 10, "unidad": "Saco", "factor": 0.5},
        {**CEMENTO, "cantidad": 3, "unidad": "SACO."},
        {**ARENA, "cantidad": 3, "unidad": "saco"},
    )

    cargadas = previas.cargar(g.compras, g.obra, _archivo(g, *filas))

    assert [(c.insumo.clave, c.unidad, c.factor, c.cantidad_en_opus) for c in cargadas] == [
        ("MAT-CEM", "Saco", D(2), D(20)),
        ("MAT-ARE", "Saco", D("0.5"), D(5)),
        ("MAT-CEM", "Saco", D(2), D(6)),
        ("MAT-ARE", "Saco", D("0.5"), D("1.5")),
    ]
    assert [str(u) for u in unidades.de(g.insumo("MAT-CEM"))] == ["1 Saco = 2 bulto"]
    assert [str(u) for u in unidades.de(g.insumo("MAT-ARE"))] == ["1 Saco = 0.5 m3"]


def test_lo_que_queda_en_unidad_de_opus_cabe_hasta_antes_de_cien_billones(g):
    # 14 enteros y 10 decimales: lo más que guarda la cantidad en unidad de Opus.
    cabe = {**CEMENTO, "cantidad": "9999999999999.9999999999", "unidad": "Tarima", "factor": 10}

    (cargada,) = previas.cargar(g.compras, g.obra, _archivo(g, cabe))

    assert cargada.cantidad_en_opus == D("99999999999999.999999999")
    assert previas.de(g.obra).get().cantidad_en_opus == D("99999999999999.999999999")


@pytest.mark.parametrize(
    ("cantidad", "factor"),
    [
        ("5000000", "20000000"),  # justo cien billones
        # 99,999,999,999,999.99999999999999999999: a diez decimales sube a cien billones.
        ("9999999.9999999999", "10000000.0000000001"),
        ("9999999999999", "9999999999999"),
    ],
    ids=["justo", "al redondear", "muy grande"],
)
def test_la_cantidad_que_en_unidad_de_opus_no_cabe_se_rechaza_en_su_fila(g, cantidad, factor):
    grande = {**ARENA, "cantidad": cantidad, "unidad": "Tarima", "factor": factor}

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, _archivo(g, CEMENTO, grande))

    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [
        (3, "La cantidad es demasiado grande.")
    ]
    assert not previas.de(g.obra).exists()


def test_en_pantalla_la_cantidad_que_en_unidad_de_opus_no_cabe_se_rechaza_en_su_campo(g):
    unidades.definir(g.compras, g.insumo("MAT-CEM"), "Tarima", D("20000000"))
    datos = {**CEMENTO, "unidad": "tarima"}

    with pytest.raises(previas.CompraRechazada) as rechazo:
        previas.guardar(g.compras, g.obra, {**datos, "cantidad": "5000000"})

    assert [(e.campo, e.mensaje) for e in rechazo.value.errores] == [
        ("cantidad", "La cantidad es demasiado grande.")
    ]
    # Con una menos de las que no caben, se guarda.
    guardada = previas.guardar(g.compras, g.obra, {**datos, "cantidad": "4999999.9999"})
    assert guardada.cantidad_en_opus == D("99999999998000")


def test_un_proveedor_que_no_existe_se_da_de_alta_una_sola_vez(g):
    filas = (
        CEMENTO,
        {**CEMENTO, "proveedor": "materiales  del VALLE"},
        {**CEMENTO, "proveedor": None},
    )
    cargadas = previas.cargar(g.compras, g.obra, _archivo(g, *filas))

    valle = proveedores.buscar("Materiales del Valle")
    assert valle is not None
    assert [c.proveedor for c in cargadas] == [valle, valle, None]


def test_se_cargan_una_sola_vez_por_obra(g):
    previas.cargar(g.compras, g.obra, _archivo(g, CEMENTO))

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, _archivo(g, CEMENTO))

    assert [str(e) for e in rechazo.value.errores] == [
        "Las compras previas de la obra ya se cargaron: corrígelas en pantalla."
    ]
    assert previas.de(g.obra).count() == 1


@pytest.mark.parametrize(
    ("contenido", "mensaje"),
    [
        (b"clave,cantidad\nMAT-CEM,1\n", "El archivo no es un libro de Excel (.xlsx)."),
        (None, "El archivo no trae compras previas."),
    ],
)
def test_un_archivo_que_no_es_la_plantilla_o_viene_vacio_se_rechaza(g, contenido, mensaje):
    archivo = io.BytesIO(contenido) if contenido else _archivo(g)

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, archivo)

    assert [str(e) for e in rechazo.value.errores] == [mensaje]


def test_a_un_libro_sin_la_columna_de_cantidad_se_le_pide_la_plantilla(g):
    libro = Workbook()
    libro.active.title = "Compras previas"
    libro.active.append(["Clave del insumo", "Unidad", "Precio unitario sin IVA", "Fecha"])
    archivo = io.BytesIO()
    libro.save(archivo)
    archivo.seek(0)

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, archivo)

    assert [str(e) for e in rechazo.value.errores] == [
        "Falta la columna «Cantidad» en la hoja «Compras previas»: usa la plantilla."
    ]


def test_una_compra_previa_se_corrige_en_pantalla_con_las_reglas_del_archivo(g):
    (compra,) = previas.cargar(g.compras, g.obra, _archivo(g, {**CEMENTO, "cantidad": 3}))
    cemento = g.insumo("MAT-CEM")

    with pytest.raises(previas.CompraRechazada) as rechazo:
        previas.guardar(g.compras, g.obra, {**CEMENTO, "fecha": datetime.date(2026, 11, 1)}, compra)
    assert [e.mensaje for e in rechazo.value.errores] == [
        "La fecha 2026-11-01 no es anterior a la fecha de corte de la obra (2026-10-01)."
    ]

    previas.guardar(g.compras, g.obra, {**CEMENTO, "cantidad": 2, "partida": g.muros(1)}, compra)

    assert saldo.de(g.muros(1), cemento).por_requisitar == D(2)
    assert saldo.de_la_obra(g.obra)[cemento.pk].descuentos == {"compras previas": D(2)}
    assert previas.de(g.obra).get().fila == 2

    previas.quitar(g.compras, compra)

    assert saldo.de(g.muros(1), cemento).por_requisitar == D(4)
    assert not previas.de(g.obra).exists()


def test_corregir_el_precio_de_una_compra_previa_en_una_partida_retirada_la_conserva(g):
    muros_del_3 = g.muros(3)
    compra = previas.guardar(g.compras, g.obra, {**CEMENTO, "partida": muros_del_3})
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())

    previas.guardar(g.compras, g.obra, {**CEMENTO, "precio": 215, "partida": muros_del_3}, compra)

    corregida = previas.de(g.obra).get()
    assert corregida.precio == D(215)
    assert corregida.partida == muros_del_3
    assert corregida.lote.nombre == "Entrega de Edificio 3"


def test_una_compra_previa_no_se_cambia_a_otra_partida_retirada(g):
    muros_del_3, cimentacion_del_3 = g.muros(3), g.cimentacion(3)
    compra = previas.guardar(g.compras, g.obra, {**CEMENTO, "partida": muros_del_3})
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())

    with pytest.raises(previas.CompraRechazada, match="ya no está en el presupuesto vigente"):
        previas.guardar(g.compras, g.obra, {**CEMENTO, "partida": cimentacion_del_3}, compra)
    with pytest.raises(previas.CompraRechazada, match="ya no está en el presupuesto vigente"):
        previas.guardar(g.compras, g.obra, {**CEMENTO, "partida": muros_del_3})

    assert previas.de(g.obra).get().partida == muros_del_3


def test_sin_lotes_la_partida_se_nombra_por_su_ruta_desde_el_catalogo():
    g = arboleda(obra="Sin lotes", nivel_de_lotificacion=None)

    plantilla = previas.plantilla(g.obra)

    ruta = "Vivienda vertical \u203a Entrega de Edificio 2"
    assert ("Arboleda sintético", None, ruta) in renglones(plantilla, "Partidas")
    archivo = io.BytesIO(
        llenar(plantilla, {**CEMENTO, "presupuesto": "arboleda sintético", "partida": ruta})
    )
    (compra,) = previas.cargar(g.compras, g.obra, archivo)
    assert compra.partida.renglon.descripcion == "Entrega de Edificio 2"


def test_una_partida_que_es_el_agrupador_de_su_lote_se_nombra_a_si_misma():
    g = arboleda(obra="Partidas en el lote", con_partidas=False)
    control = get_user_model().objects.get(username="control")
    partidas.elegir(control, g.presupuesto, [renglon_de_opus(g.presupuesto, 20)])  # y 10, 30

    plantilla = previas.plantilla(g.obra)

    assert renglones(plantilla, "Partidas") == [
        ("Arboleda sintético", f"Entrega de Edificio {n}", f"Entrega de Edificio {n}")
        for n in (1, 2, 3)
    ]
    fila = {**CEMENTO, "presupuesto": "Arboleda sintético", "lote": "Entrega de Edificio 2"}
    archivo = io.BytesIO(llenar(plantilla, {**fila, "partida": "Entrega de Edificio 2"}))
    (compra,) = previas.cargar(g.compras, g.obra, archivo)
    assert compra.partida == PartidaDeControl.objects.get(renglon__opus_id=10)


def test_la_hoja_partidas_nombra_un_concepto_por_su_ruta_de_opus_aunque_tenga_nombre_corto():
    # «MURO N1» partido (ADR 0018): el fierro trae 100 piezas de malla por edificio.
    obra = crear_obra("Muros partidos")
    control, de_compras = crear_usuario("control-muros"), crear_usuario("compras-muros")
    asignar(control, "control-de-obra", obra)
    asignar(de_compras, "compras", obra)
    muro = muro_partido(obra, control)
    partidas.nombrar(control, muro.presupuesto, {muro.en(muro.fierro, 1): "Fierro"})
    (fierro,) = (p for p in vigente.posiciones(muro.presupuesto) if p.clave == muro.fierro.clave)
    assert fierro.nombre == "MURO N1 › Fierro"  # control: el nombre corto sí está puesto
    fierro_1, fierro_2 = fierro.partidas

    plantilla = previas.plantilla(obra)

    nombre = fierro.presupuesto.nombre
    assert renglones(plantilla, "Partidas") == [
        (nombre, f"Entrega de Edificio {n}", f"MURO N1 › {concepto}")
        for n in (1, 2)
        for concepto in (
            "C-CIMBRA Cimbra de muro",
            "C-MALLA Malla electrosoldada en muro",
            "C-CONC Concreto en muro",
        )
    ]
    malla = {
        **CEMENTO,
        "clave": "MAT-MALLA",
        "unidad": "pza",
        "cantidad": 30,
        "presupuesto": nombre,
        "lote": "Entrega de Edificio 2",
    }
    con_nombre_corto = io.BytesIO(llenar(plantilla, {**malla, "partida": "MURO N1 › Fierro"}))
    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(de_compras, obra, con_nombre_corto)
    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [
        (
            2,
            f"No hay partida de control «MURO N1 › Fierro» en «{nombre}», lote «Entrega de "
            "Edificio 2» (ver la hoja Partidas).",
        )
    ]
    con_ruta = {**malla, "partida": "MURO N1 › C-MALLA Malla electrosoldada en muro"}
    (compra,) = previas.cargar(de_compras, obra, io.BytesIO(llenar(plantilla, con_ruta)))
    assert (compra.partida, compra.lote) == (fierro_2, fierro_2.lote)
    insumo = compra.insumo
    assert [saldo.de(p, insumo).por_requisitar for p in (fierro_1, fierro_2)] == [
        D("100"),
        D("70"),
    ]


def test_una_compra_previa_conserva_su_lote_si_la_partida_cambia_de_lote(g):
    muros = g.muros(1)
    edificio_1 = muros.lote
    compra = previas.guardar(g.compras, g.obra, {**CEMENTO, "partida": muros})
    # «Muros» del Edificio 1 pasa al Edificio 2 en una versión nueva.
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())
    muros = PartidaDeControl.objects.get(pk=muros.pk)

    # El Edificio 1 sigue protegido por la compra previa que se le cargó.
    assert lotificacion.usos(g.presupuesto).get(edificio_1) == ["compras previas"]
    # Corregir solo el precio no le cambia el lote.
    previas.guardar(g.compras, g.obra, {**CEMENTO, "precio": 215, "partida": muros}, compra)
    compra.refresh_from_db()
    assert (compra.precio, compra.lote) == (D(215), edificio_1)
    assert compra.cargado_a == "Muros · Entrega de Edificio 1"

    # Cambiarla de partida toma el lote de hoy de la nueva; volver a la anterior también.
    previas.guardar(g.compras, g.obra, {**CEMENTO, "partida": g.cimentacion(2)}, compra)
    compra.refresh_from_db()
    assert compra.lote.nombre == "Entrega de Edificio 2"
    previas.guardar(g.compras, g.obra, {**CEMENTO, "partida": muros}, compra)
    compra.refresh_from_db()
    assert compra.lote.nombre == "Entrega de Edificio 2"
