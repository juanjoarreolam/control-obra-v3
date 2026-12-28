"""El script que mide pantallas (`scripts/medir_pantallas.py`), corrido contra la obra sintética:
una fila por pantalla y por guardado, con los mismos árboles y lecturas que las pruebas de los
conteos de cada hoja (`avance/tests/test_conteos_de_la_hoja.py`,
`programa/tests/test_conteos_de_la_hoja.py`), y la base como estaba."""

import datetime
import importlib.util
import itertools
import os
import re
import subprocess
import sys
import types
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from avance import capturas
from avance.models import CapturaDeAvance
from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from cuentas.models import Usuario
from obras.tests.utiles import crear_maistro
from presupuesto.models import Lote, PartidaDeControl
from presupuesto.tests.utiles import unica_cimentacion_fuera_de_los_lotes
from programa import actividades
from programa.models import ActividadProgramada
from programa.tests.en_el_tiempo import DEL_12, HOY, el_dia, programada_antes
from tests.elementos import elemento
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / "scripts" / "medir_pantallas.py"


def _script():
    spec = importlib.util.spec_from_file_location("medir_pantallas", SCRIPT)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _lo_guardado(presupuesto) -> tuple:
    return (
        sorted(CapturaDeAvance.objects.values_list("pk", "paso")),
        sorted(ActividadProgramada.objects.values_list("pk", "semana", "paso")),
        sorted(
            PartidaDeControl.objects.filter(presupuesto=presupuesto).values_list(
                "pk", "etiqueta", "nombre_corto", "lote"
            )
        ),
    )


def _filas_de_la_tabla(salida: str) -> dict[str, list[str]]:
    """{pantalla: sus celdas} de cada renglón de la tabla, sin el encabezado."""
    renglones = [r for r in salida.splitlines() if r.startswith("| ")][1:]
    celdas = ([c.strip() for c in re.split(r"(?<!\\)\|", r)[1:-1]] for r in renglones)
    return {de_la_fila[0]: de_la_fila[1:] for de_la_fila in celdas}


def test_mide_cada_pantalla_y_cada_guardado_y_deja_la_base_como_estaba(
    capsys, time_machine, archivos_en_memoria
):
    el_dia(time_machine, HOY)
    g = arboleda()
    muros = g.muros(1)
    el_maistro(g.obra)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_12, 50)
    lote, presupuesto = muros.lote_id, g.presupuesto.pk
    avance = reverse("avance:lote", args=[presupuesto, lote])
    programa = reverse("programa:lote", args=[presupuesto, lote])
    no_existe = reverse("avance:lote", args=[presupuesto, 999_999])
    antes = _lo_guardado(g.presupuesto)
    assert Usuario.objects.filter(username="control").exists()

    salida = _correr(
        capsys,
        "--usuario",
        "control",
        "--corridas",
        "2",
        "--sin-jit",
        "--ruta",
        avance,
        "--ruta",
        no_existe,
        "--ruta",
        programa,
        "--captura",
        str(lote),
        "--programa",
        str(lote),
        "--rama",
        str(presupuesto),
    )

    assert _lo_guardado(g.presupuesto) == antes
    filas = _filas_de_la_tabla(salida)
    assert list(filas) == [
        avance,
        no_existe,
        programa,
        f"Guardar una captura desde la hoja de avance del lote {lote}",
        f"Guardar la hoja del programa del lote {lote}",
        f"Guardar partidas en la rama modelo del presupuesto {presupuesto}",
    ]
    assert filas[no_existe][0] == "sin datos: no se midió"
    medidas = {pantalla: celdas for pantalla, celdas in filas.items() if pantalla != no_existe}
    for celdas in medidas.values():
        corridas, mediana, consultas, en_la_base = celdas[:4]
        assert corridas == "2"
        assert int(consultas) > 0
        assert float(mediana) > 0
        assert float(en_la_base) <= float(mediana)
    # Árboles y lecturas de todas las partidas vigentes: las de las pruebas de cada hoja y, del
    # guardado de la rama modelo, las de `test_partidas_de_control_una_lectura.py`. Ese guardado
    # decía 1 antes de #601; con el contador por lo que se trae decía 3: `vigente.partidas` al
    # preguntar quién manda, y las réplicas de las partidas de la rama al etiquetar y al nombrar
    # (`partidas._con_sus_replicas`), que en un prototipo son todas las del presupuesto. Desde
    # #706 dice 1: una lectura con el presupuesto ya bloqueado, que comparten todos. Abrir la
    # hoja de avance decía (1, 3) antes de #602, que acotó a su lote los pesos del % físico, y
    # (0, 1) antes de #605, que acotó a su lote las pendientes de la hoja y de su captura. Abrir
    # y guardar la hoja del programa decían (0, 1) antes de #606, que hizo lo mismo en programa.
    arboles_y_lecturas = [tuple(map(int, celdas[4:6])) for celdas in medidas.values()]
    assert arboles_y_lecturas == [(0, 0), (0, 0), (0, 0), (0, 0), (0, 1)]
    assert "JIT apagado" in salida


