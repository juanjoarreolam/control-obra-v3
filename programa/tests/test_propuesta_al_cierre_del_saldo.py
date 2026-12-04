"""La requisición propuesta generada antes del cierre del saldo inicial de avance se marca al
cerrarlo (spec #792, E8): sin enviar, su revisión parte, en los pares que el saldo trajo, del paso
con que se cerró, no del avance guardado al generarla, y lo dice con su propio aviso.

El caso base: Arboleda (`compras.tests.utiles.arboleda`) como obra en curso, con fecha de corte el
lunes 02/11/2026. El martes 27/10/2026 el residente programó a 100 % en la semana del 16/11 Muros
del Edificio 1, Cimentación del Edificio 1 y Muros del Edificio 2, sin semanas anteriores, y generó
la propuesta de esa semana: la necesidad de cemento que guardó es de 4 bultos por Muros del
Edificio 1, 61.20204 por Cimentación del Edificio 1 y 4 por Muros del Edificio 2. El miércoles
28/10 control de obra abrió el saldo y guardó Muros del Edificio 1 en 75 % y Cimentación del
Edificio 1 en 25 %; Muros del Edificio 2 no se guardó. Lo cerró el martes 10/11/2026. La propuesta
sigue sin enviar. Las horas son de la obra (UTC-6)."""

import datetime
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from avance import capturas, saldo_inicial
from avance.models import SaldoInicialDeAvance
from avance.tests.utiles import el_maistro
from compras import propuestas as de_compras
from compras import requisiciones
from compras.models import Requisicion
from compras.tests.utiles import Arboleda, arboleda
from programa import actividades, propuestas, semanas
from programa.reglas import Cambio
from tests.a_la_hora import a_las
from tests.consultas import anotar_consultas
from tests.elementos import elemento, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

MARTES_27 = datetime.date(2026, 10, 27)
MIERCOLES_28 = datetime.date(2026, 10, 28)
JUEVES_5 = datetime.date(2026, 11, 5)
FECHA_DE_CORTE = datetime.date(2026, 11, 2)
MARTES_10 = datetime.date(2026, 11, 10)
MIERCOLES_11 = datetime.date(2026, 11, 11)
DEL_9 = datetime.date(2026, 11, 9)
DEL_16 = datetime.date(2026, 11, 16)
AVISO_DEL_CIERRE = (
    "Control de obra cerró el saldo inicial de avance después de generarla: los renglones "
    "marcados piden ahora otra cantidad."
)
AVISO_DEL_PROGRAMA = (
    "El programa de esta semana cambió desde que se generó la propuesta: los renglones marcados "
    "piden ahora otra cantidad."
)


def _programar(g: Arboleda, semana: datetime.date, *pasos) -> None:
    """Guarda cada (partida, paso) en su lote de hoy, en la `semana`."""
    cambios = [Cambio(partida, partida.lote, semana, paso) for partida, paso in pasos]
    actividades.guardar(g.residente, g.obra, cambios)


def _generar(g: Arboleda, **opciones) -> Requisicion:
    return propuestas.generar(g.obra, semanas.de(g.obra, DEL_16), **opciones)


@dataclass
class Caso:
    g: Arboleda
    control: object
    propuesta: Requisicion | None = None


@pytest.fixture
def programada(time_machine) -> Caso:
    """El martes 27/10, Arboleda en curso con las tres programadas a 100 % en la del 16/11."""
    a_las(time_machine, MARTES_27)
    g = arboleda()
    g.obra.fecha_de_corte = FECHA_DE_CORTE
    g.obra.save(update_fields=["fecha_de_corte"])
    _programar(g, DEL_16, (g.muros(1), 100), (g.cimentacion(1), 100), (g.muros(2), 100))
    return Caso(g, get_user_model().objects.get(username="control"))


@pytest.fixture
def generada(programada) -> Caso:
    """El caso base hasta la propuesta del 27/10."""
    programada.propuesta = _generar(programada.g)
    return programada


