"""Las unidades nuevas que trae el archivo de compras previas (`compras.previas.cargar`): cada
nombre se normaliza una sola vez por fila, sean cuantas sean las filas; la unidad que comparada
no cabe en su columna se rechaza, y la nueva, también si escrita no cabe; lo escrito se compara
hasta 200 caracteres; el archivo trae a lo más 200 nombres que no están en el catálogo de unidades,
y cada error cita a lo más cinco parecidos, con los nuevos de las filas anteriores como se
escribieron primero.

Las cuentas son de llamadas, no de tiempo: lo que tarda depende de la máquina."""

import datetime
import io

import pytest
from django.urls import reverse

from almacen import unidades
from almacen.models import NombreDeUnidad
from compras import previas
from compras.tests.libros import llenar
from compras.tests.utiles import arboleda
from obras.tests.utiles import crear_administrador
from presupuesto import unidad_de_opus

pytestmark = pytest.mark.django_db

FILAS = 5000  # las más que trae un archivo
CEMENTO = {
    "clave": "MAT-CEM",
    "cantidad": 10,
    "unidad": "bulto",
    "precio": 210.5,
    "fecha": datetime.date(2026, 8, 14),
}


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def normalizados(monkeypatch):
    """Cada nombre que se normaliza, en orden."""
    nombres = []
    normalizada = unidad_de_opus.normalizada

    def anotar(nombre):
        nombres.append(nombre)
        return normalizada(nombre)

    monkeypatch.setattr(unidad_de_opus, "normalizada", anotar)
    return nombres


def _archivo(g, filas) -> io.BytesIO:
    return io.BytesIO(llenar(previas.plantilla(g.obra), *filas))


def _distinta(i: int) -> str:
    """Un nombre de unidad que no se parece a ningún otro de estos: difieren en dos letras."""
    return f"{i:04d}-{i:04d}"


def _errores(g, filas) -> list[tuple[int, str]]:
    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, _archivo(g, filas))
    return [(e.fila, e.mensaje) for e in rechazo.value.errores]


_SIN_CLAVE = (FILAS + 1, "Falta la clave del insumo.")


def test_cada_nombre_se_normaliza_una_vez_por_fila_aunque_sean_cinco_mil(g, normalizados):
    # 200 nombres nuevos, cada uno en 25 filas (menos la última, que no trae clave: así nada se
    # guarda y la cuenta es solo de la revisión).
    filas = [{**CEMENTO, "unidad": _distinta(i % 200), "factor": 2} for i in range(FILAS - 1)]
    archivo = _archivo(g, [*filas, {**CEMENTO, "clave": ""}])
    normalizados.clear()  # lo de armar la plantilla no cuenta

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, archivo)

    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [_SIN_CLAVE]
    assert FILAS - 1 <= len(normalizados) < 2 * FILAS


def test_con_cinco_mil_unidades_distintas_dice_que_son_demasiadas_y_no_compara_las_demas(
    g, normalizados
):
    filas = [{**CEMENTO, "unidad": _distinta(i), "factor": 2} for i in range(FILAS)]
    archivo = _archivo(g, filas)
    normalizados.clear()

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, archivo)

    # La fila 2 trae la primera; la 202, la que ya no cabe.
    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [(202, _DEMASIADAS)]
    # El error lleva a donde se agregan, si de verdad son nuevas.
    assert [e.liga for e in rechazo.value.errores] == [reverse("almacen:catalogo")]
    assert FILAS <= len(normalizados) < 2 * FILAS
    assert not NombreDeUnidad.objects.filter(nombre__in=map(_distinta, range(FILAS))).exists()


_DEMASIADAS = (
    "El archivo trae más de 200 unidades que no están en el catálogo de unidades: revisa la "
    "columna «Unidad» o, si son unidades nuevas, agrégalas antes en el catálogo de unidades. De "
    "aquí en adelante no se revisaron las unidades nuevas."
)


def test_la_unidad_que_se_parece_a_otra_no_se_vuelve_a_comparar_en_cada_fila(g, monkeypatch):
    comparaciones = []
    se_parecen = unidades._se_parecen

    def anotar(uno, otro):
        comparaciones.append((uno, otro))
        return se_parecen(uno, otro)

    monkeypatch.setattr(unidades, "_se_parecen", anotar)
    nuevas = [{**CEMENTO, "unidad": _distinta(i), "factor": 2} for i in range(150)]
    parecida = {**CEMENTO, "unidad": f"{_distinta(0)}S", "factor": 2}
    filas = [*nuevas, *([parecida] * (FILAS - 151)), nuevas[-1]]
    del_catalogo = len(unidades.catalogo())

    errores = _errores(g, filas)

    assert len(errores) == FILAS - 151
    assert set(errores) == {
        (
            fila,
            "«0000-0000S» se parece a «0000-0000» (fila 2): usa ese nombre o, si es otra "
            "unidad, dala de alta antes en la página de unidades de MAT-CEM.",
        )
        for fila in range(152, FILAS + 1)
    }
    # Cada nombre que no está en el catálogo, contra los del catálogo y contra cada uno de los
    # otros 150, una vez.
    assert del_catalogo > 0
    assert 0 < len(comparaciones) <= 151 * (del_catalogo + 150)


