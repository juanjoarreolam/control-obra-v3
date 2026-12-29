"""Pantalla del programa de suministros (#216), pensada para el celular del residente.

    suministros -> en una de las 5 semanas visibles (`?semana=`, por omisión la siguiente a la
                   en curso), cada insumo que pide el programa con su necesidad, existencia, lo
                   pedido sin recibir y el saldo por requisitar, y qué partidas en qué lotes lo
                   piden (cada partida un encabezado con su total y, debajo, sus lotes, en el
                   orden del árbol); filtro por texto del insumo (`?q=`). A quien edita
                   requisiciones, el botón para generar la requisición propuesta de la semana
                   (#217) o el enlace a la que ya hay. Con el saldo inicial de avance abierto
                   lo avisa (`reglas.SALDO_ABIERTO`) y no ofrece generarla, ni de nuevo. Si la
                   obra comparte almacén (`almacenes.comun`), una nota dice que la existencia es
                   la del almacén común y que la propuesta no la resta

La ve quien tiene «ver el programa». Sin importes para nadie, vea o no costos (ADR 0004).
"""

from django.shortcuts import get_object_or_404, render

from almacen import almacenes
from compras import acceso as de_compras
from compras import propuestas
from cuentas import enviados
from obras.models import Obra
from programa import pantallas, reglas, semanas, suministros


def suministros_de_la_obra(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    pantallas.PROGRAMA.exigir(request.user, obra)
    visibles = semanas.visibles(obra)
    semana = _elegida(request, visibles)
    buscado = enviados.texto(request.GET.get("q")).strip()
    filas = suministros.de_la_semana(obra, semana)
    genera = de_compras.REQUISICIONES.edita(request.user, obra)
    conocido = reglas.avance_conocido(obra)
    coinciden = [f for f in filas if _coincide(f.insumo, buscado)]
    contexto = {
        "obra": obra,
        "semanas": visibles,
        "semana": semana,
        "buscado": buscado,
        "filas": coinciden,
        "renglones": list(zip(coinciden, suministros.por_partida(obra, coinciden), strict=True)),
        "insumos": len(filas),
        "comparte_almacen": bool(filas) and almacenes.comun(obra) is not None,
        "aviso_del_saldo": reglas.aviso_del_saldo(conocido),
        "propuesta": propuestas.de(obra, semana.inicio) if genera else None,
        # Con el saldo inicial abierto no se genera, ni de nuevo (`programa.propuestas`).
        "ofrece_generar": genera and bool(filas) and conocido,
    }
    return render(request, "programa/suministros.html", contexto)


def _elegida(request, visibles):
    """La semana de `?semana=<inicio>` si es una de las visibles; si no, la siguiente a la en
    curso, la primera que se programa."""
    inicio = enviados.fecha(request.GET.get("semana"))
    return next((s for s in visibles if s.inicio == inicio), visibles[1])


def _coincide(insumo, buscado: str) -> bool:
    buscado = buscado.casefold()
    return buscado in insumo.descripcion.casefold() or buscado in insumo.clave.casefold()