def _abrir(caso: Caso, time_machine, *pasos) -> None:
    """El miércoles 28/10 control de obra abre el saldo y guarda cada (partida, paso)."""
    a_las(time_machine, MIERCOLES_28)
    saldo_inicial.abrir(caso.control, caso.g.obra)
    for partida, paso in pasos:
        saldo_inicial.guardar(caso.g.presupuesto, partida.lote, {partida: paso})


def _cerrar(
    caso: Caso, time_machine, hora: int = 10, minuto: int = 0, *, dia: datetime.date = MARTES_10
) -> None:
    a_las(time_machine, dia, hora, minuto)
    saldo_inicial.cerrar(caso.control, caso.g.obra)


@pytest.fixture
def cerrado(generada, time_machine) -> Caso:
    """El caso base: el saldo abierto el 28/10 con Muros del Edificio 1 en 75 % y Cimentación del
    Edificio 1 en 25 %, cerrado el martes 10/11 a las 10:00; ese día sigue."""
    g = generada.g
    _abrir(generada, time_machine, (g.muros(1), 75), (g.cimentacion(1), 25))
    _cerrar(generada, time_machine)
    return generada


def _de(propuesta: Requisicion, *partidas) -> frozenset[int]:
    """Los pk de los renglones de la propuesta cargados a esas partidas."""
    return frozenset(propuesta.renglones.filter(partida__in=partidas).values_list("pk", flat=True))


def _cemento_guardado(propuesta: Requisicion, g: Arboleda) -> dict[str, D]:
    """La necesidad de cemento que guardó la propuesta al generarse, por partida."""
    guardada = de_compras.necesidades_al_generar(propuesta)
    cemento = g.insumo("MAT-CEM").pk
    nombres = {
        g.muros(1).pk: "Muros 1",
        g.cimentacion(1).pk: "Cimentación 1",
        g.muros(2).pk: "Muros 2",
    }
    return {
        nombres[partida]: cantidad
        for (insumo, partida), cantidad in guardada.items()
        if insumo == cemento
    }


# La propuesta generada antes del cierre marca lo que el saldo cambió.


def test_al_cerrar_el_saldo_marca_los_renglones_de_las_partidas_que_trajo(cerrado):
    g, propuesta = cerrado.g, cerrado.propuesta
    assert _cemento_guardado(propuesta, g) == {
        "Muros 1": D("4"),
        "Cimentación 1": D("61.20204"),
        "Muros 2": D("4"),
    }

    revision = de_compras.revision(propuesta)

    assert revision.cierre is True
    assert revision.renglones == _de(propuesta, g.muros(1), g.cimentacion(1))
    assert _de(propuesta, g.muros(2))  # control: Muros del Edificio 2 sí tiene renglones
    assert revision.cambio is False  # no es cambio del programa


def _requisicion(client, quien, propuesta: Requisicion, **en) -> str:
    """La pantalla de la requisición; `en`: su `insumo` y su `lote` (pk), donde salen sus
    renglones."""
    client.force_login(quien)
    url = reverse("compras:requisicion", args=[propuesta.pk])
    if en:
        url += "?" + "&".join(f"{clave}={valor}" for clave, valor in en.items())
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    return respuesta.text


def _suministros(g: Arboleda) -> str:
    return reverse("programa:suministros", args=[g.obra.pk]) + f"?semana={DEL_16.isoformat()}"


def _marcado(client, g: Arboleda, propuesta: Requisicion, partida) -> bool:
    """¿Sale marcado el renglón de cemento de la partida, en su lote?"""
    renglon = propuesta.renglones.get(insumo__clave="MAT-CEM", partida=partida)
    html = _requisicion(
        client, g.residente, propuesta, insumo=renglon.insumo_id, lote=partida.lote_id
    )
    fila = elemento(elemento(html, "[data-partidas]"), f"#renglon-{renglon.pk}")
    return "renglon--marcado" in fila.split(">", 1)[0]


