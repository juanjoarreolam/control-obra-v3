"""Respaldo sintético de Opus: las tablas que lee el importador, con la forma de las reales.

Prototipo de 3 edificios idénticos en el nivel 2, como Arboleda en miniatura. Las cuentas de la
explosión están hechas a mano en `presupuesto/tests/test_importador_opus.py`.

Recursos (`TipoRecurso`) y sus matrices (cantidad por unidad del dueño → total de la línea):

- 101 Cemento (1, bulto, 200), 102 Arena (1, m3, 300), 201 Albañil (2, jor, 500),
  202 Peón (2, jor, 300), 999 No usado (1): sin matriz.
- 210 Cuadrilla (2, composición 2, 800): 201 × 1 → 500; 202 × 1 → 300.
- `ManoDeObra` (salario base × FSR → costo, a centavos): 201 369.14 × 1.3545 → 500;
  202 218.45 × 1.37332 → 300; 210 800 × 1 (las cuadrillas traen FSR 1).
- 301 Herramienta menor (3, `(%)mo`): sin matriz; en una matriz su cantidad es un porcentaje.
- 501 Revolvedora (5, hora, 100): 202 × 0.1 → 30 (el operador; la explosión no baja aquí).
- 601 Mortero (6, m3, 1300): 101 × 5 → 1000; 102 × 1 → 300.
- 701 Muro (7, m2, 113.40): 601 × 0.02 → 26; 210 × 0.1 → 80; 301 × 0.03 (sobre 80) → 2.40;
  501 × 0.05 → 5.
- 702 Firme (7, m2, 111.34): 101 × 0.5 → 100; 701 × 0.1 → 11.34 (un concepto dentro de otro).

Árbol (id: nivel, nombre): 1 raíz (-1) → 2 «Presupuesto» (0) → 3 «Vivienda vertical» (1) →
10, 20, 30 «Entrega de Edificio 1..3» (2), cada uno con «Cimentación» (Firme × 120.004) y «Muros»
(Muro × 40) en el nivel 3. Los `Indice` de los edificios no siguen el orden de sus ids.
"""

from decimal import Decimal as D

from presupuesto.opus.armado import TablasOpus

FAMILIA = "5A3F1C2E-0000-4000-8000-000000000001"
FORK = "9B7D3E1A-0000-4000-8000-000000000002"


def recurso(rid, clave, descripcion, unidad, tipo, costo, composicion=1):
    """Un renglón de la tabla de recursos, para agregarle recursos al sintético."""
    naturalezas = {
        1: "Materiales",
        2: "Mano de Obra",
        3: "Herramienta",
        5: "Equipo con costo horario",
        6: "Auxiliares",
        7: "Matrices",
    }
    return {
        "RecursoId": rid,
        "Clave": clave,
        "Descripcion": descripcion,
        "UnidadMedida": unidad,
        "TipoRecurso": tipo,
        "Composicion": composicion,
        "CostoUnitario": D(costo),
        "Naturaleza": naturalezas[tipo],
    }


def linea(dueno, componente, cantidad, total):
    """Una línea de la matriz de un recurso (`dueno`), para agregarle matrices al sintético."""
    return {
        "MatrizDeRecursosId": dueno,
        "RecursoId": componente,
        "Cantidad": D(cantidad),
        "Total": D(total),
    }


def _renglon(rid, padre, indice, nivel, tipo, descripcion=None, recurso=None, **numeros):
    return {
        "RenglonDePresupuestoId": rid,
        "RenglonPadreId": padre,
        "Indice": indice,
        "Nivel": nivel,
        "TipoRenglonPresupuesto": tipo,
        "ClaveDeRenglon": None,
        "Descripcion": descripcion,
        "UnidadMedida": None,
        "RecursoConceptoId": recurso,
        "Cantidad": D(numeros.get("cantidad", "0")),
        "PrecioUnitario": D(numeros.get("pu", "0")),
        "Total": D(numeros["total"]),
    }


