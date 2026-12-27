// Página de carga y de error de la ventana. El shell (main.rs) la deja en su
// sitio mientras arranca el motor y vuelve a ella con ?error=...&registro=...
// si el motor no arranca o se cae; o con ?servicio=1 y ?parando=1.
(function () {
  var consulta = new URLSearchParams(window.location.search);
  var error = consulta.get("error");

  if (error) {
    document.getElementById("carga").hidden = true;
    document.getElementById("fallo").hidden = false;
    document.getElementById("fallo-titulo").textContent =
      consulta.get("titulo") || "MultiAgentG no pudo arrancar";
    document.getElementById("fallo-detalle").textContent = error;
    document.getElementById("fallo-registro").textContent =
      consulta.get("registro") || "";
    return;
  }

  // Con el servicio de segundo plano en marcha la ventana no arranca su motor:
  // lo dice y ofrece pararlo. El botón lleva a una dirección que el shell
  // convierte en la orden (main.rs); no se llega a abrir.
  if (consulta.get("servicio")) {
    document.getElementById("carga").hidden = true;
    document.getElementById("servicio").hidden = false;
    return;
  }
  if (consulta.get("parando")) {
    document.getElementById("estado").textContent = "Parando el servicio…";
    return;
  }

  // El motor tarda unos 15 s en una máquina rápida: pasados 25 s se avisa de
  // que sigue en marcha y no se ha colgado.
  window.setTimeout(function () {
    document.getElementById("paciencia").hidden = false;
  }, 25000);
})();