def test_con_200_unidades_nuevas_se_carga_y_con_una_mas_se_rechaza(g):
    filas = [{**CEMENTO, "unidad": _distinta(i), "factor": 2} for i in range(201)]

    assert _errores(g, filas) == [(202, _DEMASIADAS)]
    assert not previas.de(g.obra).exists()

    cargadas = previas.cargar(g.compras, g.obra, _archivo(g, filas[:200]))

    assert [c.unidad for c in cargadas] == [_distinta(i) for i in range(200)]
    assert NombreDeUnidad.objects.filter(nombre__in=map(_distinta, range(201))).count() == 200


def test_la_que_se_parece_a_otra_tambien_cuenta_entre_las_200_que_no_estan_en_el_catalogo(g):
    # 199 que no se parecen y una que se parece a la primera: son 200. La siguiente ya no cabe.
    filas = [{**CEMENTO, "unidad": _distinta(i), "factor": 2} for i in range(199)]
    parecida = {**CEMENTO, "unidad": f"{_distinta(0)}S", "factor": 2}
    otra = {**CEMENTO, "unidad": _distinta(300), "factor": 2}

    errores = _errores(g, [*filas, parecida, parecida, otra, otra])

    se_parece = (
        "«0000-0000S» se parece a «0000-0000» (fila 2): usa ese nombre o, si es otra unidad, dala "
        "de alta antes en la página de unidades de MAT-CEM."
    )
    assert errores == [(201, se_parece), (202, se_parece), (203, _DEMASIADAS)]


def test_la_unidad_lleva_hasta_40_letras_y_con_una_mas_se_rechaza(g, normalizados):
    cuarenta, de_mas = "U" * 40, "U" * 40 + "V"
    cien = "W" * 100
    larga = {**CEMENTO, "unidad": de_mas, "factor": 2}
    archivo = _archivo(g, [larga, larga, {**CEMENTO, "unidad": cien + "X" * 32_000}])
    normalizados.clear()

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, archivo)

    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [
        (2, f"La unidad «{de_mas}» es muy larga (más de 40 letras)."),
        (3, f"La unidad «{de_mas}» es muy larga (más de 40 letras)."),
        (4, f"La unidad «{cien}…» es muy larga (más de 40 letras)."),
    ]
    # Lo escrito se compara hasta 200 caracteres: la celda de 32,100 ni se normaliza.
    assert [len(nombre) for nombre in normalizados if len(nombre) > 40] == [41, 41]

    (cargada,) = previas.cargar(
        g.compras, g.obra, _archivo(g, [{**CEMENTO, "unidad": cuarenta, "factor": 2}])
    )

    assert cargada.unidad == cuarenta
    assert NombreDeUnidad.objects.get(nombre=cuarenta).normalizado == cuarenta


def test_la_unidad_cuyo_nombre_normalizado_no_cabe_en_su_columna_tambien_se_rechaza(g):
    # «ﬁ» es una letra que se compara como dos («FI»): 21 de ellas son 42.
    ligadas = "ﬁ" * 21

    assert _errores(g, [{**CEMENTO, "unidad": ligadas, "factor": 2}]) == [
        (2, f"La unidad «{ligadas}» es muy larga (más de 40 letras).")
    ]


@pytest.mark.parametrize(
    ("del_catalogo", "citadas"),
    [
        ("ABCDE", "«CAJAA» y «CAJAB» y «CAJAC» y «CAJAD» y «CAJAE»"),
        ("ABCDEF", "«CAJAA» y «CAJAB» y «CAJAC» y «CAJAD» y «CAJAE» y 1 más"),
        ("ABCDEFGH", "«CAJAA» y «CAJAB» y «CAJAC» y «CAJAD» y «CAJAE» y 3 más"),
    ],
    ids=["cinco", "seis", "ocho"],
)
def test_el_error_de_una_unidad_parecida_cita_a_lo_mas_cinco(g, del_catalogo, citadas):
    admin = crear_administrador()
    for letra in del_catalogo:
        unidades.agregar_nombre(admin, f"CAJA{letra}", obra=g.obra)

    assert _errores(g, [{**CEMENTO, "unidad": "caja", "factor": 2}]) == [
        (
            2,
            f"«caja» se parece a {citadas}: usa uno de esos nombres o, si es otra unidad, dala de "
            "alta antes en la página de unidades de MAT-CEM.",
        )
    ]


_BLANCO = "SACO DE CEMENTO GRIS DE 50 KILOS BLANCO"  # 39 letras; comparado, 32


