"""Quien no ve la bolsa lee el reporte de costo sin ella (#430, `CONTEXT.md`, «Bolsa de la obra», y
enmienda del ADR 0016): sin su renglón y con el presupuesto y el real sin ella. Quien la ve lo lee
completo: control de obra y contabilidad abren el reporte, pero de los tres solo dirección la ve.

La misma obra de `test_costo`:

    bolsa, en `(%)mo`                374.40288     su total, al centavo: 374.40
    presupuesto sin ella          53,317.3332   materiales 40,837.2372, mano de obra 12,480.096
    presupuesto con ella          53,691.7332   con la bolsa al centavo (la explosión: 53,691.73608)
    total de Opus                 53,690.40     Opus redondea cada concepto: -1.3332

Y `con_bolsa`, en la semana de la obra que empieza en lunes:

    Antes de la app   nómina previa                           3,000.00
    mar 06/10         5 pares de guantes de la bolsa a 27.47    137.35   semana del 05/10
    mar 20/10         nómina de la semana                     5,000.00   semana del 19/10
                      Muros 1 al 50 %: 2,220 ganados

Con la bolsa el real es 8,137.35, y su % de costo, 15.2 %. Sin ella, 8,000 y 15.0 %. El % físico
es 4.2 % para los dos: 2,220 de 53,317.3332.

Ninguna prueba escribe en `con_bolsa`: se arma una sola vez por módulo (`_mundo`) y cada prueba la
recibe recién leída de la base.
"""

import contextlib
import datetime
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
import time_machine
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import override_settings
from django.urls import reverse

import archivos
from archivos.memoria import EnMemoria
from avance.tests.utiles import el_maistro
from compras import bolsa, empresas, pedidos, proveedores, recepciones
from compras.models import Empresa, Proveedor
from compras.tests.test_recepciones import FOTO
from compras.tests.utiles import Arboleda, arboleda
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from nomina import previa, semanal
from obras.models import Obra
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from presupuesto.models import Presupuesto
from programa import semanas
from reportes import costo
from reportes.tests import test_costo as base
from reportes.tests.test_excel import _bloque, _libro
from reportes.tests.test_excel import _filas as _filas_del_libro
from tests.elementos import elemento, elementos, texto_corrido
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

_hoy, foto = base._hoy, base.foto
_HASHER_RAPIDO = ["django.contrib.auth.hashers.MD5PasswordHasher"]

HOY = base.HOY
MARTES_6 = datetime.date(2026, 10, 6)

LA_BOLSA = D("374.40")
RECIBIDO = D("137.35")
PRESUPUESTO_SIN_ELLA = D("53317.33")
PRESUPUESTO_CON_ELLA = D("53691.73")
REAL_SIN_ELLA = D("8000.00")
REAL_CON_ELLA = D("8137.35")
TOTAL_DE_OPUS = D("53690.40")


def _recibir_de_la_bolsa(g, almacenista, cemex, robledo, foto) -> None:
    """5 pares de guantes de la bolsa a 27.47: 137.35 sin IVA."""
    articulo = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("5"))
    renglon = pedidos.Renglon(articulo, D("5"), D("27.47"))
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, [renglon])
    (pares,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {pares: D("5")}, ficha_de_la_foto=foto(pedido))


@dataclass(frozen=True)
class _Mundo:
    """Los pk de lo que arma `_armar`: tras el rollback de cada prueba, los objetos de Python
    que se hubieran compartido quedarían viejos."""

    obra: int
    presupuesto: int
    residente: int
    compras: int
    direccion: int
    cemex: int
    robledo: int


@pytest.fixture(scope="module")
def _mundo(django_db_setup, django_db_blocker):
    """`con_bolsa`, armada una vez para el módulo y deshecha al terminar. Los fixtures autouse de
    función (el hasher barato, el reloj) aún no corren a esta altura: se ponen aquí."""
    memoria = EnMemoria()
    with django_db_blocker.unblock():
        anterior = archivos.usar(memoria)
        try:
            with override_settings(PASSWORD_HASHERS=_HASHER_RAPIDO), transaction.atomic():
                yield _armar(memoria)
                transaction.set_rollback(True)
        finally:
            archivos.usar(anterior)


