"""El comando `importar_opus`, con SQL Server sustituido por el respaldo sintético."""

from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from presupuesto.opus import sqlserver
from presupuesto.opus.archivo import leer
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    Copia,
    con_copias,
    con_el_peon_dos_veces,
    mano_de_obra_sin_el_peon,
    recursos_con,
)


@pytest.fixture
def respaldo(tmp_path, monkeypatch):
    ruta = tmp_path / "Arboleda sintético.zip"
    ruta.write_bytes(b"no se abre: SQL Server va sustituido")
    leidos = []

    def leer_respaldo(ruta_respaldo, conexion):
        leidos.append(ruta_respaldo)
        return opus_sintetico.tablas()

    monkeypatch.setattr(sqlserver, "leer_respaldo", leer_respaldo)
    monkeypatch.setenv("MSSQL_SA_PASSWORD", "x")
    return ruta


def test_genera_el_archivo_y_resume_lo_que_trae(respaldo, tmp_path):
    salida = tmp_path / "arboleda.json.gz"
    consola = StringIO()

    call_command("importar_opus", str(respaldo), salida=str(salida), stdout=consola)

    presupuesto = leer(salida.read_bytes())
    assert len([r for r in presupuesto.renglones if r.nivel == 2]) == 3
    resumen = consola.getvalue()
    assert "Agrupadores por nivel: 0: 1 · 1: 1 · 2: 3 · 3: 6" in resumen
    assert "Conceptos: 6" in resumen
    assert "Importe de los conceptos: 53,690.40" in resumen
    assert "Explosión de insumos: 53,691.74 (+0.002488 %)" in resumen
    assert "en blanco" not in resumen


_CIMENTACION_1 = "Vivienda vertical › Entrega de Edificio 1 › Cimentación"
_MUROS_2 = "Vivienda vertical › Entrega de Edificio 2 › Muros"


@pytest.mark.parametrize(
    ("donde", "linea"),
    [
        # (agrupador, Indice): «Cimentación» (23) del Edificio 1 y «Muros» (11) del Edificio 2.
        ([(23, 2), (23, 3)], f"Renglones en blanco que no entraron: 2 ({_CIMENTACION_1})"),
        (
            [(11, 2), (23, 2), (23, 3)],
            f"Renglones en blanco que no entraron: 3 (2 en {_CIMENTACION_1}; 1 en {_MUROS_2})",
        ),
    ],
    ids=["un-agrupador", "dos-agrupadores"],
)
def test_el_resumen_dice_cuantos_renglones_en_blanco_no_entraron_y_de_que_agrupador(
    respaldo, tmp_path, monkeypatch, donde, linea
):
    en_blanco = [
        opus_sintetico.concepto_sin_recurso(880000 + n, padre, indice, 4)
        for n, (padre, indice) in enumerate(donde)
    ]
    tablas = opus_sintetico.tablas(renglones=[*opus_sintetico.renglones(), *en_blanco])
    monkeypatch.setattr(sqlserver, "leer_respaldo", lambda ruta, conexion: tablas)
    salida = tmp_path / "arboleda.json.gz"
    consola = StringIO()

    call_command("importar_opus", str(respaldo), salida=str(salida), stdout=consola)

    resumen = consola.getvalue().splitlines()
    assert linea in resumen
    assert "Renglones: 18" in resumen
    assert "Conceptos: 6" in resumen
    assert len(leer(salida.read_bytes()).renglones) == 18


def test_sin_salida_escribe_junto_al_respaldo_con_su_nombre(respaldo):
    call_command("importar_opus", str(respaldo), stdout=StringIO())

    assert (respaldo.parent / "Arboleda sintético.presupuesto.json.gz").exists()


def test_un_respaldo_inconsistente_no_genera_archivo(respaldo, monkeypatch):
    tablas = opus_sintetico.tablas(proyecto={**opus_sintetico.tablas().proyecto, "ImporteTotal": 1})
    monkeypatch.setattr(sqlserver, "leer_respaldo", lambda ruta, conexion: tablas)

    with pytest.raises(CommandError, match="no suma el importe total"):
        call_command("importar_opus", str(respaldo), stdout=StringIO())

    assert list(respaldo.parent.glob("*.json.gz")) == []


