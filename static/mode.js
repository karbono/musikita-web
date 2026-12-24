// Se carga antes de pintar: evita el destello oscuro al abrir en modo claro.
(() => {
  let mode = "dark";
  try { mode = localStorage.getItem("musiquita_mode") || mode; } catch { /* sin almacenamiento */ }
  if (mode === "light" || (mode === "system" && matchMedia("(prefers-color-scheme: light)").matches)) {
    document.documentElement.dataset.mode = "light";
  }
})();
