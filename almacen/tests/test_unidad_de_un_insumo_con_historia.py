"""La unidad de Opus de un insumo con historia en el almacén no cambia en silencio al publicar
un presupuesto: lo registrado (5 ton) se leería en la unidad nueva (5 kg). Es un conflicto que el
administrador resuelve, y la revisión le dice qué significa: la app no convierte, así que le
muestra los costos de la obra y del archivo y le avisa si alguna unidad cambia."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, traspasos, unidades
from almacen.traspasos import PorEnviar
from almacen.unidades import Cantidad
from cuentas.acciones import Accion
from cuentas.permisos import puede
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto.models import Insumo, Presupuesto, Version
from presupuesto.publicacion import PublicacionRechazada, publicar, revisar, subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    con_unidades_de_opus,
    de_otro_archivo,
    modificado_en_opus,
    publicar_sintetico,
    recursos_con,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

EN_SACO = recursos_con("MAT-CEM", UnidadMedida="saco")
CEMENTO_EN_TON = {"UnidadMedida": "TON", "CostoUnitario": D("4321.87")}
CEMENTO_EN_KG = {"UnidadMedida": "KG", "CostoUnitario": D("4.32")}


@pytest.fixture
def almacenista():
    return crear_usuario("almacenista")


def _cemento(obra) -> Insumo:
    return Insumo.objects.get(obra=obra, clave="MAT-CEM")


def _insumo(obra, clave: str) -> Insumo:
    return Insumo.objects.get(obra=obra, clave=clave)


def _recursos(cambios: dict[str, dict]) -> list[dict]:
    """Los recursos del sintético con los campos de cada clave de `cambios` cambiados."""
    recursos = opus_sintetico.recursos()
    for recurso in recursos:
        recurso.update(cambios.get(recurso["Clave"], {}))
    return recursos


def _con_entrada_al_almacen(obra, almacenista, *claves: str) -> None:
    for clave in claves:
        libro.registrar_entrada(
            _insumo(obra, clave),
            Cantidad(D("5")),
            costo_unitario=D("200"),
            origen=obra,
            quien=almacenista,
        )


def _revision_de_cemento_de_ton_a_kg(almacenista, admin, obra) -> str:
    """El cemento de la obra, en TON y con historia, llega en un archivo en KG. Da la dirección
    de la revisión de ese archivo."""
    v1 = archivo_sintetico(recursos=_recursos({"MAT-CEM": CEMENTO_EN_TON}))
    publicar_sintetico(obra, v1)
    _con_entrada_al_almacen(obra, almacenista, "MAT-CEM")
    v2 = archivo_sintetico(recursos=_recursos({"MAT-CEM": CEMENTO_EN_KG}))
    archivo = subir(admin, obra, "v2.json.gz", v2)
    return reverse("presupuesto:revisar", args=[archivo.pk])


def test_la_revision_lista_las_unidades_de_compra_que_dejarian_de_aplicar_en_la_obra(
    client, almacenista
):
    """El cemento de Arboleda y el de Alameda (que escribe «Ton») comparten sus unidades en
    TON; el de Fresnos, en KG, tiene las suyas. Si Arboleda pasa su cemento a KG, en Arboleda
    dejan de aplicar las de TON, las dadas de alta en cualquiera de las dos obras."""
    arboleda, alameda, fresnos = (crear_obra(n) for n in ("Arboleda", "Alameda", "Fresnos"))
    publicar_sintetico(arboleda, con_unidades_de_opus({"MAT-CEM": "TON"}))
    publicar_sintetico(alameda, con_unidades_de_opus({"MAT-CEM": "Ton"}))
    publicar_sintetico(fresnos, con_unidades_de_opus({"MAT-CEM": "KG"}))
    unidades.definir(almacenista, _cemento(arboleda), "SACO", D("0.05"))
    unidades.definir(almacenista, _cemento(alameda), "PZA", D("0.00672"))
    unidades.definir(almacenista, _cemento(fresnos), "COSTAL", D("50"))
    unidades.definir(almacenista, _insumo(arboleda, "MAT-ARE"), "CAMION", D("7"))
    # La mano de obra solo cambia cómo escribe su unidad: sus unidades le siguen aplicando.
    unidades.definir(almacenista, _insumo(arboleda, "MO-ALB"), "SEMANA", D("6"))
    admin = crear_administrador()
    cambios = {"MAT-CEM": "KG", "MAT-ARE": "viaje", "MO-ALB": "Jor."}
    archivo = subir(admin, arboleda, "v2.json.gz", con_unidades_de_opus(cambios))
    client.force_login(admin)

    pagina = client.get(reverse("presupuesto:revisar", args=[archivo.pk])).text

    cemento = elemento(pagina, "[data-dejan-de-aplicar=MAT-CEM]")
    assert "1 PZA = 0.00672 Ton" in cemento
    assert "1 SACO = 0.05 TON" in cemento
    assert "COSTAL" not in cemento  # la de KG empieza a aplicar, no deja de hacerlo
    assert "CAMION" not in cemento
    arena = elemento(pagina, "[data-dejan-de-aplicar=MAT-ARE]")
    assert "1 CAMION = 7 m3" in arena
    assert "SACO" not in arena
    assert "SEMANA" not in pagina


def test_otra_unidad_en_la_version_nueva_de_un_insumo_con_movimientos_es_un_conflicto(
    almacenista,
):
    arboleda = crear_obra()
    version = publicar_sintetico(arboleda)
    cemento = _cemento(arboleda)
    libro.registrar_entrada(
        cemento, Cantidad(D("5")), costo_unitario=D("200"), origen=arboleda, quien=almacenista
    )
    archivo = subir(
        version.publicada_por, arboleda, "v2.json.gz", archivo_sintetico(recursos=EN_SACO)
    )

    [conflicto] = revisar(archivo).conflictos

    assert (conflicto.clave, conflicto.insumo.unidad, conflicto.unidad) == (
        "MAT-CEM",
        "bulto",
        "saco",
    )
    assert conflicto.usos == ["almacén"]
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicar(archivo.subido_por, archivo)
    publicar(archivo.subido_por, archivo, resoluciones={"MAT-CEM": "obra"})
    cemento.refresh_from_db()
    assert cemento.unidad == "bulto"


def test_el_insumo_que_dio_de_alta_un_traspaso_no_cambia_de_unidad_al_publicar_en_el_destino(
    almacenista,
):
    alameda, arboleda = crear_obra("Alameda"), crear_obra("Arboleda")
    publicar_sintetico(alameda)
    libro.registrar_entrada(
        _cemento(alameda),
        Cantidad(D("5")),
        costo_unitario=D("200"),
        origen=alameda,
        quien=almacenista,
    )
    traspasos.enviar(almacenista, alameda, arboleda, [PorEnviar(_cemento(alameda), D("5"))])
    archivo = subir(almacenista, arboleda, "arboleda.json.gz", archivo_sintetico(recursos=EN_SACO))

    [conflicto] = revisar(archivo).conflictos

    assert (conflicto.insumo.unidad, conflicto.unidad, conflicto.usos) == (
        "bulto",
        "saco",
        ["almacén"],
    )
    assert conflicto.presupuestos == []


def test_sin_historia_otra_unidad_en_la_version_nueva_es_una_modificacion_y_no_avisa():
    arboleda = crear_obra()
    version = publicar_sintetico(arboleda)
    archivo = subir(
        version.publicada_por, arboleda, "v2.json.gz", archivo_sintetico(recursos=EN_SACO)
    )

    assert revisar(archivo).conflictos == []
    publicar(archivo.subido_por, archivo)

    assert _cemento(arboleda).unidad == "saco"


def test_una_unidad_de_opus_que_solo_cambia_de_forma_no_es_conflicto(almacenista):
    """«jor» y «Jor.» son la misma unidad de Opus, como en el catálogo de unidades: la del albañil,
    con una unidad de compra (historia), se publica sin preguntar y la unidad le sigue aplicando."""
    arboleda = crear_obra()
    version = publicar_sintetico(arboleda)
    unidades.definir(almacenista, _insumo(arboleda, "MO-ALB"), "SEMANA", D("6"))
    unidades.definir(almacenista, _cemento(arboleda), "SACO", D("0.05"))
    cambios = con_unidades_de_opus({"MO-ALB": "Jor.", "MAT-CEM": "saco"})
    archivo = subir(version.publicada_por, arboleda, "v2.json.gz", cambios)

    # Control: el cemento sí cambia de unidad, y con su unidad de compra es un conflicto.
    assert [c.clave for c in revisar(archivo).conflictos] == ["MAT-CEM"]
    publicar(archivo.subido_por, archivo, resoluciones={"MAT-CEM": "obra"})
    albanil = _insumo(arboleda, "MO-ALB")
    assert albanil.unidad == "Jor."
    assert [str(u) for u in unidades.de(albanil)] == ["1 SEMANA = 6 jor"]


def test_cada_conflicto_trae_en_su_fila_el_costo_y_la_unidad_de_la_obra_y_los_del_archivo(
    client, almacenista
):
    arboleda = crear_obra()
    admin = crear_administrador()
    con_rol(admin, admin, arboleda, Accion.VER_COSTOS)
    v1 = {"MAT-CEM": CEMENTO_EN_TON, "MAT-ARE": {"CostoUnitario": D("350.50")}}
    publicar_sintetico(arboleda, archivo_sintetico(recursos=_recursos(v1)))
    _con_entrada_al_almacen(arboleda, almacenista, "MAT-CEM", "MAT-ARE")
    v2 = {
        "MAT-CEM": CEMENTO_EN_KG,
        "MAT-ARE": {"UnidadMedida": "viaje", "CostoUnitario": D("2100.75")},
    }
    archivo = subir(admin, arboleda, "v2.json.gz", archivo_sintetico(recursos=_recursos(v2)))
    client.force_login(admin)

    pagina = client.get(reverse("presupuesto:revisar", args=[archivo.pk])).text

    cemento = elemento(pagina, "[data-conflicto=MAT-CEM]")
    assert "$4,321.87 / TON" in elemento(cemento, "[data-costo-de-la-obra]")
    assert "$4.32 / KG" in elemento(cemento, "[data-costo-del-archivo]")
    arena = elemento(pagina, "[data-conflicto=MAT-ARE]")
    assert "$350.50 / m3" in elemento(arena, "[data-costo-de-la-obra]")
    assert "$2,100.75 / viaje" in elemento(arena, "[data-costo-del-archivo]")
    assert not muestra_monto(arena, D("4321.87")) and not muestra_monto(cemento, D("350.50"))


@pytest.mark.parametrize(
    "cambios, avisa",
    [
        ({"MAT-ARE": {"Descripcion": "Arena cernida"}}, False),
        ({"MO-ALB": {"UnidadMedida": "Jor."}}, False),
        ({"MAT-CEM": {"UnidadMedida": "KG"}}, True),
        # Basta una fila, sea la primera o la última de la sección.
        ({"MAT-CEM": {"UnidadMedida": "KG"}, "MO-ALB": {"UnidadMedida": "Jor."}}, True),
        ({"MAT-CEM": {"Descripcion": "Cemento 30R"}, "MO-ALB": {"UnidadMedida": "semana"}}, True),
    ],
)
def test_la_seccion_avisa_de_la_medida_solo_si_alguna_fila_cambia_de_unidad(client, cambios, avisa):
    """Todos son conflictos con otro presupuesto de la obra: la fila sale con o sin aviso."""
    arboleda = crear_obra()
    publicar_sintetico(arboleda)
    admin = crear_administrador()
    contenido = de_otro_archivo(recursos=_recursos(cambios))
    archivo = subir(admin, arboleda, "urbanizacion.json.gz", contenido)
    client.force_login(admin)

    pagina = client.get(reverse("presupuesto:revisar", args=[archivo.pk])).text

    seccion = elemento(pagina, "[data-conflictos]")
    for clave in cambios:
        elemento(seccion, f"[data-conflicto={clave}]")
    assert "Un insumo es el mismo en toda la obra" in seccion
    assert "lo capturado en una unidad de compra conserva su unidad y su factor" in seccion
    assert "lo ya capturado" not in seccion
    if avisa:
        aviso = elemento(seccion, "[data-aviso-de-medida]")
        assert "Conservar y Tomar solo son correctos si es la misma medida" in aviso
        assert "la app no convierte" in aviso
        # Dice qué le pasa a cada opción: conservar tampoco deja bien lo que trae el archivo.
        assert "con Tomar, lo capturado se leería en la unidad nueva" in aviso
        assert "con Conservar, las cantidades y el costo de este archivo" in aviso
        assert "corrígelo en Opus" in aviso
        assert "tenue" not in aviso
    else:
        assert elementos(pagina, "[data-aviso-de-medida]") == []
        assert "la app no convierte" not in pagina


def test_una_clave_sin_conflicto_no_sale_en_la_seccion_y_su_renglon_se_revisa_normal(
    client, almacenista
):
    """La arena, sin historia, cambia de unidad y de costo: es una modificación en Opus, y el muro
    nuevo la usa. El cemento, con historia, es el único conflicto: quien publica sin rol en la obra
    ve el costo de esa fila y el de ninguna otra clave (ADR 0002)."""
    arboleda = crear_obra()
    admin = crear_administrador()
    publicar_sintetico(arboleda, archivo_sintetico(recursos=_recursos({"MAT-CEM": CEMENTO_EN_TON})))
    _con_entrada_al_almacen(arboleda, almacenista, "MAT-CEM")
    v2 = {
        "MAT-CEM": CEMENTO_EN_KG,
        "MAT-ARE": {"UnidadMedida": "viaje", "CostoUnitario": D("777.77")},
    }
    archivo = subir(admin, arboleda, "v2.json.gz", modificado_en_opus(recursos=_recursos(v2)))
    url = reverse("presupuesto:revisar", args=[archivo.pk])
    client.force_login(admin)

    pagina = client.get(url).text

    seccion = elemento(pagina, "[data-conflictos]")
    assert "$4.32 / KG" in elemento(seccion, "[data-conflicto=MAT-CEM]")
    assert elementos(seccion, "[data-conflicto=MAT-ARE]") == []
    assert "MAT-ARE" not in pagina
    assert "777.77" not in pagina
    assert "$300.00" not in seccion  # el costo de la arena en la obra
    cambios = elemento(pagina, "[data-cambios]")
    assert "1 renglón nuevo " in cambios and "2 retirados" in cambios
    formulario = elemento(pagina, "[data-publicar]")
    assert 'name="resolucion-MAT-CEM"' in formulario
    assert 'name="resolucion-MAT-ARE"' not in formulario

    assert client.post(url, {"resolucion-MAT-CEM": "obra"}).status_code == 302
    arena = _insumo(arboleda, "MAT-ARE")
    assert (arena.unidad, arena.costo) == ("viaje", D("777.77"))


@pytest.mark.parametrize("resolucion, unidad", [("obra", "TON"), ("archivo", "KG")])
def test_las_dos_resoluciones_publican_y_ninguna_convierte_lo_registrado(
    client, almacenista, resolucion, unidad
):
    arboleda = crear_obra()
    admin = crear_administrador()
    url = _revision_de_cemento_de_ton_a_kg(almacenista, admin, arboleda)
    client.force_login(admin)

    assert client.post(url, {"resolucion-MAT-CEM": resolucion}).status_code == 302

    cemento = _cemento(arboleda)
    assert cemento.unidad == unidad
    assert cemento.costo == D("4.32")
    assert libro.existencia(cemento) == D("5")
    assert Version.objects.filter(presupuesto__obra=arboleda).count() == 2


def test_sin_decidir_se_rechaza_y_la_pantalla_sigue_con_sus_costos_y_su_aviso(client, almacenista):
    """El administrador no tiene rol en la obra: al volver tras el error, los costos siguen ahí."""
    arboleda = crear_obra()
    admin = crear_administrador()
    url = _revision_de_cemento_de_ton_a_kg(almacenista, admin, arboleda)
    client.force_login(admin)

    pagina = client.post(url, {}).text

    formulario = elemento(pagina, "[data-publicar]")
    assert "Falta decidir la unidad y descripción de: MAT-CEM." in formulario
    assert Version.objects.filter(presupuesto__obra=arboleda).count() == 1
    cemento = _cemento(arboleda)
    assert (cemento.unidad, cemento.costo) == ("TON", D("4321.87"))
    fila = elemento(pagina, "[data-conflicto=MAT-CEM]")
    assert "$4,321.87 / TON" in elemento(fila, "[data-costo-de-la-obra]")
    assert "$4.32 / KG" in elemento(fila, "[data-costo-del-archivo]")
    elemento(pagina, "[data-aviso-de-medida]")


def test_quien_publica_sin_rol_en_la_obra_ve_los_costos_de_los_conflictos(client, almacenista):
    """Elegir entre conservar y tomar es parte de publicar, y esos costos son lo que delata un
    cambio de medida (ADR 0002): el administrador los ve sin ningún rol, en esta obra ni en otra."""
    arboleda = crear_obra("Arboleda")
    admin = crear_administrador()
    url = _revision_de_cemento_de_ton_a_kg(almacenista, admin, arboleda)
    client.force_login(admin)

    pagina = client.get(url).text

    fila = elemento(pagina, "[data-conflicto=MAT-CEM]")
    assert "(TON)" in fila and "(KG)" in fila
    assert "$4,321.87 / TON" in elemento(fila, "[data-costo-de-la-obra]")
    assert "$4.32 / KG" in elemento(fila, "[data-costo-del-archivo]")
    elemento(pagina, "[data-aviso-de-medida]")

    # Quien además tiene el permiso en esta obra ve lo mismo.
    con_rol(admin, admin, arboleda, Accion.VER_COSTOS)
    fila = elemento(client.get(url).text, "[data-conflicto=MAT-CEM]")
    assert "$4,321.87 / TON" in elemento(fila, "[data-costo-de-la-obra]")
    assert "$4.32 / KG" in elemento(fila, "[data-costo-del-archivo]")


def test_fuera_de_esa_tabla_quien_publica_sigue_sin_ver_los_costos_de_la_obra(client, almacenista):
    """La excepción del ADR 0002 es solo la tabla de los conflictos: ver costos sigue siendo de un
    rol en esta obra, y tenerlo en otra no cuenta. Sin rol, la explosión no abre; con un rol sin
    ese permiso, abre sin importes; con el permiso, los muestra."""
    arboleda = crear_obra("Arboleda")
    admin = crear_administrador()
    con_rol(admin, admin, crear_obra("Alameda"), Accion.VER_COSTOS)
    revision = _revision_de_cemento_de_ton_a_kg(almacenista, admin, arboleda)
    presupuesto = Presupuesto.objects.get(obra=arboleda)
    explosion = reverse(
        "presupuesto:explosion", args=[presupuesto.pk, renglon_de_opus(presupuesto, 20).pk]
    )
    importe_del_cemento = D("13040.41")  # El del Edificio 1, como lo trae la explosión de Opus.
    client.force_login(admin)

    assert "$4,321.87 / TON" in elemento(client.get(revision).text, "[data-costo-de-la-obra]")
    assert not puede(admin, Accion.VER_COSTOS, arboleda)
    assert client.get(explosion).status_code == 403

    con_rol(admin, admin, arboleda, Accion.VER_PRESUPUESTOS)
    sin_el_permiso = client.get(explosion).text
    assert "Cemento gris" in elemento(sin_el_permiso, "[data-total]")
    assert not muestra_monto(sin_el_permiso, importe_del_cemento)

    con_rol(admin, admin, arboleda, Accion.VER_COSTOS)
    assert puede(admin, Accion.VER_COSTOS, arboleda)
    assert muestra_monto(client.get(explosion), importe_del_cemento)