def test_el_10_11_la_propuesta_dice_el_aviso_del_cierre_y_no_el_del_programa(client, cerrado):
    g, propuesta = cerrado.g, cerrado.propuesta

    html = _requisicion(client, g.residente, propuesta)

    aviso = elemento(html, "[data-aviso-del-cierre]")
    assert texto(aviso) == f"{AVISO_DEL_CIERRE} Generarla de nuevo descarta sus ediciones."
    assert f'href="{_suministros(g)}"' in aviso
    assert "data-aviso-del-programa" not in html
    assert "El programa de esta semana cambió" not in html
    assert _marcado(client, g, propuesta, g.muros(1))
    assert _marcado(client, g, propuesta, g.cimentacion(1))
    assert not _marcado(client, g, propuesta, g.muros(2))


def test_con_la_semana_anterior_programada_parte_del_mayor_entre_ella_y_el_saldo(
    programada, time_machine
):
    """Muros del Edificio 1 también a 50 % en la del 09/11: la propuesta guardó 2 bultos, de 50 a
    100; al cierre parte de 75, el mayor entre la semana anterior y el saldo, y pide 1."""
    g = programada.g
    _programar(g, DEL_9, (g.muros(1), 50))
    programada.propuesta = propuesta = _generar(g)
    assert _cemento_guardado(propuesta, g)["Muros 1"] == D("2")
    _abrir(programada, time_machine, (g.muros(1), 75), (g.cimentacion(1), 25))
    _cerrar(programada, time_machine)

    revision = de_compras.revision(propuesta)

    assert revision.cierre is True
    assert _de(propuesta, g.muros(1)) <= revision.renglones
    a_las(time_machine, MARTES_10, 10, 5)
    assert _cemento_guardado(_generar(g, reemplazar=True), g)["Muros 1"] == D("1")


def test_generada_de_nuevo_el_10_11_guarda_lo_que_pide_desde_el_saldo_y_no_avisa(
    client, cerrado, time_machine
):
    g = cerrado.g
    a_las(time_machine, MARTES_10, 10, 5)

    nueva = _generar(g, reemplazar=True)

    assert _cemento_guardado(nueva, g) == {
        "Muros 1": D("1"),
        "Cimentación 1": D("45.90153"),
        "Muros 2": D("4"),
    }
    revision = de_compras.revision(nueva)
    assert (revision.cierre, revision.cambio, revision.renglones) == (False, False, frozenset())
    html = _requisicion(client, g.residente, nueva)
    assert "data-aviso-del-cierre" not in html
    assert "Control de obra cerró el saldo inicial" not in html
    assert "Requisición propuesta" in texto(elemento(html, "[data-titulo]"))  # control


# Solo cuenta un cierre posterior a la propuesta.


def test_una_de_antes_del_despliegue_creada_un_minuto_antes_del_cierre_avisa(
    client, generada, time_machine
):
    """Generada con el saldo abierto (E6 ya no deja: se reescribe su hora de creación) el 10/11 a
    las 10:00, y el saldo cerrado a las 10:01."""
    g, propuesta = generada.g, generada.propuesta
    _abrir(generada, time_machine, (g.muros(1), 75), (g.cimentacion(1), 25))
    las_10 = datetime.datetime(2026, 11, 10, 16, tzinfo=datetime.UTC)
    Requisicion.objects.filter(pk=propuesta.pk).update(creada_en=las_10)
    propuesta.refresh_from_db()
    _cerrar(generada, time_machine, 10, 1)

    revision = de_compras.revision(propuesta)

    assert revision.cierre is True
    assert revision.renglones == _de(propuesta, g.muros(1), g.cimentacion(1))
    html = _requisicion(client, g.residente, propuesta)
    assert texto(elemento(html, "[data-aviso-del-cierre]")).startswith(AVISO_DEL_CIERRE)


