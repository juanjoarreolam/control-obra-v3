"""Armado del presupuesto a partir de las tablas de un respaldo de Opus (sin SQL Server)."""

from decimal import Decimal as D

import pytest

from presupuesto.opus.archivo import escribir, leer
from presupuesto.opus.armado import RespaldoInconsistente, armar
from presupuesto.tests import opus_sintetico


def test_el_arbol_sale_en_orden_de_indice_con_los_niveles_de_opus():
    presupuesto = armar(opus_sintetico.tablas())

    edificios = [r.descripcion for r in presupuesto.renglones if r.nivel == 2]

    assert edificios == [
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
        "Entrega de Edificio 3",
    ]
    assert [r.descripcion for r in presupuesto.hijos(20)] == ["Cimentación", "Muros"]
    assert presupuesto.raiz.id == 1
    assert presupuesto.raiz.tipo == "raiz"


def test_el_concepto_toma_clave_descripcion_y_unidad_de_su_recurso():
    presupuesto = armar(opus_sintetico.tablas())

    firme = presupuesto.renglon(24)

    assert firme.tipo == "concepto"
    assert (firme.clave, firme.descripcion, firme.unidad) == ("C-FIRME", "Firme de concreto", "m2")
    assert (firme.cantidad, firme.precio_unitario, firme.total) == (
        D("120.004"),
        D("111.34"),
        D("13360.80"),
    )


def _por_clave(insumos):
    return {i.recurso.clave: (i.cantidad, i.importe) for i in insumos}


def test_la_explosion_de_un_agrupador_suma_los_insumos_de_sus_conceptos():
    # Edificio 1 = Firme × 120.004 + Muro × 40; cuentas a mano con las matrices de opus_sintetico.
    presupuesto = armar(opus_sintetico.tablas())

    explosion = _por_clave(presupuesto.explosion(20))

    assert explosion == {
        "MAT-CEM": (D("65.20204"), D("13040.408")),  # 120.004 × (0.5 + 0.1·0.02·5) + 40 × 0.02·5
        "MAT-ARE": (D("1.040008"), D("312.0024")),
        "MO-ALB": (D("5.20004"), D("2600.02")),
        "MO-PEON": (D("5.20004"), D("1560.012")),  # sin el operador de la revolvedora
        "HE-MEN": (None, D("124.80096")),  # (%)mo: solo importe
        "EQ-REV": (D("2.60002"), D("260.002")),  # equipo con costo horario: no se baja
    }
    assert sum(i.importe for i in presupuesto.explosion(20)) == D("17897.24536")


def test_solo_trae_los_recursos_alcanzables_desde_el_arbol():
    presupuesto = armar(opus_sintetico.tablas())

    claves = {r.clave for r in presupuesto.recursos.values()}

    assert "MAT-XXX" not in claves
    assert len(claves) == 10
    cuadrilla = next(r for r in presupuesto.recursos.values() if r.clave == "CU-ALB")
    assert (cuadrilla.tipo, cuadrilla.naturaleza, cuadrilla.unidad, cuadrilla.costo) == (
        2,
        "Mano de Obra",
        "jor",
        D("800"),
    )


def _salarios(presupuesto):
    return {r.clave: (r.salario_base, r.fsr) for r in presupuesto.recursos.values()}


def test_la_mano_de_obra_trae_su_salario_base_y_su_fsr_y_los_demas_recursos_no():
    salarios = _salarios(armar(opus_sintetico.tablas()))

    assert salarios["MO-ALB"] == (D("369.14"), D("1.3545"))
    assert salarios["MO-PEON"] == (D("218.45"), D("1.37332"))
    assert salarios["CU-ALB"] == (D("800"), D("1"))
    assert salarios["MAT-CEM"] == (None, None)
    assert salarios["HE-MEN"] == (None, None)  # (%)mo: no es una categoría de mano de obra
    assert salarios["C-MURO"] == (None, None)


def test_una_categoria_sin_fila_en_mano_de_obra_queda_sin_salarios():
    sin_peon = [f for f in opus_sintetico.mano_de_obra() if f["RecursoId"] != 202]

    salarios = _salarios(armar(opus_sintetico.tablas(mano_de_obra=sin_peon)))

    assert salarios["MO-PEON"] == (None, None)
    assert salarios["MO-ALB"] == (D("369.14"), D("1.3545"))


def _con_linea(dueno, componente, total, cantidad=None):
    lineas = opus_sintetico.componentes()
    for linea in lineas:
        if (linea["MatrizDeRecursosId"], linea["RecursoId"]) == (dueno, componente):
            linea["Total"] = D(total)
            if cantidad is not None:
                linea["Cantidad"] = D(cantidad)
    return lineas


def _linea_ciclo():
    # Mortero lleva Firme, que lleva Muro, que lleva Mortero.
    return {"MatrizDeRecursosId": 601, "RecursoId": 702, "Cantidad": D("1"), "Total": D("0")}


def _renglones_mas(**fila):
    filas = opus_sintetico.renglones()
    base = dict(filas[-1])
    base.update(fila)
    return [*filas, base]


