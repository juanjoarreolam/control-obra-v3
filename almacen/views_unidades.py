"""Las rutas JSON de la ventana «Otra unidad…» (`almacen/_ventana_de_unidad.html`, con
`static/js/otra-unidad.js`) y del selector de unidad (`almacen/_selector_de_unidad.html`, con
`static/js/capturas.js`), para un insumo: buscar en el catálogo de unidades, leer al revés la
equivalencia que se escribe, dar de alta una unidad de compra y convertir lo escrito al cambiar de
unidad. Las cuentas las hace `almacen.unidades`: el navegador nunca convierte ni redondea. Las
de la ventana las usa quien da de alta unidades en la obra del insumo (la regla única,
`almacen.acceso.da_de_alta_unidades`); la de convertir, quien abre ahí una captura con el
selector (`almacen.acceso.convierte_unidades`) o en otra obra de su almacén, aunque no dé de alta. A
los demás, 403.

Convertir va en dos rutas: la de una cantidad (`convertir`, por GET, con el molde y el precio),
para las capturas de un campo, y la de varias (`convertir_cantidades`, por POST y en JSON), para las
de muchos campos con un solo selector («Editar cantidades», «Agregar por insumo», la salida por
partida): una sola petición y una sola búsqueda del insumo y sus unidades por cambio de unidad.

Una unidad va como la opción del selector de la captura: `valor` (el pk; vacío, la de Opus) y
`etiqueta` («1 PZA = 0.00672 TON»)."""

import json
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST

from almacen import almacenes, topes, unidades
from almacen.acceso import convierte_unidades, da_de_alta_unidades
from almacen.cifras import cifra, equivale, exacta, sin_coma_de_miles
from almacen.forms import FormularioDeLaVentana, opcion_de_opus
from almacen.models import Movimiento, RenglonDeConteo, UnidadDeCompra
from cuentas import enviados
from cuentas.pesos import precio as en_pesos
from presupuesto.models import Insumo

_MAS_DECIMALES = 10  # los de una cantidad guardada
_CANTIDAD = Movimiento._meta.get_field("cantidad")  # la columna en que cabe lo escrito
_NO_CABE = "Esa cantidad, en la otra unidad, es demasiado grande."


@require_GET
def catalogo(request, insumo_pk):
    """Los nombres del catálogo que contienen `?q=`, cada uno con la unidad que el insumo ya
    tiene con ese nombre, si la tiene."""
    insumo = _del_que_da_de_alta(request, insumo_pk)
    encontrados = unidades.buscar(enviados.texto(request.GET.get("q")), insumo)
    return JsonResponse(
        {
            "unidades": [
                {"nombre": e.nombre, "ya_la_tiene": _la_tiene(e, insumo)} for e in encontrados
            ]
        }
    )


@require_GET
def equivalencia(request, insumo_pk):
    """La otra lectura de la equivalencia que se escribe en la ventana (`nombre`, `factor` y
    `sentido`, como el alta): de «1 PZA = 0.00672 TON», «1 TON = 148.8095238095 PZA»; de
    «1 TON = 148.8 PZA» (`al_reves`), «1 PZA = 0.0067204301 TON», que es lo que se guarda.
    Vacía mientras no se pueda leer."""
    insumo = _del_que_da_de_alta(request, insumo_pk)
    form = FormularioDeLaVentana(request.GET)
    if not form.is_valid():
        return JsonResponse({"lectura": ""})
    nueva, de_opus = form.cleaned_data["nombre"], insumo.unidad
    de, en = (nueva, de_opus) if form.al_reves else (de_opus, nueva)
    otra = unidades.al_reves(form.cleaned_data["factor"])
    return JsonResponse({"lectura": equivale(de, otra, en)})


