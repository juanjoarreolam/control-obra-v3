from types import SimpleNamespace

import pytest

from tests.envio import a_donde_envia, como_datos, envio_al_abrir, lo_que_manda

_FORMULARIO = """
<p><input name="fuera" value="no"></p>
<form method="post" data-el-formulario>
  <input type="hidden" name="csrfmiddlewaretoken" value="abc">
  <input type="text" name="cantidad-1" value="2.5">
  <input type="text" name="cantidad-2">
  <input type="checkbox" name="quitar-1">
  <input type="checkbox" name="quitar-2" checked>
  <input type="radio" name="tipo" value="a">
  <input type="radio" name="tipo" value="b" checked>
  <input type="text" name="apagado" value="1" disabled>
  <select name="unidad" form="ver-1"><option value="kg" selected>kg</option></select>
  <input type="text" name="sin-nombre-en-otro" form="ver-1" value="x">
  <input type="text" value="sin nombre">
  <select name="iva">
    <option value="16">16 %</option><option value="8" selected>8 %</option>
  </select>
  <select name="otra"><option value="">Elige</option><option value="3-4">Muros</option></select>
  <select name="otra"><option value="">Elige</option></select>
  <textarea name="condiciones">
Entrega en obra</textarea>
  <input type="file" name="archivo">
  <button type="submit" name="agregar" value="1">Agregar</button>
  <input type="submit" name="enviar" value="Enviar">
</form>
"""


def test_da_lo_que_manda_el_navegador_sin_javascript():
    assert lo_que_manda(_FORMULARIO, "[data-el-formulario]") == [
        ("csrfmiddlewaretoken", "abc"),
        ("cantidad-1", "2.5"),
        ("cantidad-2", ""),
        ("quitar-2", "on"),
        ("tipo", "b"),
        ("iva", "8"),
        ("otra", ""),
        ("otra", ""),
        ("condiciones", "Entrega en obra"),
    ]


def test_como_datos_junta_los_valores_de_un_nombre():
    assert como_datos([("otra", ""), ("iva", "8"), ("otra", "3-4")]) == {
        "otra": ["", "3-4"],
        "iva": ["8"],
    }


_CON_BOTONES = """
<form data-sin-metodo><button data-buscar>Buscar</button></form>
<form method="POST" action="/ligar/" data-casillas>
  <button type="submit" data-ligar>Ligar</button>
  <button type="submit" formaction="/comparar/" data-comparar>Comparar</button>
  <button type="submit" formmethod="get" data-ver>Ver</button>
</form>
"""


def test_un_boton_envia_a_donde_dice_su_formulario_salvo_que_diga_otra_cosa():
    assert a_donde_envia(_CON_BOTONES, "[data-casillas]", "[data-ligar]") == ("post", "/ligar/")
    assert a_donde_envia(_CON_BOTONES, "[data-casillas]", "[data-comparar]") == (
        "post",
        "/comparar/",
    )
    assert a_donde_envia(_CON_BOTONES, "[data-casillas]", "[data-ver]") == ("get", "/ligar/")
    # Sin método ni dirección: GET a la página, como el navegador.
    assert a_donde_envia(_CON_BOTONES, "[data-sin-metodo]", "[data-buscar]") == ("get", "")


def test_un_boton_de_otro_formulario_no_se_encuentra():
    with pytest.raises(AssertionError, match="hay 0"):
        a_donde_envia(_CON_BOTONES, "[data-sin-metodo]", "[data-comparar]")


_CON_LO_DE_FUERA = """
<form method="post" action="/ligar/" id="casillas" data-casillas>
  <input type="checkbox" name="marcada" value="7" checked>
  <input type="hidden" name="de-otro" value="no" form="otro">
  <input type="hidden" name="propio" value="sí" form="casillas">
  <button type="submit" name="del_boton" value="7" data-ligar>Ligar 1 factura</button>
  <button type="button" name="ayuda" value="1" data-ayuda>Ayuda</button>
  <button type="reset" data-limpiar>Limpiar</button>
  <input type="submit" name="guardar" value="Guardar" data-guardar>
  <input type="button" value="Nada" data-nada>
</form>
<input type="hidden" name="sku" value="TUB-4" form="casillas">
<input type="hidden" name="ajeno" value="no" form="otro">
<input type="hidden" name="suelto" value="no">
<button type="submit" form="casillas" formaction="/tomar/" data-confirmar>Confirmar</button>
<button type="submit" form="otro" data-de-otro>Otro</button>
<form id="otro" data-otro><button data-ligar>Ligar</button></form>
"""


