"""Lo que el navegador manda al armar el contrato y la estimación al cliente y no es una cantidad,
no cabe en su columna o trae un carácter nulo (`cuentas.enviados`): la pantalla vuelve con su
mensaje y el texto se guarda sin él, nunca un error 500."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cobro import borradores, estimaciones
from cobro.models import Contrato, RenglonDelGenerador
from cobro.tests.utiles import a_mano, capturar, emitir, empresa, ligado
from tests.elementos import elemento, mensajes, texto
from tests.enviados import FECHAS_FUERA, NO_SON_CIFRAS

pytestmark = pytest.mark.django_db

# Doce cifras enteras y cuatro decimales: lo más que guarda la columna del volumen.
LO_MAS = "999999999999.9999"
NO_CABEN = ["1000000000000", "999999999999.99995"]


@pytest.fixture
def banqueta(control, del_valle):
    return a_mano(del_valle, control, precio=D("12.50"))


@pytest.fixture
def borrador(control, del_valle, banqueta):
    elegido = borradores.crear(control, del_valle)
    borradores.a_mano(elegido, banqueta, volumen=D("1"), renglones=[("Calle Pino", D("1"))])
    return elegido


def _del_generador(borrador) -> list[tuple[str, D]]:
    return list(
        RenglonDelGenerador.objects.filter(volumen__estimacion=borrador).values_list(
            "texto", "cantidad"
        )
    )


# La coma que no es de miles («1,5») tampoco es una cantidad: `almacen.cifras.sin_coma_de_miles`.
@pytest.mark.parametrize("mala", [*NO_SON_CIFRAS, *NO_CABEN, "1,5", "0,15"])
@pytest.mark.parametrize("campo", ["volumen", "cantidad"])
def test_lo_que_no_es_una_cantidad_vuelve_con_su_mensaje_y_no_guarda_nada(
    client, control, banqueta, borrador, campo, mala
):
    client.force_login(control)
    url = reverse("cobro:a_mano", args=[borrador.pk, banqueta.pk])
    envio = {"volumen": "5", "donde": ["Calle Roble"], "cantidad": ["5"]}
    con_la_mala = {"volumen": mala} if campo == "volumen" else {"cantidad": [mala]}

    respuesta = client.post(url, {**envio, **con_la_mala})

    assert respuesta.status_code == 200
    assert f"«{mala}» no es una cantidad." in elemento(respuesta.text, "#contenido")
    assert _del_generador(borrador) == [("Calle Pino", D("1"))]
    # Control: con las dos cifras buenas se guarda.
    assert client.post(url, envio).status_code == 302
    assert _del_generador(borrador) == [("Calle Roble", D("5"))]


def test_el_volumen_mas_grande_que_cabe_se_guarda(client, control, banqueta, borrador):
    client.force_login(control)

    respuesta = client.post(
        reverse("cobro:a_mano", args=[borrador.pk, banqueta.pk]),
        {"volumen": "999,999,999,999.9999", "donde": ["Calle Roble"], "cantidad": [LO_MAS]},
    )

    assert respuesta.status_code == 302
    assert _del_generador(borrador) == [("Calle Roble", D(LO_MAS))]


def test_el_donde_del_generador_se_guarda_sin_el_caracter_nulo(client, control, banqueta, borrador):
    client.force_login(control)

    respuesta = client.post(
        reverse("cobro:a_mano", args=[borrador.pk, banqueta.pk]),
        {"volumen": "5", "donde": ["Calle\0 Roble"], "cantidad": ["5"]},
    )

    assert respuesta.status_code == 302
    assert _del_generador(borrador) == [("Calle Roble", D("5"))]


def test_la_casilla_de_una_unidad_se_lee_sin_el_caracter_nulo(
    client, control, del_valle, lotes, muros, archivos_en_memoria
):
    concepto = ligado(del_valle, control, "nivel", [muros["Muro PB"], muros["Muro N1"]])
    capturar(
        archivos_en_memoria, del_valle.obra, control, lotes[0], [muros["Muro PB"], muros["Muro N1"]]
    )
    elegido = borradores.crear(control, del_valle)
    client.force_login(control)
    pb, n1 = f"{lotes[0].pk}|P\0B|", f"{lotes[0].pk}|N1|"

    respuesta = client.post(
        reverse("cobro:unidades_del_borrador", args=[elegido.pk, concepto.pk]),
        {"mostrada": [pb, n1], "unidad": [n1]},
    )

    assert respuesta.status_code == 302
    (del_concepto,) = estimaciones.de(elegido).conceptos
    assert [u.etiqueta for u in del_concepto.excluidas] == ["PB"]
    assert [u.etiqueta for u in del_concepto.unidades] == ["N1"]


def test_el_nombre_del_plano_se_guarda_sin_el_caracter_nulo(
    client, control, del_valle, archivos_en_memoria
):
    client.force_login(control)
    ficha = _plano_subido(client, del_valle, archivos_en_memoria)

    client.post(
        reverse("cobro:planos", args=[del_valle.pk]),
        {"nombre": "Conjunto\0 norte", "plano": ficha},
    )

    assert [p.nombre for p in del_valle.planos.all()] == ["Conjunto norte"]


# Lo que no cabe en su columna se rechaza con su mensaje, y lo más grande que cabe se guarda.


def test_el_donde_del_generador_lleva_a_lo_mas_200_caracteres(client, control, banqueta, borrador):
    client.force_login(control)
    url = reverse("cobro:a_mano", args=[borrador.pk, banqueta.pk])

    def envio(donde: str) -> dict:
        return {"volumen": "5", "donde": ["Calle Roble", donde], "cantidad": ["2", "3"]}

    de_mas = client.post(url, envio("x" * 201))

    assert de_mas.status_code == 200
    assert "El dónde de un renglón del generador lleva a lo más 200 caracteres." in texto(
        elemento(de_mas.text, "#contenido")
    )
    assert _del_generador(borrador) == [("Calle Pino", D("1"))]
    assert client.post(url, envio("x" * 200)).status_code == 302
    assert _del_generador(borrador) == [("Calle Roble", D("2")), ("x" * 200, D("3"))]


def test_el_nombre_del_plano_lleva_a_lo_mas_120_caracteres(
    client, control, del_valle, archivos_en_memoria
):
    client.force_login(control)
    url = reverse("cobro:planos", args=[del_valle.pk])
    ficha = _plano_subido(client, del_valle, archivos_en_memoria)

    de_mas = client.post(url, {"nombre": "x" * 121, "plano": ficha}, follow=True)

    assert mensajes(de_mas.text) == ["El nombre del plano lleva a lo más 120 caracteres."]
    assert not del_valle.planos.exists()
    client.post(url, {"nombre": "x" * 120, "plano": ficha})
    assert [p.nombre for p in del_valle.planos.all()] == ["x" * 120]


VIVIENDAS_DE_MAS = ["100000", "2147483648"]  # el segundo no cabe en la columna


def _del_contrato(viviendas: str, numero: str) -> dict:
    return {
        "numero": numero,
        "empresa": empresa().pk,
        "inicio": "2026-10-01",
        "fin": "2027-09-30",
        "monto_original": "10000000.00",
        "viviendas": viviendas,
        "retencion": "5",
    }


def _viviendas_por_contrato(obra) -> dict[str, int]:
    return dict(Contrato.objects.filter(obra=obra).values_list("numero", "viviendas"))


def _error_de_las_viviendas(html: str) -> str:
    return texto(elemento(html, "#id_viviendas_error"))


@pytest.mark.parametrize("de_mas", VIVIENDAS_DE_MAS)
def test_las_viviendas_de_un_contrato_son_a_lo_mas_99999(client, obra, control, del_valle, de_mas):
    client.force_login(control)
    alta = reverse("cobro:contratos", args=[obra.pk])
    edicion = reverse("cobro:editar", args=[del_valle.pk])

    for url, numero in ((alta, "INF-0002"), (edicion, del_valle.numero)):
        respuesta = client.post(url, _del_contrato(de_mas, numero))
        assert respuesta.status_code == 200
        assert "99999" in _error_de_las_viviendas(respuesta.text)
    assert _viviendas_por_contrato(obra) == {"INF-0001": 48}

    for url, numero in ((alta, "INF-0002"), (edicion, del_valle.numero)):
        assert client.post(url, _del_contrato("99999", numero)).status_code == 302
    assert _viviendas_por_contrato(obra) == {"INF-0001": 99999, "INF-0002": 99999}


@pytest.mark.parametrize("de_mas", VIVIENDAS_DE_MAS)
def test_las_viviendas_del_periodo_son_a_lo_mas_99999(client, control, borrador, de_mas):
    client.force_login(control)
    url = reverse("cobro:borrador", args=[borrador.pk])
    periodo = {"inicio": "2026-10-01", "fin": "2026-10-15"}

    respuesta = client.post(url, {**periodo, "viviendas": de_mas})

    assert respuesta.status_code == 200
    assert "99999" in _error_de_las_viviendas(respuesta.text)
    borrador.refresh_from_db()
    assert borrador.viviendas is None
    assert client.post(url, {**periodo, "viviendas": "99999"}).status_code == 302
    borrador.refresh_from_db()
    assert borrador.viviendas == 99999


# Las cantidades a mano se redondean a los cuatro decimales de su columna y luego se comparan.


@pytest.mark.parametrize("que_no_llega", [D("0.00001"), D("0.00004999"), D("1e-400")])
def test_lo_que_redondeado_es_cero_es_cero(banqueta, borrador, que_no_llega):
    with pytest.raises(borradores.EstimacionRechazada, match="una cantidad mayor que cero"):
        borradores.a_mano(
            borrador,
            banqueta,
            volumen=D("5"),
            renglones=[("Calle Roble", D("5")), ("Calle Fresno", que_no_llega)],
        )
    assert _del_generador(borrador) == [("Calle Pino", D("1"))]

    # Un volumen de cero: el concepto no entra, como con el campo vacío.
    borradores.a_mano(
        borrador, banqueta, volumen=que_no_llega, renglones=[("Calle Roble", que_no_llega)]
    )
    assert not borrador.a_mano.exists()


def test_lo_que_redondeado_llega_se_guarda_y_se_compara_redondeado(banqueta, borrador):
    """Tres renglones de 0.00005 son tres diezmilésimas, aunque sin redondear sumen 0.00015."""
    media = D("0.00005")

    borradores.a_mano(
        borrador,
        banqueta,
        volumen=D("0.00025"),
        renglones=[("Calle Roble", media), ("Calle Fresno", media), ("Calle Encino", media)],
    )

    assert [cantidad for _, cantidad in _del_generador(borrador)] == [D("0.0001")] * 3
    assert borrador.a_mano.get().volumen == D("0.0003")


# Las fechas de los formularios van de 2000 a 2100 (`cuentas.campos`).


@pytest.mark.parametrize("fin", FECHAS_FUERA[2:])
def test_el_periodo_no_se_va_al_final_del_calendario(client, control, borrador, fin):
    """La siguiente estimación empieza al otro día: tiene que haber uno."""
    client.force_login(control)
    url = reverse("cobro:borrador", args=[borrador.pk])

    respuesta = client.post(url, {"inicio": "2026-10-01", "fin": fin, "viviendas": ""})

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "#id_fin_error")) == (
        "La fecha va de 2000 a 2100: revisa el año."
    )
    # Control: hasta el último día que cabe sí se guarda, y la quincena que sigue se calcula.
    ultimo = {"inicio": "2026-10-01", "fin": "2100-12-31", "viviendas": ""}
    assert client.post(url, ultimo).status_code == 302
    emitir(borrador)
    assert borradores.periodo_propuesto(borrador.contrato) == (
        datetime.date(2101, 1, 1),
        datetime.date(2101, 1, 15),
    )


def _plano_subido(client, contrato, archivos_en_memoria) -> str:
    """La ficha de un plano ya subido al almacenamiento."""
    plano = b"%PDF-1.7 plano inventado"
    subida = client.post(
        reverse("cobro:subida_de_plano", args=[contrato.pk]),
        {"tipo": "application/pdf", "tamano": len(plano)},
    ).json()
    archivos_en_memoria.subir(subida["url"], plano, subida["cabeceras"])
    return subida["ficha"]
