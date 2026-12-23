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
// en un lote, que puede juntar varias requisiciones (spec #745). Lo que se pediría de cada uno de
// sus renglones de pedido lo da `loQueSePide` (static/js/lo-que-se-pide.js), con la cuenta del
// servidor: lo escrito en el campo, repartido en orden entre ellos, o, si el total del insumo
// difiere de lo que suman sus campos, lo que les toca de él, con su parte del excedente del pedido
// (spec #78): el total por encima del «Máx» cuenta entero, y con él se compara el umbral. Por
// renglón de pedido con cantidad, en enteros (ticket #768): su parte, a 10 decimales, por el
// precio, a 4, al centavo con la mitad hacia arriba; el IVA, del importe en centavos por la tasa
// de su insumo (select[name^=iva]), igual; como `importe_al_centavo` e `iva_al_centavo`
// (compras/models.py, ADR 0027). Al abrir da la cifra que pintó el servidor. Un insumo quitado del
// pedido (input[name^=quitar]) no suma al total. Se recalcula una vez por turno, no una por campo
// (static/js/una-vez-por-turno.js): escribir el «Total» de un insumo rellena muchas partidas, y
// cada una avisa con su input. Es una ayuda: el total que manda, y el que decide si el pedido
// rebasa el umbral, es el del servidor.
//
// Con el total, el aviso del motivo (spec #2, ADR 0036). Lleva dos sumas: la real, la que se
// muestra, y la del umbral, con IVA de 16 % por renglón (como `iva_al_centavo`) y sin el ajuste de
// IVA. Lo que cuenta el pedido para el umbral es la mayor de las dos (`compras.umbral.valor`);
// sumado a lo de los pedidos recientes a este proveedor en la obra (el data-recientes del párrafo
// del total, en pesos), si rebasa el umbral de la obra (su data-umbral), sale el aviso
// [data-rebasa-el-umbral] junto al motivo y el motivo se vuelve obligatorio, como lo exige el
// servidor (`pedidos.crear`); si no, se esconde y deja de serlo. Todo en centavos enteros. Si lo
// que cuenta no es el total, el aviso lo dice ([data-valor-del-umbral], con la cifra en
// [data-valor]). El servidor pinta el aviso con lo que abre la pantalla.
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
  var DIECISEIS = BigInt(16);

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

  // El importe de `parte` (lo que se pide de un renglón de pedido, en diezmilmillonésimas:
  // static/js/lo-que-se-pide.js) a `precio`, en centavos.
  function importe(parte, precio) {
    return alCentavo(parte * precio.entero, window.loQueSePide.DECIMALES + precio.decimales);
  }

  function enPesos(centavos) {
    return "$" + pesos.format(Number(centavos) / 100);
  }

  function calcular() {
    var suma = CERO;
    var aDieciseis = CERO;
    formulario.querySelectorAll("[data-de-insumo]").forEach(function (seccion) {
      var quitar = seccion.querySelector("input[name^=quitar]");
      var tasa = BigInt(Number(seccion.querySelector("select[name^=iva]").value) || 0);
      var sinIva = CERO;
      var conIva = CERO;
      var conIvaDe16 = CERO;
      var pedido = window.loQueSePide(seccion);
      seccion.querySelectorAll("[data-captura][data-precio]").forEach(function (renglon) {
        var precio = window.cantidadEscrita(renglon.dataset.precio);
        if (!precio) {
          return;
        }
        pedido.partesDe(renglon.querySelector("input[name^=cantidad]")).forEach(function (parte) {
          if (!(parte > CERO)) {
            return;
          }
          var subtotal = importe(parte, precio);
          sinIva += subtotal;
          conIva += subtotal + alCentavo(subtotal * tasa, 4);
          conIvaDe16 += subtotal + alCentavo(subtotal * DIECISEIS, 4);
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
        aDieciseis += conIvaDe16;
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
    avisarSiRebasa(suma, aDieciseis > suma ? aDieciseis : suma);
  }

  var umbral = window.cantidadEscrita(total.dataset.umbral || "");
  var leidos = window.cantidadEscrita(total.dataset.recientes || "");
  var recientes = leidos ? alCentavo(leidos.entero, leidos.decimales) : CERO;
  var aviso = formulario.querySelector("[data-rebasa-el-umbral]");
  var motivo = formulario.querySelector("[name=motivo_de_autorizacion]");
  var cuentaDistinto = aviso && aviso.querySelector("[data-valor-del-umbral]");
  var valorDelUmbral = cuentaDistinto && cuentaDistinto.querySelector("[data-valor]");

  // `suma`: el total que se muestra; `valor`: lo que cuenta para el umbral (nunca menos).
  function avisarSiRebasa(suma, valor) {
    if (!umbral || !aviso) {
      return;
    }
    var rebasa = valor + recientes > alCentavo(umbral.entero, umbral.decimales);
    aviso.hidden = !rebasa;
    if (cuentaDistinto) {
      cuentaDistinto.hidden = valor === suma;
      valorDelUmbral.textContent = enPesos(valor);
    }
    if (motivo) {
      motivo.required = rebasa;
    }
  }

  // Una vez por turno: los input de las partidas que rellena el «Total» llegan juntos.
  var agendar = window.unaVezPorTurno(calcular);

  formulario.addEventListener("input", agendar);
  formulario.addEventListener("change", agendar);
  // Al volver con «Atrás» (o al recargar), el navegador devuelve lo escrito después de que corrió
  // este script y sin avisar: se rehace la cuenta.
  window.addEventListener("pageshow", calcular);
  calcular();
})();