@require_POST
def alta(request, insumo_pk):
    """Da de alta `nombre` con su `factor` (1 nombre = factor de la unidad de Opus; con `sentido`
    `al_reves`, 1 de Opus = factor de la nueva) para el insumo, desde su obra. Responde la
    unidad (201); si la clave ya la tiene, `ya_existe` con la que tiene; si el nombre es nuevo en
    el catálogo y se parece a otros, los `parecidos`, y se agrega hasta que se confirma
    (`confirmar`); si no se puede, el `error` (400)."""
    insumo = _del_que_da_de_alta(request, insumo_pk)
    form = FormularioDeLaVentana(request.POST)
    if not form.is_valid():
        return _error("Escribe el nombre de la unidad y un factor mayor que cero.")
    nombre = form.cleaned_data["nombre"]
    if not request.POST.get("confirmar") and (parecidos := unidades.parecidos(nombre)):
        return JsonResponse({"parecidos": parecidos})
    try:
        unidad = unidades.definir(request.user, insumo, nombre, form.factor_de_la_unidad())
    except unidades.YaExiste as error:
        return JsonResponse({"ya_existe": _opcion(error.unidad), "mensaje": str(error)})
    except unidades.UnidadRechazada as error:
        return _error(str(error))
    return JsonResponse({"unidad": _opcion(unidad)}, status=201)


@require_GET
def convertir(request, insumo_pk):
    """Lo escrito en una captura al cambiarla de unidad, y las cifras de una unidad que la
    página aún no trae (la recién dada de alta), en la unidad `a` (el valor de su opción).

    - `cantidad`, lo escrito en la unidad `de`: la misma cantidad en `a`, a los `decimales` del
      campo y, si no pasaba del máx en `de` (`tope_de`), sin pasar del de `a` (`tope_a`; si no
      se da, el `tope` que se convierte aquí).
    - `cifra.<clave>` (la consulta de un molde, `topes.del_molde`), en la de Opus (lo por
      requisitar, la existencia…): en `cifras`, escritas para leerse.
    - `parte` (repetida), cada parte del máx en la de Opus, y `de_la_obra`, el saldo que lo
      limita (también del molde): en `topes`, el máx en `a` a los `decimales` (`topes.maximo_en`)
      y, con `con_motivo`, lo más sin motivo (`sin-motivo`), como se escriben en el campo
      (`campo`) y para leerse (`texto`).
    - `acepta`, la existencia en la de Opus (del molde de la salida y del envío de traspaso): en
      `topes`, lo más que acepta el libro en `a` (`unidades.lo_mas_que_sale`), en el campo y como lo
      escribe el aviso, hacia abajo a 4 decimales (`topes.en_el_aviso`).
    - `precio`, lo escrito por una de `de` (la cotización, las compras previas): el que vale lo
      mismo por una de `a`, a los `decimales_del_precio` de su campo. Si cambió, también cómo se
      lee el escrito (`el_precio_era`) y la frase que dice la conversión (`se_convirtio`): la
      captura la muestra, porque quien copia el papel del proveedor pudo escribirlo ya en `a`.
    - `renglon` (la captura del conteo), el que se cambia de unidad: si ya está contado, la suya va
      con el nombre y el factor que guarda, no con los de hoy, como al guardarlo
      (`unidades.al_reabrir`, ADR 0019). Uno sin contar, o de otro insumo, no cambia nada.

    Responde también el `nombre` de `a`; si algo no es una cifra (la coma, solo la de miles en
    grupos de tres: «1,500» es 1500; «1,5» y «12,5» no son cifras) o una unidad del insumo, o si
    ya convertido es demasiado grande, el `error` (400)."""
    insumo = _del_que_convierte(request, insumo_pk)
    datos = request.GET
    contado = enviados.elegido(
        RenglonDeConteo.objects.filter(insumo=insumo, contado__isnull=False), datos.get("renglon")
    )
    try:
        a = _unidad(datos.get("a", ""), insumo, contado)
        respuesta = {"nombre": a.nombre_en(insumo)}
        molde = topes.del_molde(datos, datos.getlist(topes.PARTE))
        if molde.cifras:
            respuesta["cifras"] = {
                k: cifra(a.desde_opus(_leida(v))) for k, v in molde.cifras.items()
            }
        topes_en_a = {}
        if molde.partes:
            maximo = topes.maximo_en(
                a,
                [_leida(p) for p in molde.partes],
                decimales=_decimales(datos.get("decimales")),
                de_la_obra_en_opus=None if molde.de_la_obra is None else _leida(molde.de_la_obra),
            )
            topes_en_a["tope"] = maximo.tope
            if molde.con_motivo:
                topes_en_a["sin-motivo"] = maximo.sin_motivo
            respuesta["topes"] = {
                k: {"campo": topes.en_el_campo(t), "texto": cifra(t)} for k, t in topes_en_a.items()
            }
        if molde.acepta is not None:
            acepta = unidades.lo_mas_que_sale(
                a, _leida(molde.acepta), decimales=_decimales(datos.get("decimales"))
            )
            respuesta.setdefault("topes", {})["acepta"] = {
                "campo": topes.en_el_campo(acepta),
                "texto": topes.en_el_aviso(acepta),
            }
        if escrito := datos.get("cantidad", "").strip():
            tope_a = datos.get("tope_a")
            convertida = unidades.convertir_lo_escrito(
                _leida(escrito),
                _unidad(datos.get("de", ""), insumo, contado),
                a,
                decimales=_decimales(datos.get("decimales")),
                tope_de=_leida(datos["tope_de"]) if datos.get("tope_de") else None,
                tope_a=_leida(tope_a) if tope_a else topes_en_a.get("tope"),
            )
            respuesta["cantidad"] = exacta(convertida)
        if precio := datos.get("precio", "").strip():
            escrito, de = _leida(precio), _unidad(datos.get("de", ""), insumo, contado)
            convertido = unidades.convertir_el_precio(
                escrito, de, a, decimales=_decimales(datos.get("decimales_del_precio"))
            )
            respuesta["precio"] = exacta(convertido)
            if convertido != escrito:
                respuesta["el_precio_era"] = en_pesos(escrito)
                respuesta["se_convirtio"] = (
                    f"Convertimos {en_pesos(escrito)} por {de.nombre_en(insumo)} a "
                    f"{en_pesos(convertido)} por {a.nombre_en(insumo)}."
                )
    except _NoSeConvierte as error:
        return _error(str(error))
    except InvalidOperation:  # cabe como se escribió y no en la unidad nueva
        return _error(_NO_CABE)
    return JsonResponse(respuesta)


