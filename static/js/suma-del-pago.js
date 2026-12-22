// Registrar pago (pagos/registrar_pago.html): la suma de lo marcado y su diferencia con el monto de
// la transferencia, en vivo, al marcar un documento o cambiar un monto (spec #172).
//
// Cada documento de la lista es un renglón [data-documento] con su casilla
// (input[name=documento]) y el campo de su monto (input[data-monto-del-documento]); a quien ve
// costos en su obra, el renglón trae data-propuesto, su saldo a centavos. Marcar un documento con
// el monto vacío le propone ese saldo; desmarcarlo vacía su monto; escribir un monto marca su
// documento. La suma ([data-suma]) es la de los montos de los marcados, y la diferencia
// ([data-diferencia]) la del monto de la transferencia (input[data-monto-de-la-transferencia])
// menos esa suma: «Faltan $X por aplicar» si queda algo, «$0.00» si dan lo mismo, «Lo marcado pasa
// del monto por $X» si se pasa, y «—» sin monto. Un monto vacío o que su campo no admite (lo que
// no es cifra, más de dos decimales) cuenta cero. Se suma en centavos exactos (BigInt, con
// static/js/cantidad-escrita.js), una vez por turno (static/js/una-vez-por-turno.js). Es una
// ayuda: lo que se registra y si los renglones suman el monto lo decide el servidor.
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

  // Lo escrito en `campo`, en centavos; null si está vacío o su campo no lo admite.
  function centavos(campo) {
    if (!campo || campo.value === "" || !campo.validity.valid) {
      return null;
    }
    var leida = window.cantidadEscrita(campo.value);
    if (!leida || leida.decimales > 2) {
      return null;
    }
    return leida.entero * DIEZ ** BigInt(2 - leida.decimales);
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

  function calcular() {
    var total = CERO;
    formulario.querySelectorAll("[data-documento]").forEach(function (renglon) {
      var suyo = partes(renglon);
      if (suyo.casilla && suyo.casilla.checked) {
        total += centavos(suyo.monto) || CERO;
      }
    });
    suma.textContent = enPesos(total);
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
      } else if (suyo.monto.value === "" && renglon.dataset.propuesto) {
        suyo.monto.value = renglon.dataset.propuesto;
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
