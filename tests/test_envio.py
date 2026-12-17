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


def test_al_abrir_una_pantalla_que_no_abre_falla():
    with pytest.raises(AssertionError, match="respondió 403"):
        envio_al_abrir(_Navegador(estado=403), "/pedido/nuevo/")