def test_lo_de_fuera_que_nombra_al_formulario_viaja_con_el():
    assert lo_que_manda(_CON_LO_DE_FUERA, "[data-casillas]") == [
        ("marcada", "7"),
        ("propio", "sí"),
        ("sku", "TUB-4"),
    ]
    assert lo_que_manda(_CON_LO_DE_FUERA, "[data-otro]") == [("de-otro", "no"), ("ajeno", "no")]


def test_de_los_botones_viaja_solo_el_que_se_pulsa_si_lleva_nombre():
    con_ligar = lo_que_manda(_CON_LO_DE_FUERA, "[data-casillas]", "[data-ligar]")
    con_guardar = lo_que_manda(_CON_LO_DE_FUERA, "[data-casillas]", "[data-guardar]")
    con_confirmar = lo_que_manda(_CON_LO_DE_FUERA, "[data-casillas]", "[data-confirmar]")

    assert con_ligar == [("marcada", "7"), ("propio", "sí"), ("sku", "TUB-4"), ("del_boton", "7")]
    assert con_guardar == [
        ("marcada", "7"),
        ("propio", "sí"),
        ("sku", "TUB-4"),
        ("guardar", "Guardar"),
    ]
    assert con_confirmar == [
        ("marcada", "7"),
        ("propio", "sí"),
        ("sku", "TUB-4"),
    ]  # sin nombre: no deja par


def test_un_boton_de_fuera_que_nombra_al_formulario_lo_envia():
    assert a_donde_envia(_CON_LO_DE_FUERA, "[data-casillas]", "[data-confirmar]") == (
        "post",
        "/tomar/",
    )
    with pytest.raises(AssertionError, match="hay 0"):
        a_donde_envia(_CON_LO_DE_FUERA, "[data-casillas]", "[data-de-otro]")


@pytest.mark.parametrize("boton", ["[data-ayuda]", "[data-limpiar]", "[data-nada]"])
def test_un_boton_que_no_es_de_envio_no_envia_nada(boton):
    with pytest.raises(AssertionError, match="no envía el formulario"):
        a_donde_envia(_CON_LO_DE_FUERA, "[data-casillas]", boton)
    with pytest.raises(AssertionError, match="no envía el formulario"):
        lo_que_manda(_CON_LO_DE_FUERA, "[data-casillas]", boton)
    # Control: el de envío del mismo formulario, sí.
    assert a_donde_envia(_CON_LO_DE_FUERA, "[data-casillas]", "[data-guardar]") == (
        "post",
        "/ligar/",
    )


class _Navegador:
    """Un cliente de pruebas de mentira: cada GET pinta el formulario protegido con otro token, y
    un formulario sin marca al lado."""

    def __init__(self, estado: int = 200):
        self.estado = estado
        self.abiertas = 0

    def get(self, url):
        self.abiertas += 1
        html = (
            '<form data-buscar><input name="q" value="cemento"></form>'
            '<form method="post" data-enviar-una-vez>'
            f'<input type="hidden" name="token" value="token-{self.abiertas}">'
            '<input name="cantidad" value="4"></form>'
        )
        return SimpleNamespace(status_code=self.estado, content=html.encode())


def test_al_abrir_da_lo_que_manda_el_formulario_protegido_con_su_token():
    navegador = _Navegador()

    primero = envio_al_abrir(navegador, "/pedido/nuevo/")
    segundo = envio_al_abrir(navegador, "/pedido/nuevo/")

    assert primero == {"token": ["token-1"], "cantidad": ["4"]}
    assert segundo == {"token": ["token-2"], "cantidad": ["4"]}
    assert envio_al_abrir(navegador, "/pedido/nuevo/", "[data-buscar]") == {"q": ["cemento"]}


def test_al_abrir_da_tambien_el_par_del_boton_que_se_pulsa():
    class _ConBoton:
        def get(self, url):
            html = (
                '<form method="post" data-enviar-una-vez><input name="cantidad" value="4">'
                '<button type="submit" name="del_boton" value="9" data-ligar>Ligar</button></form>'
            )
            return SimpleNamespace(status_code=200, content=html.encode())

    assert envio_al_abrir(_ConBoton(), "/ligar/") == {"cantidad": ["4"]}
    assert envio_al_abrir(_ConBoton(), "/ligar/", boton="[data-ligar]") == {
        "cantidad": ["4"],
        "del_boton": ["9"],
    }


def test_al_abrir_una_pantalla_que_no_abre_falla():
    with pytest.raises(AssertionError, match="respondió 403"):
        envio_al_abrir(_Navegador(estado=403), "/pedido/nuevo/")