def _correr(capsys, *argumentos) -> str:
    assert _script().main(list(argumentos)) == 0
    return capsys.readouterr().out


def test_una_ruta_que_no_abre_no_cambia_las_demas_filas(capsys, archivos_en_memoria):
    g = arboleda()
    avance = reverse("avance:lote", args=[g.presupuesto.pk, g.muros(1).lote_id])
    no_existe = reverse("avance:lote", args=[g.presupuesto.pk, 999_999])

    sola = _filas_de_la_tabla(_correr(capsys, "--usuario", "residente", "--ruta", avance))
    con_otra = _filas_de_la_tabla(
        _correr(capsys, "--usuario", "residente", "--ruta", no_existe, "--ruta", avance)
    )

    assert con_otra[no_existe][0] == "sin datos: no se midió"

    # Lo que no depende del reloj: corridas, consultas, árboles, lecturas y las repetidas.
    def sin_tiempos(celdas):
        return [celdas[0], celdas[2], *celdas[4:]]

    assert sin_tiempos(con_otra[avance]) == sin_tiempos(sola[avance])
    assert sin_tiempos(sola[avance])[2:4] == ["0", "0"]


def test_la_ultima_columna_dice_los_kb_de_la_pagina(capsys, client, archivos_en_memoria):
    """Lo que pesa lo que contesta, sin comprimir: la hoja de un lote y el inicio, que pesan
    distinto."""
    g = arboleda()
    hoja = reverse("avance:lote", args=[g.presupuesto.pk, g.muros(1).lote_id])
    inicio = reverse("inicio")
    client.force_login(g.residente)
    pesan = {ruta: f"{len(client.get(ruta).content) / 1024:.1f}" for ruta in (hoja, inicio)}

    salida = _correr(
        capsys, "--usuario", "residente", "--corridas", "2", "--ruta", hoja, "--ruta", inicio
    )

    (encabezado,) = [r for r in salida.splitlines() if r.startswith("| Pantalla")]
    assert encabezado.endswith("| KB |")
    assert {ruta: celdas[-1] for ruta, celdas in _filas_de_la_tabla(salida).items()} == pesan
    assert pesan[hoja] != pesan[inicio]


def test_un_lote_sin_partidas_que_se_capturen_no_se_mide(capsys, archivos_en_memoria):
    g = arboleda(con_partidas=False)
    lote = Lote.objects.get(
        renglon__presupuesto=g.presupuesto, renglon__descripcion="Entrega de Edificio 1"
    )
    hoja = reverse("avance:lote", args=[g.presupuesto.pk, lote.pk])

    filas = _filas_de_la_tabla(
        _correr(capsys, "--usuario", "residente", "--captura", str(lote.pk), "--ruta", hoja)
    )

    captura = f"Guardar una captura desde la hoja de avance del lote {lote.pk}"
    assert filas[captura] == ["sin datos: no se midió", "", "", "", "", "", "", ""]
    # Control: la hoja de ese lote abre y se mide; lo que falta es qué capturar.
    assert filas[hoja][0] == str(_script().CORRIDAS)


def _captura(lote) -> str:
    return f"Guardar una captura desde la hoja de avance del lote {lote}"


def _con_los_datos_anotados(monkeypatch, script) -> list[dict]:
    """Lo que manda cada captura que arma el script, en su orden."""
    armados = []
    original = script._captura

    def anotada(*argumentos):
        peticion = original(*argumentos)
        armados.append(peticion.datos)
        return peticion

    monkeypatch.setattr(script, "_captura", anotada)
    return armados


