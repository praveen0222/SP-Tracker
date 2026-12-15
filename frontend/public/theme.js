// Applies the saved theme before React loads (avoids a flash). Kept as a file so the CSP needs no inline scripts.
(function () {
  var t = localStorage.getItem("spt-theme");
  if (!t || t === "system") t = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  document.documentElement.dataset.theme = t;
})();
