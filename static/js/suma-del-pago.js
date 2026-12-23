// Registrar pago (pagos/registrar_pago.html): la suma de lo marcado y su diferencia con el monto de
// la transferencia, en vivo, al marcar un documento o cambiar un monto (spec #172).
//
// Cada documento de la lista es un renglón [data-documento] con su casilla
// (input[name=documento]) y el campo de su monto (input[data-monto-del-documento]); a quien ve
// costos en su obra, el renglón trae data-propuesto, lo que se puede pagar ya de él, a centavos.
// Marcar un documento con el monto vacío le propone eso; desmarcarlo vacía su monto; escribir un
// monto marca su documento. Si su pedido tiene facturado de más por autorizar, el renglón trae
// además su pedido (data-del-pedido) y lo que se le puede pagar hoy (data-tope-del-pedido): lo
// propuesto no pasa de lo que queda de eso después de los demás marcados del mismo pedido, y si no
// queda nada no propone. El documento del que hoy no se puede pagar nada no tiene casilla ni campo.
// La suma ([data-suma]) es la de los montos de los marcados, o «—» mientras no sume nada, como la
// pinta la plantilla; y la diferencia ([data-diferencia]), la del monto de la transferencia
// (input[data-monto-de-la-transferencia]) menos esa suma: «Faltan $X por aplicar» si queda algo,
// «$0.00» si dan lo mismo, «Lo marcado pasa del monto por $X» si se pasa, y «—» sin monto. Un monto
// vacío o que su campo no admite (lo que no es cifra, más de dos decimales) cuenta cero. Se suma en
// centavos exactos (BigInt, con static/js/cantidad-escrita.js), una vez por turno
// (static/js/una-vez-por-turno.js). Es una ayuda: lo que se registra y si los renglones suman el
// monto lo decide el servidor.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var formulario = document.querySelector("form[data-registrar-pago]");
  if (!formulario) {
    return;
  }
  var suma = formulario.querySelector("[data-suma]");
  var diferencia = formulario.querySelector("[data-diferencia]");
  var montoDeLaTransferencia = formulario.querySelector("input[data-monto-de-la-transferencia]");
  var pesos = new Intl.NumberFormat("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  var CERO = BigInt(0);
  var DIEZ = BigInt(10);

  // La cifra de `texto`, en centavos; null si no se lee o trae más de dos decimales.
  function enCentavos(texto) {
    var leida = window.cantidadEscrita(texto);
    if (!leida || leida.decimales > 2) {
      return null;
    }
    return leida.entero * DIEZ ** BigInt(2 - leida.decimales);
  }

  // Lo escrito en `campo`, en centavos; null si está vacío o su campo no lo admite.
  function centavos(campo) {
    if (!campo || campo.value === "" || !campo.validity.valid) {
      return null;
    }
    return enCentavos(campo.value);
  }

  // Los centavos como los lleva un campo: «16000.00».
  function comoCifra(cuantos) {
    var digitos = cuantos.toString().padStart(3, "0");
    return digitos.slice(0, -2) + "." + digitos.slice(-2);
  }

  function enPesos(cuantos) {
    return "$" + pesos.format(Number(cuantos) / 100);
  }

  function partes(renglon) {
    return {
      casilla: renglon.querySelector("input[name=documento]"),
      monto: renglon.querySelector("input[data-monto-del-documento]"),
    };
  }

  // Lo que se le propone al documento de `renglon` al marcarlo, en centavos: lo que se puede pagar
  // ya de él, sin pasar de lo que queda del tope de su pedido.
  function propuesta(renglon) {
    var suya = enCentavos(renglon.dataset.propuesto || "");
    var queda = enCentavos(renglon.dataset.topeDelPedido || "");
    if (suya === null || queda === null) {
      return suya;
    }
    formulario.querySelectorAll("[data-documento][data-del-pedido]").forEach(function (otro) {
      var partesDelOtro = partes(otro);
      if (
        otro !== renglon &&
        otro.dataset.delPedido === renglon.dataset.delPedido &&
        partesDelOtro.casilla &&
        partesDelOtro.casilla.checked
      ) {
        queda -= centavos(partesDelOtro.monto) || CERO;
      }
    });
    return queda < suya ? queda : suya;
  }

  function calcular() {
    var total = CERO;
    formulario.querySelectorAll("[data-documento]").forEach(function (renglon) {
      var suyo = partes(renglon);
      if (suyo.casilla && suyo.casilla.checked) {
        total += centavos(suyo.monto) || CERO;
      }
    });
    suma.textContent = total > CERO ? enPesos(total) : "—";
    var monto = centavos(montoDeLaTransferencia);
    if (monto === null) {
      diferencia.textContent = "—";
    } else if (monto > total) {
      diferencia.textContent = "Faltan " + enPesos(monto - total) + " por aplicar";
    } else if (monto < total) {
      diferencia.textContent = "Lo marcado pasa del monto por " + enPesos(total - monto);
    } else {
      diferencia.textContent = enPesos(CERO);
    }
  }

  var agendar = window.unaVezPorTurno(calcular);

  formulario.addEventListener("change", function (evento) {
    var renglon = evento.target.closest("[data-documento]");
    if (renglon && evento.target.name === "documento") {
      var suyo = partes(renglon);
      if (!suyo.casilla.checked) {
        suyo.monto.value = "";
      } else if (suyo.monto.value === "") {
        var cuanto = propuesta(renglon);
        if (cuanto !== null && cuanto > CERO) {
          suyo.monto.value = comoCifra(cuanto);
        }
      }
    }
    agendar();
  });
  formulario.addEventListener("input", function (evento) {
    var renglon = evento.target.closest("[data-documento]");
    if (renglon && evento.target.hasAttribute("data-monto-del-documento")) {
      var suyo = partes(renglon);
      if (evento.target.value !== "") {
        suyo.casilla.checked = true;
      }
    }
    agendar();
  });
  // Al volver con «Atrás» (o al recargar), el navegador devuelve las casillas y los montos que
  // había después de que corrió este script y sin avisar: se rehace la cuenta.
  window.addEventListener("pageshow", calcular);
  calcular();
})();