@pytest.mark.parametrize(("llevaba", "sube_a"), [(75, "100"), (63, "75")])
def test_la_captura_sube_la_primera_partida_con_una_foto_y_el_maistro_que_propone_la_hoja(
    capsys, monkeypatch, archivos_en_memoria, llevaba, sube_a
):
    """63 no es un paso: sube al de arriba, 75, sin error."""
    g = arboleda()
    crear_maistro(g.obra, nombre="Abel Ruiz")  # la primera opción, que la hoja no propone
    pedro = crear_maistro(g.obra, nombre="Pedro Soto")
    cimentacion, muros = g.cimentacion(1), g.muros(1)  # la primera de la hoja de su lote y la otra
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [cimentacion], llevaba, maistro=pedro
    )
    lote = cimentacion.lote_id
    script = _script()
    armados = _con_los_datos_anotados(monkeypatch, script)

    assert script.main(["--usuario", "residente", "--corridas", "2", "--captura", str(lote)]) == 0

    assert _filas_de_la_tabla(capsys.readouterr().out)[_captura(lote)][0] == "2"
    (datos,) = armados
    escritos = {
        campo: valor
        for campo, valor in datos.items()
        if campo.startswith(("porcentaje-", "cantidad-")) and valor
    }
    assert escritos == {f"porcentaje-{cimentacion.pk}": sube_a}
    assert len(datos["foto"]) == 1
    assert datos["maistro"] == str(pedro.pk)
    # El paso que tenía cada renglón al abrir la hoja, para que no se rechace por cambiar.
    assert (datos[f"tenia-{cimentacion.pk}"], datos[f"tenia-{muros.pk}"]) == (str(llevaba), "0")
    # Nada queda escrito.
    assert capturas.pasos([cimentacion])[(cimentacion.pk, lote)] == llevaba


def test_un_lote_con_todo_al_100_no_mide_su_captura_y_las_demas_se_miden(
    capsys, archivos_en_memoria
):
    g = arboleda()
    capturar_con_foto(
        archivos_en_memoria,
        g.residente,
        g.obra,
        [g.cimentacion(1), g.muros(1)],
        100,
        maistro=el_maistro(g.obra),
    )
    al_100, otro = g.muros(1).lote_id, g.muros(2).lote_id
    hoja = reverse("avance:lote", args=[g.presupuesto.pk, al_100])

    filas = _filas_de_la_tabla(
        _correr(
            capsys,
            "--usuario",
            "residente",
            "--corridas",
            "2",
            "--captura",
            str(al_100),
            "--captura",
            str(otro),
            "--ruta",
            hoja,
        )
    )

    assert filas[_captura(al_100)] == ["sin datos: no se midió", "", "", "", "", "", "", ""]
    # Control: la captura del otro lote y la hoja del que está al 100 sí se miden.
    assert filas[_captura(otro)][0] == "2"
    assert filas[hoja][0] == "2"


def _varios_lotes(presupuesto) -> str:
    return f"Programar en los lotes marcados del presupuesto {presupuesto}"


def test_mide_programar_en_los_lotes_marcados_y_deja_la_base_como_estaba(
    capsys, time_machine, archivos_en_memoria
):
    """Cada posición que se programa, al 100 %, en todos los lotes y en la última semana editable
    (spec #716, ticket #717)."""
    el_dia(time_machine, HOY)
    g = arboleda()
    antes = _lo_guardado(g.presupuesto)

    salida = _correr(
        capsys, "--usuario", "control", "--corridas", "2", "--varios-lotes", str(g.presupuesto.pk)
    )

    assert _lo_guardado(g.presupuesto) == antes
    filas = _filas_de_la_tabla(salida)
    assert list(filas) == [_varios_lotes(g.presupuesto.pk)]
    corridas, mediana, consultas, en_la_base = filas[_varios_lotes(g.presupuesto.pk)][:4]
    assert corridas == "2"
    assert int(consultas) > 0
    assert float(mediana) > 0
    assert float(en_la_base) <= float(mediana)


def _lo_que_guarda_cada_corrida(monkeypatch) -> list[list[tuple]]:
    """Lo que guarda cada petición que el script manda, antes de que su punto de guardado se
    deshaga: de cada actividad creada o cambiada, su partida, su lote, su semana y su paso."""
    cada_corrida = []
    guardar = actividades.guardar

    def y_anotarlo(*args, **kwargs):
        guardado = guardar(*args, **kwargs)
        cada_corrida.append(
            sorted((a.partida_id, a.lote_id, a.semana, a.paso) for a in guardado.guardadas)
        )
        return guardado

    monkeypatch.setattr(actividades, "guardar", y_anotarlo)
    return cada_corrida


