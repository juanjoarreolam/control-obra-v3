"""El ayudante que recorta la página al elemento que una prueba vigila (`tests.elementos`)."""

import pytest

from tests.elementos import (
    elegida,
    elemento,
    elementos,
    etiqueta,
    mensajes,
    mensajes_con_su_nivel,
    opciones,
    texto,
)

PAGINA = """<nav id="menu"><a href="/obras/1/">Bosques Arboleda</a></nav>
<main id="contenido">
  <section data-mis-obras>
    <div class="tabla"><div><a href="/obras/1/">Bosques &amp; Arboleda</a></div></div>
    <input name="buscar"><br/>
  </section>
  <ul><li data-renglon="1">Cemento</li><li data-renglon="2">Varilla <b>3/8</b></li></ul>
</main>"""

# Como los pinta `base.html`: cada mensaje con su icono y su nivel, en la lista de mensajes. Fuera
# de ella, una nota de la pantalla con la misma clase, que no es un mensaje.
CON_MENSAJES = """<main id="contenido">
  <p class="mensaje mensaje--warning">El administrador aún no da de alta las empresas del grupo.</p>
  <ul class="mensajes" data-mensajes>
    <li class="mensaje mensaje--success" data-mensaje data-nivel="success">
      <svg class="icono" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/></svg>
      <span>Versión 2 de Bosques &amp; Arboleda publicada:
        3 pendientes.</span>
    </li>
    <li class="mensaje mensaje--warning extra" data-mensaje data-nivel="info">
      <svg class="icono" viewBox="0 0 24 24"><path d="M12 3.5l9.5 16.5h-19z"/></svg>
      <span>No casó: «Losa plana» en «Edificio 3».</span>
    </li>
  </ul>
  <p>No casó: lo que dice la página, fuera de los mensajes.</p>
</main>"""


def test_recorta_al_elemento_marcado_aunque_traiga_otros_iguales_dentro():
    obras = elemento(PAGINA, "[data-mis-obras]")

    assert obras.startswith("<section data-mis-obras>")
    assert obras.endswith("</section>")
    assert "Bosques &amp; Arboleda</a></div></div>" in obras
    assert '<input name="buscar"><br/>' in obras
    assert "Cemento" not in obras
    assert (
        elemento(PAGINA, "#menu") == '<nav id="menu"><a href="/obras/1/">Bosques Arboleda</a></nav>'
    )


def test_distingue_los_renglones_por_el_valor_de_su_marca():
    assert elementos(PAGINA, "[data-renglon]") == [
        '<li data-renglon="1">Cemento</li>',
        '<li data-renglon="2">Varilla <b>3/8</b></li>',
    ]
    assert elemento(PAGINA, '[data-renglon="2"]') == '<li data-renglon="2">Varilla <b>3/8</b></li>'
    assert elemento(PAGINA, "[data-renglon=1]") == '<li data-renglon="1">Cemento</li>'


def test_falla_si_no_hay_un_solo_elemento_o_la_marca_es_una_clase():
    with pytest.raises(AssertionError, match="hay 0"):
        elemento(PAGINA, "#pendientes")
    with pytest.raises(AssertionError, match="hay 2"):
        elemento(PAGINA, "[data-renglon]")
    with pytest.raises(ValueError, match="no es una marca"):
        elemento(PAGINA, ".tabla")


def test_da_la_etiqueta_que_abre_el_elemento_marcado_sin_lo_que_trae_dentro():
    formularios = (
        '<form method="post" title="a > b" data-captura data-con-error>'
        '<input name="t" data-con-error></form><form data-con-error></form>'
    )

    assert etiqueta(formularios, "[data-captura]") == (
        '<form method="post" title="a > b" data-captura data-con-error>'
    )
    assert etiqueta(PAGINA, "[data-mis-obras]") == "<section data-mis-obras>"
    assert etiqueta(PAGINA, '[data-renglon="2"]') == '<li data-renglon="2">'
    with pytest.raises(AssertionError, match="hay 0"):
        etiqueta(PAGINA, "#pendientes")
    with pytest.raises(AssertionError, match="hay 2"):
        etiqueta(PAGINA, "[data-renglon]")


def test_lee_los_mensajes_en_su_orden_como_se_leen():
    assert mensajes(CON_MENSAJES) == [
        "Versión 2 de Bosques & Arboleda publicada: 3 pendientes.",
        "No casó: «Losa plana» en «Edificio 3».",
    ]


def test_lee_cada_mensaje_con_el_nivel_de_su_marca_y_solo_los_de_la_lista():
    # El nivel sale de `data-nivel`, no de la clase (el segundo dice «warning» en su clase); la
    # nota de la pantalla con la misma clase no es un mensaje.
    assert mensajes_con_su_nivel(CON_MENSAJES) == [
        ("Versión 2 de Bosques & Arboleda publicada: 3 pendientes.", "success"),
        ("No casó: «Losa plana» en «Edificio 3».", "info"),
    ]
    sin_su_nivel = CON_MENSAJES.replace(' data-nivel="info"', "")
    with pytest.raises(AssertionError, match="sin su nivel"):
        mensajes_con_su_nivel(sin_su_nivel)
    with pytest.raises(AssertionError, match=r"\[data-mensajes\].*hay 0"):
        mensajes_con_su_nivel(PAGINA)


def test_lee_el_texto_de_un_elemento_sin_etiquetas_ni_entidades_y_con_los_espacios_juntos():
    assert texto(elemento(PAGINA, "[data-mis-obras]")) == "Bosques & Arboleda"
    assert texto(elemento(PAGINA, "[data-renglon=2]")) == "Varilla 3/8"


def test_sin_lista_de_mensajes_falla_en_vez_de_leer_ninguno():
    with pytest.raises(AssertionError, match=r"\[data-mensajes\].*hay 0"):
        mensajes(PAGINA)


# Como pinta Django un selector: con el rótulo de la que dejó de aplicar y una marca propia.
SELECTOR = """<select name="u-1" data-ya-no-aplica="7">
  <option value="">KG (de Opus)</option>
  <option value="3">1 COSTAL &amp; MEDIO = 75 KG</option>
  <option value="7" selected>PZA (ya no aplica)</option>
</select>"""


def test_lee_las_opciones_de_un_selector_y_la_elegida_como_se_leen():
    assert opciones(SELECTOR) == [
        ("", "KG (de Opus)"),
        ("3", "1 COSTAL & MEDIO = 75 KG"),
        ("7", "PZA (ya no aplica)"),
    ]
    assert elegida(SELECTOR) == "7"


def test_sin_una_opcion_elegida_falla_en_vez_de_leer_ninguna():
    with pytest.raises(ValueError, match="not enough values"):
        elegida(SELECTOR.replace(" selected", ""))