@require_POST
def convertir_cantidades(request, insumo_pk):
    """Varias cantidades escritas en las capturas de un insumo, al cambiar su selector de unidad,
    en una sola petición. El cuerpo es JSON:

        {"decimales": "4", "entradas": [
            {"de": "", "a": "12", "cantidad": "1,500", "tope_de": "3", "tope_a": "0.4285"},
            {"de": "12", "a": "15", "cantidad": "150", "tope_en_opus": "3"},
            {"a": "15"},
        ]}

    - `decimales`, los del campo de la cantidad (de 0 a 10), uno para todas.
    - `de` y `a`, la unidad de origen y la de destino de cada entrada: el valor de su opción en
      el selector (vacío o sin darse, la de Opus).
    - `cantidad`, lo escrito en `de`; sin ella (o vacía), la entrada solo pide el nombre de `a`.
      «0» es una cantidad.
    - Los topes, si los trae: `tope_de` y `tope_a`, como en la ruta de una cantidad, o en su
      lugar `tope_en_opus`, el máx en la de Opus, que se baja a `de` y a `a`
      (`Unidad.tope_desde_opus`, a los `decimales`). Sin tope en `a` no hay tope. Se leen
      aunque la entrada no traiga cantidad.
    - `que_llegue`, si lo trae con cualquier texto no vacío (también «0» o «false»; las pantallas
      mandan «1» o no lo mandan): lo escrito, si no es cero, tiene que llegar en `a` a lo menos que
      se escribe en el campo (0.0001 con 4 decimales), medido antes de redondear. Si no llega, el
      `error` dice cuál («0.0003 bulto no llega a 0.0001 caja: …») y va con `no_llega`.

    Las cifras van como texto, como en el campo, y se leen con la coma de miles solo en grupos de
    tres (`almacen.cifras.sin_coma_de_miles`): «1,500» es 1500; «1,5» no es una cifra. Cada una
    se convierte con `unidades.convertir_lo_escrito`. Responde, en el mismo orden:

        {"entradas": [{"nombre": "kilo", "exacta": "30", "cifra": "30"}, ..., {"nombre": "caja"}]}

    con el `nombre` de `a` y, si trajo cantidad, la convertida como se escribe en el campo
    (`exacta`) y como la escriben las cifras de la página (`cifra`: a 4 decimales, con coma de
    miles). Todo o nada: si una entrada no es una cifra o una unidad del insumo, o una que pide
    `que_llegue` no llega, o los decimales no van de 0 a 10, el `error` (400) y ninguna cantidad;
    también si el cuerpo no es JSON o no trae la lista de entradas."""
    insumo = _del_que_convierte(request, insumo_pk)
    try:
        cuerpo = json.loads(request.body)
    except (ValueError, RecursionError):  # el segundo, con listas dentro de listas sin fin
        cuerpo = None
    entradas = cuerpo.get("entradas") if isinstance(cuerpo, dict) else None
    if not isinstance(entradas, list) or not all(isinstance(e, dict) for e in entradas):
        return _error("La petición no trae la lista de cantidades que convertir.")
    try:
        decimales = _decimales(cuerpo.get("decimales"))
        suyas = _suyas(insumo)
        convertidas = [_convertida(e, insumo, suyas, decimales) for e in entradas]
    except _NoLlega as error:
        return JsonResponse({"error": str(error), "no_llega": True}, status=400)
    except _NoSeConvierte as error:
        return _error(str(error))
    except InvalidOperation:  # cabe como se escribió y no en la unidad nueva
        return _error(_NO_CABE)
    return JsonResponse({"entradas": convertidas})


