// A film opens over the page and plays; without this script its link opens the file. A card of a question is a plain link.
const box = document.createElement("dialog");
box.className = "player";
box.innerHTML = '<button autofocus>×</button><video controls playsinline></video>';
document.body.append(box);
const film = box.querySelector("video"), close = box.querySelector("button");
close.ariaLabel = document.documentElement.lang === "sk" ? "Zavrieť" : "Close";
close.onclick = () => box.close();
box.onclick = (e) => { if (e.target === box) box.close(); };
box.onclose = () => { film.pause(); film.removeAttribute("src"); film.load(); };
document.addEventListener("click", (e) => {
  const link = e.target.closest('a.film[href$=".mp4"]');
  if (!link || e.metaKey || e.ctrlKey || e.shiftKey) return;
  e.preventDefault();
  film.src = link.href;
  film.ariaLabel = (link.querySelector("h3") ?? link.parentElement.querySelector("h3")).textContent;
  box.showModal();
  film.play().catch(() => {});
});