def test_el_respaldo_tiene_que_existir(tmp_path):
    with pytest.raises(CommandError, match="No existe"):
        call_command("importar_opus", str(tmp_path / "no-hay.zip"), stdout=StringIO())


# Spec #566, ticket #568: el resumen nombra la mano de obra sin salario base. El sintético trae
# MO-ALB Albañil (201) y MO-PEON Peón (202), la cuadrilla CU-ALB (210, no llega a la explosión) y
# la herramienta menor en porcentaje HE-MEN.
_SIN_SALARIO = "Mano de obra sin salario base en Opus:"


def _importar_con(respaldo, tmp_path, monkeypatch, mano_de_obra, **cambios):
    tablas = opus_sintetico.tablas(mano_de_obra=mano_de_obra, **cambios)
    monkeypatch.setattr(sqlserver, "leer_respaldo", lambda ruta, conexion: tablas)
    salida = tmp_path / "arboleda.json.gz"
    consola = StringIO()
    call_command("importar_opus", str(respaldo), salida=str(salida), stdout=consola)
    return consola.getvalue().splitlines(), leer(salida.read_bytes())


def _linea_sin_salario(resumen):
    (linea,) = [renglon for renglon in resumen if renglon.startswith(_SIN_SALARIO)]
    return linea


def test_el_resumen_nombra_la_categoria_sin_salario_y_el_archivo_se_escribe(
    respaldo, tmp_path, monkeypatch
):
    resumen, presupuesto = _importar_con(
        respaldo, tmp_path, monkeypatch, mano_de_obra_sin_el_peon()
    )

    linea = _linea_sin_salario(resumen)
    assert linea.startswith(f"{_SIN_SALARIO} 1 (MO-PEON Peón). El respaldo no se rechaza")
    assert "toda la obra se comparará a salario real en Pagado contra ganado." in linea
    assert "la nómina" not in linea  # a secas es la fiscal (CONTEXT.md)
    assert "Captura su salario en Opus y genera el archivo otra vez." in linea
    assert "Albañil" not in linea
    assert presupuesto.recursos[202].salario_base is None
    assert presupuesto.recursos[201].salario_base == Decimal("369.14")


def test_con_la_tabla_de_salarios_vacia_nombra_las_dos_categorias_y_nada_mas(
    respaldo, tmp_path, monkeypatch
):
    # La herramienta menor va de tipo 2, como mano de obra: en porcentaje, no es una categoría.
    herramienta_de_tipo_2 = recursos_con("HE-MEN", TipoRecurso=2)

    resumen, _ = _importar_con(respaldo, tmp_path, monkeypatch, [], recursos=herramienta_de_tipo_2)

    linea = _linea_sin_salario(resumen)
    assert linea.startswith(f"{_SIN_SALARIO} 2 (MO-ALB Albañil; MO-PEON Peón). ")
    assert "Captura sus salarios en Opus" in linea
    assert "CU-ALB" not in linea
    assert "Cuadrilla" not in linea
    assert "HE-MEN" not in linea


def test_de_dos_recursos_con_la_misma_clave_cuenta_el_primero_como_al_publicar(
    respaldo, tmp_path, monkeypatch
):
    # El primero (202) trae salario y el segundo no: se guardará con salario, no se avisa.
    con_el_primero, presupuesto = _importar_con(
        respaldo, tmp_path, monkeypatch, **con_el_peon_dos_veces(None)
    )
    # Al revés: el primero no lo trae; se avisa, una sola vez.
    sin_el_primero, _ = _importar_con(
        respaldo, tmp_path, monkeypatch, **con_el_peon_dos_veces(("218.45", "1.37332"), peon=None)
    )

    assert not [renglon for renglon in con_el_primero if renglon.startswith(_SIN_SALARIO)]
    assert presupuesto.recursos[203].salario_base is None  # el segundo sí va sin salario
    assert _linea_sin_salario(sin_el_primero).startswith(f"{_SIN_SALARIO} 1 (MO-PEON Peón). ")


