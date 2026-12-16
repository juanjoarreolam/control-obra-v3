// Pedido nuevo (compras/nuevo_pedido.html): lo que se pediría de cada renglón de un insumo del
// pedido con lo escrito en su sección ([data-de-insumo]): en los campos de sus partidas
// ([data-campo-del-pedido] input[name^=cantidad]) y en su total ([data-total-a-pedir] input). Es la
// cuenta que hace el servidor al recibirlo (compras/forms_pedidos.py, `_lo_que_se_pide`), para que
// la pantalla diga antes de enviar lo que él va a decidir: la lista, la tabla de lotes
// (static/js/pedido-por-insumo.js), los importes y el total con IVA (static/js/total-del-pedido.js)
// y si hay que pedir el motivo del excedente (static/js/total-del-insumo.js).
//
//   - Lo escrito en cada campo se reparte en orden entre sus renglones (su data-reparto:
//     [[turno en el reparto del insumo, "por pedir"], …]), cada uno hasta lo que tiene por pedir y
//     lo que sobra, al último (compras/reparto.py, `en_orden`).
//   - Si el total no es una cantidad, o dice a la cifra exacta lo que suman sus campos, mandan los
//     campos.
//   - Si difiere, manda el total, sobre los renglones que van en el pedido: los de cada campo que
//     lleva cantidad (si ninguno lleva, todos), en el orden del reparto. Si no los completa, en
//     orden; si los completa, cada uno lleva lo suyo y lo que pasa de ahí, el excedente del pedido
//     (spec #78), se divide entre ellos en proporción a lo que tienen por pedir, a 10 decimales
//     con la mitad hacia arriba y el residuo al último (`con_excedente`). El renglón de un campo
//     en cero no recibe nada.
//
//   loQueSePide(seccion) -> { total, excedente, partesDe(campo) }
//   loQueSePide.enOrdenExacto(cantidad, admiten) -> { partes, noCupo }
//   loQueSePide.exacta(texto) -> la cifra escrita, o null si no es una cantidad
//   loQueSePide.enTexto(cifra) -> la cifra escrita como se escribe en un campo
//   loQueSePide.enNumero(cifra) -> la cifra como número
//
// `total`, lo que se pide del insumo; `excedente`, lo que de eso pasa de lo por pedir (cero si no
// hay); `partesDe(campo)`, lo de cada renglón del campo, en el orden del reparto. Todo exacto, en
// diezmilmillonésimas (BigInt): 1.25 es 12500000000.
//
// El relleno de las partidas al escribir el total (static/js/total-del-insumo.js) usa el reparto
// en orden exacto, `enOrdenExacto`: `cantidad` entre `admiten` (lo que admite cada renglón, ya en
// el orden del reparto), a cada uno hasta lo que admite, con su tope por renglón, y lo que no cupo,
// aparte, en `noCupo`; no el reparto en orden de arriba, que manda lo que sobra al último. Así el
// total que pasa de lo por pedir viaja sin cortarse (ticket #84). `exacta` lee lo escrito como
// `loQueSePide` (con más de 10 decimales, al más cercano), y `enTexto` lo escribe con decimales,
// sin ceros a la derecha ni notación científica: «3», «0.5», «0.0000001», «989394.89».
//
// Lo escrito se lee como el servidor, con `cantidadNoNegativa` (static/js/cantidad-escrita.js); lo
// que no es una cantidad cuenta como nada. La página la carga antes que los tres scripts que la
// usan.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var CERO = BigInt(0);
  var DOS = BigInt(2);
  var DIEZ = BigInt(10);
  var DECIMALES = 10; // los de las cantidades del renglón de pedido

  // n / d al entero más cercano, con la mitad hacia arriba (ROUND_HALF_UP); n y d, no negativos.
  function alMasCercano(n, d) {
    return (DOS * n + d) / (DOS * d);
  }

  // Una cifra leída ({entero, decimales}) en diezmilmillonésimas; lo que no se leyó, cero. Con más
  // de 10 decimales (el servidor la rechaza en su campo), al más cercano.
  function enDiezmilmillonesimas(cifra) {
    if (!cifra) {
      return CERO;
    }
    if (cifra.decimales <= DECIMALES) {
      return cifra.entero * DIEZ ** BigInt(DECIMALES - cifra.decimales);
    }
    return alMasCercano(cifra.entero, DIEZ ** BigInt(cifra.decimales - DECIMALES));
  }

  function porTurno(a, b) {
    return a.turno - b.turno;
  }

  // `cantidad` entre `admiten`, en orden: a cada uno hasta lo que admite (lo que admite menos de
  // cero, cero); lo que no cupo, aparte.
  function enOrdenExacto(cantidad, admiten) {
    var queda = cantidad;
    var partes = admiten.map(function (admite) {
      var tope = admite > CERO ? admite : CERO;
      var toca = queda < tope ? queda : tope;
      queda -= toca;
      return toca;
    });
    return { partes: partes, noCupo: queda };
  }

  // `cantidad` entre `renglones`, en orden: a cada uno hasta lo que admite; lo que sobra, al último.
  function enOrden(cantidad, renglones) {
    var reparto = enOrdenExacto(
      cantidad,
      renglones.map(function (renglon) {
        return renglon.admite;
      })
    );
    if (reparto.partes.length) {
      reparto.partes[reparto.partes.length - 1] += reparto.noCupo;
    }
    return reparto.partes;
  }

  // `cantidad` entre `renglones`, en proporción a lo que admite cada uno; el residuo, al último.
  function enProporcion(cantidad, renglones) {
    var suma = renglones.reduce(function (cuenta, renglon) {
      return cuenta + renglon.admite;
    }, CERO);
    var queda = cantidad;
    var partes = renglones.slice(0, -1).map(function (renglon) {
      var toca = suma > CERO ? alMasCercano(cantidad * renglon.admite, suma) : CERO;
      if (toca > queda) {
        toca = queda; // al más cercano, el residuo del último no baja de cero
      }
      queda -= toca;
      return toca;
    });
    partes.push(queda);
    return partes;
  }

  window.loQueSePide = function (seccion) {
    var leer = window.cantidadNoNegativa;
    var delInsumo = []; // los renglones de todos sus campos
    var enLosCampos = CERO;
    var deCadaCampo = new Map();
    var campos = seccion.querySelectorAll("[data-campo-del-pedido] input[name^=cantidad]");
    campos.forEach(function (campo) {
      var escrito = enDiezmilmillonesimas(leer(campo.value));
      var renglones = JSON.parse(campo.dataset.reparto || "[]")
        .map(function (renglon) {
          return {
            turno: renglon[0],
            admite: enDiezmilmillonesimas(leer(renglon[1])),
            va: escrito > CERO,
            toca: CERO,
          };
        })
        .sort(porTurno);
      if (!renglones.length) {
        renglones = [{ turno: 0, admite: CERO, va: escrito > CERO, toca: CERO }];
      }
      enOrden(escrito, renglones).forEach(function (parte, i) {
        renglones[i].toca = parte;
      });
      enLosCampos += escrito;
      delInsumo = delInsumo.concat(renglones);
      deCadaCampo.set(campo, renglones);
    });

    var campoDelTotal = seccion.querySelector("[data-total-a-pedir] input");
    var total = campoDelTotal ? leer(campoDelTotal.value) : null;
    var excedente = CERO;
    if (total && enDiezmilmillonesimas(total) !== enLosCampos && delInsumo.length) {
      var escritoEnElTotal = enDiezmilmillonesimas(total);
      var enElPedido = delInsumo.filter(function (renglon) {
        return renglon.va;
      });
      if (!enElPedido.length) {
        enElPedido = delInsumo.slice();
      }
      enElPedido.sort(porTurno);
      var completa = enElPedido.reduce(function (cuenta, renglon) {
        return cuenta + renglon.admite;
      }, CERO);
      delInsumo.forEach(function (renglon) {
        renglon.toca = CERO;
      });
      if (escritoEnElTotal <= completa) {
        enOrden(escritoEnElTotal, enElPedido).forEach(function (parte, i) {
          enElPedido[i].toca = parte;
        });
      } else {
        excedente = escritoEnElTotal - completa;
        enProporcion(excedente, enElPedido).forEach(function (parte, i) {
          enElPedido[i].toca = enElPedido[i].admite + parte;
        });
      }
    }

    return {
      total: delInsumo.reduce(function (cuenta, renglon) {
        return cuenta + renglon.toca;
      }, CERO),
      excedente: excedente,
      partesDe: function (campo) {
        return (deCadaCampo.get(campo) || []).map(function (renglon) {
          return renglon.toca;
        });
      },
    };
  };

  window.loQueSePide.enOrdenExacto = enOrdenExacto;

  // Lo escrito, leído como el servidor, en diezmilmillonésimas; null si no es una cantidad.
  window.loQueSePide.exacta = function (texto) {
    var cifra = window.cantidadNoNegativa(texto);
    return cifra ? enDiezmilmillonesimas(cifra) : null;
  };

  // Una cifra no negativa en diezmilmillonésimas, como se escribe en un campo: con decimales y
  // sin ceros a la derecha («3», no «3.0000000000»), ni notación científica («0.0000001», no
  // «1e-7»).
  window.loQueSePide.enTexto = function (cifra) {
    var texto = cifra.toString().padStart(DECIMALES + 1, "0");
    var entero = texto.slice(0, -DECIMALES);
    var decimales = texto.slice(-DECIMALES).replace(/0+$/, "");
    return decimales ? entero + "." + decimales : entero;
  };

  // Una cifra en diezmilmillonésimas, como número.
  window.loQueSePide.enNumero = function (cifra) {
    return Number(cifra) / 1e10;
  };

  window.loQueSePide.DECIMALES = DECIMALES;
})();
