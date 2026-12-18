document.getElementById("greeting").textContent = "Content rendered by JavaScript.";

const modal = document.getElementById("modal");
document.getElementById("open-modal").addEventListener("click", () => modal.classList.add("open"));
document.getElementById("close-modal").addEventListener("click", () => modal.classList.remove("open"));

// Entries are appended only when the container is scrolled.
const log = document.getElementById("log");
const entries = [
  "Week 2: architecture agreed with the client.",
  "Week 3: first ingestion pipeline deployed.",
  "Week 4: monitoring and alerting enabled.",
];
// Spacer that makes the container scrollable so the first scroll event can fire.
const filler = document.createElement("div");
filler.style.height = "150px";
log.appendChild(filler);
log.addEventListener("scroll", () => {
  while (entries.length) {
    const item = document.createElement("p");
    item.textContent = entries.shift();
    log.insertBefore(item, filler);
  }
});
