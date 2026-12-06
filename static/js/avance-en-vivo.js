// El % en vivo de una captura de avance en cantidad (ADR 0031), en el control del valor de la
// partida en un lote y del saldo inicial (avance/templates/avance/_valor_de_avance.html): al escribir
// la cantidad acumulada hecha, junto a su total se lee el % al que la convierte el servidor. Con la
// regla de `avance.reglas.porcentaje_de`: 100 solo si la cantidad llega al total; si no,
// cantidad × 100 ÷ total truncado. En aritmética entera escalada (BigInt, en millonésimas, los
// decimales que se guardan), no en punto flotante: 0.29 de 1 es 29 %, no 28. Si hay duda, manda el
// servidor: lo que no se lee (texto, negativa, más de seis decimales) deja el % en blanco.
//
// La cantidad y el % no van juntos (`reglas.valor_elegido`): escribir la cantidad desmarca el % y
// borra «Otra»; elegir un % o escribir en «Otra» borra la cantidad.
//
// Lee la cantidad con `cantidadEscrita` (static/js/cantidad-escrita.js, que la página carga antes):
// la misma regla de la coma de miles que el servidor. Archivo estático y sin nada en línea: lo
// exige la CSP (config/settings.py).
(function () {
  "use strict";

  var DECIMALES = 6;
  var DIEZ = BigInt(10);
  var CERO = BigInt(0);
  var CIEN = BigInt(100);

  // La cifra en millonésimas, o null si trae más decimales de los que se guardan.
  function enMillonesimas(cifra) {
    var entero = cifra.entero;
    var decimales = cifra.decimales;
    while (decimales > DECIMALES && entero % DIEZ === CERO) {
      entero = entero / DIEZ;
      decimales -= 1;
    }
    if (decimales > DECIMALES) {
      return null;
    }
    return entero * DIEZ ** BigInt(DECIMALES - decimales);
  }

  // El % entero de la cantidad escrita contra el total, o null si no se lee.
  function porcentaje(escrita, total) {
    var hecha = window.cantidadEscrita(escrita);
    var de = window.cantidadEscrita(total);
    if (!hecha || !de) {
      return null;
    }
    var cantidad = enMillonesimas(hecha);
    var medida = enMillonesimas(de);
    if (cantidad === null || medida === null || cantidad < CERO || medida <= CERO) {
      return null;
    }
    if (cantidad >= medida) {
      return 100;
    }
    return Number((cantidad * CIEN) / medida);
  }

  function pintar(campo) {
    var control = campo.closest("[data-valor]");
    var enVivo = control && control.querySelector("[data-en-vivo]");
    if (!enVivo) {
      return;
    }
    var calculado = campo.value.trim() ? porcentaje(campo.value, campo.dataset.total) : null;
    enVivo.textContent = calculado === null ? "" : calculado + " %";
  }

  document.querySelectorAll("[data-valor]").forEach(function (control) {
    var campo = control.querySelector("input[data-total]");
    if (!campo) {
      return;
    }
    var opciones = control.querySelectorAll("input[type=radio]");
    var otra = control.querySelector("input[type=text]:not([data-total])");
    campo.addEventListener("input", function () {
      if (campo.value.trim()) {
        opciones.forEach(function (opcion) {
          opcion.checked = false;
        });
        if (otra) {
          otra.value = "";
        }
      }
      pintar(campo);
    });
    function sinCantidad() {
      campo.value = "";
      pintar(campo);
    }
    opciones.forEach(function (opcion) {
      opcion.addEventListener("change", sinCantidad);
    });
    if (otra) {
      otra.addEventListener("input", sinCantidad);
    }
    pintar(campo);
  });
})();
