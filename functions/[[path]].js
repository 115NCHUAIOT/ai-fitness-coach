const dynamicPath = (pathname) =>
  pathname === "/api" || pathname.startsWith("/api/") ||
  pathname === "/auth" || pathname.startsWith("/auth/") ||
  pathname === "/healthz";

function trustedApiOrigin(value) {
  if (typeof value !== "string" || !value.trim()) return "";
  try {
    const url = new URL(value.trim());
    const loopback = ["localhost", "127.0.0.1", "[::1]", "::1"].includes(url.hostname);
    if (url.username || url.password || url.pathname !== "/" || url.search || url.hash) return "";
    if (url.protocol === "https:" && url.hostname !== "cyb.hackmad.net") return "";
    if (url.protocol === "https:" && url.port) return "";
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
    const upstream = await fetch(new Request(upstreamUrl, request), { redirect: "manual" });
    const headers = new Headers(upstream.headers);
    headers.delete("Cf-Access-Jwt-Assertion");
    const location = headers.get("Location");
    if (location) {
      const target = new URL(location, upstreamUrl);
      if (target.origin !== apiOrigin) return unavailable(502, "API returned an invalid redirect");
      const path = target.pathname.startsWith("//") ? "/." + target.pathname : target.pathname;
      headers.set("Location", path + target.search + target.hash);
    }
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