def _convertida(entrada: dict, insumo: Insumo, suyas: dict, decimales: int) -> dict:
    """Una entrada de `convertir_cantidades`: el nombre de su unidad de destino y, si trae
    cantidad, la convertida. Sus topes se leen aunque no la traiga: uno que no es una cifra es
    el error de toda la petición."""
    de, a = (_de_las_suyas(entrada.get(k), insumo, suyas) for k in ("de", "a"))
    respuesta = {"nombre": a.nombre_en(insumo)}
    tope_de, tope_a = _topes(entrada, de, a, decimales)
    if not (escrito := _escrita(entrada.get("cantidad"))):
        return respuesta
    cantidad = _leida(escrito)
    if entrada.get("que_llegue"):
        _que_llegue(cantidad, escrito, de, a, insumo, decimales)
    convertida = unidades.convertir_lo_escrito(
        cantidad,
        de,
        a,
        decimales=decimales,
        tope_de=tope_de,
        tope_a=tope_a,
    )
    respuesta.update(exacta=exacta(convertida), cifra=cifra(convertida))
    return respuesta


def _topes(
    entrada: dict, de: unidades.Unidad, a: unidades.Unidad, decimales: int
) -> tuple[Decimal | None, Decimal | None]:
    """Los topes de una entrada en su unidad de origen y en la de destino: los dos desde el máx en
    la de Opus (`tope_en_opus`), hacia abajo a los decimales, o, sin él, `tope_de` y `tope_a` tal
    cual (sin darse, None)."""
    if en_opus := _escrita(entrada.get("tope_en_opus")):
        maximo = _leida(en_opus)
        return de.tope_desde_opus(maximo, decimales), a.tope_desde_opus(maximo, decimales)
    tope_de, tope_a = (
        _leida(t) if (t := _escrita(entrada.get(k))) else None for k in ("tope_de", "tope_a")
    )
    return tope_de, tope_a


def _que_llegue(
    cantidad: Decimal, escrito: str, de: unidades.Unidad, a: unidades.Unidad, insumo, decimales
) -> None:
    """Lo escrito en `de`, si no es cero, tiene que llegar en `a` a lo menos que se escribe en el
    campo (0.0001 con 4 decimales): si no, se quedaría en «0», que un campo que no acepta el cero
    no puede guardar (lo pide quien manda `que_llegue`). Se mide con lo exacto, antes de redondear
    a los decimales: 0.0006 bulto son 0.0000857… caja, que redondeado sería 0.0001 pero no
    llega."""
    minimo = Decimal(1).scaleb(-decimales)
    if cantidad and abs(unidades.Cantidad(cantidad, de).convertida_a(a)) < minimo:
        raise _NoLlega(
            f"{escrito} {de.nombre_en(insumo)} no llega a {exacta(minimo)} {a.nombre_en(insumo)}: "
            "escribe más o elige otra unidad."
        )


