// Un archivo adjunto que se sube tal cual, sin reducirlo, directo al bucket con una URL firmada:
// los planos de conjunto y las imágenes de firma del contrato (cobro), y el logo de la empresa y
// la firma de autorización de la obra (compras; la copia reducida la guarda el servidor). Va
// después de subir-foto.js (subirArchivo).
//
// <input type="file" data-adjunto="campo"> dentro de un formulario con data-subida:
// 1. Al elegir el archivo se pide la subida (subirArchivo) y se sube al bucket.
// 2. La ficha firmada que da la app va en el campo oculto «campo» del formulario; al guardar, la
//    app confirma que el archivo llegó. Si la app devuelve una vista (`ver`, solo la de la
//    firma, solo al administrador), se muestra debajo.
// 3. Con data-enviar, el formulario se manda en cuanto el archivo subió (reemplazar un plano).
//
// Mientras sube, ni el selector ni el botón de enviar se pueden usar (mientrasSube).
//
// Si algo falla, se muestra el mensaje de la app (ya dice qué hacer) o uno propio, en
// [data-estado] del formulario.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  document.querySelectorAll("input[type=file][data-adjunto]").forEach(function (entrada) {
    var formulario = entrada.form;
    var ficha = formulario.querySelector("input[type=hidden][name=" + entrada.dataset.adjunto + "]");
    var estado = formulario.querySelector("[data-estado]");
    var boton = formulario.querySelector("button[type=submit]");
    var vista = null;

    entrada.addEventListener("change", function () {
      var archivo = entrada.files && entrada.files[0];
      if (!archivo) {
        return;
      }
      ficha.value = "";
      if (vista) {
        vista.remove();
        vista = null;
      }
      var yaSubio = window.mientrasSube(entrada, boton);
      estado.textContent = "Subiendo " + archivo.name + "…";
      window
        .subirArchivo(formulario, archivo)
        .then(function (subida) {
          ficha.value = subida.ficha;
          estado.textContent = archivo.name + " listo.";
          if (subida.ver) {
            vista = document.createElement("img");
            vista.className = "adjunto__vista";
            vista.alt = "Vista de " + archivo.name;
            vista.src = subida.ver;
            estado.after(vista);
          }
          if (entrada.hasAttribute("data-enviar")) {
            formulario.submit();
          }
        })
        .catch(function (error) {
          entrada.value = "";
          estado.textContent = error.message;
        })
        .then(yaSubio);
    });
  });
})();