def test_la_generada_un_minuto_despues_del_cierre_no_se_compara_con_el_saldo(
    client, programada, time_machine, archivos_en_memoria
):
    """Sin la propuesta del 27/10: cerrado a las 9:59, Cimentación del Edificio 1 capturada a
    50 % y la propuesta generada a las 10:00."""
    g = programada.g
    _abrir(programada, time_machine, (g.muros(1), 75), (g.cimentacion(1), 25))
    _cerrar(programada, time_machine, 9, 59)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.cimentacion(1)], 50, maistro=el_maistro(g.obra)
    )
    a_las(time_machine, MARTES_10)

    propuesta = _generar(g)

    assert _cemento_guardado(propuesta, g)["Cimentación 1"] == D("30.60102")  # desde 50
    revision = de_compras.revision(propuesta)
    assert (revision.cierre, revision.cambio, revision.renglones) == (False, False, frozenset())
    html = _requisicion(client, g.residente, propuesta)
    assert "data-aviso-del-cierre" not in html
    assert "Requisición propuesta" in texto(elemento(html, "[data-titulo]"))  # control


def test_un_saldo_que_no_trae_partidas_de_la_propuesta_no_la_marca(generada, time_machine):
    """Cerrado el 10/11 con solo Muros del Edificio 3 en 50 %: no está en la propuesta."""
    g, propuesta = generada.g, generada.propuesta
    _abrir(generada, time_machine, (g.muros(3), 50))
    _cerrar(generada, time_machine)
    # Control: el saldo sí trajo Muros del Edificio 3.
    assert capturas.pasos([g.muros(3)]) == {(g.muros(3).pk, g.muros(3).lote_id): 50}

    revision = de_compras.revision(propuesta)

    assert (revision.cierre, revision.cambio, revision.renglones) == (False, False, frozenset())


def test_la_propuesta_de_una_obra_sin_saldo_no_avisa(client, generada, time_machine):
    g, propuesta = generada.g, generada.propuesta
    a_las(time_machine, MARTES_10)

    revision = de_compras.revision(propuesta)

    assert (revision.cierre, revision.cambio, revision.renglones) == (False, False, frozenset())
    html = _requisicion(client, g.residente, propuesta)
    assert "data-aviso-del-cierre" not in html
    assert "Requisición propuesta" in texto(elemento(html, "[data-titulo]"))  # control


def test_enviada_el_05_11_con_el_saldo_abierto_es_una_requisicion_cualquiera(
    client, generada, time_machine
):
    g, propuesta = generada.g, generada.propuesta
    _abrir(generada, time_machine, (g.muros(1), 75), (g.cimentacion(1), 25))
    a_las(time_machine, JUEVES_5)
    requisiciones.enviar(g.residente, propuesta)
    _cerrar(generada, time_machine)

    html = _requisicion(client, g.residente, propuesta)

    assert de_compras.revision(propuesta) is None
    assert "data-aviso-del-cierre" not in html
    assert "Control de obra cerró el saldo inicial" not in html
    assert "Requisición R-1" in texto(elemento(html, "[data-titulo]"))  # control: sí es ella


# Una captura normal sigue sin ser cambio, y el cambio del programa conserva su aviso.


def test_una_captura_despues_del_cierre_no_marca_su_partida(
    cerrado, time_machine, archivos_en_memoria
):
    g, propuesta = cerrado.g, cerrado.propuesta
    a_las(time_machine, MIERCOLES_11)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(2)], 50, maistro=el_maistro(g.obra)
    )

    revision = de_compras.revision(propuesta)

    assert not _de(propuesta, g.muros(2)) & revision.renglones
    assert revision.renglones == _de(propuesta, g.muros(1), g.cimentacion(1))  # control
    assert (revision.cierre, revision.cambio) == (True, False)


