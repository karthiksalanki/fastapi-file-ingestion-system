const toggle = document.getElementById("toggle");
toggle.addEventListener("click", () => {
  document.getElementById("details").hidden = false;
  toggle.setAttribute("aria-expanded", "true");
});
