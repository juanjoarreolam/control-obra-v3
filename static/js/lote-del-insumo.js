// Elegir un lote en la tabla de lotes de un insumo, sin recargar la página (spec #745): el pedido
// nuevo (compras/nuevo_pedido.html) y el pedido creado (compras/pedido.html). Solo lee estas
// marcas, sin campos ni formulario:
//
//   [data-lotes] tr[data-lote]   la tabla de lotes: el renglón «todos» y uno por lote, con su
//                                clave en data-lote y su nombre en la liga (a[href]) del renglón
//   [data-partidas]              la tabla de partidas, hermana de [data-lotes] (el mismo padre)
//   tbody[data-del-lote]         en ella, las partidas de cada lote, con la clave del lote y su
//                                banda ([data-banda])
//   [data-lote-elegido]          en su encabezado, «· {lote}» con un lote elegido; escondido en
//                                «Todos los lotes»
//
// Cada insumo abre en «Todos los lotes», con todas sus partidas agrupadas por lote. Tocar un lote
// esconde las partidas de los demás y su banda, marca su renglón (aria-current) y pone su nombre
// en el encabezado; tocar «Todos los lotes» las regresa. Lo escondido se queda en la página: un
// campo de un lote escondido conserva lo escrito y viaja en el envío. Si el navegador rechaza al
// enviar un campo de un lote escondido (el evento invalid), el insumo vuelve a «Todos los lotes»
// para que el navegador lo señale.
//
// Mejora progresiva: sin JavaScript se ven todos los lotes y cada liga lleva a la banda de su lote.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  function todos(selector, dentro) {
    return Array.prototype.slice.call(dentro.querySelectorAll(selector));
  }

  // La liga del clic, si es un clic simple: con una tecla, el navegador la abre como siempre.
  function liga(evento) {
    if (evento.defaultPrevented || evento.button !== 0) {
      return null;
    }
    if (evento.metaKey || evento.ctrlKey || evento.shiftKey || evento.altKey) {
      return null;
    }
    return evento.target.closest("a[href]");
  }

  function preparar(lotes) {
    var ambito = lotes.parentElement;
    var partidas = ambito.querySelector(":scope > [data-partidas]");
    if (!partidas) {
      return;
    }
    var renglones = todos("tr[data-lote]", lotes);
    var grupos = todos("tbody[data-del-lote]", partidas);
    var elegido = partidas.querySelector("[data-lote-elegido]");

    function elegir(clave) {
      renglones.forEach(function (renglon) {
        if (renglon.dataset.lote === clave) {
          renglon.setAttribute("aria-current", "true");
        } else {
          renglon.removeAttribute("aria-current");
        }
      });
      var solo = clave !== "todos";
      grupos.forEach(function (grupo) {
        grupo.hidden = solo && grupo.dataset.delLote !== clave;
        todos("[data-banda]", grupo).forEach(function (banda) {
          banda.hidden = solo;
        });
      });
      if (elegido) {
        var renglon = lotes.querySelector('tr[data-lote="' + clave + '"] a[href]');
        elegido.textContent = solo && renglon ? "· " + renglon.textContent.trim() : "";
        elegido.hidden = !solo;
      }
    }

    lotes.addEventListener("click", function (evento) {
      var elegida = liga(evento);
      var renglon = elegida && elegida.closest("tr[data-lote]");
      if (!renglon) {
        return;
      }
      evento.preventDefault();
      elegir(renglon.dataset.lote);
    });

    // El navegador avisa invalid de cada campo que no vale antes de señalar el primero; uno en un
    // lote escondido no se puede señalar.
    partidas.addEventListener(
      "invalid",
      function (evento) {
        var grupo = evento.target.closest("tbody[data-del-lote]");
        if (grupo && grupo.hidden) {
          elegir("todos");
        }
      },
      true
    );

    elegir("todos");
  }

  todos("[data-lotes]", document).forEach(preparar);
})();