def test_lo_que_mide_programar_en_los_lotes_marcados_es_cada_posicion_al_100_en_todos_sus_lotes(
    capsys, time_machine, monkeypatch, archivos_en_memoria
):
    """Muros y Cimentación, cada una en los tres lotes de Arboleda: las 6 actividades al 100 % la
    semana del 16/11/2026, la última editable (hoy es el martes 20/10/2026), en cada petición: la
    que no cuenta y las dos corridas. Con un lote, una posición, otro paso u otra semana serían
    otras, y un «Ya estaba así» no guardaría ninguna."""
    el_dia(time_machine, HOY)
    g = arboleda()
    cada_corrida = _lo_que_guarda_cada_corrida(monkeypatch)

    _correr(
        capsys, "--usuario", "control", "--corridas", "2", "--varios-lotes", str(g.presupuesto.pk)
    )

    partidas = [g.muros(n) for n in (1, 2, 3)] + [g.cimentacion(n) for n in (1, 2, 3)]
    del_16 = datetime.date(2026, 11, 16)
    assert cada_corrida == [sorted((p.pk, p.lote_id, del_16, 100) for p in partidas)] * 3


def _lo_que_manda_cada_corrida(monkeypatch) -> list[tuple[str, dict]]:
    """La ruta y los datos de cada POST que el script manda."""
    cada_corrida = []
    post = Client.post

    def y_anotarlo(cliente, ruta, datos=None, *args, **kwargs):
        cada_corrida.append((ruta, datos))
        return post(cliente, ruta, datos, *args, **kwargs)

    monkeypatch.setattr(Client, "post", y_anotarlo)
    return cada_corrida


def test_programar_en_los_lotes_marcados_manda_lo_que_la_pantalla_ofrece(
    capsys, time_machine, monkeypatch, client, archivos_en_memoria
):
    """Sin réplicas, la Cimentación del Edificio 1 queda arriba de los lotes: su posición no tiene
    lote que programar y la pantalla no la ofrece, así que el script tampoco la manda. Lo que
    manda sale de lo que la pantalla ofrece: cada posición al paso más alto, todos los lotes y la
    última semana."""
    el_dia(time_machine, HOY)
    g = arboleda()
    control = Usuario.objects.get(username="control")
    unica = unica_cimentacion_fuera_de_los_lotes(g.obra, control)
    en_masa = reverse("programa:en_masa", args=[g.presupuesto.pk])
    client.force_login(control)
    formulario = elemento(client.get(en_masa).text, "[data-programar]")
    cada_corrida = _lo_que_manda_cada_corrida(monkeypatch)

    _correr(
        capsys, "--usuario", "control", "--corridas", "2", "--varios-lotes", str(g.presupuesto.pk)
    )

    ofrecidas = sorted(set(re.findall(r'name="(paso-\d+)"', formulario)))
    pasos = re.findall(r'name="paso-\d+" value="(\d+)"', formulario)
    lotes = sorted(set(re.findall(r'name="lote" value="(\d+)"', formulario)))
    semanas = re.findall(r'name="semana" value="([\d-]+)"', formulario)
    # Control: la pantalla ofrece Muros, en sus tres lotes, y no la Cimentación.
    assert ofrecidas == [f"paso-{g.muros(1).pk}"]
    assert f"paso-{unica.pk}" not in formulario
    assert len(lotes) == 3
    assert len(cada_corrida) == 3
    for ruta, datos in cada_corrida:
        assert ruta == en_masa
        assert sorted(c for c in datos if c.startswith("paso-")) == ofrecidas
        assert [datos[c] for c in ofrecidas] == [max(pasos, key=int)]
        assert sorted(datos["lote"]) == lotes
        assert datos["semana"] == semanas[-1]


def test_programar_en_los_lotes_de_un_presupuesto_que_no_existe_no_se_mide(
    capsys, time_machine, archivos_en_memoria
):
    el_dia(time_machine, HOY)
    g = arboleda()
    avance = reverse("avance:lote", args=[g.presupuesto.pk, g.muros(1).lote_id])

    filas = _filas_de_la_tabla(
        _correr(capsys, "--usuario", "control", "--varios-lotes", "999999", "--ruta", avance)
    )

    assert filas[_varios_lotes(999_999)] == ["sin datos: no se midió", "", "", "", "", "", "", ""]
    # Control: la ruta de la misma corrida sí se mide.
    assert filas[avance][0] == str(_script().CORRIDAS)


