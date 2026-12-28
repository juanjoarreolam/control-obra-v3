"""«Dar de alta otro proveedor» a media cotización, en Chromium (fixture `navegador`): al regresar,
lo capturado vuelve como se dejó, con el proveedor nuevo elegido (`data-conserva-lo-capturado`,
`static/js/recargar-al-elegir.js`).

En Arboleda se pide cemento MAT-CEM (bulto) en kilo de 0.02 bulto y arena MAT-ARE en m3."""

from decimal import Decimal as D
from urllib.parse import urlsplit

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import cotizaciones, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import Cotizacion, Proveedor
from compras.tests.utiles import arboleda

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

NUEVO = "Aceros del Norte"


@pytest.fixture
def g():
    """Con el cemento en kilo y la arena requisitados, y Cemex ya dado de alta."""
    g = arboleda()
    g.cemento, g.arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    g.kilo = unidades.definir(g.compras, g.cemento, "kilo", D("0.02"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.cemento, D("100"), unidad=g.kilo)
    requisiciones.agregar(requisicion, [g.muros(1)], g.arena, D("0.5"))
    requisiciones.enviar(g.residente, requisicion)
    g.cemex = proveedores.dar_de_alta(g.compras, "Cemex")
    g.nueva = reverse("compras:nueva_cotizacion", args=[g.obra.pk])
    return g


def _abrir(navegador, g, ruta: str):
    pagina = navegador(g.compras)
    pagina.goto(ruta)
    return pagina


def _llega_a(pagina, ruta: str) -> None:
    pagina.wait_for_url(lambda url: urlsplit(url).path == ruta)


def _precio(pagina, insumo):
    return pagina.locator(f"[data-renglon='i{insumo.pk}'] input[name^=precio]")


def _unidad(pagina, insumo):
    return pagina.locator(f"[data-renglon='i{insumo.pk}'] select")


def _proveedor(pagina):
    return pagina.locator("select[name=proveedor]")


def _a_dar_de_alta(pagina) -> None:
    pagina.get_by_role("link", name="Dar de alta otro proveedor").click()
    _llega_a(pagina, reverse("compras:proveedores"))


def _dar_de_alta(pagina, nombre: str) -> None:
    formulario = pagina.locator("details.accion")
    if formulario.get_attribute("open") is None:
        formulario.locator("summary").click()
    formulario.locator("input[name=nombre]").fill(nombre)
    formulario.get_by_role("button", name="Dar de alta").click()


def _capturar(pagina, g) -> None:
    """Cemex, 3 días, unas condiciones, el cemento a $285 el bulto y la arena a $3,500 el m3."""
    _proveedor(pagina).select_option(str(g.cemex.pk))
    pagina.locator("input[name=dias_de_entrega]").fill("3")
    pagina.locator("textarea[name=otras_condiciones]").fill("Descarga por cuenta de la obra")
    _unidad(pagina, g.cemento).select_option("")
    _precio(pagina, g.cemento).fill("285")
    _precio(pagina, g.arena).fill("3500")


def _sigue_lo_capturado(pagina, g) -> None:
    expect(pagina.locator("input[name=dias_de_entrega]")).to_have_value("3")
    condiciones = pagina.locator("textarea[name=otras_condiciones]")
    expect(condiciones).to_have_value("Descarga por cuenta de la obra")
    expect(_unidad(pagina, g.cemento)).to_have_value("")
    expect(_precio(pagina, g.cemento)).to_have_value("285")
    expect(_precio(pagina, g.arena)).to_have_value("3500")


def test_al_regresar_lo_capturado_sigue_y_el_proveedor_nuevo_llega_elegido(navegador, g):
    pagina = _abrir(navegador, g, g.nueva)
    convertidas = []
    pagina.on("request", lambda p: "convertir" in p.url and convertidas.append(p.url))
    _capturar(pagina, g)

    _a_dar_de_alta(pagina)
    _dar_de_alta(pagina, "CEMEX")  # ya existe: la captura espera otro intento
    expect(pagina.get_by_text("ya existe")).to_be_visible()
    _dar_de_alta(pagina, NUEVO)
    _llega_a(pagina, g.nueva)

    _sigue_lo_capturado(pagina, g)
    expect(_proveedor(pagina).locator("option:checked")).to_have_text(NUEVO)
    # El cemento llega en kilo y se dejó en bulto: su precio no se convierte otra vez.
    assert convertidas == []
    pagina.get_by_role("button", name="Guardar cotización").click()
    _llega_a(pagina, reverse("compras:cotizaciones", args=[g.obra.pk]))
    cotizacion = Cotizacion.objects.get()
    assert (cotizacion.proveedor.nombre, cotizacion.dias_de_entrega) == (NUEVO, 3)
    capturados = {
        r.insumo.clave: (r.precio, r.unidad_de_compra)
        for r in cotizacion.renglones.select_related("insumo")
    }
    assert capturados == {"MAT-CEM": (D("285"), None), "MAT-ARE": (D("3500"), None)}


def test_volver_sin_darlo_de_alta_lo_deja_todo_como_estaba(navegador, g):
    pagina = _abrir(navegador, g, g.nueva)
    _capturar(pagina, g)

    _a_dar_de_alta(pagina)
    pagina.get_by_role("link", name="Volver", exact=True).click()
    _llega_a(pagina, g.nueva)

    _sigue_lo_capturado(pagina, g)
    expect(_proveedor(pagina)).to_have_value(str(g.cemex.pk))


def test_tras_un_rechazo_tambien_sigue_lo_que_se_mando(navegador, g):
    """La página que vuelve con su error ya trae lo mandado: nada de eso cambió a mano."""
    pagina = _abrir(navegador, g, g.nueva)
    _capturar(pagina, g)
    pagina.locator("input[name=dias_de_credito]").fill("30")
    pagina.get_by_role("button", name="Guardar cotización").click()
    expect(pagina.locator("[data-rechazo], .errorlist").first).to_be_visible()
    assert not Cotizacion.objects.exists()

    _a_dar_de_alta(pagina)
    _dar_de_alta(pagina, NUEVO)
    _llega_a(pagina, g.nueva)

    _sigue_lo_capturado(pagina, g)
    expect(pagina.locator("input[name=dias_de_credito]")).to_have_value("30")
    expect(_proveedor(pagina).locator("option:checked")).to_have_text(NUEVO)


def test_irse_a_otra_pantalla_olvida_lo_capturado(navegador, g):
    pagina = _abrir(navegador, g, g.nueva)
    _capturar(pagina, g)
    _a_dar_de_alta(pagina)

    pagina.goto(reverse("compras:cotizaciones", args=[g.obra.pk]))
    pagina.goto(g.nueva)

    expect(_precio(pagina, g.arena)).to_have_value("")
    expect(pagina.locator("input[name=dias_de_entrega]")).to_have_value("")


@pytest.mark.parametrize("como", ["recargar", "abrirla otra vez"])
def test_si_la_otra_pantalla_no_llego_la_captura_no_vuelve_con_lo_anotado(navegador, g, como):
    """La carga de la otra pantalla se detuvo y la captura sigue ahí. Al recargarla, o al entrar
    otra vez a ella, llega en blanco: solo se repone al regresar de la otra."""
    pagina = _abrir(navegador, g, g.nueva)
    _capturar(pagina, g)
    pagina.route(f"**{reverse('compras:proveedores')}**", lambda ruta: ruta.abort("aborted"))
    with pagina.expect_event("requestfailed"):
        pagina.get_by_role("link", name="Dar de alta otro proveedor").click()
    _sigue_lo_capturado(pagina, g)  # control: sigue en la captura, con lo suyo

    if como == "recargar":
        pagina.reload()
    else:
        pagina.goto(g.nueva)

    expect(_precio(pagina, g.arena)).to_have_value("")
    expect(pagina.locator("input[name=dias_de_entrega]")).to_have_value("")


def test_atras_deja_lo_que_devuelve_el_navegador_y_no_lo_anotado(navegador, g):
    """Dos capturas en la misma pestaña: la primera, solo con la arena a $3,400; de la segunda, con
    todo lo demás, se sale a dar de alta al proveedor. «Atrás» hasta la primera la deja como
    estaba."""
    pagina = _abrir(navegador, g, g.nueva)
    _precio(pagina, g.arena).fill("3400")
    pagina.goto(reverse("compras:cotizaciones", args=[g.obra.pk]))
    pagina.goto(g.nueva)
    _capturar(pagina, g)
    _a_dar_de_alta(pagina)

    # Tras contestar: si la página se va antes, la llamada se queda sin quién le conteste.
    pagina.evaluate("() => { setTimeout(() => history.go(-3), 0); }")
    _llega_a(pagina, g.nueva)

    expect(_precio(pagina, g.arena)).to_have_value("3400")
    expect(pagina.locator("input[name=dias_de_entrega]")).to_have_value("")


def test_al_corregir_la_captura_regresa_abierta_con_lo_suyo(navegador, g):
    capturada = cotizaciones.capturar(g.compras, g.obra, g.cemex, [Precio(g.arena, D("3400"))])
    ruta = reverse("compras:cotizacion", args=[capturada.pk])
    pagina = _abrir(navegador, g, ruta)
    pagina.locator("summary", has_text="Corregir").click()
    _precio(pagina, g.arena).fill("3500")

    _a_dar_de_alta(pagina)
    _dar_de_alta(pagina, NUEVO)
    _llega_a(pagina, ruta)

    expect(_precio(pagina, g.arena)).to_be_visible()
    expect(_precio(pagina, g.arena)).to_have_value("3500")
    expect(_proveedor(pagina)).to_have_value(str(Proveedor.objects.get(nombre=NUEVO).pk))