@contextlib.contextmanager
def _el_dia(dia: datetime.date):
    """`base._el_dia`, para el mundo del módulo, que no tiene el `time_machine` de la prueba."""
    destino = datetime.datetime.combine(dia, datetime.time(15), tzinfo=datetime.UTC)
    with time_machine.travel(destino, tick=False):
        yield


def _armar(memoria) -> _Mundo:
    """Lo que armaban por prueba `g`, `almacenista`, `cemex`, `robledo`, `foto` y `rh` de
    `test_costo`, y luego `con_bolsa`."""
    with _el_dia(HOY):
        g = arboleda()
        almacenista = crear_usuario("almacenista")
        asignar(almacenista, "almacenista", g.obra)
        cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
        robledo = empresas.dar_de_alta(
            crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
        )
        rh = crear_usuario("recursos-humanos")
        asignar(rh, "recursos-humanos", g.obra)
        previa.guardar(rh, g.obra, datetime.date(2026, 9, 30), D("3000"))

    def subir_foto(pedido):
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        memoria.subir(subida.url, FOTO, subida.cabeceras)
        return subida.ficha

    with _el_dia(MARTES_6):
        _recibir_de_la_bolsa(g, almacenista, cemex, robledo, subir_foto)
    with _el_dia(HOY):
        semanal.guardar(rh, g.obra, semanas.en_curso(g.obra), {el_maistro(g.obra): D("5000")})
        capturar_con_foto(
            memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=el_maistro(g.obra)
        )
    return _Mundo(
        g.obra.pk,
        g.presupuesto.pk,
        g.residente.pk,
        g.compras.pk,
        g.direccion.pk,
        cemex.pk,
        robledo.pk,
    )


@pytest.fixture
def con_bolsa(_mundo):
    """La obra del docstring del módulo, recién leída."""
    usuarios = get_user_model().objects.in_bulk(
        [_mundo.residente, _mundo.compras, _mundo.direccion]
    )
    return Arboleda(
        Obra.objects.get(pk=_mundo.obra),
        Presupuesto.objects.get(pk=_mundo.presupuesto),
        usuarios[_mundo.residente],
        usuarios[_mundo.compras],
        usuarios[_mundo.direccion],
    )


# La obra que solo tuvo gasto de la bolsa: otra, porque la del mundo ya trae nómina y avance. Con
# otros nombres, para no chocar con los usuarios del mundo; el proveedor y la empresa, los suyos.


@pytest.fixture
def g(_mundo):
    return arboleda(obra="Real de Minas", sufijo="-sola")


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista-sola")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def cemex(_mundo):
    return Proveedor.objects.get(pk=_mundo.cemex)


@pytest.fixture
def robledo(_mundo):
    return Empresa.objects.get(pk=_mundo.robledo)


def _con_el_rol(clave, obra):
    usuario = crear_usuario(f"con-{clave}")
    asignar(usuario, clave, obra)
    return usuario


def _pantalla(client, usuario, vista, obra) -> str:
    client.force_login(usuario)
    return client.get(reverse(vista, args=[obra.pk])).text


def _de_la_obra(client, usuario, obra) -> str:
    return _pantalla(client, usuario, "reportes:obra", obra)


def _del_total(html: str, columna: str) -> str:
    return elemento(elemento(html, "[data-total]"), f"[data-etiqueta={columna}]")


# La vista de la obra.


@pytest.mark.parametrize("clave", ["control-de-obra", "contabilidad"])
def test_sin_ver_la_bolsa_la_obra_no_lleva_su_renglon_ni_su_bloque(client, con_bolsa, clave):
    html = _de_la_obra(client, _con_el_rol(clave, con_bolsa.obra), con_bolsa.obra)

    contenido = elemento(html, "#contenido")
    assert "data-renglon-de-la-bolsa" not in html
    assert "bolsa" not in contenido.lower()  # ni su bloque ni el nombre en el lado de la hoja
    assert "Total de la bolsa" not in html
    assert "Recibido de ella" not in html
    # Control: la misma pantalla sí dice todo lo demás.
    assert "Materiales y equipo" in elemento(html, "[data-por-tipo]")
    assert "Sin partida de control" in elemento(html, "[data-por-tipo]")
    assert "Cuadre del almacén" in contenido
    assert "Nómina" in contenido


