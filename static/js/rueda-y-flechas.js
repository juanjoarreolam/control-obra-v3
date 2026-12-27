// La cifra de un campo de número (input[type=number]) cambia solo al escribirla. Lo carga
// templates/base.html en todas las páginas. Con el cursor en el campo, el navegador le sube o le
// baja uno con la rueda del ratón o con las flechas arriba y abajo, sin avisar: quien escribe un
// precio y recorre la página se lleva un peso menos.
//
// - La rueda sobre el campo con el foco se lo quita: la cifra se queda y la página se recorre.
// - Las flechas arriba y abajo no hacen nada en el campo.
//
// Mejora progresiva: sin JavaScript el campo se captura igual. Archivo estático y sin nada en
// línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  function esDeNumero(campo) {
    return campo.tagName === "INPUT" && campo.type === "number";
  }

  document.addEventListener(
    "wheel",
    function (evento) {
      if (evento.target === document.activeElement && esDeNumero(evento.target)) {
        evento.target.blur();
      }
    },
    { capture: true, passive: true }
  );

  document.addEventListener("keydown", function (evento) {
    if ((evento.key === "ArrowUp" || evento.key === "ArrowDown") && esDeNumero(evento.target)) {
      evento.preventDefault();
    }
  });
})();
