// «Programar en varios lotes» (programa/en_masa.html, spec #620): lo que solo existe con
// JavaScript en el formulario [data-programar].
//
//   [data-filtro]   «Filtrar partidas»: deja a la vista las partidas [data-partida] cuyo nombre
//                   contiene lo escrito, en su agrupador [data-agrupador] o en lo propio
//                   [data-propio], sin distinguir mayúsculas ni acentos; si está en el agrupador,
//                   todas las suyas. No busca en el texto de los controles. Esconde el bloque
//                   [data-bloque] y el grupo de etiqueta [data-grupo] que se quedan sin nada a la
//                   vista y abre el grupo plegado que trae algo (también al borrar lo escrito:
//                   vuelven todas). Solo esconde: lo escondido conserva su paso, cuenta y se
//                   guarda. Enter en el campo no envía.
//
//   [data-poner]    en el encabezado de cada agrupador, sus botones [data-paso] («—», 25, 50, 75
//                   y 100): ponen ese paso a las partidas del bloque que están a la vista; las
//                   que el filtro esconde no cambian.
//
//   [data-marcar-todos], [data-marcar-grupo]
//                   en los lotes [data-lotes] y en la banda de cada grupo [data-grupo]: marcan
//                   todos los suyos o, si ya lo están, los desmarcan, y lo dicen (su
//                   data-dice-marcar o su data-dice-desmarcar). No recargan la página.
//
//   [data-lo-que-se-programa]
//                   junto al botón de guardar (aria-live): «3 partidas con paso × 2 lotes = 6
//                   actividades», con lo escondido por el filtro; se rehace con cada cambio.
//
// «—» no viaja: al enviar, el paso de las partidas en «—» sale del envío (evento formdata): lo
// vacío no viaja (spec #620); viajan el paso de las que tienen uno, un campo por lote
// marcado, la semana y el token. El formulario no se toca: si el navegador regresa a la página
// («Atrás»), los pasos se pueden volver a elegir; y si devuelve los que había, se rehace la cuenta
// y se abre el grupo plegado que trae alguno (pageshow). El servidor lee igual un paso que no
// llegó y uno vacío.
//
// Mejora progresiva: el filtro, el control del agrupador, los botones de marcar y la cuenta
// llegan ocultos y este script los muestra. Sin JavaScript se pone el paso de cada partida y se
// marca cada lote, y se guarda igual.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var formulario = document.querySelector("form[data-programar]");
  if (!formulario) {
    return;
  }
  var partidas = formulario.querySelector("[data-partidas]");
  var filtro = formulario.querySelector("[data-filtro]");
  var lotes = formulario.querySelector("[data-lotes]");
  var cuenta = formulario.querySelector("[data-lo-que-se-programa]");

  function lista(ambito, selector) {
    return Array.prototype.slice.call(ambito.querySelectorAll(selector));
  }

  // Para comparar sin mayúsculas ni acentos: «Cimentación» y «CIMENTACION» son lo mismo.
  function normal(texto) {
    return texto
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();
  }

  function contiene(elemento, buscado) {
    return elemento !== null && normal(elemento.textContent).indexOf(buscado) !== -1;
  }

  // Al escribir o al borrar lo escrito, abre los grupos que dejan algo a la vista: al borrar
  // vuelven todas. Al llegar no se filtra: el campo llega vacío y, con autocomplete="off", el
  // navegador no lo devuelve al volver con «Atrás». Tras cambiar el «Agrupar por», lo escrito lo
  // vuelve a poner recargar-al-elegir.js, que avisa con `input`: se filtra entonces.
  function filtrar() {
    var buscado = normal(filtro.value);
    lista(partidas, "[data-grupo]").forEach(function (grupo) {
      var algoEnElGrupo = false;
      lista(grupo, "[data-bloque]").forEach(function (bloque) {
        var delAgrupador = contiene(bloque.querySelector("[data-agrupador]"), buscado);
        var algoEnElBloque = false;
        lista(bloque, "[data-partida]").forEach(function (renglon) {
          var pasa = delAgrupador || contiene(renglon.querySelector("[data-propio]"), buscado);
          renglon.hidden = !pasa;
          algoEnElBloque = algoEnElBloque || pasa;
        });
        bloque.hidden = !algoEnElBloque;
        algoEnElGrupo = algoEnElGrupo || algoEnElBloque;
      });
      grupo.hidden = !algoEnElGrupo;
      if (algoEnElGrupo) {
        grupo.open = true;
      }
    });
  }

  filtro.addEventListener("input", function () {
    filtrar();
    rehacer(); // la cuenta no cambia: lo escondido sigue contando
  });
  filtro.addEventListener("keydown", function (evento) {
    if (evento.key === "Enter") {
      evento.preventDefault();
    }
  });

  // El control del agrupador: su paso a las suyas que están a la vista.
  partidas.addEventListener("click", function (evento) {
    var boton = evento.target.closest("[data-poner] [data-paso]");
    if (!boton) {
      return;
    }
    lista(boton.closest("[data-bloque]"), "[data-partida]").forEach(function (renglon) {
      var opcion = renglon.querySelector(
        'input[type="radio"][value="' + boton.dataset.paso + '"]'
      );
      if (!renglon.hidden && opcion) {
        opcion.checked = true;
      }
    });
  });

  // Marcar los lotes de todos o de un grupo; con todos los suyos marcados, desmarcarlos.
  var marcadores = lista(lotes, "[data-marcar-todos], [data-marcar-grupo]");

  function suyos(boton) {
    var ambito = boton.hasAttribute("data-marcar-todos") ? lotes : boton.closest("[data-grupo]");
    return lista(ambito, 'input[name="lote"]');
  }

  function todosMarcados(boton) {
    var casillas = suyos(boton);
    return (
      casillas.length > 0 &&
      casillas.every(function (casilla) {
        return casilla.checked;
      })
    );
  }

  function rotular() {
    marcadores.forEach(function (boton) {
      boton.textContent = todosMarcados(boton)
        ? boton.dataset.diceDesmarcar
        : boton.dataset.diceMarcar;
    });
  }

  marcadores.forEach(function (boton) {
    boton.addEventListener("click", function () {
      var marcar = !todosMarcados(boton);
      suyos(boton).forEach(function (casilla) {
        casilla.checked = marcar;
      });
    });
  });

  // La cuenta: lo más que se programaría. No sabe de la partida que falta en un lote ni de lo
  // que las reglas rechacen.
  function plural(n, uno, varios) {
    return n + " " + (n === 1 ? uno : varios);
  }

  function contar() {
    var conPaso = lista(partidas, '[data-partida] input[type="radio"]:checked').filter(
      function (opcion) {
        return opcion.value !== "";
      }
    ).length;
    var marcados = lotes.querySelectorAll('input[name="lote"]:checked').length;
    cuenta.textContent =
      plural(conPaso, "partida", "partidas") +
      " con paso × " +
      plural(marcados, "lote", "lotes") +
      " = " +
      plural(conPaso * marcados, "actividad", "actividades");
  }

  function rehacer() {
    rotular();
    contar();
  }

  // Los botones cambian las casillas sin que el navegador avise: rehacen después del clic.
  formulario.addEventListener("change", rehacer);
  formulario.addEventListener("click", function (evento) {
    var botones = "[data-poner] [data-paso], [data-marcar-todos], [data-marcar-grupo]";
    if (evento.target.closest(botones)) {
      rehacer();
    }
  });

  // «—» no viaja: se saca del envío, no del formulario, así que al volver con «Atrás» los pasos
  // siguen ahí y se pueden elegir.
  formulario.addEventListener("formdata", function (evento) {
    var sinCambio = [];
    evento.formData.forEach(function (valor, nombre) {
      if (nombre.indexOf("paso-") === 0 && valor === "") {
        sinCambio.push(nombre);
      }
    });
    sinCambio.forEach(function (nombre) {
      evento.formData.delete(nombre);
    });
  });

  // Al volver con «Atrás» (o al recargar), el navegador devuelve los pasos y los lotes que había
  // después de que corrió este script y sin avisar: se rehace la cuenta y se abre el grupo
  // plegado que trae un paso, como hace el servidor al volver con un error, para que nada se
  // programe sin verlo.
  window.addEventListener("pageshow", function () {
    lista(partidas, "[data-grupo]").forEach(function (grupo) {
      if (grupo.querySelector('[data-partida] input[type="radio"]:not([value=""]):checked')) {
        grupo.open = true;
      }
    });
    rehacer();
  });

  filtro.hidden = false;
  lista(partidas, "[data-poner]").forEach(function (control) {
    control.hidden = false;
  });
  marcadores.forEach(function (boton) {
    boton.hidden = false;
  });
  cuenta.hidden = false;
  rehacer();
})();
