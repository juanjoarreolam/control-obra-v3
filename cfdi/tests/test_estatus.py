"""La consulta del estatus de un CFDI en el SAT, con el doble en memoria (`cfdi.memoria`): lo que se
le pregunta, lo que responde, lo que no responde, el tiempo límite de varias consultas y cuántas
esperan al SAT a la vez.

Ninguna prueba toca el SAT: el fixture `sat_en_memoria` (en `conftest.py`, para todas las pruebas
del repo) pone el doble en lugar del servicio.
"""

from dataclasses import replace
from decimal import Decimal as D

import pytest

from cfdi import estatus
from cfdi.memoria import CANCELADO, NO_ENCONTRADO, VIGENTE
from tests import hilos

UUID = "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"


def _pregunta(uuid: str = UUID, total: str = "9847.180000") -> estatus.Pregunta:
    return estatus.Pregunta(
        rfc_emisor="ROGM750312K45",
        rfc_receptor="COD150311QX2",
        total=D(total),
        uuid=uuid,
        sello="q7Lw3A==",
    )


def _consultar(*preguntas, por_consulta=5, en_total=25):
    return estatus.consultar(list(preguntas), por_consulta=por_consulta, en_total=en_total)


def test_pregunta_con_la_expresion_del_qr_con_el_total_sin_ceros_de_mas(sat_en_memoria):
    _consultar(
        _pregunta(),
        _pregunta("A7D2E4B9-1C3F-4E6A-8B5D-2F9C0E1A4B73", total="14300.000000"),
        _pregunta("C1B8F0D2-6E4A-4B9C-A3D7-5E2F8A0B6C94", total="0.123400"),
    )

    assert sat_en_memoria.expresiones == [
        "?id=5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18&re=ROGM750312K45&rr=COD150311QX2"
        "&tt=9847.18&fe=q7Lw3A==",
        "?id=A7D2E4B9-1C3F-4E6A-8B5D-2F9C0E1A4B73&re=ROGM750312K45&rr=COD150311QX2"
        "&tt=14300.00&fe=q7Lw3A==",
        "?id=C1B8F0D2-6E4A-4B9C-A3D7-5E2F8A0B6C94&re=ROGM750312K45&rr=COD150311QX2"
        "&tt=0.1234&fe=q7Lw3A==",
    ]
    assert sat_en_memoria.consultados == [UUID, OTRO, TERCERO]


OTRO = "A7D2E4B9-1C3F-4E6A-8B5D-2F9C0E1A4B73"
TERCERO = "C1B8F0D2-6E4A-4B9C-A3D7-5E2F8A0B6C94"


def test_responde_vigente_cancelado_o_no_encontrado_y_solo_el_cancelado_lo_esta(sat_en_memoria):
    sat_en_memoria.responder(OTRO, CANCELADO)
    sat_en_memoria.responder(TERCERO, NO_ENCONTRADO)

    respuestas = _consultar(_pregunta(), _pregunta(OTRO), _pregunta(TERCERO))

    assert [(r.estado, r.cancelado) for r in respuestas] == [
        ("Vigente", False),
        ("Cancelado", True),
        ("No Encontrado", False),
    ]


def test_no_encontrado_con_el_codigo_601_o_el_602_y_ningun_otro_estado_lo_es(sat_en_memoria):
    con_601 = replace(NO_ENCONTRADO, codigo_estatus="N - 601: La expresión impresa no es válida.")
    sat_en_memoria.responder(OTRO, con_601)
    sat_en_memoria.responder(TERCERO, replace(VIGENTE, estado="Expirado"))
    sat_en_memoria.responder("D" * 36, NO_ENCONTRADO)  # el 602

    respuestas = _consultar(_pregunta(), _pregunta(OTRO), _pregunta(TERCERO), _pregunta("D" * 36))

    assert [(r.estado, r.no_encontrado) for r in respuestas] == [
        ("Vigente", False),
        ("No Encontrado", True),
        ("Expirado", False),
        ("No Encontrado", True),
    ]


