"""La cantidad y el precio de una compra previa siguen una sola regla en sus dos entradas, la
carga del Excel y la pantalla «Compra previa»: se redondean (la cantidad a 10 decimales y el precio
a 4, la mitad hacia arriba) y lo que queda debajo de 0.0001 se rechaza. La misma tabla de casos
corre por las dos: la carga, directo contra `compras.previas`; la pantalla, con el cliente de
pruebas, enviando lo que el formulario pinta. El factor de una unidad nueva, que solo trae el Excel,
se rechaza si redondeado a sus 10 decimales quedaría en cero.

Caso base: una compra previa de «Cemento gris MAT-CEM», 10 bulto a $250.00 con fecha anterior a
la de corte (2026-10-01); cada caso cambia solo el dato que nombra."""

import datetime
import io
from decimal import Decimal as D

import pytest
from django.core.validators import MinValueValidator
from django.urls import reverse

from compras import previas
from compras.models import CompraPrevia, RenglonDePedido
from compras.tests.libros import llenar
from compras.tests.utiles import arboleda
from tests.elementos import elemento, elementos, etiqueta, texto
from tests.envio import como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

BASE = {"cantidad": "10", "precio": "250.00"}
EN_EL_ARCHIVO = {"clave": "MAT-CEM", "unidad": "bulto", "fecha": datetime.date(2026, 8, 14)}
EN_PANTALLA = {"fecha": "2026-08-14"}

PRECIO_AL_MENOS = "El precio debe ser al menos 0.0001."
CANTIDAD_AL_MENOS = "La cantidad debe ser al menos 0.0001."
PRECIO_MAYOR_QUE_CERO = "El precio debe ser mayor que cero."
CANTIDAD_MAYOR_QUE_CERO = "La cantidad debe ser mayor que cero."
PRECIO_DEMASIADO_GRANDE = "El precio es demasiado grande."
CANTIDAD_DEMASIADO_GRANDE = "La cantidad es demasiado grande."

# (campo, lo escrito, lo que se guarda: (cantidad, precio)).
GUARDAN = [
    ("precio", "30.767142", (D("10"), D("30.7671"))),
    ("precio", "30.76715", (D("10"), D("30.7672"))),
    ("precio", "30.76725", (D("10"), D("30.7673"))),  # la mitad hacia arriba; al par, 30.7672
    ("precio", "0.00005", (D("10"), D("0.0001"))),
    ("precio", "0.0001", (D("10"), D("0.0001"))),
    ("cantidad", "12.34567890123", (D("12.3456789012"), D("250"))),
    ("cantidad", "12.34567890125", (D("12.3456789013"), D("250"))),  # al par, 12.3456789012
    ("cantidad", "0.0001", (D("0.0001"), D("250"))),
    ("cantidad", "0.00009999995", (D("0.0001"), D("250"))),
    # Trece cifras enteras caben; con catorce es demasiado grande (RECHAZAN).
    ("precio", "9999999999999", (D("10"), D("9999999999999"))),
    ("cantidad", "9999999999999", (D("9999999999999"), D("250"))),
    (None, None, (D("10"), D("250"))),  # control: el caso base, sin cambios
]

# (campo, lo escrito, el rechazo).
RECHAZAN = [
    ("precio", "0.00004", PRECIO_AL_MENOS),
    ("precio", "0", PRECIO_MAYOR_QUE_CERO),
    ("cantidad", "0.00005", CANTIDAD_AL_MENOS),
    ("cantidad", "0.000000000000014", CANTIDAD_AL_MENOS),
    ("cantidad", "0.00009999994", CANTIDAD_AL_MENOS),
    ("cantidad", "-3", CANTIDAD_MAYOR_QUE_CERO),
    ("cantidad", "0", CANTIDAD_MAYOR_QUE_CERO),
    ("precio", "10000000000000", PRECIO_DEMASIADO_GRANDE),
    ("cantidad", "10000000000000", CANTIDAD_DEMASIADO_GRANDE),
]

