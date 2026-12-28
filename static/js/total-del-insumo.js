// Pedido nuevo (compras/nuevo_pedido.html): el total de cada insumo del pedido, en la sección de su
// insumo ([data-de-insumo]), su campo dentro de [data-total-a-pedir], y los de sus partidas
// (input[name^=cantidad] en cada [data-campo-del-pedido]: uno por partida de control en un lote,
// spec #745). Cada campo lleva en su data-reparto sus renglones, uno por requisición: el turno de
// cada uno en el orden del reparto del insumo y lo que tiene por pedir, [[turno, "por pedir"], …].
// Ticket #670.
//
//   - Al abrir, el total vacío se llena con lo que suman las partidas.
//   - Escribir el total (o su «Máx», static/js/capturas.js) rellena las partidas con el reparto en
//     orden exacto (`loQueSePide.enOrdenExacto`, static/js/lo-que-se-pide.js) sobre los renglones
//     de las que van en el pedido (todas, salvo las que se pusieron en cero a mano), en el orden
//     del reparto (primero toda la requisición más antigua), no en el de la pantalla: cada
//     renglón hasta lo por pedir antes de pasar al siguiente, con su tope por renglón, y lo que no
//     cupo, aparte; no con el reparto en orden de compras/reparto.py, que manda lo que sobra al
//     último. Cada campo dice lo que les toca a sus renglones, sin pasar de lo suyo. Si el total
//     no pasa de lo por pedir, repartir cada campo entre sus renglones (el servidor, al enviarse)
//     da lo mismo que repartir el total. Un total por encima no se corta: lo que no cupo se queda
//     en el total, como se escribió, con las partidas en todo lo suyo, y viaja (no dice lo que
//     suman); lo de más es el excedente del pedido (spec #78), que el servidor divide en
//     proporción. Escribe y avisa con su evento input solo los campos que cambian; los demás
//     scripts (la lista, la tabla de lotes, los importes, el total con IVA, los avisos de cada
//     partida) lo siguen por ese evento, y la lista, la tabla de lotes y el total con IVA se
//     recalculan una vez por turno (ticket #768).
//   - Ajustar una partida pone en el total lo que suman.
//   - Las cuentas son exactas, en diezmilmillonésimas, como las del servidor
//     (`loQueSePide.exacta`): el total que se llena al abrir y al ajustar una partida es la suma
//     exacta de sus partidas (545617.68 y 443777.21 suman 989394.89, no 989394.8900000001), y
//     el relleno no escribe una cifra que el servidor rechace o lea como excedente. Cada cifra se
//     escribe con decimales, sin ceros a la derecha ni notación científica (`loQueSePide.enTexto`:
//     «3», «0.5», «0.0000001»).
//   - Una partida que se pone en cero (o se vacía) a mano queda fuera del pedido: el total que se
//     escriba después se reparte entre las demás, y lo que pase de lo por pedir de ellas es su
//     excedente (ticket #80: un renglón quitado no recibe excedente). Vuelve al pedido al
//     escribirle una cantidad. La partida que deja en cero este script, al repartir un total que
//     no le alcanza, no queda fuera: el siguiente total la vuelve a llenar. De regreso con un
//     excedente, las partidas en cero siguen fuera.
//   - El motivo del excedente ([data-motivo-del-excedente], en [data-total-a-pedir]) se ve
//     mientras lo escrito lleva excedente, como lo decide el servidor (`loQueSePide`,
//     static/js/lo-que-se-pide.js): el total difiere de lo que suman sus partidas y pasa de lo
//     por pedir de las que van en el pedido; si no, se oculta (lo escrito viaja igual, y el
//     servidor solo lo exige con excedente).
//   - Al enviar, el total que dice lo mismo que sus partidas, a la cifra exacta, no viaja: sin él
//     mandan las partidas, igual que con él, y es un campo menos contra el tope de campos por envío
//     (DATA_UPLOAD_MAX_NUMBER_FIELDS; lo vigila `test_lo_que_vale_cero_no_viaja`). El motivo del
//     excedente vacío tampoco viaja: sin él, el servidor lo lee vacío igual.
//
// Lo escrito se lee como el servidor, con `cantidadNoNegativa` (static/js/cantidad-escrita.js,
// ticket #768): «1e1» en el total rellena las partidas como «10».
//
// Mejora progresiva: sin JavaScript el total llega vacío y mandan las partidas. El reparto que
// manda es el del servidor (compras/forms_pedidos.py): si el total difiere de la suma, lo reparte
// él.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var raiz = document.querySelector("[data-pedido-por-insumo]");
  if (!raiz) {
    return;
  }
  var formulario = raiz.closest("form");
  var ocupado = false; // mientras este script escribe: sus propios eventos no se atienden
  var fuera = new Set(); // los campos de las partidas que se pusieron en cero a mano
  var CERO = BigInt(0);

  // Lo escrito, leído como el servidor; null si no es una cantidad (lo negativo tampoco).
  var leido = window.cantidadNoNegativa;

  // Lo mismo, en diezmilmillonésimas (BigInt); null si no es una cantidad.
  var exacta = window.loQueSePide.exacta;

  // ¿Dice el total, a la cifra exacta, lo que suman sus partidas? Lo que no es una cantidad, en
  // una partida, cuenta como nada.
  function diceLoMismo(seccion) {
    var total = leido(totalDe(seccion).value);
    if (!total) {
      return false;
    }
    var escritos = camposDe(seccion)
      .map(function (campo) {
        return leido(campo.value);
      })
      .filter(Boolean);
    var decimales = Math.max.apply(
      null,
      escritos.concat([total]).map(function (n) {
        return n.decimales;
      })
    );
    function aLosDecimales(n) {
      return n.entero * BigInt(10) ** BigInt(decimales - n.decimales);
    }
    var suma = escritos.reduce(function (cuenta, n) {
      return cuenta + aLosDecimales(n);
    }, CERO);
    return suma === aLosDecimales(total);
  }

  // Los campos de sus partidas, en el orden de la pantalla.
  function camposDe(seccion) {
    return Array.prototype.slice.call(
      seccion.querySelectorAll("[data-campo-del-pedido] input[name^=cantidad]")
    );
  }

  function totalDe(seccion) {
    return seccion.querySelector("[data-total-a-pedir] input");
  }

  // Lo que suman sus partidas, exacto; lo que no es una cantidad cuenta como nada.
  function suma(seccion) {
    return camposDe(seccion).reduce(function (cuenta, campo) {
      return cuenta + (exacta(campo.value) || CERO);
    }, CERO);
  }

  // Escribe `valor` (exacto) en `campo` y lo avisa, solo si cambia lo que dice.
  function escribir(campo, valor) {
    if (exacta(campo.value) === valor) {
      return;
    }
    ocupado = true;
    try {
      campo.value = window.loQueSePide.enTexto(valor);
      campo.dispatchEvent(new Event("input", { bubbles: true }));
    } finally {
      ocupado = false;
    }
  }

  // Los renglones de los campos del insumo, en el orden del reparto: {de: el índice de su campo,
  // admite: lo que tiene por pedir, exacto}.
  function renglonesDe(campos) {
    var renglones = [];
    campos.forEach(function (campo, de) {
      JSON.parse(campo.dataset.reparto || "[]").forEach(function (renglon) {
        renglones.push({ turno: renglon[0], de: de, admite: exacta(renglon[1]) || CERO });
      });
    });
    return renglones.sort(function (a, b) {
      return a.turno - b.turno;
    });
  }

  // ¿Lleva excedente lo escrito en el insumo, como lo decide el servidor?
  function llevaExcedente(seccion) {
    return window.loQueSePide(seccion).excedente > CERO;
  }

  // Muestra el motivo del excedente mientras lo escrito lo lleva.
  function pedirMotivo(seccion) {
    var motivo = seccion.querySelector("[data-motivo-del-excedente]");
    if (motivo) {
      motivo.hidden = !llevaExcedente(seccion);
    }
  }

  // ¿Está el campo vacío o en cero?
  function enCero(campo) {
    var cantidad = leido(campo.value);
    return campo.value.trim() === "" || Boolean(cantidad && cantidad.entero === CERO);
  }

  // Los campos entre los que se reparte el total: los que no se pusieron en cero a mano; si
  // todos, todos, y dejan de estar fuera.
  function enElPedido(seccion) {
    var todos = camposDe(seccion);
    var quedan = todos.filter(function (campo) {
      return !fuera.has(campo);
    });
    if (quedan.length) {
      return quedan;
    }
    todos.forEach(function (campo) {
      fuera.delete(campo);
    });
    return todos;
  }

  function repartir(seccion, total) {
    if (total === suma(seccion)) {
      return;
    }
    var campos = enElPedido(seccion);
    var renglones = renglonesDe(campos);
    if (!renglones.length) {
      return;
    }
    // Lo que no cupo no va a ninguna partida: se queda en el total, que viaja.
    var partes = window.loQueSePide.enOrdenExacto(
      total,
      renglones.map(function (renglon) {
        return renglon.admite;
      })
    ).partes;
    var tocan = campos.map(function () {
      return CERO;
    });
    renglones.forEach(function (renglon, i) {
      tocan[renglon.de] += partes[i];
    });
    campos.forEach(function (campo, i) {
      escribir(campo, tocan[i]);
    });
  }

  // Lo que la sección trae sin que nadie lo haya escrito aquí: de regreso con un excedente, las
  // partidas en cero son las que quedaron fuera del pedido, y se pide su motivo.
  function retomar(seccion) {
    if (llevaExcedente(seccion)) {
      camposDe(seccion).filter(enCero).forEach(function (campo) {
        fuera.add(campo);
      });
    }
    pedirMotivo(seccion);
  }

  raiz.querySelectorAll("[data-de-insumo]").forEach(function (seccion) {
    var total = totalDe(seccion);
    if (total && total.value.trim() === "") {
      escribir(total, suma(seccion));
    }
    retomar(seccion);
  });

  // Si el envío se detuvo (sin conexión: static/js/enviar-una-vez.js, que va antes), el total y el
  // motivo se quedan como están.
  formulario.addEventListener("submit", function (evento) {
    if (evento.defaultPrevented) {
      return;
    }
    raiz.querySelectorAll("[data-de-insumo]").forEach(function (seccion) {
      var total = totalDe(seccion);
      if (total && (total.value.trim() === "" || diceLoMismo(seccion))) {
        total.disabled = true;
      }
      var motivo = seccion.querySelector("[data-motivo-del-excedente] textarea");
      if (motivo && motivo.value.trim() === "") {
        motivo.disabled = true;
      }
    });
  });

  // De regreso con «Atrás», el total y el motivo vuelven a poder escribirse, y se retoma lo que el
  // navegador devolvió, después de que corrió este script y sin avisar.
  window.addEventListener("pageshow", function () {
    raiz
      .querySelectorAll("[data-total-a-pedir] input, [data-motivo-del-excedente] textarea")
      .forEach(function (campo) {
        campo.disabled = false;
      });
    raiz.querySelectorAll("[data-de-insumo]").forEach(retomar);
  });

  formulario.addEventListener("input", function (evento) {
    if (ocupado) {
      return;
    }
    var seccion = evento.target.closest("[data-de-insumo]");
    var total = seccion && totalDe(seccion);
    if (!total) {
      return;
    }
    if (evento.target === total) {
      var escrito = exacta(total.value);
      if (escrito !== null) {
        repartir(seccion, escrito);
      }
    } else if (evento.target.matches("input[name^=cantidad]")) {
      // A mano: en cero queda fuera del pedido; con una cantidad, vuelve.
      if (enCero(evento.target)) {
        fuera.add(evento.target);
      } else {
        fuera.delete(evento.target);
      }
      escribir(total, suma(seccion));
    }
    pedirMotivo(seccion);
  });
})();