def test_sin_respuesta_del_sat_esa_queda_en_none_y_las_demas_siguen(sat_en_memoria):
    sat_en_memoria.sin_respuesta.add(OTRO)

    respuestas = _consultar(_pregunta(), _pregunta(OTRO), _pregunta(TERCERO))

    assert [r and r.estado for r in respuestas] == ["Vigente", None, "Vigente"]


def test_el_emisor_en_la_lista_del_69b_con_los_codigos_100_a_104(sat_en_memoria):
    codigos = ["100", "101", "104", "200", "201", ""]
    uuids = [f"5F3C9A1E-7B2D-4C8E-9A41-{n:012d}" for n in range(len(codigos))]
    for uuid, codigo in zip(uuids, codigos, strict=True):
        sat_en_memoria.responder(uuid, replace(VIGENTE, validacion_efos=codigo))

    respuestas = _consultar(*(_pregunta(uuid) for uuid in uuids))

    assert [r.emisor_en_el_69b for r in respuestas] == [True, True, True, False, False, False]


def test_las_que_ya_no_alcanzan_el_tiempo_total_quedan_sin_respuesta_y_ni_se_preguntan(
    sat_en_memoria,
):
    sat_en_memoria.tarda = 2  # la primera acaba a los 2 s y la segunda, a los 4
    preguntas = [_pregunta(), _pregunta(OTRO), _pregunta(TERCERO), _pregunta("D" * 36)]

    respuestas = _consultar(*preguntas, por_consulta=3, en_total=5)

    # La tercera solo tiene 1 s: se agota. A la cuarta ya no le queda nada.
    assert [r and r.estado for r in respuestas] == ["Vigente", "Vigente", None, None]
    assert len(sat_en_memoria.expresiones) == 3
    assert sat_en_memoria.reloj() == 5


def test_cada_consulta_espera_a_lo_mas_su_tiempo_limite(sat_en_memoria):
    sat_en_memoria.tarda = 4

    respuestas = _consultar(_pregunta(), _pregunta(OTRO), por_consulta=3, en_total=25)

    assert respuestas == [None, None]
    assert sat_en_memoria.reloj() == 6


# Cuántas a la vez (ADR 0035): el doble detenido es un SAT lento de verdad.


def _detenidas(sat_en_memoria, *llamadas):
    """Arranca cada llamada a `_consultar` (sus preguntas) en su hilo, con el SAT detenido, y
    espera a que todas estén esperando su respuesta."""
    sat_en_memoria.detener()
    en_curso = []
    for preguntas in llamadas:
        en_curso.append(hilos.en_otro_hilo(lambda p=preguntas: _consultar(*p)))
        assert sat_en_memoria.esperar_en_curso(len(en_curso))
    return en_curso


def test_con_dos_consultas_en_curso_la_tercera_no_espera_ni_pregunta_y_al_terminar_una_pasa(
    sat_en_memoria,
):
    primera, segunda = _detenidas(sat_en_memoria, [_pregunta()], [_pregunta(OTRO)])

    with pytest.raises(estatus.SatOcupado, match=r"^El SAT está ocupado, intenta en un momento\.$"):
        _consultar(_pregunta(TERCERO))

    assert len(sat_en_memoria.expresiones) == 2  # la tercera no llegó al SAT
    sat_en_memoria.soltar()
    assert [r.estado for r in primera.resultado()] == ["Vigente"]
    assert [r.estado for r in segunda.resultado()] == ["Vigente"]
    # Con los lugares libres, la siguiente sí pregunta.
    assert [r.estado for r in _consultar(_pregunta(TERCERO))] == ["Vigente"]


def test_al_terminar_una_de_las_dos_la_siguiente_ocupa_su_lugar(sat_en_memoria):
    sat_en_memoria.detener()
    rapida = hilos.en_otro_hilo(lambda: _consultar(_pregunta()))
    assert sat_en_memoria.esperar_en_curso(1)
    sat_en_memoria.soltar()
    rapida.resultado()
    (lenta,) = _detenidas(sat_en_memoria, [_pregunta(OTRO)])

    # Uno ocupado: la siguiente entra; con dos, la tercera ya no.
    siguiente = hilos.en_otro_hilo(lambda: _consultar(_pregunta(TERCERO)))
    assert sat_en_memoria.esperar_en_curso(2)
    with pytest.raises(estatus.SatOcupado):
        _consultar(_pregunta("D" * 36))

    sat_en_memoria.soltar()
    assert [len(h.resultado()) for h in (lenta, siguiente)] == [1, 1]