def test_direccion_sigue_viendo_su_renglon_y_su_bloque(client, con_bolsa):
    html = _de_la_obra(client, con_bolsa.direccion, con_bolsa.obra)

    renglon = elemento(html, "[data-renglon-de-la-bolsa]")
    assert muestra_monto(renglon, LA_BOLSA)
    assert muestra_monto(renglon, RECIBIDO)
    contenido = elemento(html, "#contenido")
    assert "Total de la bolsa" in contenido
    assert "Recibido de ella, sin IVA" in contenido


def test_cada_total_es_menor_que_el_de_direccion_exactamente_en_su_cifra(client, con_bolsa):
    obra = con_bolsa.obra
    completa = _de_la_obra(client, con_bolsa.direccion, obra)
    sin_ella = _de_la_obra(client, _con_el_rol("control-de-obra", obra), obra)

    assert muestra_monto(_del_total(completa, "Presupuesto"), PRESUPUESTO_CON_ELLA)
    assert muestra_monto(_del_total(completa, "Real"), REAL_CON_ELLA)
    assert muestra_monto(_del_total(sin_ella, "Presupuesto"), PRESUPUESTO_SIN_ELLA)
    assert muestra_monto(_del_total(sin_ella, "Real"), REAL_SIN_ELLA)
    # La diferencia real menos ganado también va sin ella: 8,000 - 2,220.
    assert muestra_monto(_del_total(sin_ella, "Real menos ganado"), D("5780.00"))
    assert muestra_monto(_del_total(completa, "Real menos ganado"), D("5917.35"))


def test_sin_ver_la_bolsa_sus_montos_no_salen_en_ningun_lado_de_la_obra(client, con_bolsa):
    obra = con_bolsa.obra
    completa = _de_la_obra(client, con_bolsa.direccion, obra)
    sin_ella = _de_la_obra(client, _con_el_rol("control-de-obra", obra), obra)

    for monto in (LA_BOLSA, RECIBIDO, PRESUPUESTO_CON_ELLA, REAL_CON_ELLA):
        assert muestra_monto(completa, monto)
        assert not muestra_monto(sin_ella, monto)


def test_la_regla_es_el_permiso_de_ver_la_bolsa_y_no_el_rol(client, con_bolsa):
    admin = crear_administrador("admin-de-roles")
    obra = con_bolsa.obra
    sin_el_permiso = con_rol(
        admin, crear_usuario("sin-el-permiso"), obra, Accion.VER_REPORTES, Accion.VER_COSTOS
    )
    con_el_permiso = con_rol(
        admin,
        crear_usuario("con-el-permiso"),
        obra,
        Accion.VER_REPORTES,
        Accion.VER_COSTOS,
        Accion.VER_BOLSA,
    )

    assert "data-renglon-de-la-bolsa" not in _de_la_obra(client, sin_el_permiso, obra)
    assert "data-renglon-de-la-bolsa" in _de_la_obra(client, con_el_permiso, obra)


# La nota del redondeo de Opus: su total, frente al de la pantalla, deduciría la bolsa.


def test_direccion_lee_la_nota_del_redondeo_de_opus_con_la_misma_cifra(client, con_bolsa):
    html = _de_la_obra(client, con_bolsa.direccion, con_bolsa.obra)

    nota = elemento(html, "[data-redondeo-de-opus]")
    assert "El total de Opus de los presupuestos vigentes es $53,690.40" in nota


def test_sin_ver_la_bolsa_no_sale_la_nota_del_redondeo_de_opus(client, con_bolsa):
    obra = con_bolsa.obra

    html = _de_la_obra(client, _con_el_rol("control-de-obra", obra), obra)

    assert "data-redondeo-de-opus" not in html
    assert "Opus redondea" not in html
    assert not muestra_monto(html, TOTAL_DE_OPUS)
    # Control: la nota de su mano de obra, que también nombra a Opus, sí sale.
    assert "el real es la nómina más las cuotas" in elemento(html, "[data-por-tipo]")


