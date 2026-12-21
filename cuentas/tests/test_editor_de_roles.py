"""El editor de roles: los permisos de rol en 11 grupos con su encabezado y su nota (#332)."""

import re

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.urls import reverse

from cuentas.acciones import (
    ACCIONES_DE_ROL,
    DEL_ADMINISTRADOR,
    GRUPOS_DE_PERMISOS,
    Accion,
    GrupoDePermisos,
    agrupar_permisos,
    verificar_grupos,
)
from cuentas.models import Cambio, Rol
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

# Los grupos y sus permisos como los pide la spec #329, en el orden del editor.
ESPERADOS = [
    (
        "Obra y montos",
        ["costos.ver", "precio_de_venta.ver", "reportes.ver", "ficha.editar", "indirectos.fijar"],
    ),
    (
        "Presupuesto, lotes y avance",
        ["presupuestos.ver", "presupuestos.editar", "lotes.editar", "avance.capturar"],
    ),
    (
        "Requisiciones y bolsa",
        ["requisiciones.ver", "bolsa.ver", "requisiciones.editar", "requisiciones.rechazar"],
    ),
    (
        "Pedidos, proveedores y cotizaciones",
        ["pedidos.ver", "pedidos.editar", "pedidos.autorizar"],
    ),
    ("Pagos", ["pagos.ver", "pagos.registrar"]),
    ("Almacén", ["almacen.ver", "almacen.editar"]),
    ("Ajustes de inventario", ["ajustes.ver", "ajustes.solicitar", "ajustes.autorizar"]),
    ("Programa y entregas", ["programa.ver", "programa.capturar", "entregas.editar"]),
    ("Cobro al cliente", ["estimaciones.ver", "estimaciones.preparar"]),
    ("Contratistas", ["subcontratos.ver", "subcontratos.editar", "subcontratos.autorizar"]),
    ("Mano de obra propia", ["nomina.ver", "nomina.capturar", "nomina.maistros"]),
]


def _valores(html: str) -> list[str]:
    return re.findall(r'<input[^>]*type="checkbox"[^>]*value="([^"]+)"', html)


def _marcados(html: str) -> set[str]:
    return {
        valor
        for casilla in re.findall(r'<input[^>]*type="checkbox"[^>]*>', html)
        if "checked" in casilla
        for valor in re.findall(r'value="([^"]+)"', casilla)
    }


def _encabezado(grupo: str) -> str:
    return re.sub(r"<[^>]+>", "", elemento(grupo, "[data-encabezado-de-grupo]")).strip()


def test_el_editor_muestra_los_11_grupos_en_orden_con_sus_permisos(como_admin):
    pantalla = como_admin.get(reverse("cuentas:rol_nuevo")).text

    grupos = elementos(pantalla, "[data-grupo-de-permisos]")
    assert [(_encabezado(g), _valores(g)) for g in grupos] == ESPERADOS
    todos = [v for g in grupos for v in _valores(g)]
    assert len(todos) == 34 == len(set(todos)) == len(ACCIONES_DE_ROL)


def test_cada_grupo_con_una_dependencia_lleva_su_nota(como_admin):
    pantalla = como_admin.get(reverse("cuentas:rol_nuevo")).text
    grupos = {_encabezado(g): g for g in elementos(pantalla, "[data-grupo-de-permisos]")}

    def nota(nombre):
        return " ".join(elementos(grupos[nombre], "[data-nota-de-grupo]"))

    assert "reporte de costo" in nota("Obra y montos")
    assert "Ver costos e importes" in nota("Obra y montos")
    assert "valor ganado" in nota("Mano de obra propia")
    assert "Ver costos e importes" in nota("Mano de obra propia")
    for autoriza in ["Pedidos, proveedores y cotizaciones", "Ajustes de inventario"]:
        assert "Nadie autoriza lo que creó, llenó o envió, salvo dirección" in nota(autoriza)

    # Los permisos que solos no abren ninguna pantalla dicen con cuál van (#473).
    programa = nota("Programa y entregas")
    assert "Capturar el programa semanal" in programa
    assert "Ver el programa semanal" in programa
    presupuesto = nota("Presupuesto, lotes y avance")
    assert "Elegir partidas de control" in presupuesto
    assert "Ver presupuestos, lotes, partidas de control" in presupuesto
    cobro = nota("Cobro al cliente")
    assert "preparar y emitir estimaciones" in cobro
    assert "Ver los contratos con el cliente" in cobro
    requisiciones = nota("Requisiciones y bolsa")
    assert "Rechazar renglones de requisiciones" in requisiciones
    assert "Ver requisiciones" in requisiciones
    contratistas = nota("Contratistas")
    assert "Ver los contratos con contratistas" in contratistas
    assert "Autorizar o rechazar contratos con contratistas" in contratistas
    assert "Ver costos e importes" in contratistas
    assert "Nadie autoriza lo que creó, llenó o envió, salvo dirección" in contratistas

    # Sin dependencias, sin nota; las de arriba muestran que la nota sí se pinta.
    assert nota("Almacén") == ""


