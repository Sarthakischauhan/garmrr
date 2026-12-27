// Runs before the first paint, so that the light theme never flashes black.
{
  let kept = null;
  try {
    kept = localStorage.getItem("garmrr-theme");
  } catch {}
  document.documentElement.dataset.theme = kept === '"light"' ? "light" : "dark";
}
