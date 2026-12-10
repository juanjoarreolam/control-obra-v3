// Pedido nuevo (compras/nuevo_pedido.html): el total de cada insumo del pedido, en la sección de su
// insumo ([data-de-insumo]), su campo dentro de [data-total-a-pedir], y los de sus partidas
// (input[name^=cantidad] en cada [data-campo-del-pedido]: uno por partida de control en un lote,
// spec #745). Cada campo lleva en su data-reparto sus renglones, uno por requisición: el turno de
// cada uno en el orden del reparto del insumo y lo que tiene por pedir, [[turno, "por pedir"], …].
// Ticket #670.
//
//   - Al abrir, el total vacío se llena con lo que suman las partidas.
//   - Escribir el total (o su «Máx», static/js/capturas.js) rellena las partidas con el reparto en
//     orden de compras/reparto.py sobre los renglones de todas, en el orden del reparto (primero
//     toda la requisición más antigua), no en el de la pantalla: cada renglón hasta lo por pedir
//     antes de pasar al siguiente; cada campo dice lo que les toca a sus renglones, sin pasar de
//     lo suyo. Así, hasta el «Máx», al enviarse, repartir cada campo entre sus renglones (el
//     servidor) da lo mismo que repartir el total. Un total por encima del «Máx» no se corta: se
//     queda como se escribió, con las partidas en todo lo suyo, y viaja (no dice lo que suman);
//     lo de más es el excedente del pedido (spec #78), que el servidor divide en proporción.
//     Escribe y avisa con su evento input solo los campos que cambian; los demás scripts (la
//     lista, la tabla de lotes, los importes, el total con IVA, los avisos de cada partida) lo
//     siguen por ese evento, y la lista, la tabla de lotes y el total con IVA se recalculan una
//     vez por turno (ticket #768).
//   - Ajustar una partida pone en el total lo que suman.
//   - El motivo del excedente ([data-motivo-del-excedente], en [data-total-a-pedir]) se ve
//     mientras el total pasa del «Máx» y no dice lo que suman sus partidas, es decir, mientras
//     viaja con excedente; si no, se oculta (lo escrito viaja igual, y el servidor solo lo exige
//     con excedente).
//   - Al enviar, el total que dice lo mismo que sus partidas, a la cifra exacta, no viaja: sin él
//     mandan las partidas, igual que con él, y no viaja un total sumado en flotante. El motivo del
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

  // Lo escrito, leído como el servidor; null si no es una cantidad (lo negativo tampoco).
  var leido = window.cantidadNoNegativa;

  // Como número; null si no es una cantidad.
  function numero(texto) {
    var cantidad = leido(texto);
    return cantidad ? cantidad.numero : null;
  }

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
    }, BigInt(0));
    return suma === aLosDecimales(total);
  }

  // Sin el ruido del flotante: a 10 decimales a lo más, como los campos del servidor.
  function redondear(n) {
    return Number(n.toFixed(10));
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

  function suma(seccion) {
    return redondear(
      camposDe(seccion).reduce(function (cuenta, campo) {
        return cuenta + (numero(campo.value) || 0);
      }, 0)
    );
  }

  // Escribe `valor` en `campo` y lo avisa, solo si cambia lo que dice.
  function escribir(campo, valor) {
    if (numero(campo.value) === valor) {
      return;
    }
    ocupado = true;
    try {
      campo.value = String(valor);
      campo.dispatchEvent(new Event("input", { bubbles: true }));
    } finally {
      ocupado = false;
    }
  }

  // Los renglones de los campos del insumo, en el orden del reparto: {de: el índice de su campo,
  // admite: lo que tiene por pedir}.
  function renglonesDe(campos) {
    var renglones = [];
    campos.forEach(function (campo, de) {
      JSON.parse(campo.dataset.reparto || "[]").forEach(function (renglon) {
        renglones.push({ turno: renglon[0], de: de, admite: Math.max(Number(renglon[1]) || 0, 0) });
      });
    });
    return renglones.sort(function (a, b) {
      return a.turno - b.turno;
    });
  }

  // Lo por pedir de todos sus renglones: el «Máx» del total.
  function maximo(seccion) {
    return redondear(
      renglonesDe(camposDe(seccion)).reduce(function (cuenta, renglon) {
        return cuenta + renglon.admite;
      }, 0)
    );
  }

  // Muestra el motivo del excedente si el total pasa del «Máx» (y no lo dicen sus partidas).
  function pedirMotivo(seccion) {
    var motivo = seccion.querySelector("[data-motivo-del-excedente]");
    var total = totalDe(seccion);
    if (!motivo || !total) {
      return;
    }
    var escrito = numero(total.value);
    motivo.hidden = !(escrito !== null && escrito > maximo(seccion) && !diceLoMismo(seccion));
  }

  function repartir(seccion, total) {
    var campos = camposDe(seccion);
    var renglones = renglonesDe(campos);
    if (!renglones.length || total === suma(seccion)) {
      return;
    }
    var queda = total;
    var tocan = campos.map(function () {
      return 0;
    });
    renglones.forEach(function (renglon) {
      var toca = Math.min(queda, renglon.admite);
      queda = redondear(queda - toca);
      tocan[renglon.de] = redondear(tocan[renglon.de] + toca);
    });
    campos.forEach(function (campo, i) {
      escribir(campo, tocan[i]);
    });
  }

  raiz.querySelectorAll("[data-de-insumo]").forEach(function (seccion) {
    var total = totalDe(seccion);
    if (total && total.value.trim() === "") {
      escribir(total, suma(seccion));
    }
    pedirMotivo(seccion);
  });

  formulario.addEventListener("submit", function () {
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

  // De regreso con «Atrás», el total y el motivo vuelven a poder escribirse.
  window.addEventListener("pageshow", function () {
    raiz
      .querySelectorAll("[data-total-a-pedir] input, [data-motivo-del-excedente] textarea")
      .forEach(function (campo) {
        campo.disabled = false;
      });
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
      var escrito = numero(total.value);
      if (escrito !== null) {
        repartir(seccion, escrito);
      }
    } else if (evento.target.matches("input[name^=cantidad]")) {
      escribir(total, suma(seccion));
    }
    pedirMotivo(seccion);
  });
})();