@pytest.mark.parametrize("cobro_al_cliente", [True, False])
def test_la_nota_de_obra_y_montos_dice_que_el_porcentaje_de_indirectos_se_fija_en_la_casa(
    como_admin, settings, cobro_al_cliente
):
    """«Fijar el % de indirectos» (spec #36, #50) no abre ninguna liga del menú: se fija en la casa
    de la obra, y la nota de su grupo lo dice, con el cobro al cliente encendido y apagado."""
    settings.COBRO_AL_CLIENTE = cobro_al_cliente
    pantalla = como_admin.get(reverse("cuentas:rol_nuevo")).text

    grupo = elemento(pantalla, "[data-grupo-de-permisos=obra-y-montos]")
    nota = texto(elemento(grupo, "[data-nota-de-grupo]"))
    assert "«Fijar el % de indirectos» se fija en la casa de la obra" in nota
    assert 'value="indirectos.fijar"' in grupo
    # Control: la misma nota sigue diciendo lo del reporte de costo.
    assert "reporte de costo" in nota
    # Solo esa nota lo dice. Otras nombran la bolsa de indirectos (`requisiciones.editar`, #52) o
    # los gastos indirectos (la nota de Pagos, #53), pero ninguna el % ni dónde se fija.
    otras = [
        g
        for g in elementos(pantalla, "[data-grupo-de-permisos]")
        if _encabezado(g) != "Obra y montos"
    ]
    assert "Pagos" in [_encabezado(g) for g in otras]
    assert all("% de indirectos" not in g and "casa de la obra" not in g for g in otras)


def test_las_etiquetas_de_la_nomina_nombran_las_cuotas_de_mano_de_obra(como_admin):
    """Las cuotas de mano de obra (spec #36, #51) se ven con «ver la nómina» y se capturan con
    «capturar la nómina»: sus etiquetas las nombran."""
    pantalla = como_admin.get(reverse("cuentas:rol_nuevo")).text

    grupo = texto(elemento(pantalla, "[data-grupo-de-permisos=nomina]"))

    assert (
        "Ver la nómina semanal y la nómina previa contra el valor ganado, y las cuotas de mano de "
        "obra" in grupo
    )
    assert "Capturar la nómina semanal, la nómina previa y las cuotas de mano de obra" in grupo
    # Control: el tercer permiso del grupo sigue igual.
    assert "Dar de alta y de baja maistros mayores" in grupo


def test_la_etiqueta_de_editar_requisiciones_nombra_las_dos_bolsas(como_admin):
    """Los artículos de indirectos (spec #36, #52) se piden con el permiso de editar
    requisiciones: su etiqueta nombra la bolsa de la obra y la de indirectos."""
    pantalla = como_admin.get(reverse("cuentas:rol_nuevo")).text

    grupo = texto(elemento(pantalla, "[data-grupo-de-permisos=requisiciones]"))

    assert (
        "Crear, enviar y cancelar requisiciones y pedir artículos de la bolsa de la obra y de la "
        "bolsa de indirectos" in grupo
    )
    assert "pedir contra la bolsa de la obra" not in grupo
    # Control: los otros permisos del grupo siguen igual.
    assert "Ver los montos de la bolsa de la obra" in grupo


def test_la_nota_de_pedidos_dice_que_las_facturas_piden_ver_costos(como_admin):
    """Ligar facturas no tiene casilla propia: es editar pedidos con «Ver costos e importes» en la
    obra del pedido (`compras.acceso.LIGAN_FACTURAS`); la nota de su grupo lo dice."""
    pantalla = como_admin.get(reverse("cuentas:rol_nuevo")).text
    grupo = elemento(pantalla, "[data-grupo-de-permisos=pedidos]")
    nota = elemento(grupo, "[data-nota-de-grupo]")

    for que in ["compras previas", "cotizaciones", "ligar facturas", "cuadre de facturas"]:
        assert que in nota
    assert "exigen además «Ver costos e importes»" in nota
    assert "Nadie autoriza lo que creó, llenó o envió, salvo dirección" in nota
    # Va en la nota, no en una casilla: ninguna otra nota del editor habla de facturas.
    otras = [g for g in elementos(pantalla, "[data-grupo-de-permisos]") if g != grupo]
    assert all("factura" not in g for g in otras)


def _nota_de_contratistas(pantalla: str) -> str:
    return elemento(
        elemento(pantalla, "[data-grupo-de-permisos=contratistas]"), "[data-nota-de-grupo]"
    )