# Lo que solo se puede escribir en la pantalla: la celda del Excel no guarda tantas cifras.
# (campo, lo escrito, lo que se guarda: (cantidad, precio)).
CON_MAS_CIFRAS_QUE_LAS_QUE_SE_GUARDAN = [
    ("precio", "30.7671420000000000001", (D("10"), D("30.7671"))),  # 21 cifras; se guardan 18
    ("cantidad", "12.345678901230000000000001", (D("12.3456789012"), D("250"))),  # 26; 24
]


def _id(caso) -> str:
    campo, escrito, _ = caso
    return "base" if campo is None else f"{campo}={escrito}"


@pytest.fixture
def g():
    return arboleda()


def _fila(campo, escrito, **otros) -> dict:
    """Una fila del Excel: los números, como números de la celda."""
    fila = {**EN_EL_ARCHIVO, **{k: float(v) for k, v in BASE.items()}, **otros}
    if campo is not None:
        fila[campo] = float(escrito)
    return fila


def _archivo(g, *filas) -> io.BytesIO:
    return io.BytesIO(llenar(previas.plantilla(g.obra), *filas))


def _nueva(g) -> str:
    return f"{reverse('compras:nueva_compra_previa', args=[g.obra.pk])}?clave=MAT-CEM"


def _enviar(client, url, **cambios):
    """Envía lo que pinta el formulario de `url`, con `cambios` escritos encima."""
    datos = como_datos(lo_que_manda(client.get(url).text, "[data-captura]"))
    for nombre, valor in cambios.items():
        datos[nombre] = [valor]
    return client.post(url, datos)


def _en_pantalla(client, g, campo, escrito):
    client.force_login(g.compras)
    cambios = {**BASE, **EN_PANTALLA}
    if campo is not None:
        cambios[campo] = escrito
    return _enviar(client, _nueva(g), **cambios)


@pytest.mark.parametrize(("campo", "escrito", "guardada"), GUARDAN, ids=map(_id, GUARDAN))
def test_la_carga_redondea_y_guarda(g, campo, escrito, guardada):
    (compra,) = previas.cargar(g.compras, g.obra, _archivo(g, _fila(campo, escrito)))

    compra.refresh_from_db()
    assert (compra.cantidad, compra.precio) == guardada


@pytest.mark.parametrize(("campo", "escrito", "guardada"), GUARDAN, ids=map(_id, GUARDAN))
def test_la_pantalla_redondea_y_guarda_igual_que_la_carga(client, g, campo, escrito, guardada):
    respuesta = _en_pantalla(client, g, campo, escrito)

    assert respuesta.status_code == 302
    compra = previas.de(g.obra).get()
    assert (compra.cantidad, compra.precio) == guardada


@pytest.mark.parametrize(("campo", "escrito", "mensaje"), RECHAZAN, ids=map(_id, RECHAZAN))
def test_la_carga_rechaza_senalando_la_fila(g, campo, escrito, mensaje):
    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, _archivo(g, _fila(campo, escrito)))

    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [(2, mensaje)]
    assert not previas.de(g.obra).exists()


# El factor de una unidad nueva se guarda a 10 decimales; el de una fórmula puede traer un residuo.
@pytest.mark.parametrize(
    ("escrito", "mensaje"),
    [
        (1e-11, "El factor debe ser al menos 0.0000000001."),
        (0, "El factor debe ser mayor que cero."),
    ],
)
def test_la_carga_rechaza_el_factor_que_se_guardaria_en_cero_senalando_la_fila(g, escrito, mensaje):
    filas = _fila(None, None), _fila(None, None, unidad="caja", factor=escrito)

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, _archivo(g, *filas))

    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [(3, mensaje)]
    assert not previas.de(g.obra).exists()


@pytest.mark.parametrize(("escrito", "guardado"), [(1e-10, D("1E-10")), (40, D("40"))])
def test_la_carga_guarda_el_factor_de_una_unidad_nueva(g, escrito, guardado):
    (compra,) = previas.cargar(
        g.compras, g.obra, _archivo(g, _fila(None, None, unidad="caja", factor=escrito))
    )

    compra.refresh_from_db()
    assert (compra.unidad, compra.factor) == ("caja", guardado)


