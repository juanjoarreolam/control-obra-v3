// Pedido nuevo (compras/nuevo_pedido.html): el importe de cada insumo del pedido y el total con
// IVA en vivo, mientras se escriben las cantidades, el IVA de cada insumo y se quitan insumos.
//
// Solo lo ve quien ve costos: la plantilla pone data-precio (sin IVA, en la unidad de la
// cotización) en cada renglón [data-captura] de la sección de su insumo [data-de-insumo], el
// importe de cada insumo en la lista ([data-insumos] [data-insumo] [data-importe]) y el párrafo
// [data-total-del-pedido] de la barra de envío, que el servidor ya llena con lo que trae la
// pantalla, y la casilla del ajuste de IVA de todo el pedido (input[name=ajuste_de_iva], spec
// #681), que suma completa al total (al crearlo, nada ha vuelto a quedar por pedir). Vacía o
// lo que la casilla no admite (lo que no es un número, más de dos decimales) cuenta cero, como en
// el servidor (FormularioDePedido.total_con_iva).
//
// El campo de cada renglón de la pantalla (input[name^=cantidad]) es el de una partida de control
// en un lote, que puede juntar varias requisiciones (spec #745): lo escrito se reparte entre sus
// renglones de pedido como lo reparte el servidor (compras/reparto.py, con el data-reparto del
// campo: [[turno en el reparto, "por pedir"], …]), cada uno hasta lo que tiene por pedir y lo que
// sobra, al último. Lo escrito se lee como el servidor, con `cantidadNoNegativa`
// (static/js/cantidad-escrita.js, ticket #768). Por renglón de pedido con cantidad, en enteros
// (ticket #768): su parte, a 10 decimales, por el precio, a 4, al centavo con la mitad hacia
// arriba; el IVA, del importe en centavos por la tasa de su insumo (select[name^=iva]), igual;
// como `importe_al_centavo` e `iva_al_centavo` (compras/models.py, ADR 0027). Al abrir da la
// cifra que pintó el servidor. Un insumo quitado del pedido (input[name^=quitar]) no suma al
// total. Se recalcula una vez por turno, no una por campo (static/js/una-vez-por-turno.js):
// escribir el «Total» de un insumo rellena muchas partidas, y cada una avisa con su input.
// Es una ayuda: el total que manda, y el que decide si el pedido rebasa el umbral, es el del
// servidor.
//
// Con el total, el aviso del motivo (spec #2): si rebasa el umbral de la obra (el data-umbral del
// párrafo del total, en pesos), sale el aviso [data-rebasa-el-umbral] junto al motivo y el motivo
// se vuelve obligatorio, como lo exige el servidor (`pedidos.crear`); si no, se esconde y deja de
// serlo. El servidor pinta el aviso con el total con que abre la pantalla.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var total = document.querySelector("[data-total-del-pedido]");
  if (!total) {
    return;
  }
  var formulario = total.closest("form");
  var cifra = total.querySelector("[data-total]");
  var pesos = new Intl.NumberFormat("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  var CERO = BigInt(0);
  var DIEZ = BigInt(10);

  // Una cifra exacta, entero / 10^decimales, al centavo con la mitad hacia arriba (ROUND_HALF_UP:
  // lejos del cero), en centavos.
  function alCentavo(entero, decimales) {
    if (decimales <= 2) {
      return entero * DIEZ ** BigInt(2 - decimales);
    }
    var divisor = DIEZ ** BigInt(decimales - 2);
    var signo = entero < CERO ? -BigInt(1) : BigInt(1);
    return (signo * (signo * entero + divisor / BigInt(2))) / divisor;
  }

  // Lo escrito en un campo, como número; 0 si no es una cantidad (lo negativo tampoco).
  function numero(texto) {
    var cantidad = window.cantidadNoNegativa(texto);
    return cantidad ? cantidad.numero : 0;
  }

  // El importe de `cantidad` (la parte de un renglón, a 10 decimales) a `precio`, en centavos.
  function importe(cantidad, precio) {
    var parte = window.cantidadEscrita(cantidad.toFixed(10));
    return alCentavo(parte.entero * precio.entero, parte.decimales + precio.decimales);
  }

  // Sin el ruido del flotante: a 10 decimales a lo más, como los campos del servidor.
  function redondear(n) {
    return Number(n.toFixed(10));
  }

  // Lo escrito en el campo, repartido en orden entre sus renglones de pedido: lo de cada uno.
  function enSusRenglones(campo) {
    var cantidad = numero(campo.value);
    if (!(cantidad > 0)) {
      return [];
    }
    var renglones = JSON.parse(campo.dataset.reparto || "[]").sort(function (a, b) {
      return a[0] - b[0];
    });
    if (!renglones.length) {
      return [cantidad];
    }
    var queda = cantidad;
    var partes = renglones.map(function (renglon) {
      var toca = Math.min(queda, Math.max(Number(renglon[1]) || 0, 0));
      queda = redondear(queda - toca);
      return toca;
    });
    partes[partes.length - 1] = redondear(partes[partes.length - 1] + queda);
    return partes;
  }

  function enPesos(centavos) {
    return "$" + pesos.format(Number(centavos) / 100);
  }

  function calcular() {
    var suma = CERO;
    formulario.querySelectorAll("[data-de-insumo]").forEach(function (seccion) {
      var quitar = seccion.querySelector("input[name^=quitar]");
      var tasa = BigInt(Number(seccion.querySelector("select[name^=iva]").value) || 0);
      var sinIva = CERO;
      var conIva = CERO;
      seccion.querySelectorAll("[data-captura][data-precio]").forEach(function (renglon) {
        var precio = window.cantidadEscrita(renglon.dataset.precio);
        if (!precio) {
          return;
        }
        enSusRenglones(renglon.querySelector("input[name^=cantidad]")).forEach(function (cantidad) {
          if (!(cantidad > 0)) {
            return;
          }
          var subtotal = importe(cantidad, precio);
          sinIva += subtotal;
          conIva += subtotal + alCentavo(subtotal * tasa, 4);
        });
      });
      var suyo = formulario.querySelector(
        '[data-insumos] [data-insumo="' + seccion.dataset.deInsumo + '"] [data-importe]'
      );
      if (suyo) {
        suyo.textContent = enPesos(sinIva);
      }
      if (!(quitar && quitar.checked)) {
        suma += conIva;
      }
    });
    var ajuste = formulario.querySelector("input[name=ajuste_de_iva]");
    // step="0.01" (dos decimales) lo pone Django: con más, la casilla no es válida. Con signo.
    var leido = ajuste && ajuste.value !== "" && ajuste.validity.valid
      ? window.cantidadEscrita(ajuste.value)
      : null;
    if (leido) {
      suma += alCentavo(leido.entero, leido.decimales);
    }
    cifra.textContent = enPesos(suma);
    avisarSiRebasa(suma);
  }

  var umbral = window.cantidadEscrita(total.dataset.umbral || "");
  var aviso = formulario.querySelector("[data-rebasa-el-umbral]");
  var motivo = formulario.querySelector("[name=motivo_de_autorizacion]");

  function avisarSiRebasa(suma) {
    if (!umbral || !aviso) {
      return;
    }
    var rebasa = suma > alCentavo(umbral.entero, umbral.decimales);
    aviso.hidden = !rebasa;
    if (motivo) {
      motivo.required = rebasa;
    }
  }

  // Una vez por turno: los input de las partidas que rellena el «Total» llegan juntos.
  var agendar = window.unaVezPorTurno(calcular);

  formulario.addEventListener("input", agendar);
  formulario.addEventListener("change", agendar);
  calcular();
})();