def test_sin_ver_la_bolsa_el_reporte_no_trae_con_que_deducirla(con_bolsa):
    completo = costo.de_la_obra(con_bolsa.obra, HOY, con_bolsa=True)
    sin_ella = costo.de_la_obra(con_bolsa.obra, HOY, con_bolsa=False)

    assert completo.redondeo_de_opus == D("-1.3332")
    assert sin_ella.importe_de_opus is None
    assert sin_ella.redondeo_de_opus is None


# La vista por semana.


def _de_las_semanas(client, usuario, obra) -> str:
    return _pantalla(client, usuario, "reportes:semanas", obra)


def _filas(reporte) -> list[tuple]:
    return [
        (f.semana and f.semana.inicio, f.ganado, f.real, f.ganado_acumulado, f.real_acumulado)
        for f in reporte.filas
    ]


def _ultima_fila(html: str) -> str:
    return elementos(html, "[data-fila-de-semana]")[-1]


def test_sin_ver_la_bolsa_el_real_y_sus_acumulados_van_sin_lo_recibido_y_no_abre_su_semana(
    con_bolsa,
):
    completo = costo.por_semana(con_bolsa.obra, HOY, con_bolsa=True)
    sin_ella = costo.por_semana(con_bolsa.obra, HOY, con_bolsa=False)

    assert _filas(completo) == [
        (None, 0, D("3000"), 0, D("3000")),
        (datetime.date(2026, 10, 5), 0, RECIBIDO, 0, D("3137.35")),  # solo los guantes
        (datetime.date(2026, 10, 12), 0, 0, 0, D("3137.35")),
        (datetime.date(2026, 10, 19), D("2220"), D("5000"), D("2220"), REAL_CON_ELLA),
    ]
    assert _filas(sin_ella) == [
        (None, 0, D("3000"), 0, D("3000")),
        (datetime.date(2026, 10, 19), D("2220"), D("5000"), D("2220"), REAL_SIN_ELLA),
    ]


def test_sin_ver_la_bolsa_el_de_costo_es_el_real_sin_ella_entre_el_total_sin_ella(con_bolsa):
    completo = costo.por_semana(con_bolsa.obra, HOY, con_bolsa=True)
    sin_ella = costo.por_semana(con_bolsa.obra, HOY, con_bolsa=False)

    assert completo.presupuesto == D("53691.7332")
    assert sin_ella.presupuesto == D("53317.3332")
    assert completo.filas[-1].de_costo == D("8137.35") * 100 / D("53691.7332")
    assert sin_ella.filas[-1].de_costo == D("8000") * 100 / D("53317.3332")


def test_la_pantalla_de_cada_uno_dice_su_real_y_su_de_costo_y_el_mismo_fisico(client, con_bolsa):
    obra = con_bolsa.obra

    completa = _de_las_semanas(client, con_bolsa.direccion, obra)
    sin_ella = _de_las_semanas(client, _con_el_rol("contabilidad", obra), obra)

    assert ">15.2 %<" in elemento(_ultima_fila(completa), "[data-de-costo]")
    assert ">15.0 %<" in elemento(_ultima_fila(sin_ella), "[data-de-costo]")
    assert muestra_monto(_ultima_fila(completa), REAL_CON_ELLA)
    assert muestra_monto(_ultima_fila(sin_ella), REAL_SIN_ELLA)
    # Control: el % físico nunca llevó la bolsa.
    assert ">4.2 %<" in elemento(_ultima_fila(completa), "[data-fisico]")
    assert ">4.2 %<" in elemento(_ultima_fila(sin_ella), "[data-fisico]")
    assert len(elementos(completa, "[data-fila-de-semana]")) == 4
    assert len(elementos(sin_ella, "[data-fila-de-semana]")) == 2