def _de_las_suyas(valor, insumo: Insumo, suyas: dict) -> unidades.Unidad:
    """La unidad de la opción `valor` entre las `suyas` ({valor: Unidad}): vacía, la de Opus."""
    if valor is None or valor == "":
        return unidades.OPUS
    if not isinstance(valor, str) or valor not in suyas:
        raise _NoSeConvierte(f"Esa unidad no es de «{insumo}».")
    return suyas[valor]


def _escrita(valor) -> str:
    """Una cifra del cuerpo JSON, que va como texto (sin darse, vacía)."""
    if valor is None:
        return ""
    if not isinstance(valor, str):
        raise _NoSeConvierte(f"«{valor}» no es una cifra.")
    return valor.strip()


class _NoSeConvierte(Exception):
    pass


class _NoLlega(_NoSeConvierte):
    """Lo escrito no llega a lo menos que se escribe en el campo en la unidad nueva: la respuesta
    lo marca (`no_llega`), para que la pantalla diga el error en lugar de solo regresar."""


def _unidad(valor: str, insumo: Insumo, contado: RenglonDeConteo | None = None) -> unidades.Unidad:
    """La unidad de la opción `valor` del selector del insumo: vacía, la de Opus, sin leer sus
    unidades (`_de_las_suyas`)."""
    return _de_las_suyas(valor, insumo, _suyas(insumo, contado) if valor else {})


def _suyas(insumo: Insumo, contado: RenglonDeConteo | None = None) -> dict[str, unidades.Unidad]:
    """Las unidades del insumo por el valor de su opción en el selector; la de `contado`, como la
    guarda."""
    return {str(u.pk): unidades.al_reabrir(u, insumo, contado) for u in unidades.de(insumo)}


def _decimales(valor) -> int:
    """Los decimales del campo, de la dirección (texto) o del cuerpo JSON (texto o entero)."""
    if (decimales := enviados.entero(valor)) is None or decimales > _MAS_DECIMALES:
        raise _NoSeConvierte(f"Los decimales del campo van de 0 a {_MAS_DECIMALES}.")
    return decimales


def _leida(texto: str) -> Decimal:
    """La cifra que manda el navegador, como se escribe en un campo («1.5», «1,500»), leída con la
    coma de miles solo en grupos de tres (`almacen.cifras.sin_coma_de_miles`, la regla de la
    requisición y del conteo): «1,5» y «12,5» no son cifras, ni lo que no cabe en la columna de
    una cantidad."""
    valor = enviados.decimal(sin_coma_de_miles(texto), _CANTIDAD)
    if valor is None:
        raise _NoSeConvierte(f"«{texto}» no es una cifra.")
    return valor


def _error(mensaje: str) -> JsonResponse:
    return JsonResponse({"error": mensaje}, status=400)


def _del_que_da_de_alta(request, insumo_pk) -> Insumo:
    return _el_insumo(request, insumo_pk, da_de_alta_unidades)


def _del_que_convierte(request, insumo_pk) -> Insumo:
    return _el_insumo(request, insumo_pk, _convierte_en_su_almacen)


def _convierte_en_su_almacen(usuario, obra) -> bool:
    """¿Convierte en la obra o en otra de su almacén? La salida de una obra puede llevar el insumo
    de otra que comparte su almacén, y quien la captura quizá no está en esa."""
    return convierte_unidades(usuario, obra) or any(
        convierte_unidades(usuario, otra) for otra in almacenes.las_que_comparten(obra)
    )


def _el_insumo(request, insumo_pk, puede_en_la_obra) -> Insumo:
    """El insumo de la ruta (404 si no existe); 403 si `puede_en_la_obra(usuario, su obra)` no."""
    insumo = get_object_or_404(Insumo.objects.select_related("obra"), pk=insumo_pk)
    if not puede_en_la_obra(request.user, insumo.obra):
        raise PermissionDenied
    return insumo


def _la_tiene(encontrado: unidades.EnElCatalogo, insumo: Insumo) -> dict | None:
    if encontrado.de_opus:
        valor, etiqueta = opcion_de_opus(insumo)
        return {"valor": valor, "etiqueta": etiqueta}
    if encontrado.unidad is not None:
        return _opcion(encontrado.unidad)
    return None


def _opcion(unidad: UnidadDeCompra) -> dict:
    return {"valor": str(unidad.pk), "etiqueta": str(unidad)}
