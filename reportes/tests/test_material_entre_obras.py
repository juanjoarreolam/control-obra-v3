"""El reporte de costo de una obra que comparte almacén (spec #210, ticket #220; ADR 0016): el
cuadre es el del almacén con todas sus obras y, a su lado, «Material entre obras» dice cuánto entró
por cada una, cuánto usó y cuánto tomó de las demás. El Excel lleva lo mismo que la pantalla: las
pruebas leen los dos y exigen que coincidan.

El almacén «Cumbres» surte a Cumbres Etapa 1 y Cumbres Etapa 2; «Los Fresnos», solo a Los Fresnos.
El cemento (MAT-CEM) va en bulto y la arena (MAT-ARE) en m3. Salvo que se diga otra cosa, Etapa 1
recibió 100 bulto a $200.00 y usó 60; Etapa 2 recibió 20 a $230.00 y usó 50. Se recibe el lunes 19
de octubre de 2026 y se usa el martes 20."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import ajustes, libro, salidas
from almacen.models import MotivoDeAjuste
from compras import pagos
from compras.tests.utiles import recibido_entero
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_usuario
from presupuesto.models import Insumo
from reportes import costo
from reportes.tests.test_costo import _el_dia
from reportes.tests.test_excel import _bloque, _filas, _leido, _libro
from tests.cumbres_con_compras import (
    ETAPA_1,
    ETAPA_2,
    FOTO,
    CumbresConCompras,
    CumbresEnPantalla,
)
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir
from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina

pytestmark = pytest.mark.django_db

LUNES_19, MARTES_20 = datetime.date(2026, 10, 19), datetime.date(2026, 10, 20)
CEMENTO, ARENA = "Cemento gris", "Arena"
ROTULOS = [
    "Comprado, sin IVA",
    "Más compras previas",
    "Más traspasos netos (recibidos menos enviados)",
    "Más ajustes netos",
    "Menos lo que queda en almacén",
    "Consumido",
]
COLUMNAS = (  # las del Excel
    "Material entre obras",
    "Clave",
    "Unidad",
    "Obra",
    "Entró",
    "Usó",
    "Tomó de las demás",
    "Importe de lo que tomó",
)
NOTA = (
    "Entró: lo recibido de sus pedidos en el almacén, menos lo devuelto a proveedor, más su parte "
    "del sobrante del inventario inicial. Usó: sus salidas menos sus devoluciones al almacén, más "
    "su parte del faltante. Tomó: lo que usó de más sobre lo que entró, al costo promedio de lo "
    "que usó, sin IVA. Lo que llega directo al frente no pasa por la bodega y no cuenta."
)


class Cumbres(CumbresConCompras):
    """Dora es la dirección de las dos etapas. La de cada una (`g.direccion`) ve costos solo en
    ella."""

    def __init__(self, client, time_machine):
        self.client, self.reloj = client, time_machine
        _el_dia(time_machine, LUNES_19)
        self.dora = crear_usuario("dora")
        super().__init__()

    def entran_a(self, g) -> None:
        super().entran_a(g)
        asignar(self.dora, "direccion", g.obra)

    def el(self, dia: datetime.date) -> None:
        _el_dia(self.reloj, dia)

    def usa(self, g, cantidad, clave="MAT-CEM"):
        return salidas.registrar(
            self.tomas, g.insumo(clave), g.muros(1), D(cantidad), recibe=self.tomas
        )

    def da_de_alta(self, g, clave: str, descripcion: str) -> None:
        Insumo.objects.create(
            obra=g.obra,
            clave=clave,
            descripcion=descripcion,
            unidad="saco",
            tipo=1,
            naturaleza="Material",
            costo=D("120"),
        )

    # --- El reporte ---

    def paginas(self, quien, g, al=MARTES_20) -> tuple[str, list[tuple]]:
        """La pantalla de la obra de `g` y las filas de su Excel, como los ve `quien`."""
        self.client.force_login(quien)
        del_dia = {"al": al.isoformat()}
        pantalla = self.client.get(reverse("reportes:obra", args=[g.obra.pk]), del_dia)
        assert pantalla.status_code == 200
        libro_de_excel = self.client.get(reverse("reportes:obra_excel", args=[g.obra.pk]), del_dia)
        return pantalla.text, _filas(_libro(libro_de_excel))

    def cuadre(self, g, al=MARTES_20) -> list[D]:
        """Las seis cifras del cuadre, en su orden, como las ve Dora."""
        html, filas = self.paginas(self.dora, g, al)
        en_pantalla = elemento(html, "[data-cuadre]")
        rotulos = [texto(r) for r in _celdas(en_pantalla, "dt")]
        cifras = [_monto(texto(c)) for c in _celdas(en_pantalla, "dd")]
        assert rotulos == ROTULOS
        del_excel = [_leido(f[:2], [1]) for f in _bloque(filas, "Cuadre del almacén")]
        assert del_excel[:6] == list(zip(rotulos, cifras, strict=True))
        return cifras

    def material(self, g, quien=None, al=MARTES_20) -> dict[tuple[str, str], tuple]:
        """{(insumo, obra): (entró, usó, tomó, importe)}, en el orden de la tabla, como lo ve
        `quien` (Dora)."""
        html, filas = self.paginas(quien or self.dora, g, al)
        en_pantalla = []
        for fila in elementos(html, "[data-material-de-la-obra]"):
            insumo, obra, *cantidades, importe = [texto(c) for c in _celdas(fila, "td")]
            nombre, clave = insumo.rsplit(" · ", 1)
            cifras, unidades = zip(*(c.split() for c in cantidades), strict=True)
            (unidad,) = set(unidades)
            cifras = [D(c.replace(",", "")) for c in cifras]
            en_pantalla.append((nombre, clave, unidad, obra, *cifras, _monto(importe)))
        del_excel = [
            (*f[:4], *(D(str(c)) for c in f[4:8])) for f in _bloque(filas, *COLUMNAS) if f[3]
        ]
        assert del_excel == en_pantalla
        return {(nombre, obra): tuple(cifras) for nombre, _, _, obra, *cifras in en_pantalla}

    def sin_material(self, g, quien) -> str:
        """Lo que dice «Material entre obras» sin ningún renglón, como lo ve `quien`."""
        html, filas = self.paginas(quien, g)
        seccion = elemento(html, "[data-material-entre-obras]")
        assert elementos(seccion, "[data-material-de-la-obra]") == []
        dice = _bloque(filas, "Material entre obras")[0][0]
        assert dice in texto(seccion)
        return dice


def _celdas(html: str, etiqueta: str) -> list[str]:
    return re.findall(rf"<{etiqueta}\b.*?</{etiqueta}>", html, re.S)


def _monto(escrito: str) -> D:
    return D(escrito.replace("\N{MINUS SIGN}", "-").replace("$", "").replace(",", ""))


@pytest.fixture
def m(client, time_machine):
    """Las dos etapas en el almacén «Cumbres», vacío, el lunes 19."""
    return Cumbres(client, time_machine)


@pytest.fixture
def base(m):
    """Los datos comunes: recibido el 19 y usado el 20."""
    m.recibe(m.uno, "MAT-CEM", 100, 200)
    m.recibe(m.dos, "MAT-CEM", 20, 230)
    m.el(MARTES_20)
    m.usa(m.dos, 50)
    m.usa(m.uno, 60)
    return m


# --- El cuadre es el del almacén y cierra ---------------------------------------------------------


def test_el_cuadre_es_el_del_almacen_desde_cualquiera_de_sus_obras(base):
    m = base

    assert m.cuadre(m.uno) == m.cuadre(m.dos) == [24600, 0, 0, 0, 2050, 22550]
    html, _ = m.paginas(m.dora, m.dos)
    surte = f"Almacén Cumbres: surte a {ETAPA_1} y {ETAPA_2}"
    assert surte in texto(elemento(html, "[data-del-almacen]"))


def test_un_ajuste_no_es_de_ninguna_obra_y_se_lee_en_el_cuadre(base):
    m = base
    merma = ajustes.solicitar(
        m.tomas, m.uno.insumo("MAT-CEM"), D(1), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )
    ajustes.autorizar(m.dora, merma)

    assert m.cuadre(m.dos) == [24600, 0, 0, -205, 1845, 22550]


def test_las_compras_previas_y_el_sobrante_del_inventario_inicial_son_los_de_todas(m):
    m.compro(m.uno, "MAT-CEM", 300, 190)
    m.compro(m.dos, "MAT-CEM", 100, 210)
    m.inventario({"MAT-CEM": "40"})

    assert m.cuadre(m.uno) == m.cuadre(m.dos) == [0, 78000, 0, 0, 7800, 70200]


def test_lo_que_llega_de_otro_almacen_va_en_traspasos_y_cierra(base):
    m = base
    fresnos = m.otra("Los Fresnos", conectada=False)
    m.recibe(fresnos, "MAT-CEM", 15, 190)
    m.trae(fresnos, "MAT-CEM", 8)

    assert m.cuadre(m.uno) == [24600, 0, 1520, 0, 3570, 22550]
    # Lo recibido no es de ninguna obra: no entró por Etapa 2.
    assert m.material(m.uno)[CEMENTO, ETAPA_2] == (20, 50, 30, 6150)


def test_lo_pagado_junto_al_cuadre_es_de_los_pedidos_de_todas(m):
    contabilidad = crear_usuario("contabilidad")
    for g, monto, bultos in ((m.uno, "1000", "10"), (m.dos, "300", "5")):
        asignar(contabilidad, "contabilidad", g.obra)
        pedido = m.pide(g, bultos, "200")
        pagos.registrar(
            contabilidad, pedido, fecha=LUNES_19, monto=D(monto), referencia=f"SPEI {monto}"
        )

    html, filas = m.paginas(m.dora, m.uno)

    dice = texto(elemento(html, "[data-pagado-de-pedidos]"))
    assert "Pagado de pedidos, con IVA: $1,300.00." in dice
    assert "de todas las obras del almacén" in dice
    (pagado,) = [f for f in filas if f[0] == "Pagado de pedidos, con IVA"]
    assert pagado[1] == 1300 and "de todas las obras del almacén" in pagado[2]


# --- El costo de cada obra es lo que usó ----------------------------------------------------------


def test_materiales_y_equipo_es_lo_que_uso_cada_obra(base):
    def real(g) -> D:
        html, _ = base.paginas(base.dora, g)
        (materiales, *_) = elementos(html, "[data-tipo-de-insumo]")
        assert "Materiales y equipo" in materiales
        return _monto(texto(elemento(materiales, "[data-etiqueta='Real']")))

    assert (real(base.uno), real(base.dos)) == (12300, 10250)


# --- Material entre obras -------------------------------------------------------------------------


def test_dice_cuanto_entro_uso_y_tomo_cada_obra(base):
    esperado = {
        (CEMENTO, ETAPA_1): (100, 60, 0, 0),
        (CEMENTO, ETAPA_2): (20, 50, 30, 6150),
    }

    assert base.material(base.uno) == base.material(base.dos) == esperado
    html, _ = base.paginas(base.dora, base.dos)
    # La obra que se mira va primero; las cantidades, en la unidad de Opus.
    de_etapa_2 = elementos(html, "[data-material-de-la-obra]")[0]
    assert [texto(c) for c in _celdas(de_etapa_2, "td")] == [
        "Cemento gris · MAT-CEM",
        ETAPA_2,
        "20 bulto",
        "50 bulto",
        "30 bulto",
        "$6,150.00",
    ]


def test_los_insumos_van_por_su_nombre_y_no_por_su_clave(base):
    m = base
    m.da_de_alta(m.uno, "MAT-ADH", "Pegazulejo")
    m.recibe(m.uno, "MAT-ADH", 7, 130)
    m.recibe(m.dos, "MAT-ARE", 3, 300)

    assert list(m.material(m.dos)) == [
        (ARENA, ETAPA_2),
        (CEMENTO, ETAPA_2),
        (CEMENTO, ETAPA_1),
        ("Pegazulejo", ETAPA_1),
    ]


def test_la_pantalla_y_el_excel_dicen_que_es_cada_cifra_y_a_quien_surte_el_almacen(base):
    html, filas = base.paginas(base.dora, base.dos)
    surte = f"Almacén Cumbres: surte a {ETAPA_1} y {ETAPA_2}."

    assert texto(elemento(html, "[data-del-almacen]")) == surte
    assert texto(elemento(html, "[data-que-es-cada-cifra]")) == NOTA
    al_pie = [f[1] for f in _bloque(filas, "Reporte de costo") if f[0] == "Nota"]
    assert (al_pie.count(surte), al_pie.count(NOTA)) == (1, 1)


def test_si_cada_una_usa_justo_lo_que_compro_ninguna_tomo(m):
    m.recibe(m.uno, "MAT-CEM", 100, 200)
    m.recibe(m.dos, "MAT-CEM", 100, 220)
    m.usa(m.uno, 100)
    m.usa(m.dos, 100)

    assert m.material(m.uno) == {
        (CEMENTO, ETAPA_1): (100, 100, 0, 0),
        (CEMENTO, ETAPA_2): (100, 100, 0, 0),
    }
    assert m.cuadre(m.uno)[-1] == 42000  # control: las dos salieron al promedio, $210.00


def test_lo_que_tomo_va_al_costo_promedio_de_lo_que_uso(m):
    m.recibe(m.uno, "MAT-CEM", 100, 200)
    m.recibe(m.dos, "MAT-CEM", 20, 230)
    m.usa(m.dos, 20)  # a $205.00
    m.usa(m.uno, 60)
    m.recibe(m.uno, "MAT-CEM", 40, 195)  # quedaban 40 a $205.00: el promedio baja a $200.00
    m.usa(m.dos, 30)

    assert m.material(m.dos)[CEMENTO, ETAPA_2] == (20, 50, 30, 6060)


def test_lo_que_regresa_del_frente_ya_no_cuenta_como_usado(base):
    m = base
    salida = salidas.de_la_obra(m.dos.obra).get()
    salidas.devolver(m.tomas, salida, D(10))

    assert m.material(m.dos)[CEMENTO, ETAPA_2] == (20, 40, 20, 4100)


def test_lo_que_sobra_de_un_insumo_no_tapa_lo_que_se_tomo_de_otro(base):
    m = base
    for g in (m.uno, m.dos):
        Insumo.objects.create(
            obra=g.obra,
            clave="MAT-VAR",
            descripcion="Varilla",
            unidad="ton",
            tipo=1,
            naturaleza="Material",
            costo=D("18000"),
        )
    m.recibe(m.dos, "MAT-VAR", 10, 18000)
    m.usa(m.dos, 4, "MAT-VAR")

    assert m.material(m.dos) == {
        (CEMENTO, ETAPA_1): (100, 60, 0, 0),
        (CEMENTO, ETAPA_2): (20, 50, 30, 6150),
        ("Varilla", ETAPA_2): (10, 4, 0, 0),
    }


def test_el_residuo_de_convertir_no_es_haber_tomado(m):
    """Etapa 1 recibió 10 bulto y sacó 60 costales de 0.1666666667: 10.000000002 bulto."""
    m.recibe(m.uno, "MAT-CEM", 10, 200)
    m.recibe(m.dos, "MAT-CEM", 5, 200)
    m.usa(m.uno, "10.000000002")

    (de_etapa_1,) = libro.entre_obras([m.uno.obra], MARTES_20).values()
    assert (de_etapa_1.uso, de_etapa_1.tomo) == (D("10.000000002"), 0)
    m.usa(m.uno, "0.5")  # control: medio bulto más sí es de Etapa 2
    (de_etapa_1,) = libro.entre_obras([m.uno.obra], MARTES_20).values()
    assert de_etapa_1.tomo == D("0.500000002")


# --- El inventario inicial cuenta en la parte de cada obra ----------------------------------------


def test_su_parte_del_sobrante_entro_por_ella(m):
    m.compro(m.uno, "MAT-CEM", 300, 190)
    m.compro(m.dos, "MAT-CEM", 100, 210)
    m.inventario({"MAT-CEM": "40"})
    m.usa(m.dos, 25)

    assert m.material(m.dos) == {
        (CEMENTO, ETAPA_1): (30, 0, 0, 0),
        (CEMENTO, ETAPA_2): (10, 25, 15, 2925),
    }


def test_su_parte_del_faltante_la_uso_ella(m):
    m.recibe(m.uno, "MAT-ARE", 12, 300)
    m.recibe(m.dos, "MAT-ARE", 4, 300)
    m.inventario({"MAT-ARE": "8"})

    assert m.material(m.dos) == {
        (ARENA, ETAPA_1): (12, 6, 0, 0),
        (ARENA, ETAPA_2): (4, 2, 0, 0),
    }


def test_su_parte_del_faltante_tambien_cuenta_en_el_importe_de_lo_que_tomo(m):
    """Etapa 1 recibió 2 m3, Etapa 2 recibió 1 y de Los Fresnos llegaron 10. Se cuentan 4: faltan 9,
    dos partes a una."""
    fresnos = m.otra("Los Fresnos", conectada=False)
    for g, cantidad in ((m.uno, 2), (m.dos, 1), (fresnos, 10)):
        m.recibe(g, "MAT-ARE", cantidad, 300)
    m.trae(fresnos, "MAT-ARE", 10)

    m.inventario({"MAT-ARE": "4"})

    assert m.material(m.dos) == {
        (ARENA, ETAPA_1): (2, 6, 4, 1200),
        (ARENA, ETAPA_2): (1, 3, 2, 600),
    }


# --- Lo que no pasa por la bodega y la fecha ------------------------------------------------------


def test_lo_que_llega_directo_al_frente_no_es_material_entre_obras(base, archivos_en_memoria):
    m = base
    pedido = m.pide(m.dos, "30", "230")
    recibido_entero(
        m.tomas, pedido, archivos_en_memoria, FOTO, directo_al_frente=pedido.renglones.all()
    )

    assert m.material(m.uno)[CEMENTO, ETAPA_2] == (20, 50, 30, 6150)
    assert m.cuadre(m.uno) == [31500, 0, 0, 0, 2050, 29450]


def test_un_insumo_que_solo_llego_directo_al_frente_no_sale(m, archivos_en_memoria):
    m.recibe(m.uno, "MAT-ARE", 12, 300)
    pedido = m.pide(m.dos, "30", "230")
    recibido_entero(
        m.tomas, pedido, archivos_en_memoria, FOTO, directo_al_frente=pedido.renglones.all()
    )

    assert m.material(m.dos) == {(ARENA, ETAPA_1): (12, 0, 0, 0)}


def test_lo_que_se_devuelve_al_proveedor_no_entro(base):
    m = base
    m.devuelve(m.dos, "MAT-CEM", 5)

    assert m.material(m.dos)[CEMENTO, ETAPA_2] == (15, 50, 35, 7175)


def test_lo_que_devolvio_de_lo_que_otra_recibio_no_es_haber_tomado(m):
    """De Etapa 2 salió 1 al proveedor y no usó nada: tampoco tomó."""
    m.recibe(m.uno, "MAT-CEM", 100, 200)
    m.devuelve(m.dos, "MAT-CEM", 1)

    assert m.material(m.dos) == {
        (CEMENTO, ETAPA_2): (-1, 0, 0, 0),
        (CEMENTO, ETAPA_1): (100, 0, 0, 0),
    }


def test_todo_corta_en_la_fecha_del_reporte(base):
    m = base
    m.recibe(m.dos, "MAT-CEM", 5, 205)  # el martes 20, como las salidas

    assert m.material(m.dos, al=LUNES_19) == {
        (CEMENTO, ETAPA_1): (100, 0, 0, 0),
        (CEMENTO, ETAPA_2): (20, 0, 0, 0),
    }
    assert m.cuadre(m.dos, al=LUNES_19) == [24600, 0, 0, 0, 24600, 0]
    assert m.material(m.dos, al=MARTES_20)[CEMENTO, ETAPA_2] == (25, 50, 25, 5125)


def test_las_partes_del_inventario_inicial_cortan_en_la_fecha_de_su_autorizacion(m):
    m.recibe(m.uno, "MAT-ARE", 12, 300)
    m.compro(m.dos, "MAT-CEM", 100, 210)
    m.el(MARTES_20)
    m.inventario({"MAT-ARE": "8", "MAT-CEM": "10"})

    assert m.material(m.uno, al=LUNES_19) == {(ARENA, ETAPA_1): (12, 0, 0, 0)}
    assert m.material(m.uno, al=MARTES_20) == {
        (ARENA, ETAPA_1): (12, 4, 0, 0),
        (CEMENTO, ETAPA_2): (10, 0, 0, 0),
    }


def _no_hay_nada(obras: str) -> str:
    return (
        f"Al 20/10/2026, de los pedidos de {obras} no hay nada recibido en el almacén, y en sus "
        "partidas no hay nada usado de él."
    )


def test_sin_material_a_esa_fecha_lo_dice(m):
    m.el(MARTES_20)

    assert m.sin_material(m.uno, m.dora) == _no_hay_nada(f"{ETAPA_1} y {ETAPA_2}")


def test_lo_que_entro_por_la_obra_que_no_se_ve_no_se_calla_como_si_no_hubiera(m):
    """Por Etapa 1 entraron 100: a quien solo ve costos en Etapa 2 se le habla de la suya."""
    m.recibe(m.uno, "MAT-CEM", 100, 200)
    m.el(MARTES_20)

    assert m.sin_material(m.dos, m.dos.direccion) == _no_hay_nada(ETAPA_2)
    # Control: Dora, que los ve en las dos, ve lo que entró.
    assert m.material(m.dos) == {(CEMENTO, ETAPA_1): (100, 0, 0, 0)}


def test_lo_que_solo_llego_por_traspaso_no_es_de_los_pedidos_de_ninguna(m):
    """El almacén sí se movió, y el cuadre lo dice: 8 bulto a $190.00."""
    fresnos = m.otra("Los Fresnos", conectada=False)
    m.recibe(fresnos, "MAT-CEM", 15, 190)
    m.trae(fresnos, "MAT-CEM", 8)
    m.el(MARTES_20)

    assert m.sin_material(m.uno, m.dora) == _no_hay_nada(f"{ETAPA_1} y {ETAPA_2}")
    assert m.cuadre(m.uno) == [0, 0, 1520, 0, 1520, 0]


# --- Compartir bodega no enseña los importes de otra obra -----------------------------------------


def test_quien_ve_costos_en_una_sola_ve_lo_suyo_y_nada_de_la_otra(base):
    m = base
    solo_en_dos = m.dos.direccion

    assert m.material(m.dos, solo_en_dos) == {(CEMENTO, ETAPA_2): (20, 50, 30, 6150)}
    html, filas = m.paginas(solo_en_dos, m.dos)
    del_excel = " ".join(str(celda) for fila in filas for celda in fila if celda is not None)
    for sale in (html, del_excel):
        assert ETAPA_1 not in sale and "Almacén Cumbres" not in sale
        assert "Comprado, sin IVA" not in sale and "Pagado de pedidos" not in sale
    for ajena in ("12,300", "24,600", "22,550", "2,050"):
        assert ajena not in html
    for ajena in (12300, 24600, 22550, 2050, 100, 60):
        assert not any(celda == ajena for fila in filas for celda in fila)
    assert "data-cuadre" not in html
    aviso = "lo ve quien ve costos en todas"
    assert aviso in texto(elemento(html, "[data-sin-el-cuadre]")) and aviso in del_excel
    # Control: Dora, que los ve en las dos, sí ve todo.
    assert set(m.material(m.dos)) == {(CEMENTO, ETAPA_1), (CEMENTO, ETAPA_2)}
    assert m.cuadre(m.dos)[0] == 24600
    assert "data-sin-el-cuadre" not in m.paginas(m.dora, m.dos)[0]


def test_quien_no_ve_costos_en_la_obra_no_abre_su_reporte(base):
    m = base
    m.client.force_login(m.uno.direccion)

    for vista in ("reportes:obra", "reportes:obra_excel"):
        assert m.client.get(reverse(vista, args=[m.dos.obra.pk])).status_code == 403
        assert m.client.get(reverse(vista, args=[m.uno.obra.pk])).status_code == 200


def test_ver_la_otra_obra_sin_sus_costos_no_basta(base):
    m = base
    con_rol(m.ines, m.dos.direccion, m.uno.obra, Accion.VER_REPORTES, Accion.VER_ALMACEN)
    assert set(m.material(m.dos, m.dos.direccion)) == {(CEMENTO, ETAPA_2)}

    con_rol(m.ines, m.dos.direccion, m.uno.obra, Accion.VER_COSTOS)
    assert set(m.material(m.dos, m.dos.direccion)) == {(CEMENTO, ETAPA_1), (CEMENTO, ETAPA_2)}
    assert "data-cuadre" in m.paginas(m.dos.direccion, m.dos)[0]


def test_basta_ver_costos_en_la_otra_obra_aunque_ahi_no_vea_los_reportes(base):
    m = base
    con_rol(m.ines, m.dos.direccion, m.uno.obra, Accion.VER_COSTOS)

    assert set(m.material(m.dos, m.dos.direccion)) == {(CEMENTO, ETAPA_1), (CEMENTO, ETAPA_2)}
    assert "data-cuadre" in m.paginas(m.dos.direccion, m.dos)[0]
    # Control: en la otra no ve los reportes, y el suyo no lo abre.
    assert m.client.get(reverse("reportes:obra", args=[m.uno.obra.pk])).status_code == 403


def test_sin_decir_donde_se_ven_costos_el_reporte_calla_lo_de_las_demas(base):
    reporte = costo.de_la_obra(base.dos.obra, MARTES_20, con_bolsa=True)

    assert reporte.cuadre is None
    assert [r.obra for r in reporte.material_entre_obras.renglones] == [base.dos.obra]


# --- Con tres obras -------------------------------------------------------------------------------


def test_con_tres_obras_dice_cuanto_tomo_y_no_de_cual(base):
    m = base
    tres = m.otra("Cumbres Etapa 3", conectada=True)
    m.usa(tres, 5)

    assert m.material(tres)[CEMENTO, "Cumbres Etapa 3"] == (0, 5, 5, 1025)
    assert m.cuadre(tres) == [24600, 0, 0, 0, 1025, 23575]
    # Con costos en dos de las tres: sus renglones y ni el cuadre ni la que falta.
    asignar(m.dos.direccion, "direccion", tres.obra)
    assert set(m.material(tres, m.dos.direccion)) == {
        (CEMENTO, ETAPA_2),
        (CEMENTO, "Cumbres Etapa 3"),
    }
    html, _ = m.paginas(m.dos.direccion, tres)
    assert "data-cuadre" not in html and ETAPA_1 not in html


def test_al_insumo_lo_nombra_la_ficha_de_una_obra_que_si_se_ve(m):
    """Etapa 3 no tiene la clave, y Etapa 1 y Etapa 2 la describen distinto."""
    m.da_de_alta(m.uno, "MAT-ADH", "Pegazulejo")
    m.da_de_alta(m.dos, "MAT-ADH", "Adhesivo")
    tres = m.otra("Cumbres Etapa 3", conectada=True)
    asignar(m.dos.direccion, "direccion", tres.obra)
    m.recibe(m.dos, "MAT-ADH", 7, 130)

    assert m.material(tres, m.dos.direccion) == {("Adhesivo", ETAPA_2): (7, 0, 0, 0)}
    assert "Pegazulejo" not in m.paginas(m.dos.direccion, tres)[0]
    # Control: a Dora, que ve costos en las tres, la de siempre; y en Etapa 2, la suya.
    assert m.material(tres) == {("Pegazulejo", ETAPA_2): (7, 0, 0, 0)}
    assert m.material(m.dos) == {("Adhesivo", ETAPA_2): (7, 0, 0, 0)}


def test_la_parte_del_faltante_de_lo_que_solo_tiene_otra_obra_no_se_pierde(m):
    """El pegazulejo solo está en Etapa 1 y llegó de Los Fresnos: sin compras de nadie, de los 6 que
    faltan a cada etapa le tocan 3. Se nombra como en Etapa 1: Etapa 2 no lo tiene."""
    fresnos = m.otra("Los Fresnos", conectada=False)
    for g in (m.uno, fresnos):
        m.da_de_alta(g, "MAT-ADH", "Pegazulejo")
    m.recibe(fresnos, "MAT-ADH", 10, 130)
    m.trae(fresnos, "MAT-ADH", 10)
    m.inventario({"MAT-ADH": "4"})

    assert m.material(m.dos, m.dos.direccion) == {("Pegazulejo", ETAPA_2): (0, 3, 3, 390)}


# --- Una obra que no comparte ---------------------------------------------------------------------


def test_la_que_no_comparte_ve_el_reporte_de_hoy(base):
    m = base
    fresnos = m.otra("Los Fresnos", conectada=False)
    m.recibe(fresnos, "MAT-CEM", 15, 190)
    m.usa(fresnos, 5)

    assert m.cuadre(fresnos) == [2850, 0, 0, 0, 1900, 950]
    html, filas = m.paginas(fresnos.direccion, fresnos)
    assert "data-cuadre" in html
    assert "data-material-entre-obras" not in html and "data-del-almacen" not in html
    assert not any("Material entre obras" in str(fila[0]) for fila in filas)
    dice = "Pagado de pedidos, con IVA: $0.00. Es información: no se resta del costo."
    assert texto(elemento(html, "[data-pagado-de-pedidos]")) == dice
    (pagado,) = [f for f in filas if f[0] == "Pagado de pedidos, con IVA"]
    assert pagado[:2] == ("Pagado de pedidos, con IVA", 0) and pagado[2] == dice.split(". ", 1)[1]
    # Control: la que comparte sí trae la tabla.
    assert "data-material-entre-obras" in m.paginas(m.dora, m.uno)[0]


# --- Consultas y ancho ----------------------------------------------------------------------------


@pytest.mark.parametrize("vista", ["reportes:obra", "reportes:obra_excel"])
def test_consulta_lo_mismo_con_un_insumo_que_con_cinco(base, vista):
    m = base
    m.client.force_login(m.dora)
    url = reverse(vista, args=[m.dos.obra.pk])

    def consultas() -> int:
        m.client.get(url)  # llena los cachés del proceso
        with CaptureQueriesContext(connection) as hechas:
            assert m.client.get(url).status_code == 200
        return len(hechas)

    con_uno = consultas()
    for n in range(4):
        Insumo.objects.create(
            obra=m.uno.obra,
            clave=f"MAT-{n}",
            descripcion=f"Insumo {n}",
            unidad="pza",
            tipo=1,
            costo=9,
        )
        m.recibe(m.uno, f"MAT-{n}", 3, 100)
        m.usa(m.uno, 1, f"MAT-{n}")

    assert consultas() == con_uno
    assert len(m.material(m.dos)) == 6  # control


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_la_tabla_cabe_en_la_laptop_y_en_el_celular(navegador, base):
    ruta = reverse("reportes:obra", args=[base.dos.obra.pk])
    for ancho in (LAPTOP, CELULAR):
        pagina = abrir(navegador, base.dora, ruta, ancho, barras=ancho == LAPTOP)
        tabla = pagina.locator("[data-material-entre-obras] .tabla")
        assert tabla.evaluate("e => e.scrollWidth <= e.clientWidth"), ancho
        assert ancho_de_la_pagina(pagina) <= ancho
        pagina.close()


# --- De punta a punta -----------------------------------------------------------------------------


def test_de_punta_a_punta_una_existencia_un_costo_el_cuadre_y_el_material(
    client, archivos_en_memoria
):
    """Por las pantallas: cada etapa recibe su pedido, las dos leen la misma existencia y el mismo
    costo, sacan del mismo montón y el reporte cuadra entre las dos."""
    m = CumbresEnPantalla(archivos_en_memoria)
    dora = crear_usuario("dora")
    for g in (m.uno, m.dos):
        asignar(dora, "direccion", g.obra)
    m.recibe_el_pedido(m.uno, "100", "200")
    m.recibe_el_pedido(m.dos, "20", "230")
    assert m.lee(m.uno) == m.lee(m.dos) == ["120 bulto", "$205.00 / bulto", "$24,600.00"]

    def saca(g, bultos):
        client.force_login(m.tomas)
        nueva = reverse("almacen:nueva_salida", args=[g.obra.pk])
        url = f"{nueva}?insumo={g.insumo('MAT-CEM').pk}"
        campo = f"cantidad-{g.muros(1).pk}"
        envio = envio_al_abrir(client, url) | {campo: bultos, "otro": "Don Chuy"}
        return client.post(url, envio).status_code

    assert (saca(m.dos, "50"), saca(m.uno, "60")) == (302, 302)
    assert m.lee(m.uno) == m.lee(m.dos) == ["10 bulto", "$205.00 / bulto", "$2,050.00"]
    # El tope es uno: 11 no salen desde ninguna de las dos.
    assert (saca(m.dos, "11"), saca(m.uno, "11")) == (200, 200)

    client.force_login(dora)
    reales = []
    for g in (m.uno, m.dos):
        html = client.get(reverse("reportes:obra", args=[g.obra.pk])).text
        cuadre = [_monto(texto(c)) for c in _celdas(elemento(html, "[data-cuadre]"), "dd")]
        assert cuadre == [24600, 0, 0, 0, 2050, 22550]
        materiales = elementos(html, "[data-tipo-de-insumo]")[0]
        reales.append(_monto(texto(elemento(materiales, "[data-etiqueta='Real']"))))
        filas = {
            celdas[1]: celdas[2:]
            for celdas in (
                [texto(c) for c in _celdas(fila, "td")]
                for fila in elementos(html, "[data-material-de-la-obra]")
            )
        }
        assert filas == {
            ETAPA_1: ["100 bulto", "60 bulto", "0 bulto", "$0.00"],
            ETAPA_2: ["20 bulto", "50 bulto", "30 bulto", "$6,150.00"],
        }
    assert reales == [12300, 10250] and sum(reales) == cuadre[-1]

    assert saca(m.dos, "10") == 302  # control: 10 sí
    assert libro.existencias(m.uno.obra) == libro.existencias(m.dos.obra) == {}
