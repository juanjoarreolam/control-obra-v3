// Una cantidad escrita en un campo, leída como la lee el servidor antes de validarla. Es la regla de
// las celdas de «Agregar por insumo» y de «Editar cantidades», la de
// `almacen.cifras.sin_coma_de_miles` (almacen/cifras.py) seguida del campo decimal de Django:
//
// - Sin espacios en las orillas. La coma de miles se quita solo si va en toda la cifra en grupos de
//   tres, como la escribe la pantalla («1,500», «1,000.5»); si no, se queda y no es cifra («1,5»,
//   «3,06.1», «30,60.1», «,060»).
// - Después, como `Decimal`: el signo y el exponente («+5» es 5, «1e1» es 10, «-1» es -1) y los
//   guiones bajos entre cifras, que no cuenta. Nunca junto con la coma: «+1,500» y «1,500e1» no son
//   cifra, porque a ellos la coma no se les quita.
//
// No imita las validaciones (4 decimales, mayor que cero, no negativa): esas las dice el servidor.
//
// El pedido nuevo lee sus campos con `cantidadNoNegativa`: como su campo decimal de Django, que no
// quita la coma de miles («1,500» no es cifra) y no admite lo negativo (min_value=0), ni lo que no
// es finito. La da su lectura de `cantidadEscrita` o nada (ticket #768).
//
// La página la carga antes que los scripts que la usan: static/js/agregar-por-insumo-ayudas.js y
// static/js/editar-cantidades.js (`cantidadEscrita`), y los del pedido nuevo,
// static/js/lo-que-se-pide.js (la cuenta de lo que se pide de cada renglón, para los otros tres),
// static/js/pedido-por-insumo.js y static/js/total-del-insumo.js (`cantidadNoNegativa`), y
// static/js/total-del-pedido.js (`cantidadEscrita`, para el precio y el ajuste de IVA).
//
//   cantidadEscrita(texto) -> null si no es cifra (o está vacío); si no, {numero, entero, decimales}:
//                             el número, y la cifra exacta, entero / 10^decimales (BigInt, para
//                             sumar sin el error de la coma flotante): «1.10» es 110 y 2, «1e1» es
//                             10 y 0
//   cantidadNoNegativa(texto) -> la de cantidadEscrita si el texto no lleva coma y es finita y no
//                                negativa; si no, null
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var CON_COMA_DE_MILES = /^\d{1,3}(?:,\d{3})+(?:\.\d*)?$/;
  var CIFRA = /^([+-]?)(\d*)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/;
  // Un exponente que pasa de esto se lee como este: ninguna cifra que se escriba de verdad llega,
  // y así un «1e999999999» no detiene la página haciendo la cifra exacta.
  var EXPONENTE_MAXIMO = 9999;

  window.cantidadEscrita = function (texto) {
    var limpio = String(texto === null || texto === undefined ? "" : texto).trim();
    if (CON_COMA_DE_MILES.test(limpio)) {
      limpio = limpio.replace(/,/g, "");
    }
    limpio = limpio.replace(/_/g, "");
    var partes = CIFRA.exec(limpio);
    if (!partes || (partes[2] === "" && !partes[3])) {
      return null;
    }
    var signo = partes[1] === "-" ? "-" : "";
    var fraccion = partes[3] || "";
    var exponente = partes[4] ? Number(partes[4]) : 0;
    exponente = Math.max(-EXPONENTE_MAXIMO, Math.min(EXPONENTE_MAXIMO, exponente));
    var entero = BigInt(signo + (partes[2] || "0") + fraccion);
    var decimales = fraccion.length - exponente;
    if (decimales < 0) {
      entero = entero * BigInt(10) ** BigInt(-decimales);
      decimales = 0;
    }
    return { numero: Number(limpio), entero: entero, decimales: decimales };
  };

  window.cantidadNoNegativa = function (texto) {
    if (String(texto === null || texto === undefined ? "" : texto).indexOf(",") !== -1) {
      return null;
    }
    var cantidad = window.cantidadEscrita(texto);
    return cantidad && Number.isFinite(cantidad.numero) && cantidad.numero >= 0 ? cantidad : null;
  };
})();