def test_una_consulta_de_20_preguntas_ocupa_un_solo_lugar(sat_en_memoria):
    veinte = [_pregunta(f"5F3C9A1E-7B2D-4C8E-9A41-{n:012d}") for n in range(20)]
    (larga,) = _detenidas(sat_en_memoria, veinte)

    # Con la de 20 a media consulta, otra todavía entra.
    otra = hilos.en_otro_hilo(lambda: _consultar(_pregunta(OTRO)))
    assert sat_en_memoria.esperar_en_curso(2)
    with pytest.raises(estatus.SatOcupado):
        _consultar(_pregunta(TERCERO))

    sat_en_memoria.soltar()
    assert len(larga.resultado()) == 20
    assert len(otra.resultado()) == 1


def test_una_consulta_que_falla_a_media_consulta_suelta_su_lugar(sat_en_memoria):
    sat_en_memoria.falla = RuntimeError("se rompió la conexión")
    for _ in range(3):
        with pytest.raises(RuntimeError, match="se rompió"):
            _consultar(_pregunta(), _pregunta(OTRO))
    sat_en_memoria.falla = None

    # Tres fallidas seguidas no se quedaron con ningún lugar: dos más entran a la vez.
    primera, segunda = _detenidas(sat_en_memoria, [_pregunta()], [_pregunta(OTRO)])
    sat_en_memoria.soltar()
    assert [len(h.resultado()) for h in (primera, segunda)] == [1, 1]


def test_sin_preguntas_no_ocupa_lugar_aunque_el_sat_este_ocupado(sat_en_memoria):
    primera, segunda = _detenidas(sat_en_memoria, [_pregunta()], [_pregunta(OTRO)])

    assert _consultar() == []

    # Control: con preguntas, sí lo pide y no lo hay.
    with pytest.raises(estatus.SatOcupado):
        _consultar(_pregunta(TERCERO))
    sat_en_memoria.soltar()
    primera.resultado(), segunda.resultado()


def test_liberar_los_lugares_deja_entrar_a_otras_dos_y_las_que_esperaban_sueltan_los_suyos(
    sat_en_memoria,
):
    """Lo que hace la fixture al empezar cada prueba: dos consultas que se quedaron detenidas no
    le dejan el SAT ocupado a la siguiente, y al terminar no le quitan los lugares nuevos."""
    viejas = _detenidas(sat_en_memoria, [_pregunta()], [_pregunta(OTRO)])
    with pytest.raises(estatus.SatOcupado):  # control: sin liberarlos, no hay lugar
        _consultar(_pregunta(TERCERO))

    estatus.liberar_los_lugares()

    nuevas = [hilos.en_otro_hilo(lambda u=u: _consultar(_pregunta(u))) for u in (TERCERO, "D" * 36)]
    assert sat_en_memoria.esperar_en_curso(4)
    with pytest.raises(estatus.SatOcupado):  # los nuevos también son dos
        _consultar(_pregunta("E" * 36))
    sat_en_memoria.soltar()
    assert [len(h.resultado()) for h in (*viejas, *nuevas)] == [1, 1, 1, 1]
    sat_en_memoria.detener()
    otras = [hilos.en_otro_hilo(lambda u=u: _consultar(_pregunta(u))) for u in (UUID, OTRO)]
    assert sat_en_memoria.esperar_en_curso(2)
    with pytest.raises(estatus.SatOcupado):  # ni uno de más: las viejas soltaron los suyos
        _consultar(_pregunta(TERCERO))
    sat_en_memoria.soltar()
    assert [len(h.resultado()) for h in otras] == [1, 1]