def recursos():
    return [
        recurso(101, "MAT-CEM", "Cemento gris", "bulto", 1, "200"),
        recurso(102, "MAT-ARE", "Arena", "m3", 1, "300"),
        recurso(201, "MO-ALB", "Albañil", "jor", 2, "500"),
        recurso(202, "MO-PEON", "Peón", "jor", 2, "300"),
        recurso(210, "CU-ALB", "Cuadrilla albañil + peón", "jor", 2, "800", composicion=2),
        recurso(301, "HE-MEN", "Herramienta menor", "(%)mo", 3, "0"),
        recurso(501, "EQ-REV", "Revolvedora", "hora", 5, "100"),
        recurso(601, "AUX-MOR", "Mortero", "m3", 6, "1300", composicion=2),
        recurso(701, "C-MURO", "Muro de block", "m2", 7, "113.40", composicion=2),
        recurso(702, "C-FIRME", "Firme de concreto", "m2", 7, "111.34", composicion=2),
        recurso(999, "MAT-XXX", "No usado", "pza", 1, "1"),
    ]


def componentes():
    return [
        linea(210, 201, "1", "500"),
        linea(210, 202, "1", "300"),
        linea(501, 202, "0.1", "30"),
        linea(601, 101, "5", "1000"),
        linea(601, 102, "1", "300"),
        linea(701, 601, "0.02", "26"),
        linea(701, 210, "0.1", "80"),
        linea(701, 301, "0.03", "2.40"),
        linea(701, 501, "0.05", "5"),
        linea(702, 101, "0.5", "100"),
        linea(702, 701, "0.1", "11.34"),
    ]


def mano_de_obra():
    """La tabla `ManoDeObra`: dos categorías con FSR distintos y la cuadrilla con FSR 1."""
    return [
        {"RecursoId": 201, "SalarioBase": D("369.14"), "FactorDeSalarioReal": D("1.3545")},
        {"RecursoId": 202, "SalarioBase": D("218.45"), "FactorDeSalarioReal": D("1.37332")},
        {"RecursoId": 210, "SalarioBase": D("800"), "FactorDeSalarioReal": D("1")},
    ]


def concepto_sin_recurso(rid, padre, indice, nivel, **capturado):
    """Un renglón de concepto sin recurso, como los que Opus deja en blanco; `capturado` (columnas
    de Opus) es lo que alguien alcanzó a escribirle."""
    fila = _renglon(rid, padre, indice, nivel, 2, total="0")
    assert capturado.keys() <= fila.keys(), "`capturado` va con las columnas de Opus"
    return {**fila, **capturado}


def renglones():
    filas = [
        _renglon(1, None, 0, -1, 3, "Arboleda sintético", total="53690.40"),
        _renglon(2, 1, 1, 0, 1, "Presupuesto", total="53690.40"),
        _renglon(3, 2, 1, 1, 1, "Vivienda vertical", total="53690.40"),
    ]
    # Edificio 2 tiene el id más chico para que el orden por id y por Indice no coincidan.
    for edificio, rid in ((1, 20), (2, 10), (3, 30)):
        filas += [
            _renglon(rid, 3, edificio, 2, 1, f"Entrega de Edificio {edificio}", total="17896.80"),
            _renglon(rid + 1, rid, 2, 3, 1, "Muros", total="4536.00"),
            _renglon(
                rid + 2, rid + 1, 1, 4, 2, recurso=701, cantidad="40", pu="113.40", total="4536.00"
            ),
            _renglon(rid + 3, rid, 1, 3, 1, "Cimentación", total="13360.80"),
            _renglon(
                rid + 4,
                rid + 3,
                1,
                4,
                2,
                recurso=702,
                cantidad="120.004",
                pu="111.34",
                total="13360.80",
            ),
        ]
    return filas


def tablas(**cambios) -> TablasOpus:
    datos = {
        "respaldo": {
            "Archivo": "arboleda-sintetico.bak",
            "Sha256": "0" * 64,
            "FamilyGUID": FAMILIA,
            "RecoveryForkID": FORK,
            "BindingID": "1C0D2E3F-0000-4000-8000-000000000003",
            "DatabaseName": "C:\\USERS\\OPUS\\ARBOLEDA.MDF",
            "DatabaseCreationDate": "2025-01-10T09:00:00",
            "BackupFinishDate": "2026-09-24T18:30:00",
        },
        "proyecto": {
            "ProyectoPropuestaId": 4001,
            "Nombre": "Arboleda sintético",
            "HojaDePresupuestoId": 5001,
            "RenglonRaizId": 1,
            "ImporteTotal": D("53690.40"),
            "Version": "8.0.0.18",
        },
        "renglones": renglones(),
        "recursos": recursos(),
        "componentes": componentes(),
        "mano_de_obra": mano_de_obra(),
    }
    datos.update(cambios)
    return TablasOpus(**datos)