def test_una_obra_que_solo_tuvo_gasto_de_la_bolsa_no_abre_semanas_a_quien_no_la_ve(
    client, g, almacenista, cemex, robledo, foto
):
    _recibir_de_la_bolsa(g, almacenista, cemex, robledo, foto)

    completa = _de_las_semanas(client, g.direccion, g.obra)
    sin_ella = _de_las_semanas(client, _con_el_rol("control-de-obra", g.obra), g.obra)

    assert len(elementos(completa, "[data-fila-de-semana]")) == 2
    assert muestra_monto(_ultima_fila(completa), RECIBIDO)
    assert len(elementos(sin_ella, "[data-fila-de-semana]")) == 1
    assert "no tiene semanas con costo ni avance" in elemento(sin_ella, "[data-sin-semanas]")
    assert not muestra_monto(sin_ella, RECIBIDO)


def test_la_nota_de_por_semana_deja_de_nombrar_la_bolsa(client, con_bolsa):
    obra = con_bolsa.obra

    completa = _de_las_semanas(client, con_bolsa.direccion, obra)
    sin_ella = _de_las_semanas(client, _con_el_rol("control-de-obra", obra), obra)

    assert "lo recibido de la bolsa" in elemento(completa, "[data-nota-de-las-semanas]")
    base_completa = elemento(completa, "[data-base-de-los-porcentajes]")
    assert "sin la bolsa" in base_completa
    assert muestra_monto(base_completa, PRESUPUESTO_CON_ELLA)
    assert "bolsa" not in elemento(sin_ella, "#contenido").lower()
    # Control: siguen las dos notas, con lo que sí cuenta y con su base.
    assert "la nómina de la semana" in elemento(sin_ella, "[data-nota-de-las-semanas]")
    base_sin_ella = elemento(sin_ella, "[data-base-de-los-porcentajes]")
    assert muestra_monto(base_sin_ella, PRESUPUESTO_SIN_ELLA)
    assert not muestra_monto(sin_ella, PRESUPUESTO_CON_ELLA)


# La respuesta de cada vista, en un renglón bajo el título, sin recorrer la tabla.


@pytest.mark.parametrize("vista", ["reportes:obra", "reportes:semanas"])
def test_bajo_el_titulo_va_el_real_contra_el_ganado_y_el_avance_de_cada_quien(
    client, con_bolsa, vista
):
    obra = con_bolsa.obra

    completa = _pantalla(client, con_bolsa.direccion, vista, obra)
    sin_ella = _pantalla(client, _con_el_rol("control-de-obra", obra), vista, obra)

    # 5,917.35 y 5,780.00 entre los 2,220 ganados; 2,220 de 53,317.3332.
    assert _en_un_renglon(completa) == [
        "Real $8,137.35 contra ganado $2,220.00: $5,917.35 (+266.5 %)",
        "Avance físico 4.2 %",
    ]
    assert _en_un_renglon(sin_ella) == [
        "Real $8,000.00 contra ganado $2,220.00: $5,780.00 (+260.4 %)",
        "Avance físico 4.2 %",
    ]


def _en_un_renglon(html: str) -> list[str]:
    renglon = elemento(html, "[data-en-un-renglon]")
    return [
        texto_corrido(elemento(renglon, marca))
        for marca in ("[data-real-y-ganado]", "[data-avance]")
    ]


# El Excel de las dos vistas dice lo mismo que su pantalla, para cada uno.


def _del_excel(client, usuario, vista, obra) -> list[tuple]:
    client.force_login(usuario)
    return _filas_del_libro(_libro(client.get(reverse(vista, args=[obra.pk]))))


def _texto(filas) -> str:
    """Las celdas del libro como texto, para `muestra_monto`, que las busca como en una pantalla;
    los importes ya vienen a centavos."""
    return " | ".join(str(celda) for fila in filas for celda in fila if celda is not None)


def _renglones_de_la_tabla(filas) -> dict:
    return {fila[0]: fila for fila in _bloque(filas, "Tipo de insumo")}


