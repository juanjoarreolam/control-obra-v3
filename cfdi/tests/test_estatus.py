"""La consulta del estatus de un CFDI en el SAT, con el doble en memoria (`cfdi.memoria`): lo que se
le pregunta, lo que responde, lo que no responde y el tiempo límite de varias consultas.

Ninguna prueba toca el SAT: el fixture `sat_en_memoria` (en `conftest.py`, para todas las pruebas
del repo) pone el doble en lugar del servicio.
"""

from dataclasses import replace
from decimal import Decimal as D

from cfdi import estatus
from cfdi.memoria import CANCELADO, NO_ENCONTRADO, VIGENTE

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