def _dice_lo_de_las_estimaciones(nota: str) -> None:
    autorizar = f"«{Accion('subcontratos.autorizar').label}»"
    costos = f"«{Accion('costos.ver').label}»"
    assert f"{autorizar} autoriza también las estimaciones de subcontrato." in nota
    assert f"Ver las estimaciones de subcontrato, y autorizarlas, exige además {costos}." in nota
    # Control: conserva lo que ya decía.
    assert f"«{Accion('subcontratos.editar').label}» exige además {costos}" in nota
    assert "Nadie autoriza lo que creó, llenó o envió, salvo dirección." in nota


def test_la_nota_de_contratistas_dice_que_autorizar_contratos_autoriza_sus_estimaciones(
    como_admin,
):
    """Las estimaciones de subcontrato se autorizan con el permiso de autorizar contratos con
    contratistas y se abren solo con «Ver costos e importes» (#565); lo dice la nota, no la
    etiqueta, que cambiarla pide una migración de `Rol.permisos`."""
    pantalla = como_admin.get(reverse("cuentas:rol_nuevo")).text

    _dice_lo_de_las_estimaciones(_nota_de_contratistas(pantalla))
    assert Accion("subcontratos.autorizar").label == (
        "Autorizar o rechazar contratos con contratistas y sus cambios"
    )
    # Va en la nota de su grupo: ninguna otra nota del editor habla de esas estimaciones.
    otras = [
        elemento(g, "[data-nota-de-grupo]") if "data-nota-de-grupo" in g else ""
        for g in elementos(pantalla, "[data-grupo-de-permisos]")
        if 'data-grupo-de-permisos="contratistas"' not in g
    ]
    assert len(otras) == len(ESPERADOS) - 1
    assert all("estimaciones de subcontrato" not in nota for nota in otras)


def test_las_notas_de_pagos_y_de_contratistas_dicen_que_por_pagar_a_contratistas_exige_costos(
    como_admin,
):
    """«Por pagar a contratistas», de General (#909), lo abre quien abre los pagos de la obra o los
    contratos con contratistas y además ve costos: lo dice la nota de esos dos grupos."""
    pantalla = como_admin.get(reverse("cuentas:rol_nuevo")).text
    dice = f"«Por pagar a contratistas», en General, exige además «{Accion('costos.ver').label}»."

    for grupo in ["pagos", "contratistas"]:
        de_grupo = elemento(pantalla, f"[data-grupo-de-permisos={grupo}]")
        assert dice in elemento(de_grupo, "[data-nota-de-grupo]")
    # Solo esas dos: ninguna otra nota del editor nombra el reporte.
    otras = [
        g
        for g in elementos(pantalla, "[data-grupo-de-permisos]")
        if 'data-grupo-de-permisos="pagos"' not in g
        and 'data-grupo-de-permisos="contratistas"' not in g
    ]
    assert len(otras) == len(ESPERADOS) - 2
    assert all("Por pagar a contratistas" not in g for g in otras)


def test_la_nota_de_pagos_dice_que_pagos_exige_costos_y_que_registrar_mueve_las_fechas(
    como_admin,
):
    """Pagos sale de Compras (spec #35, #46): la nota del grupo «Pagos» dice que Pagos exige
    además ver costos en la obra, que «Registrar pagos» también mueve las fechas y captura los
    gastos indirectos (spec #36, #53) y, como antes, lo de «Por pagar a contratistas». Sus
    permisos se siguen llamando igual."""
    pantalla = como_admin.get(reverse("cuentas:rol_nuevo")).text
    costos = f"«{Accion('costos.ver').label}»"

    pagos = elemento(pantalla, "[data-grupo-de-permisos=pagos]")
    nota = texto(elemento(pagos, "[data-nota-de-grupo]"))
    assert f"Pagos, en General, exige además {costos} en la obra: «Ver pagos» va con él." in nota
    assert (
        "«Registrar pagos» también mueve las fechas de vencimiento y programada, y captura los "
        "gastos indirectos." in nota
    )
    assert f"«Por pagar a contratistas», en General, exige además {costos}." in nota
    casillas = texto(pagos).replace(nota, "")
    assert "Ver pagos" in casillas
    assert "Registrar pagos" in casillas
    assert [Accion("pagos.ver").label, Accion("pagos.registrar").label] == [
        "Ver pagos",
        "Registrar pagos",
    ]
    # La de «Contratistas» no cambia: sigue diciendo lo de «Por pagar a contratistas», y no lo de
    # Pagos.
    contratistas = texto(_nota_de_contratistas(pantalla))
    assert f"«Por pagar a contratistas», en General, exige además {costos}." in contratistas
    assert "Pagos, en General" not in contratistas
    assert "mueve las fechas" not in contratistas