def _con_un_concepto_en_medio_del_edificio_1(**capturado):
    """El Edificio 1 (20) con un concepto sin recurso entre «Cimentación» (Indice 1) y «Muros», que
    pasa al Indice 3."""
    filas = opus_sintetico.renglones()
    for fila in filas:
        if fila["RenglonDePresupuestoId"] == 21:
            fila["Indice"] = 3
    return [*filas, opus_sintetico.concepto_sin_recurso(880077, 20, 2, 3, **capturado)]


@pytest.mark.parametrize(
    "capturado",
    [
        {},
        {"Descripcion": "   "},
        {"ClaveDeRenglon": " ", "UnidadMedida": "\t"},
        {"Cantidad": None, "PrecioUnitario": None, "Total": None},
    ],
    ids=["nada", "descripcion-de-espacios", "clave-y-unidad-de-espacios", "numeros-nulos"],
)
def test_un_renglon_en_blanco_no_entra_y_sus_hermanos_quedan_como_en_opus(capturado):
    filas = _con_un_concepto_en_medio_del_edificio_1(**capturado)

    presupuesto = armar(opus_sintetico.tablas(renglones=filas))

    assert [(r.descripcion, r.indice) for r in presupuesto.hijos(20)] == [
        ("Cimentación", 1),
        ("Muros", 3),
    ]
    assert 880077 not in {r.id for r in presupuesto.renglones}
    assert len(presupuesto.renglones) == 18
    assert presupuesto.importe_conceptos() == D("53690.40")
    assert leer(escribir(presupuesto)).renglones == presupuesto.renglones


def test_un_agrupador_en_blanco_si_entra():
    # Solo se salta el renglón de concepto: el agrupador en blanco quedó fuera del #527.
    filas = opus_sintetico.renglones()
    muros = next(f for f in filas if f["RenglonDePresupuestoId"] == 21)
    vacio = {**muros, "RenglonDePresupuestoId": 880001, "Indice": 3, "Descripcion": None}

    presupuesto = armar(opus_sintetico.tablas(renglones=[*filas, vacio]))

    assert [(r.id, r.tipo, r.descripcion) for r in presupuesto.hijos(20)] == [
        (23, "agrupador", "Cimentación"),
        (21, "agrupador", "Muros"),
        (880001, "agrupador", ""),
    ]


def _rechazo(*intrusos, filas=None) -> str:
    filas = opus_sintetico.renglones() if filas is None else filas
    with pytest.raises(RespaldoInconsistente) as rechazo:
        armar(opus_sintetico.tablas(renglones=[*filas, *intrusos]))
    return str(rechazo.value)


def _pendiente(rid, padre, indice, nivel, descripcion="PENDIENTE"):
    return opus_sintetico.concepto_sin_recurso(rid, padre, indice, nivel, Descripcion=descripcion)


_TRAE_PENDIENTE = "no tiene concepto pero trae «PENDIENTE». Complétalo o bórralo en Opus."


@pytest.mark.parametrize(
    ("capturado", "trae"),
    [
        ({"Descripcion": " PENDIENTE DEFINIR "}, "«PENDIENTE DEFINIR»"),
        ({"ClaveDeRenglon": "TEMP*1"}, "clave TEMP*1"),
        ({"UnidadMedida": "m2"}, "unidad m2"),
        ({"Cantidad": D("3.500000")}, "cantidad 3.5"),
        ({"PrecioUnitario": D("1250.000000")}, "precio unitario 1,250"),
        ({"Total": D("-4375.50")}, "total -4,375.5"),
        ({"Total": D("0.004")}, "total 0.004"),
        (
            {
                "Descripcion": "PENDIENTE",
                "ClaveDeRenglon": "TEMP*1",
                "UnidadMedida": "m2",
                "Cantidad": D("3.5"),
                "PrecioUnitario": D("1250"),
                "Total": D("4375"),
            },
            "«PENDIENTE», clave TEMP*1, unidad m2, cantidad 3.5, precio unitario 1,250, "
            "total 4,375",
        ),
    ],
    ids=["descripcion", "clave", "unidad", "cantidad", "precio", "total", "milesimas", "todo"],
)
def test_rechaza_un_concepto_sin_recurso_que_trae_algo_en_cualquier_columna(capturado, trae):
    # En «Cimentación» (23) del Edificio 1, después del firme (24, Indice 1, clave C-FIRME).
    mensaje = _rechazo(opus_sintetico.concepto_sin_recurso(880077, 23, 2, 4, **capturado))

    assert mensaje == (
        "Vivienda vertical › Entrega de Edificio 1 › Cimentación: el renglón 2 (después de "
        f"C-FIRME) no tiene concepto pero trae {trae}. Complétalo o bórralo en Opus."
    )
    assert "880077" not in mensaje  # El ID de Opus no se ve en Opus.


