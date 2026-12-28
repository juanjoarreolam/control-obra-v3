// Pedido nuevo (compras/nuevo_pedido.html), por insumo: la lista de los insumos del pedido
// ([data-insumos], una liga [data-insumo] por insumo) y, por cada uno, su sección [data-de-insumo]
// con su IVA, su «Quitar del pedido» (input[name^=quitar]) y un campo por partida de control en un
// lote (input[name^=cantidad], spec #745; en la bolsa, el de su artículo).
//
// Todo va en un solo envío, así que los campos de todos los insumos están en la página: sin
// JavaScript se ven todos, uno tras otro, y la lista lleva a cada uno. Con él:
//
//   - se ve un insumo a la vez: el primero con un error, el de la dirección (#insumo-<clave>) o
//     el primero; tocar otro en la lista lo muestra sin recargar ni cambiar la dirección (el
//     envío lleva a la pantalla del pedido), y lo escrito en los demás se queda. Por debajo de 64rem, como en la requisición, la lista y el detalle se apilan: tocar
//     un insumo abre su detalle, con «Insumos» de vuelta.
//   - la lista sigue lo escrito: lo que se pediría de cada insumo ([data-cantidad-del-insumo]) y
//     si se quitó del pedido ([data-fuera-del-pedido]). Los importes y el total, para quien ve
//     costos, los sigue static/js/total-del-pedido.js.
//   - el crédito con que quedaría el pedido ([data-credito-del-pedido]) sigue los insumos que se
//     piden: los menores días de sus cotizaciones (data-dias-de-credito de cada sección), con las
//     palabras de `FormularioDePedido.credito` (compras/forms_pedidos.py).
//   - elegir un insumo lleva el foco al nombre de su detalle, para seguir con el teclado en sus
//     campos, y «Insumos» lo regresa a su renglón en la lista.
//   - la tabla de lotes de cada insumo ([data-lotes], spec #745) también: la cantidad de cada lote
//     (tr[data-lote] [data-suma]) es lo que se pediría de sus partidas (las de su
//     tbody[data-del-lote] en [data-partidas]), y la de «todos», la del insumo. Elegir un lote lo
//     hace static/js/lote-del-insumo.js.
//   - lo que se pediría es lo que dicen los campos de las partidas o, si el total del insumo
//     difiere de lo que suman (un total por encima del «Máx»: el excedente del pedido, spec #78),
//     lo que les toca de él: la cuenta del servidor, que hace static/js/lo-que-se-pide.js.
//   - al enviar, los campos vacíos o que valen cero («0», «0e0») no viajan: no se piden igual, y
//     lo vacío no viaja (spec #745).
//   - si al enviar un campo no vale en un insumo oculto, se muestra ese insumo para que el
//     navegador lo señale.
//
// Lo escrito se lee como el servidor, con `cantidadNoNegativa` (static/js/cantidad-escrita.js,
// ticket #768): «1e1» vale 10 aquí, en el total del insumo (static/js/total-del-insumo.js), en el
// importe y en el pedido. La lista y la tabla de lotes se recalculan una vez por turno, no una por
// campo: escribir el «Total» rellena muchas partidas, y cada una avisa con su input
// (static/js/una-vez-por-turno.js: las cifras quedan pintadas al terminar la tecla).
//
// Mejora progresiva: la validación que manda es la del servidor.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var raiz = document.querySelector("[data-pedido-por-insumo]");
  if (!raiz) {
    return;
  }
  var formulario = raiz.closest("form");

  function todos(selector, dentro) {
    return Array.prototype.slice.call((dentro || raiz).querySelectorAll(selector));
  }

  var secciones = todos("[data-de-insumo]");
  var ligas = todos("[data-insumos] [data-insumo]");

  // A 4 decimales a lo más, con separador de miles, como las cifras de la pantalla.
  function escribir(n) {
    return n.toLocaleString("en-US", { maximumFractionDigits: 4 });
  }

  function ligaDe(seccion) {
    return raiz.querySelector('[data-insumos] [data-insumo="' + seccion.dataset.deInsumo + '"]');
  }

  function marcar(elemento, atributo, valor, si) {
    if (si) {
      elemento.setAttribute(atributo, valor);
    } else {
      elemento.removeAttribute(atributo);
    }
  }

  function mostrar(clave) {
    secciones.forEach(function (seccion) {
      seccion.hidden = seccion.dataset.deInsumo !== clave;
    });
    ligas.forEach(function (liga) {
      marcar(liga, "aria-current", "true", liga.dataset.insumo === clave);
    });
  }

  // La tabla de lotes: cada lote, lo que se pediría de sus partidas; «todos», lo del insumo.
  // `pedido`, lo que se pide del insumo (static/js/lo-que-se-pide.js).
  function sumarLotes(seccion, pedido) {
    var enNumero = window.loQueSePide.enNumero;
    var partidas = seccion.querySelector("[data-partidas]");
    todos("[data-lotes] tr[data-lote]", seccion).forEach(function (lote) {
      var cifra = lote.querySelector("[data-suma]");
      if (!cifra) {
        return;
      }
      if (lote.dataset.lote === "todos") {
        cifra.textContent = escribir(enNumero(pedido.total));
        return;
      }
      var suyas = partidas.querySelector('tbody[data-del-lote="' + lote.dataset.lote + '"]');
      if (suyas) {
        var suma = BigInt(0);
        todos("input[name^=cantidad]", suyas).forEach(function (campo) {
          pedido.partesDe(campo).forEach(function (parte) {
            suma += parte;
          });
        });
        cifra.textContent = escribir(enNumero(suma));
      }
    });
  }

  var credito = formulario.querySelector("[data-credito-del-pedido]");

  function enLista(nombres) {
    var ultimo = nombres[nombres.length - 1];
    return nombres.length < 2 ? ultimo : nombres.slice(0, -1).join(", ") + " y " + ultimo;
  }

  // `seVan`, las secciones de los insumos que se piden; sin ninguna, todas.
  function decirElCredito(seVan) {
    if (!credito) {
      return;
    }
    var van = seVan.length ? seVan : secciones;
    var plazos = van.map(function (seccion) {
      return Number(seccion.dataset.diasDeCredito);
    });
    var dias = Math.min.apply(null, plazos);
    var coinciden = Math.max.apply(null, plazos) === dias;
    var dice = dias ? "Crédito a " + dias + (dias === 1 ? " día" : " días") : "De contado";
    if (!coinciden && dias) {
      dice += ", el menor plazo de sus cotizaciones";
    } else if (!coinciden) {
      var sinDias = van
        .filter(function (seccion, i) {
          return plazos[i] === 0;
        })
        .map(function (seccion) {
          return ligaDe(seccion).querySelector("[data-nombre]").textContent.trim();
        });
      dice =
        "Queda de contado: " +
        enLista(sinDias) +
        (sinDias.length > 1 ? " no traen" : " no trae") +
        " días de crédito";
    }
    var loPierde = !coinciden && dias === 0;
    credito.classList.toggle("aviso-exceso", loPierde);
    credito.classList.toggle("tenue", !loPierde);
    // Solo si cambió: el lector de pantalla lo dice cada vez que se escribe.
    if (credito.textContent !== dice) {
      credito.textContent = dice;
    }
  }

  function resumir() {
    var sePiden = [];
    secciones.forEach(function (seccion) {
      var liga = ligaDe(seccion);
      if (!liga) {
        return;
      }
      var pedido = window.loQueSePide(seccion);
      var delInsumo = window.loQueSePide.enNumero(pedido.total);
      liga.querySelector("[data-cantidad-del-insumo]").textContent = escribir(delInsumo);
      sumarLotes(seccion, pedido);
      var quitar = seccion.querySelector("input[name^=quitar]");
      var fuera = Boolean(quitar && quitar.checked);
      liga.querySelector("[data-fuera-del-pedido]").hidden = !fuera;
      liga.toggleAttribute("data-quitado", fuera);
      if (!fuera && delInsumo > 0) {
        sePiden.push(seccion);
      }
    });
    decirElCredito(sePiden);
  }

  // El insumo que se ve al abrir: el primero con un error, el de la dirección o el primero.
  var conError = secciones.filter(function (seccion) {
    return seccion.querySelector(".errorlist");
  })[0];
  var deLaDireccion = secciones.filter(function (seccion) {
    return "#" + seccion.id === window.location.hash;
  })[0];
  var primero = conError || deLaDireccion || secciones[0];
  if (!primero) {
    return;
  }
  raiz.classList.add("por-insumo--de-uno-en-uno");
  if (conError || deLaDireccion) {
    raiz.classList.add("por-insumo--en-el-detalle");
  }
  todos("[data-a-la-lista]").forEach(function (volver) {
    volver.hidden = false;
  });
  mostrar(primero.dataset.deInsumo);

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

  raiz.addEventListener("click", function (evento) {
    var elegida = liga(evento);
    if (!elegida) {
      return;
    }
    if (elegida.matches("[data-insumos] [data-insumo]")) {
      evento.preventDefault();
      mostrar(elegida.dataset.insumo);
      raiz.classList.add("por-insumo--en-el-detalle");
      document
        .getElementById("insumo-" + elegida.dataset.insumo + "-nombre")
        .focus({ preventScroll: true });
      return;
    }
    if (elegida.closest("[data-a-la-lista]")) {
      evento.preventDefault();
      raiz.classList.remove("por-insumo--en-el-detalle");
      ligaDe(elegida.closest("[data-de-insumo]")).focus();
    }
  });

  // Una vez por turno: los input de las partidas que rellena el «Total» llegan juntos.
  var agendar = window.unaVezPorTurno(resumir);

  formulario.addEventListener("input", agendar);
  formulario.addEventListener("change", agendar);

  // Un campo que no vale en un insumo oculto: el navegador no envía y, como no lo ve, no puede
  // señalarlo. Al primero que no vale (los avisa en orden) se le muestra su insumo, y el navegador
  // lo señala ahí.
  var atendido = false;
  formulario.addEventListener(
    "invalid",
    function (evento) {
      if (atendido) {
        return;
      }
      atendido = true;
      window.setTimeout(function () {
        atendido = false;
      }, 0);
      var seccion = evento.target.closest("[data-de-insumo]");
      if (seccion && seccion.hidden) {
        mostrar(seccion.dataset.deInsumo);
        raiz.classList.add("por-insumo--en-el-detalle");
      }
    },
    true
  );

  // Si el envío se detuvo (sin conexión: static/js/enviar-una-vez.js, que va antes), los campos se
  // quedan como están: se siguen escribiendo y van en el siguiente envío.
  formulario.addEventListener("submit", function (evento) {
    if (evento.defaultPrevented) {
      return;
    }
    todos("input[name^=cantidad]").forEach(function (campo) {
      var cantidad = window.cantidadNoNegativa(campo.value);
      if (campo.value.trim() === "" || (cantidad && cantidad.entero === BigInt(0))) {
        campo.disabled = true;
      }
    });
  });

  // De regreso con «Atrás», los campos vuelven a poder escribirse, y la lista y la tabla de lotes
  // siguen lo que el navegador devolvió, después de que corrió este script y sin avisar.
  window.addEventListener("pageshow", function () {
    todos("input[name^=cantidad]").forEach(function (campo) {
      campo.disabled = false;
    });
    resumir();
  });

  resumir();
})();