def test_una_captura_del_mismo_dia_de_corte_no_cuenta_como_paso_del_saldo(
    generada, time_machine, archivos_en_memoria
):
    """El saldo se cierra el mismo día de corte, el lunes 02/11 a las 10:00, y a las 11:00 el
    residente captura Muros del Edificio 2 a 50 %: su captura lleva la fecha de corte, como las del
    saldo, pero no es del saldo."""
    g, propuesta = generada.g, generada.propuesta
    muros_2 = g.muros(2)
    _abrir(generada, time_machine, (g.muros(1), 75), (g.cimentacion(1), 25))
    _cerrar(generada, time_machine, dia=FECHA_DE_CORTE)
    a_las(time_machine, FECHA_DE_CORTE, 11)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros_2], 50, maistro=el_maistro(g.obra)
    )
    # Control: la captura entró, y con la fecha de corte.
    assert capturas.pasos([muros_2], al=FECHA_DE_CORTE) == {(muros_2.pk, muros_2.lote_id): 50}

    revision = de_compras.revision(propuesta)

    assert _de(propuesta, muros_2)  # control: Muros del Edificio 2 sí tiene renglones
    assert not _de(propuesta, muros_2) & revision.renglones
    assert revision.renglones == _de(propuesta, g.muros(1), g.cimentacion(1))
    assert (revision.cierre, revision.cambio) == (True, False)


def _bajar_muros_2(g: Arboleda, time_machine) -> None:
    """El miércoles 11/11 el residente baja Muros del Edificio 2 a 75 % en la del 16/11."""
    a_las(time_machine, MIERCOLES_11)
    _programar(g, DEL_16, (g.muros(2), 75))


def test_con_el_programa_cambiado_despues_del_cierre_salen_los_dos_avisos(
    client, cerrado, time_machine
):
    g, propuesta = cerrado.g, cerrado.propuesta
    _bajar_muros_2(g, time_machine)

    revision = de_compras.revision(propuesta)
    html = _requisicion(client, g.residente, propuesta)

    assert (revision.cambio, revision.cierre) == (True, True)
    assert revision.renglones == _de(propuesta, g.muros(1), g.cimentacion(1), g.muros(2))
    assert texto(elemento(html, "[data-aviso-del-programa]")) == (
        f"{AVISO_DEL_PROGRAMA} Generarla de nuevo descarta sus ediciones."
    )
    assert texto(elemento(html, "[data-aviso-del-cierre]")) == (
        f"{AVISO_DEL_CIERRE} Generarla de nuevo descarta sus ediciones."
    )


def test_si_el_saldo_no_cambia_lo_que_pide_ningun_par_el_cambio_del_programa_no_es_del_cierre(
    client, programada, time_machine
):
    """Muros del Edificio 1 también a 75 % en la del 09/11: la propuesta guardó 1 bulto, de 75 a
    100. El saldo solo lo trae a él, en 50 %: por debajo de la semana anterior, así que sigue
    pidiendo 1. Después del cierre el residente baja Muros del Edificio 2: lo único que cambió es
    el programa."""
    g = programada.g
    muros_1 = g.muros(1)
    _programar(g, DEL_9, (muros_1, 75))
    programada.propuesta = propuesta = _generar(g)
    assert _cemento_guardado(propuesta, g)["Muros 1"] == D("1")
    _abrir(programada, time_machine, (muros_1, 50))
    _cerrar(programada, time_machine)
    # Control: el saldo sí trajo Muros del Edificio 1, y sin cambio del programa no marca nada.
    assert capturas.pasos([muros_1]) == {(muros_1.pk, muros_1.lote_id): 50}
    sin_cambio = de_compras.revision(propuesta)
    assert (sin_cambio.cierre, sin_cambio.cambio, sin_cambio.renglones) == (
        False,
        False,
        frozenset(),
    )
    _bajar_muros_2(g, time_machine)

    revision = de_compras.revision(propuesta)
    html = _requisicion(client, g.residente, propuesta)

    assert (revision.cambio, revision.cierre) == (True, False)
    assert revision.renglones == _de(propuesta, g.muros(2))
    assert texto(elemento(html, "[data-aviso-del-programa]")).startswith(AVISO_DEL_PROGRAMA)
    assert "data-aviso-del-cierre" not in html
    assert "Control de obra cerró el saldo inicial" not in html


