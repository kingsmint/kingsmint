// The button #share sends the link of this page, or copies it where the browser cannot share; #shared says so.
document.getElementById("share").onclick = async () => {
  const url = document.querySelector("link[rel=canonical]").href, said = document.getElementById("shared");
  if (navigator.share) return navigator.share({ title: document.title, url }).catch(() => {});
  try {
    await navigator.clipboard.writeText(url);
    said.textContent = said.dataset.copied;
  } catch { said.textContent = url; }
};
