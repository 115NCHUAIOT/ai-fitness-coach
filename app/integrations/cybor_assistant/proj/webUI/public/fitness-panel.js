for (const [id, port, path] of [["fitness-food", "8002", "/food.html"], ["fitness-nutrition", "8000", "/docs"]]) {
  const url = new URL(window.location.href);
  url.port = port;
  url.pathname = path;
  url.search = "";
  url.hash = "";
  document.getElementById(id).href = url.href;
}
