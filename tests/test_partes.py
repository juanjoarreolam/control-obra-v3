"""El reparto de la suite en partes del CI (`tests.partes`): `--parte K/N` de `conftest.py`."""

import pytest

from tests.partes import leer_parte, repartir

pytest_plugins = ["pytester"]


def test_lee_la_parte_y_cuantas_hay():
    assert leer_parte("2/4") == (2, 4)
    assert leer_parte("1/1") == (1, 1)
    assert leer_parte("3/3") == (3, 3)


@pytest.mark.parametrize(
    "texto", ["", "2", "2/", "/4", "a/4", "2/b", "2/4/1", "2-4", "-1/4", "1.5/4"]
)
def test_rechaza_lo_que_no_es_k_de_n(texto):
    with pytest.raises(ValueError, match="K/N"):
        leer_parte(texto)


@pytest.mark.parametrize("texto", ["0/3", "4/3", "1/0", "0/0"])
def test_rechaza_una_parte_fuera_de_1_a_n(texto):
    with pytest.raises(ValueError, match="entre 1 y"):
        leer_parte(texto)


def test_el_archivo_con_mas_pruebas_va_a_la_parte_con_menos():
    conteos = {"a.py": 5, "b.py": 3, "c.py": 3, "d.py": 2, "e.py": 1}

    # a (5) a la 1; b (3) a la 2; c (3) a la 2, que lleva 3 contra 5; d (2) a la 1, que lleva 5
    # contra 6; e (1) a la 2, que lleva 6 contra 7.
    assert repartir(conteos, 2) == [{"a.py", "d.py"}, {"b.py", "c.py", "e.py"}]


def test_desempata_por_nombre_y_por_numero_de_parte():
    # Los tres con 4: van en orden de nombre, y cada uno a la primera parte de las que empatan.
    conteos = {"z.py": 4, "m.py": 4, "a.py": 4, "q.py": 1}

    assert repartir(conteos, 3) == [{"a.py", "q.py"}, {"m.py"}, {"z.py"}]


def test_no_depende_del_orden_en_que_llegan_los_archivos():
    conteos = {f"app{i}/tests/test_{i}.py": (i * 7) % 11 + 1 for i in range(40)}
    al_reves = dict(reversed(list(conteos.items())))

    assert repartir(conteos, 4) == repartir(al_reves, 4)


def test_cada_archivo_va_en_una_sola_parte_y_ninguno_se_pierde():
    conteos = {f"app{i}/tests/test_{i}.py": (i * 7) % 11 + 1 for i in range(40)}

    partes = repartir(conteos, 3)

    assert len(partes) == 3
    assert sum(len(parte) for parte in partes) == 40
    assert set().union(*partes) == set(conteos)
    # Repartidas por número de pruebas: ninguna se aleja de otra más que el archivo más grande.
    cargas = [sum(conteos[archivo] for archivo in parte) for parte in partes]
    assert max(cargas) - min(cargas) <= max(conteos.values())


def test_con_menos_archivos_que_partes_sobran_partes_vacias():
    assert repartir({"b.py": 2, "a.py": 9}, 4) == [{"a.py"}, {"b.py"}, set(), set()]


# El hook de `--parte` (tests/partes.py como plugin), en una suite de juguete: pytester la corre en
# el mismo proceso, sin el plugin de Django (esta suite no toca la base).

_TRES_ARCHIVOS = {
    # a lleva 3 pruebas y b y c una: por archivo, la parte 1 de 2 es a y la 2 es b y c; contadas
    # por prueba, a quedaría partido entre las dos.
    "test_a": "def test_1(): pass\ndef test_2(): pass\ndef test_3(): pass\n",
    "test_b": "def test_b(): pass\n",
    "test_c": "def test_c(): pass\n",
}


def _elegidas(pytester, *opciones):
    corrida = pytester.runpytest(
        "-p",
        "tests.partes",
        "-p",
        "no:django",
        "-p",
        "no:cacheprovider",
        "--collect-only",
        "-q",
        *opciones,
    )
    return corrida, sorted(linea for linea in corrida.outlines if "::" in linea)


def test_sin_la_opcion_quedan_todas(pytester):
    pytester.makepyfile(**_TRES_ARCHIVOS)

    _, elegidas = _elegidas(pytester)

    assert elegidas == [
        "test_a.py::test_1",
        "test_a.py::test_2",
        "test_a.py::test_3",
        "test_b.py::test_b",
        "test_c.py::test_c",
    ]


def test_cada_parte_lleva_archivos_completos_y_lo_demas_sale_como_deselected(pytester):
    pytester.makepyfile(**_TRES_ARCHIVOS)

    corrida_1, parte_1 = _elegidas(pytester, "--parte", "1/2")
    corrida_2, parte_2 = _elegidas(pytester, "--parte", "2/2")

    assert parte_1 == ["test_a.py::test_1", "test_a.py::test_2", "test_a.py::test_3"]
    assert parte_2 == ["test_b.py::test_b", "test_c.py::test_c"]
    corrida_1.stdout.fnmatch_lines(["3/5 tests collected (2 deselected)*"])
    corrida_2.stdout.fnmatch_lines(["2/5 tests collected (3 deselected)*"])


def test_reparte_lo_que_quedo_despues_de_m(pytester):
    pytester.makeini("[pytest]\nmarkers =\n    navegador: en Chromium\n")
    marcada = "import pytest\n@pytest.mark.navegador\ndef test_marcada(): pass\n"
    pytester.makepyfile(
        test_a=marcada + "".join(f"def test_{i}(): pass\n" for i in range(4)),
        test_b=marcada,
        test_c=marcada,
    )

    _, parte_1 = _elegidas(pytester, "-m", "navegador", "--parte", "1/2")
    _, parte_2 = _elegidas(pytester, "-m", "navegador", "--parte", "2/2")

    # Después de -m, cada archivo lleva una: a y c a la parte 1, b a la 2. Repartidos antes de -m,
    # a (5 pruebas) iría solo en la parte 1, y b y c en la 2.
    assert parte_1 == ["test_a.py::test_marcada", "test_c.py::test_marcada"]
    assert parte_2 == ["test_b.py::test_marcada"]


def test_una_parte_fuera_de_1_a_n_es_un_error_de_uso(pytester):
    pytester.makepyfile(**_TRES_ARCHIVOS)

    corrida, _ = _elegidas(pytester, "--parte", "3/2")

    assert corrida.ret == pytest.ExitCode.USAGE_ERROR
    corrida.stderr.fnmatch_lines(["*--parte*«3/2»: K/N lleva K entre 1 y N*"])