def test_el_rechazo_nombra_al_renglon_de_justo_antes_aunque_sea_un_agrupador():
    # En el Edificio 1 (20): «Cimentación» (1), «Muros» (2), el rechazado (3) y «Acabados» (4).
    filas = opus_sintetico.renglones()
    muros = next(f for f in filas if f["RenglonDePresupuestoId"] == 21)
    acabados = {**muros, "RenglonDePresupuestoId": 880001, "Indice": 4, "Descripcion": "Acabados"}

    mensaje = _rechazo(_pendiente(880077, 20, 3, 3), filas=[*filas, acabados])

    assert mensaje == (
        "Vivienda vertical › Entrega de Edificio 1: el renglón 3 (después de Muros) "
        f"{_TRAE_PENDIENTE}"
    )


def test_el_primero_de_su_agrupador_se_rechaza_sin_renglon_anterior():
    mensaje = _rechazo(_pendiente(880077, 23, 0, 4))

    assert mensaje == (
        f"Vivienda vertical › Entrega de Edificio 1 › Cimentación: el renglón 1 {_TRAE_PENDIENTE}"
    )


def test_el_rechazo_cuenta_los_renglones_en_blanco_que_lleva_antes():
    en_blanco = opus_sintetico.concepto_sin_recurso(880076, 23, 2, 4)

    mensaje = _rechazo(en_blanco, _pendiente(880077, 23, 3, 4))

    assert mensaje == (
        "Vivienda vertical › Entrega de Edificio 1 › Cimentación: el renglón 3 (después de otro "
        f"renglón en blanco) {_TRAE_PENDIENTE}"
    )


def test_la_ruta_del_rechazo_lleva_la_clave_de_cada_agrupador_y_marca_al_que_no_tiene_nombre():
    filas = opus_sintetico.renglones()
    for fila in filas:
        if fila["RenglonDePresupuestoId"] == 20:
            fila["Descripcion"] = None
        if fila["RenglonDePresupuestoId"] == 23:
            fila["ClaveDeRenglon"] = "2"

    mensaje = _rechazo(_pendiente(880077, 23, 2, 4), filas=filas)

    assert mensaje == (
        "Vivienda vertical › (sin nombre) › 2 Cimentación: el renglón 2 (después de C-FIRME) "
        f"{_TRAE_PENDIENTE}"
    )


def test_la_ruta_de_lo_que_cuelga_arriba_del_nivel_1_de_opus_es_solo_su_agrupador():
    # «Presupuesto» (2) es el Nivel 0 de Opus; su único hijo es «Vivienda vertical» (Indice 1).
    mensaje = _rechazo(_pendiente(880077, 2, 2, 1))

    assert mensaje == f"Presupuesto: el renglón 2 (después de Vivienda vertical) {_TRAE_PENDIENTE}"


def test_el_rechazo_dice_todos_los_conceptos_sin_recurso_que_traen_algo():
    # Uno en «Muros» (11) del Edificio 2 y otro en «Cimentación» (23) del Edificio 1.
    mensaje = _rechazo(_pendiente(880011, 11, 2, 4, "OTRO"), _pendiente(880077, 23, 2, 4))

    assert mensaje.splitlines() == [
        "Vivienda vertical › Entrega de Edificio 1 › Cimentación: el renglón 2 (después de "
        "C-FIRME) no tiene concepto pero trae «PENDIENTE».",
        "Vivienda vertical › Entrega de Edificio 2 › Muros: el renglón 2 (después de C-MURO) no "
        "tiene concepto pero trae «OTRO».",
        "Complétalos o bórralos en Opus.",
    ]


@pytest.mark.parametrize(
    ("cambios", "mensaje"),
    [
        ({"componentes": _con_linea(702, 101, "150")}, "La explosión no cuadra"),
        (
            {"renglones": _renglones_mas(RenglonDePresupuestoId=99, RenglonPadreId=777)},
            "1 renglones no cuelgan de la raíz",
        ),
        (
            {
                "renglones": [
                    *_renglones_mas(RenglonDePresupuestoId=99, RenglonPadreId=777),
                    opus_sintetico.concepto_sin_recurso(880077, 23, 2, 4),
                ]
            },
            "^1 renglones no cuelgan de la raíz",
        ),
        (
            {"proyecto": {**opus_sintetico.tablas().proyecto, "ImporteTotal": D("1")}},
            "no suma el importe total de la hoja",
        ),
        (
            {"componentes": [*opus_sintetico.componentes(), _linea_ciclo()]},
            "ciclo en las matrices",
        ),
    ],
    ids=["explosion", "inalcanzable", "inalcanzable-y-en-blanco", "importe-total", "ciclo"],
)
def test_rechaza_un_respaldo_inconsistente(cambios, mensaje):
    with pytest.raises(RespaldoInconsistente, match=mensaje):
        armar(opus_sintetico.tablas(**cambios))


def test_trae_la_identidad_del_archivo_de_opus_de_origen():
    origen = armar(opus_sintetico.tablas()).origen

    assert origen.family_guid == "5a3f1c2e-0000-4000-8000-000000000001"
    assert origen.recovery_fork_id == "9b7d3e1a-0000-4000-8000-000000000002"
    assert (origen.proyecto_id, origen.hoja_id) == (4001, 5001)
    assert origen.proyecto == "Arboleda sintético"
    assert origen.fecha_respaldo == "2026-09-24T18:30:00"
    assert origen.respaldo == "arboleda-sintetico.bak"
