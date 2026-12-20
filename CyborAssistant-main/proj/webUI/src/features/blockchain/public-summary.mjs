const iso = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?(?:Z|[+-]\d{2}:\d{2})$/;
function timestamp(value) {
  if (typeof value !== 'string' || !iso.test(value)) return NaN;
  const time = Date.parse(value);
  // Reject dates that Date.parse silently normalizes, such as February 30.
  const day = value.slice(0, 10);
  const [year, month, date] = day.split('-').map(Number);
  const check = new Date(Date.UTC(year, month - 1, date));
  return check.toISOString().slice(0, 10) === day ? time : NaN;
}


const SUMMARY_PATH = "/api/v1/integration/public-summary";

/**
 * Optional, read-only client. Accepts an HTTP(S) origin or the full summary URL.
 * Returns {status: "available", summary} or {status: "unavailable", summary: null}.
 */
export async function fetchBlockchainPublicSummary({
  url,
  fetchImpl = globalThis.fetch,
  now = Date.now(),
} = {}) {
  const unavailable = { status: "unavailable", summary: null };
  if (!url) return unavailable;

  try {
    const endpoint = new URL(url);
    if (!["http:", "https:"].includes(endpoint.protocol) ||
        (endpoint.protocol === "http:" && !["localhost", "127.0.0.1", "[::1]"].includes(endpoint.hostname)) ||
        endpoint.username || endpoint.password || endpoint.search || endpoint.hash ||
        !["/", SUMMARY_PATH].includes(endpoint.pathname)) {
      return unavailable;
    }
    endpoint.pathname = SUMMARY_PATH;
    const response = await fetchImpl(endpoint.href, {
      method: "GET",
      credentials: "omit",
      cache: "no-store",
      redirect: "error",
      referrerPolicy: "no-referrer",
      headers: { Accept: "application/json" },
      signal: AbortSignal.timeout(5000),
    });
    if (!response.ok) return unavailable;
    const data = await response.json();
    if (data?.schemaVersion !== 1 ||
        typeof data.generatedAt !== "string" || !data.generatedAt.trim() ||
        !Number.isSafeInteger(data.publicEvents) || data.publicEvents < 0 ||
        !Object.hasOwn(data, "latestAnchor")) {
      return unavailable;
    }

    const { schemaVersion, generatedAt, publicEvents, latestAnchor } = data;
    const generated = timestamp(generatedAt);
    if (!Number.isFinite(generated) || generated > now || now - generated > 5 * 60_000) return unavailable;
    let anchor = null;
    if (latestAnchor !== null) {
      if (!latestAnchor || typeof latestAnchor !== "object" || Array.isArray(latestAnchor)) {
        return unavailable;
      }
      const { chainId, txHash, anchoredAt } = latestAnchor;
      const validChainId = Number.isSafeInteger(chainId) && chainId >= 0;
      if (!validChainId ||
          typeof txHash !== "string" || !txHash.trim() ||
          !Number.isFinite(timestamp(anchoredAt)) || timestamp(anchoredAt) > generated) {
        return unavailable;
      }
      anchor = { chainId, txHash, anchoredAt };
    }
    return {
      status: "available",
      summary: { schemaVersion, generatedAt, publicEvents, latestAnchor: anchor },
    };
  } catch {
    return unavailable;
  }
}