def test_una_categoria_con_salario_base_y_sin_fsr_tambien_se_nombra(
    respaldo, tmp_path, monkeypatch
):
    """Publicar guarda el salario solo con los dos datos (ticket #568: «sin salario base o sin
    FSR»)."""
    mano_de_obra = [
        {**m, "FactorDeSalarioReal": None} if m["RecursoId"] == 202 else m
        for m in opus_sintetico.mano_de_obra()
    ]

    resumen, presupuesto = _importar_con(respaldo, tmp_path, monkeypatch, mano_de_obra)

    assert _linea_sin_salario(resumen).startswith(f"{_SIN_SALARIO} 1 (MO-PEON Peón). ")
    # Control: el salario base del peón sí viene, y el albañil, con los dos, no se nombra.
    assert presupuesto.recursos[202].salario_base == Decimal("218.45")
    assert presupuesto.recursos[202].fsr is None


def test_con_todos_los_salarios_el_resumen_no_habla_de_salarios(respaldo, tmp_path, monkeypatch):
    resumen, _ = _importar_con(respaldo, tmp_path, monkeypatch, opus_sintetico.mano_de_obra())

    assert not [renglon for renglon in resumen if "salario base" in renglon]
    # Control: el resumen sí salió.
    assert any(r.startswith("Recursos alcanzables: ") for r in resumen)
    assert any(r.startswith("Explosión de insumos: 53,691.74") for r in resumen)


# Spec #725, ticket #726: el resumen avisa de la mano de obra con más de un salario base para la
# misma clave, y el archivo se escribe igual. El peón dos veces: la copia 203 a $240.00 × 1.25.
_VARIOS = "Mano de obra con más de un salario base para la misma clave:"
_VARIOS_RESTO = (
    "El respaldo no se rechaza: en la obra cada clave es un solo insumo y todos sus jornales se "
    "leerán al salario base con que se publica. Deja una sola clave por categoría en Opus, o el "
    "mismo salario base en sus copias, y genera el archivo otra vez."
)


def test_el_resumen_avisa_del_peon_con_dos_salarios_base_y_el_archivo_se_escribe(
    respaldo, tmp_path, monkeypatch
):
    resumen, presupuesto = _importar_con(respaldo, tmp_path, monkeypatch, **con_el_peon_dos_veces())

    assert (
        f"{_VARIOS} 1 (MO-PEON Peón, $218.45 y $240.00, se publicará con $218.45). {_VARIOS_RESTO}"
        in resumen
    )
    assert presupuesto.recursos[202].salario_base == Decimal("218.45")
    assert presupuesto.recursos[203].salario_base == Decimal("240.00")


def test_el_resumen_nombra_cada_categoria_con_dos_salarios_base_en_orden_de_clave(
    respaldo, tmp_path, monkeypatch
):
    # El albañil también dos veces: la copia 205 a $400.00 × 1.25.
    tablas = con_copias(Copia(203, 202, ("240.00", "1.25")), Copia(205, 201, ("400.00", "1.25")))

    resumen, _ = _importar_con(respaldo, tmp_path, monkeypatch, **tablas)

    assert (
        f"{_VARIOS} 2 (MO-ALB Albañil, $369.14 y $400.00, se publicará con $369.14; MO-PEON Peón, "
        f"$218.45 y $240.00, se publicará con $218.45). {_VARIOS_RESTO}"
    ) in resumen


def test_con_el_mismo_salario_base_en_las_copias_no_avisa(respaldo, tmp_path, monkeypatch):
    resumen, _ = _importar_con(
        respaldo, tmp_path, monkeypatch, **con_el_peon_dos_veces(("218.45", "1.37332"))
    )

    assert not [renglon for renglon in resumen if "más de un salario base" in renglon]
    # Control: el resumen sí salió.
    assert any(r.startswith("Recursos alcanzables: ") for r in resumen)


def test_sin_salario_la_primera_copia_solo_sale_la_linea_de_hoy(respaldo, tmp_path, monkeypatch):
    resumen, _ = _importar_con(
        respaldo, tmp_path, monkeypatch, **con_el_peon_dos_veces(("240.00", "1.25"), peon=None)
    )

    assert _linea_sin_salario(resumen).startswith(f"{_SIN_SALARIO} 1 (MO-PEON Peón). ")
    assert not [renglon for renglon in resumen if "más de un salario base" in renglon]
