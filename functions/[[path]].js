const dynamicPath = (pathname) =>
  pathname === "/api" || pathname.startsWith("/api/") ||
  pathname === "/auth" || pathname.startsWith("/auth/") ||
  pathname === "/login" || pathname === "/logout" || pathname === "/healthz";

function trustedApiOrigin(value) {
  if (typeof value !== "string" || !value.trim()) return "";
  try {
    const url = new URL(value.trim());
    const loopback = ["localhost", "127.0.0.1", "[::1]", "::1"].includes(url.hostname);
    if (url.username || url.password || url.pathname !== "/" || url.search || url.hash) return "";
    if (url.protocol !== "https:" && !(url.protocol === "http:" && loopback)) return "";
    return url.origin;
  } catch {
    return "";
  }
}

function unavailable(status, message) {
  return new Response(JSON.stringify({ error: message }), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}

export async function onRequest({ request, env, next }) {
  const incomingUrl = new URL(request.url);
  if (!dynamicPath(incomingUrl.pathname)) return next();

  const apiOrigin = trustedApiOrigin(env.API_ORIGIN);
  if (!apiOrigin) return unavailable(503, "API origin is not configured");

  const upstreamUrl = new URL(incomingUrl.pathname + incomingUrl.search, apiOrigin);
  try {
    const upstream = await fetch(new Request(upstreamUrl, request));
    const headers = new Headers(upstream.headers);
    headers.set("Cache-Control", "private, no-store");
    return new Response(upstream.body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers,
    });
  } catch {
    return unavailable(502, "API is unavailable");
  }
}