def test_con_el_cobro_apagado_la_nota_de_contratistas_dice_lo_mismo(como_admin, settings):
    settings.COBRO_AL_CLIENTE = False
    pantalla = como_admin.get(reverse("cuentas:rol_nuevo")).text

    assert 'data-grupo-de-permisos="cobro"' not in pantalla  # sí está apagado
    _dice_lo_de_las_estimaciones(_nota_de_contratistas(pantalla))


def test_ninguna_nota_copia_una_facultad_del_administrador():
    notas = " ".join(g.nota for g in GRUPOS_DE_PERMISOS)
    assert "Nadie autoriza" in notas
    for facultad in DEL_ADMINISTRADOR:
        assert facultad.label not in notas


def _lo_que_manda_el_navegador(html: str) -> dict[str, list[str]]:
    """Lo que el formulario pintado manda por POST: cada `name` con su `value`.

    Se lee de la página (no se escribe en la prueba) para que la prueba se ponga roja si
    la plantilla pierde el `name` de las casillas o el del nombre.
    """
    datos: dict[str, list[str]] = {}
    for campo in re.findall(r"<input[^>]*>", elemento(html, "#formulario-del-rol")):
        nombre = re.search(r'name="([^"]+)"', campo)
        if not nombre or nombre.group(1) == "csrfmiddlewaretoken":
            continue
        if 'type="checkbox"' in campo and "checked" not in campo:
            continue
        valor = re.search(r'value="([^"]*)"', campo)
        datos.setdefault(nombre.group(1), []).append(valor.group(1) if valor else "")
    return datos


def test_guardar_el_rol_de_serie_sin_tocarlo_guarda_los_mismos_permisos(como_admin):
    residente = Rol.objects.get(clave="residente")
    antes = list(residente.permisos)
    url = reverse("cuentas:rol", args=[residente.pk])
    datos = _lo_que_manda_el_navegador(como_admin.get(url).text)
    assert datos["nombre"] == [residente.nombre]
    assert 0 < len(datos.get("permisos", [])) < 33

    respuesta = como_admin.post(url, datos)

    assert respuesta.status_code == 302
    assert Rol.objects.get(pk=residente.pk).permisos == antes
    assert not Cambio.objects.exists()


def test_quitar_una_casilla_de_la_pagina_guarda_el_rol_sin_ese_permiso(como_admin):
    """El control positivo del anterior: el mismo POST, con una casilla menos, sí guarda."""
    residente = Rol.objects.get(clave="residente")
    url = reverse("cuentas:rol", args=[residente.pk])
    datos = _lo_que_manda_el_navegador(como_admin.get(url).text)
    quitado = datos["permisos"].pop()

    respuesta = como_admin.post(url, datos)

    assert respuesta.status_code == 302
    guardados = Rol.objects.get(pk=residente.pk).permisos
    assert quitado not in guardados
    assert sorted(guardados) == sorted(datos["permisos"])
    assert Cambio.objects.get().detalle["quito"] == [quitado]


def test_los_roles_de_serie_salen_con_sus_casillas_marcadas(como_admin):
    compras = Rol.objects.get(clave="compras")
    pantalla = como_admin.get(reverse("cuentas:rol", args=[compras.pk])).text

    marcados = _marcados(elemento(pantalla, "#permisos-del-rol"))
    assert "pedidos.editar" in marcados
    assert "nomina.capturar" not in marcados
    assert marcados == set(compras.permisos)


def test_agrupar_permisos_sigue_el_orden_del_editor_y_omite_los_grupos_vacios():
    agrupados = agrupar_permisos(["nomina.ver", "pedidos.autorizar", "costos.ver", "pedidos.ver"])

    assert [(g.nombre, [str(p) for p in ps]) for g, ps in agrupados] == [
        ("Obra y montos", ["costos.ver"]),
        ("Pedidos, proveedores y cotizaciones", ["pedidos.ver", "pedidos.autorizar"]),
        ("Mano de obra propia", ["nomina.ver"]),
    ]


def test_cada_permiso_de_rol_esta_en_un_solo_grupo():
    verificar_grupos(GRUPOS_DE_PERMISOS, ACCIONES_DE_ROL)


def test_la_guarda_se_pone_roja_con_un_permiso_sin_grupo_o_en_dos():
    sin_pagos = tuple(g for g in GRUPOS_DE_PERMISOS if g.nombre != "Pagos")
    with pytest.raises(ImproperlyConfigured, match=re.escape("pagos.registrar")):
        verificar_grupos(sin_pagos, ACCIONES_DE_ROL)

    repetido = (*GRUPOS_DE_PERMISOS, GrupoDePermisos("Otra vez", "otra-vez", ("costos.ver",)))
    with pytest.raises(ImproperlyConfigured, match=re.escape("costos.ver")):
        verificar_grupos(repetido, ACCIONES_DE_ROL)