def test_una_unidad_que_ya_existe_se_reconoce_aunque_escrita_pase_de_40_letras(g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    unidades.definir(g.compras, cemento, _BLANCO, 2)
    con_puntos = "S.A.C.O. DE CEMENTO GRIS DE 50 KILOS BLANCO"
    de_opus = "b. u. l. t. o. . . . . . . . . . . . . . . . . ."
    assert (len(con_puntos), len(de_opus)) == (43, 48)
    filas = [
        {**CEMENTO, "cantidad": 3, "unidad": con_puntos},  # la que el cemento ya tiene
        {**CEMENTO, "cantidad": 4, "unidad": de_opus},  # la de Opus del cemento
        # Del catálogo y nueva para la arena: se da de alta con el nombre del catálogo.
        {**CEMENTO, "clave": "MAT-ARE", "cantidad": 5, "unidad": con_puntos, "factor": 0.5},
    ]

    cargadas = previas.cargar(g.compras, g.obra, _archivo(g, filas))

    assert [(c.unidad, c.factor, c.cantidad_en_opus) for c in cargadas] == [
        (_BLANCO, 2, 6),
        ("bulto", 1, 4),
        (_BLANCO, 0.5, 2.5),
    ]
    assert [u.nombre for u in unidades.de(arena)] == [_BLANCO]
    assert NombreDeUnidad.objects.filter(normalizado=unidades.normalizado(_BLANCO)).count() == 1


def test_lo_escrito_se_compara_hasta_200_caracteres_y_con_uno_mas_se_rechaza(g, normalizados):
    unidades.definir(g.compras, g.insumo("MAT-CEM"), "Saco", 2)
    doscientos, de_mas = "saco" + "." * 196, "saco" + "." * 197
    archivo = _archivo(g, [{**CEMENTO, "unidad": de_mas}, {**CEMENTO, "unidad": doscientos}])
    normalizados.clear()

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, archivo)

    cien = "saco" + "." * 96
    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [
        (2, f"La unidad «{cien}…» es muy larga (más de 40 letras).")
    ]
    assert not [nombre for nombre in normalizados if len(nombre) > 200]

    (cargada,) = previas.cargar(g.compras, g.obra, _archivo(g, [{**CEMENTO, "unidad": doscientos}]))

    assert (cargada.unidad, cargada.factor) == ("Saco", 2)


def test_el_nombre_nuevo_que_escrito_pasa_de_40_letras_se_rechaza_aunque_comparado_quepa(g):
    cuarenta, de_mas = "Tarima" + "." * 34, "Tarima" + "." * 35
    nueva = {**CEMENTO, "unidad": de_mas, "factor": 2}

    assert _errores(g, [nueva, {**CEMENTO, "unidad": "bulto"}]) == [
        (2, f"La unidad «{de_mas}» es muy larga (más de 40 letras).")
    ]
    assert not NombreDeUnidad.objects.filter(normalizado="TARIMA").exists()

    # Con 40 entra al catálogo como se escribió, y la fila siguiente ya la escribe como quiera.
    filas = [
        {**CEMENTO, "unidad": cuarenta, "factor": 2},
        {**CEMENTO, "unidad": de_mas},
        {**CEMENTO, "clave": "MAT-ARE", "unidad": de_mas, "factor": 0.5},
    ]
    cargadas = previas.cargar(g.compras, g.obra, _archivo(g, filas))

    assert [(c.unidad, c.factor) for c in cargadas] == [
        (cuarenta, 2),
        (cuarenta, 2),
        (cuarenta, 0.5),
    ]
    assert NombreDeUnidad.objects.get(normalizado="TARIMA").nombre == cuarenta


def _se_parece(nombre: str, a: str, usa: str = "ese nombre") -> str:
    return (
        f"«{nombre}» se parece a {a}: usa {usa} o, si es otra unidad, dala de alta antes en la "
        "página de unidades de MAT-CEM."
    )


def test_el_nombre_rechazado_se_vuelve_a_comparar_con_los_nuevos_que_llegaron_despues(g):
    unidades.agregar_nombre(crear_administrador(), "CAJAA", obra=g.obra)
    filas = [
        {**CEMENTO, "unidad": "CAJA", "factor": 2},  # se parece a «CAJAA», del catálogo
        {**CEMENTO, "unidad": "Cajo", "factor": 3},  # nuevo: se parece a «CAJA» y no a «CAJAA»
        {**CEMENTO, "unidad": "CAJA", "factor": 2},
        {**CEMENTO, "unidad": "caja.", "factor": 2},
    ]

    de_los_dos = _se_parece("{}", "«CAJAA» y «Cajo» (fila 3)", "uno de esos nombres")
    assert _errores(g, filas) == [
        (2, _se_parece("CAJA", "«CAJAA»")),
        (4, de_los_dos.format("CAJA")),
        (5, de_los_dos.format("caja.")),  # cada parecido, una vez
    ]


def test_el_nombre_nuevo_se_cita_como_se_escribio_primero_aunque_otra_clave_lo_use_despues(g):
    filas = [
        {**CEMENTO, "unidad": "Cubeta", "factor": 2},
        {**CEMENTO, "clave": "MAT-ARE", "unidad": "CUBETA.", "factor": 0.019},
        {**CEMENTO, "unidad": "Cubetas", "factor": 2},
    ]

    assert _errores(g, filas) == [(4, _se_parece("Cubetas", "«Cubeta» (fila 2)"))]