def test_el_excel_de_la_obra_sin_ver_la_bolsa_va_sin_su_renglon_su_bloque_ni_sus_montos(
    client, con_bolsa
):
    obra = con_bolsa.obra
    con_ella = _del_excel(client, con_bolsa.direccion, "reportes:obra_excel", obra)
    sin_ella = _del_excel(client, _con_el_rol("control-de-obra", obra), "reportes:obra_excel", obra)

    assert "Bolsa de la obra" in _renglones_de_la_tabla(con_ella)
    assert _bloque(con_ella, "Bolsa de la obra", "Importe")
    assert "Bolsa de la obra" not in _renglones_de_la_tabla(sin_ella)
    assert "bolsa" not in _texto(sin_ella).lower()
    assert "Opus redondea" not in _texto(sin_ella)
    for monto in (LA_BOLSA, RECIBIDO, PRESUPUESTO_CON_ELLA, REAL_CON_ELLA, TOTAL_DE_OPUS):
        assert muestra_monto(_texto(con_ella), monto)
        assert not muestra_monto(_texto(sin_ella), monto)
    # Control: lo demás sigue en el libro, en el mismo orden que la pantalla.
    assert list(_renglones_de_la_tabla(sin_ella)) == [
        "Materiales y equipo",
        "Mano de obra",
        "Subcontrato",
        "Sin partida de control",
        "Total",
    ]
    assert _bloque(sin_ella, "Cuadre del almacén")


def test_el_excel_de_la_obra_dice_los_totales_de_la_pantalla_de_cada_uno(client, con_bolsa):
    obra = con_bolsa.obra
    control = _con_el_rol("control-de-obra", obra)

    for usuario, presupuesto, real in (
        (con_bolsa.direccion, PRESUPUESTO_CON_ELLA, REAL_CON_ELLA),
        (control, PRESUPUESTO_SIN_ELLA, REAL_SIN_ELLA),
    ):
        html = _de_la_obra(client, usuario, obra)
        total = _renglones_de_la_tabla(_del_excel(client, usuario, "reportes:obra_excel", obra))[
            "Total"
        ]
        assert muestra_monto(_del_total(html, "Presupuesto"), presupuesto)
        assert muestra_monto(_del_total(html, "Real"), real)
        assert (D(str(total[1])), D(str(total[3]))) == (presupuesto, real)


def test_la_nota_del_redondeo_de_opus_del_excel_es_de_quien_ve_la_bolsa(client, con_bolsa):
    obra = con_bolsa.obra

    con_ella = _del_excel(client, con_bolsa.direccion, "reportes:obra_excel", obra)
    sin_ella = _del_excel(client, _con_el_rol("contabilidad", obra), "reportes:obra_excel", obra)

    notas_con_ella = [f[1] for f in _bloque(con_ella, "Reporte de costo") if f[0] == "Nota"]
    notas_sin_ella = [f[1] for f in _bloque(sin_ella, "Reporte de costo") if f[0] == "Nota"]
    assert [nota for nota in notas_con_ella if "$53,690.40" in nota]
    assert notas_sin_ella == []  # sin contratos, la del redondeo era la única del pie
    # Control: el pie de quien no la ve sí está.
    datos = {fila[0]: fila[1] for fila in _bloque(sin_ella, "Reporte de costo")}
    assert datos["Obra"] == "Bosques Arboleda"


def test_el_excel_por_semana_de_cada_uno_dice_lo_que_su_pantalla(client, con_bolsa):
    obra = con_bolsa.obra
    control = _con_el_rol("control-de-obra", obra)

    for usuario, filas, real, de_costo in (
        (con_bolsa.direccion, 4, REAL_CON_ELLA, D("15.2")),
        (control, 2, REAL_SIN_ELLA, D("15.0")),
    ):
        html = _de_las_semanas(client, usuario, obra)
        libro = _del_excel(client, usuario, "reportes:semanas_excel", obra)
        semanas_del_libro = _bloque(libro, "Semana del")
        assert len(semanas_del_libro) == len(elementos(html, "[data-fila-de-semana]")) == filas
        assert D(str(semanas_del_libro[-1][6])) == real  # real acumulado
        assert muestra_monto(_ultima_fila(html), real)
        assert D(str(semanas_del_libro[-1][8])) == de_costo
        assert f">{de_costo} %<" in elemento(_ultima_fila(html), "[data-de-costo]")
        assert D(str(semanas_del_libro[-1][7])) == D("4.2")  # el % físico, el mismo para los dos