@pytest.mark.parametrize(("campo", "escrito", "mensaje"), RECHAZAN, ids=map(_id, RECHAZAN))
def test_la_pantalla_rechaza_con_el_mismo_mensaje_bajo_su_campo(client, g, campo, escrito, mensaje):
    respuesta = _en_pantalla(client, g, campo, escrito)

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, f"#id_{campo}_error")) == mensaje
    assert not previas.de(g.obra).exists()


@pytest.mark.parametrize(
    ("campo", "escrito", "guardada"),
    CON_MAS_CIFRAS_QUE_LAS_QUE_SE_GUARDAN,
    ids=map(_id, CON_MAS_CIFRAS_QUE_LAS_QUE_SE_GUARDAN),
)
def test_la_pantalla_no_cuenta_las_cifras_de_lo_escrito_las_redondea_la_revision(
    client, g, campo, escrito, guardada
):
    respuesta = _en_pantalla(client, g, campo, escrito)

    assert respuesta.status_code == 302
    compra = previas.de(g.obra).get()
    assert (compra.cantidad, compra.precio) == guardada


@pytest.mark.parametrize(
    ("campo", "mensaje"),
    [("precio", PRECIO_DEMASIADO_GRANDE), ("cantidad", CANTIDAD_DEMASIADO_GRANDE)],
)
def test_un_numero_que_ni_redondearse_puede_se_rechaza_en_pantalla_bajo_su_campo(
    client, g, campo, mensaje
):
    respuesta = _en_pantalla(client, g, campo, "1e400")

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, f"#id_{campo}_error")) == mensaje
    assert elementos(respuesta.text, "[data-errores-de-la-compra]") == []
    assert not previas.de(g.obra).exists()


def test_la_carga_senala_cada_fila_y_no_guarda_ninguna(g):
    filas = (
        _fila("cantidad", "100"),
        _fila("precio", "0.00004"),
        _fila("cantidad", "0.00005"),
    )

    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, _archivo(g, *filas))

    assert [(e.fila, e.mensaje) for e in rechazo.value.errores] == [
        (3, PRECIO_AL_MENOS),
        (4, CANTIDAD_AL_MENOS),
    ]
    assert not previas.de(g.obra).exists()


def test_el_error_del_precio_sale_bajo_su_campo_y_conserva_lo_escrito(client, g):
    respuesta = _en_pantalla(client, g, "precio", "0.00004")

    pantalla = respuesta.text
    assert texto(elemento(pantalla, "#id_precio_error")) == PRECIO_AL_MENOS
    assert elementos(pantalla, "#id_cantidad_error") == []
    assert elementos(pantalla, "[data-errores-de-la-compra]") == []
    assert 'value="0.00004"' in etiqueta(pantalla, "#id_precio")
    assert 'value="10"' in etiqueta(pantalla, "#id_cantidad")


def test_el_error_de_la_cantidad_sale_bajo_su_campo(client, g):
    respuesta = _en_pantalla(client, g, "cantidad", "0.00005")

    pantalla = respuesta.text
    assert texto(elemento(pantalla, "#id_cantidad_error")) == CANTIDAD_AL_MENOS
    assert elementos(pantalla, "#id_precio_error") == []
    assert elementos(pantalla, "[data-errores-de-la-compra]") == []
    assert 'value="0.00005"' in etiqueta(pantalla, "#id_cantidad")


def test_una_fecha_posterior_al_corte_se_rechaza_en_los_errores_generales_como_hoy(client, g):
    respuesta = _en_pantalla(client, g, "fecha", "2026-10-05")

    assert respuesta.status_code == 200
    generales = texto(elemento(respuesta.text, "[data-errores-de-la-compra]"))
    assert generales == (
        "La fecha 2026-10-05 no es anterior a la fecha de corte de la obra (2026-10-01)."
    )
    assert elementos(respuesta.text, "#id_fecha_error") == []
    assert not previas.de(g.obra).exists()


def test_el_formulario_no_pide_un_minimo_ni_decimales_al_navegador(client, g):
    """Al navegador, el mínimo se lo pediría `min`, y los decimales, un `step` que no fuera «any»:
    con `step="0.0001"` no dejaría enviar 30.767142."""
    client.force_login(g.compras)
    pantalla = client.get(_nueva(g)).text

    for campo in ("cantidad", "precio"):
        entrada = etiqueta(pantalla, f"#id_{campo}")
        assert 'step="any"' in entrada
        assert "min=" not in entrada