def test_el_par_que_el_saldo_trajo_y_el_programa_quito_despues_es_cambio_del_programa(
    client, generada, time_machine
):
    """El saldo solo trae Muros del Edificio 1, en 75 %, y después del cierre el residente lo
    quita de la del 16/11: ese par cambia también partiendo del avance guardado, así que es del
    programa, y ningún otro cambia solo por el saldo."""
    g, propuesta = generada.g, generada.propuesta
    muros_1 = g.muros(1)
    _abrir(generada, time_machine, (muros_1, 75))
    _cerrar(generada, time_machine)
    antes_de_quitar = de_compras.revision(propuesta)
    # Control: hasta aquí el único motivo es el cierre.
    assert (antes_de_quitar.cierre, antes_de_quitar.cambio) == (True, False)
    assert antes_de_quitar.renglones == _de(propuesta, muros_1)
    a_las(time_machine, MIERCOLES_11)
    _programar(g, DEL_16, (muros_1, None))

    revision = de_compras.revision(propuesta)
    html = _requisicion(client, g.residente, propuesta)

    assert (revision.cambio, revision.cierre) == (True, False)
    assert revision.renglones == _de(propuesta, muros_1)
    assert texto(elemento(html, "[data-aviso-del-programa]")).startswith(AVISO_DEL_PROGRAMA)
    assert "data-aviso-del-cierre" not in html


def test_en_una_obra_sin_saldo_el_mismo_cambio_solo_dice_el_aviso_del_programa(
    client, generada, time_machine
):
    g, propuesta = generada.g, generada.propuesta
    _bajar_muros_2(g, time_machine)

    revision = de_compras.revision(propuesta)
    html = _requisicion(client, g.residente, propuesta)

    assert (revision.cambio, revision.cierre) == (True, False)
    assert revision.renglones == _de(propuesta, g.muros(2))
    assert texto(elemento(html, "[data-aviso-del-programa]")).startswith(AVISO_DEL_PROGRAMA)
    assert "data-aviso-del-cierre" not in html
    assert "Control de obra cerró el saldo inicial" not in html


# El aviso del cierre, como el del programa, sin enlace si su semana ya pasó y sin la frase de los
# renglones marcados si no marca ninguno.


def test_si_su_semana_ya_paso_el_aviso_del_cierre_no_ofrece_generarla_de_nuevo(
    client, cerrado, time_machine
):
    g, propuesta = cerrado.g, cerrado.propuesta
    # El martes 01/12 la del 16/11 ya no es una de las visibles: no se puede generar.
    a_las(time_machine, datetime.date(2026, 12, 1))

    html = _requisicion(client, g.residente, propuesta)

    assert texto(elemento(html, "[data-aviso-del-cierre]")) == (
        f"{AVISO_DEL_CIERRE} Su semana ya pasó: ya no se genera de nuevo."
    )
    assert "Generarla de nuevo" not in html and "?semana=" not in html


def test_sin_renglones_de_lo_que_el_saldo_cambio_el_aviso_no_habla_de_marcados(client, cerrado):
    g, propuesta = cerrado.g, cerrado.propuesta
    # El residente quitó de la propuesta los renglones de Muros y Cimentación del Edificio 1.
    propuesta.renglones.filter(partida__in=[g.muros(1), g.cimentacion(1)]).delete()

    html = _requisicion(client, g.residente, propuesta)

    assert texto(elemento(html, "[data-aviso-del-cierre]")) == (
        "Control de obra cerró el saldo inicial de avance después de generarla. Generarla de "
        "nuevo descarta sus ediciones."
    )
    assert de_compras.revision(propuesta).renglones == frozenset()


def test_cerrado_el_saldo_la_propuesta_lo_lee_una_vez(client, cerrado):
    """De una lectura salen si está abierto y si se cerró después de generarla."""
    client.force_login(cerrado.g.residente)
    url = reverse("compras:requisicion", args=[cerrado.propuesta.pk])

    with anotar_consultas() as consultas:
        html = client.get(url).text

    tabla = SaldoInicialDeAvance._meta.db_table
    assert sum(f'FROM "{tabla}"' in c.sql for c in consultas) == 1
    assert "data-aviso-del-cierre" in html  # control: sí lo preguntó