def test_el_excel_por_semana_sin_ver_la_bolsa_no_la_nombra_ni_trae_sus_montos(client, con_bolsa):
    obra = con_bolsa.obra

    con_ella = _del_excel(client, con_bolsa.direccion, "reportes:semanas_excel", obra)
    sin_ella = _del_excel(client, _con_el_rol("contabilidad", obra), "reportes:semanas_excel", obra)

    assert "bolsa" in _texto(con_ella).lower()
    assert "bolsa" not in _texto(sin_ella).lower()
    for monto in (RECIBIDO, PRESUPUESTO_CON_ELLA, REAL_CON_ELLA):
        assert muestra_monto(_texto(con_ella), monto)
        assert not muestra_monto(_texto(sin_ella), monto)
    # Control: la base del % de costo de quien no la ve, en sus datos y en su nota.
    datos = {fila[0]: fila[1] for fila in _bloque(sin_ella, "Reporte de costo")}
    assert D(str(datos["Presupuesto total"])) == PRESUPUESTO_SIN_ELLA
    assert muestra_monto(_texto(sin_ella), PRESUPUESTO_SIN_ELLA)


# La vista por partida ya no lleva la bolsa: sus cifras son las mismas para todos, y su nota del
# real la nombra solo a quien la ve.


def _nota_del_real_del_excel(filas) -> str:
    (nota,) = [
        f[1]
        for f in _bloque(filas, "Reporte de costo")
        if f[0] == "Nota" and f[1].startswith("El real de cada partida")
    ]
    return nota


def test_la_vista_por_partida_tiene_las_mismas_cifras_para_quien_ve_la_bolsa_y_quien_no(
    client, con_bolsa
):
    obra = con_bolsa.obra
    control = _con_el_rol("control-de-obra", obra)

    completa = _pantalla(client, con_bolsa.direccion, "reportes:partidas", obra)
    sin_ella = _pantalla(client, control, "reportes:partidas", obra)

    assert elemento(completa, "[data-total]") == elemento(sin_ella, "[data-total]")
    assert muestra_monto(_del_total(sin_ella, "Presupuesto"), PRESUPUESTO_SIN_ELLA)
    assert not muestra_monto(completa, LA_BOLSA)
    assert not muestra_monto(completa, RECIBIDO)
    excel_de_quien_la_ve = _del_excel(client, con_bolsa.direccion, "reportes:partidas_excel", obra)
    excel_de_quien_no = _del_excel(client, control, "reportes:partidas_excel", obra)
    assert _bloque(excel_de_quien_la_ve, "Partida de control") == _bloque(
        excel_de_quien_no, "Partida de control"
    )


def test_la_nota_del_real_de_por_partida_nombra_la_bolsa_solo_a_quien_la_ve(client, con_bolsa):
    obra = con_bolsa.obra
    control = _con_el_rol("control-de-obra", obra)

    completa = _pantalla(client, con_bolsa.direccion, "reportes:partidas", obra)
    sin_ella = _pantalla(client, control, "reportes:partidas", obra)
    excel_completo = _del_excel(client, con_bolsa.direccion, "reportes:partidas_excel", obra)
    excel_sin_ella = _del_excel(client, control, "reportes:partidas_excel", obra)

    for nota in (
        elemento(completa, "[data-nota-del-real]"),
        _nota_del_real_del_excel(excel_completo),
    ):
        assert "la bolsa" in nota
    for nota in (
        elemento(sin_ella, "[data-nota-del-real]"),
        _nota_del_real_del_excel(excel_sin_ella),
    ):
        assert "bolsa" not in nota.lower()
        # Control: sigue diciendo lo que es de la vista de la obra.
        assert (
            "La nómina, las cuotas de mano de obra, el consumo sin partida, los indirectos y lo "
            "que los contratos ya traían"
        ) in nota