@pytest.mark.parametrize(("campo", "escrito", "guardada"), GUARDAN, ids=map(_id, GUARDAN))
def test_lo_que_la_carga_acepta_se_corrige_en_pantalla_cambiando_solo_la_fecha(
    client, g, campo, escrito, guardada
):
    """Todo lo que la carga acepta en la tabla, con sus bordes: el mínimo y las trece cifras
    enteras. Lo que las reglas de antes no dejaban corregir, como la cantidad 0.00005 que la carga
    guardaba, ya no se carga: eso lo vigila `test_la_carga_rechaza_senalando_la_fila`."""
    (compra,) = previas.cargar(g.compras, g.obra, _archivo(g, _fila(campo, escrito)))
    client.force_login(g.compras)

    respuesta = _enviar(
        client, reverse("compras:compra_previa", args=[compra.pk]), fecha="2026-09-30"
    )

    assert respuesta.status_code == 302
    compra.refresh_from_db()
    assert compra.fecha == datetime.date(2026, 9, 30)
    assert (compra.cantidad, compra.precio) == guardada


def test_una_fila_que_redondea_a_cero_no_baja_el_precio_de_las_compras_previas(g):
    cien_a_250 = _fila("cantidad", "100")

    with pytest.raises(previas.ArchivoConErrores):
        previas.cargar(
            g.compras, g.obra, _archivo(g, cien_a_250, _fila("precio", "0.00004", cantidad=50))
        )

    assert not previas.de(g.obra).exists()
    assert previas.por_obra_y_clave([g.obra]) == {}

    previas.cargar(g.compras, g.obra, _archivo(g, cien_a_250))
    # 100 bulto por $25,000: a $250.00.
    assert previas.por_obra_y_clave([g.obra]) == {(g.obra.pk, "MAT-CEM"): (100, 25000)}


def test_con_la_segunda_fila_a_100_entran_las_dos_y_el_precio_de_las_compras_previas_es_200(g):
    filas = (_fila("cantidad", "100"), _fila("precio", "100", cantidad=50))

    assert len(previas.cargar(g.compras, g.obra, _archivo(g, *filas))) == 2

    # 150 bulto por $25,000 más $5,000: a $200.00.
    assert previas.por_obra_y_clave([g.obra]) == {(g.obra.pk, "MAT-CEM"): (150, 30000)}


def test_el_minimo_se_cambia_en_un_solo_lugar_y_el_mensaje_lo_escribe_con_sus_ceros(
    client, g, monkeypatch
):
    monkeypatch.setattr(previas, "MINIMO", D("0.0000001"))
    mensaje = "La cantidad debe ser al menos 0.0000001."

    respuesta = _en_pantalla(client, g, "cantidad", "0.00000004")
    assert texto(elemento(respuesta.text, "#id_cantidad_error")) == mensaje
    with pytest.raises(previas.ArchivoConErrores) as rechazo:
        previas.cargar(g.compras, g.obra, _archivo(g, _fila("cantidad", "0.00000004")))
    assert [e.mensaje for e in rechazo.value.errores] == [mensaje]
    # Control: con ese mínimo, lo que hoy se rechaza por debajo de 0.0001 ya entra.
    (compra,) = previas.cargar(g.compras, g.obra, _archivo(g, _fila("cantidad", "0.0000001")))
    compra.refresh_from_db()
    assert compra.cantidad == D("0.0000001")


def _minimos(modelo, campo: str) -> list[MinValueValidator]:
    validadores = modelo._meta.get_field(campo).validators
    return [v for v in validadores if isinstance(v, MinValueValidator)]


def test_el_modelo_no_declara_otro_minimo():
    assert _minimos(CompraPrevia, "cantidad") == []
    assert _minimos(CompraPrevia, "precio") == []
    # Control: el mismo filtro ve el mínimo que sí declara el precio de un renglón de pedido.
    assert [v.limit_value for v in _minimos(RenglonDePedido, "precio")] == [D("0.0001")]
