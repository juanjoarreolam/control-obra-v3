// Una función que corre una sola vez por turno aunque la llamen muchas veces seguidas: la primera
// llamada la agenda en un microtask y las demás del mismo turno no hacen nada. Así un recálculo
// que sigue a varios eventos input seguidos (el «Total» del pedido nuevo rellena muchas partidas,
// y cada una avisa con el suyo) corre una vez, y sus cifras quedan pintadas al terminar la tecla,
// sin esperar un cuadro (ticket #768). La página la carga antes que los scripts que la usan
// (static/js/pedido-por-insumo.js y static/js/total-del-pedido.js).
//
//   unaVezPorTurno(funcion) -> la función que agenda `funcion`
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  window.unaVezPorTurno = function (funcion) {
    var agendada = false;
    return function () {
      if (agendada) {
        return;
      }
      agendada = true;
      window.queueMicrotask(function () {
        agendada = false;
        funcion();
      });
    };
  };
})();