def test_programar_en_los_lotes_de_un_presupuesto_sin_lotes_no_se_mide(
    capsys, time_machine, archivos_en_memoria
):
    """Sin nivel de lotificación, «Programar en varios lotes» no abre: no hay con qué, y no es un
    error. Control: el mismo guardado con lotes, en la misma corrida, sí se mide."""
    el_dia(time_machine, HOY)
    sin_lotes = arboleda(obra="Sin lotes", sufijo="-sin-lotes", nivel_de_lotificacion=None)
    con_lotes = arboleda()

    filas = _filas_de_la_tabla(
        _correr(
            capsys,
            "--usuario",
            "control",
            "--corridas",
            "2",
            "--varios-lotes",
            str(sin_lotes.presupuesto.pk),
            "--varios-lotes",
            str(con_lotes.presupuesto.pk),
        )
    )

    assert filas[_varios_lotes(sin_lotes.presupuesto.pk)] == [
        "sin datos: no se midió",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
    ]
    assert filas[_varios_lotes(con_lotes.presupuesto.pk)][0] == "2"


def test_un_error_al_medir_sale_en_su_fila_y_las_demas_se_miden(
    capsys, monkeypatch, archivos_en_memoria
):
    """Un error de programación no pasa por falta de datos."""
    g = arboleda()
    lote = g.muros(1).lote_id
    hoja = reverse("avance:lote", args=[g.presupuesto.pk, lote])
    script = _script()

    def truena(*_):
        raise AttributeError("no hay tal cosa")

    monkeypatch.setattr(script, "_captura", truena)
    assert script.main(["--usuario", "residente", "--captura", str(lote), "--ruta", hoja]) == 0
    filas = _filas_de_la_tabla(capsys.readouterr().out)

    captura = f"Guardar una captura desde la hoja de avance del lote {lote}"
    assert filas[captura][0] == "sin datos: no se midió (AttributeError: no hay tal cosa)"
    assert filas[hoja][0] == str(script.CORRIDAS)


def test_el_tiempo_en_la_base_es_la_suma_de_lo_que_tarda_cada_consulta(
    monkeypatch, archivos_en_memoria
):
    """Con un reloj que avanza una décima de milisegundo cada vez que se le pregunta, cada
    consulta tarda eso: el tiempo que anota Django, redondeado al milisegundo, daría otra cifra."""
    g = arboleda()
    script = _script()
    reloj = itertools.count()
    de_mentira = types.SimpleNamespace(perf_counter=lambda: next(reloj) / 10_000)
    monkeypatch.setattr(script, "time", de_mentira)  # solo el reloj del script

    (fila,) = script.medir(
        g.residente,
        rutas=[reverse("avance:lote", args=[g.presupuesto.pk, g.muros(1).lote_id])],
        corridas=2,
    )

    assert fila.consultas > 10
    assert fila.en_la_base_ms == pytest.approx(fila.consultas * 0.1)
    # La petición: sus dos lecturas del reloj y las dos de cada consulta.
    assert fila.mediana_ms == pytest.approx(fila.consultas * 0.2 + 0.1)


def test_mide_como_dice_su_docstring_con_el_allowed_hosts_de_omision(
    capsys, settings, archivos_en_memoria
):
    """El de `config.settings`, sin el `testserver` que pytest le suma y una corrida a mano no."""
    settings.ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
    g = arboleda()
    hoja = reverse("avance:lote", args=[g.presupuesto.pk, g.muros(1).lote_id])

    salida = _correr(capsys, "--usuario", "residente", "--corridas", "1", "--ruta", hoja)

    assert _filas_de_la_tabla(salida)[hoja][0] == "1"


def test_contra_una_base_que_no_es_local_no_mide_nada():
    entorno = {**os.environ, "POSTGRES_HOST": "db.invalid", "PYTHONIOENCODING": "utf-8"}

    corrida = subprocess.run(
        [sys.executable, str(SCRIPT), "--usuario", "control", "--ruta", "/"],
        cwd=RAIZ,
        env=entorno,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )

    assert corrida.returncode == 1
    assert "La base del .env no es local (POSTGRES_HOST=db.invalid): no mido nada." in (
        corrida.stderr
    )
    assert "| Pantalla" not in corrida.stdout
    assert "Traceback" not in corrida.stderr


def test_una_base_local_si_se_mide():
    script = _script()
    assert script.no_es_local({"HOST": "127.0.0.1"}, "no mido nada") == ""
    assert script.no_es_local({"HOST": "localhost"}, "no mido nada") == ""
    assert "no es local" in script.no_es_local({"HOST": "servidor.render.com"}, "no mido nada")
