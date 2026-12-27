// Runs before the first paint, so that the light theme never flashes black.
document.documentElement.dataset.theme = localStorage.getItem("garmrr-theme") === "light" ? "light" : "dark";
