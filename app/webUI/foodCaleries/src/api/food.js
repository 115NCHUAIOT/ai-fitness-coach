/** REST client for food upload, analysis, correction, and meal confirmation. */
const SIGN_IN_MESSAGE = window.location.pathname.startsWith("/food/")
  ? "請先在主頁確認 email 白名單以啟用 DEMO。"
  : "請先登入後再操作。";

async function parseJsonSafe(res) {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

async function request(path, options = {}) {
  const res = await fetch(path, {
    credentials: "same-origin",
    ...options,
  });
  if (res.status === 204) return null;
  const body = await parseJsonSafe(res);
  if (!res.ok) {
    const err = body?.error || {};
    const error = new Error(res.status === 401 ? SIGN_IN_MESSAGE : (err.message || body?.detail || `請求失敗 (${res.status})`));
    error.code = err.code || "HTTP_ERROR";
    error.status = res.status;
    error.retryable = Boolean(err.retryable);
    throw error;
  }
  return body?.data ?? body;
}

export function loginDemo(username, password) {
  return request("/api/v1/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
}

export function logout() {
  const path = window.location.pathname.startsWith("/food/")
    ? "/auth/logout"
    : "/api/v1/auth/logout";
  return request(path, { method: "POST" });
}

export function getMe() {
  return request("/api/v1/me");
}

export function listFoodReference(q = "") {
  return request(`/api/v1/food/reference?q=${encodeURIComponent(q)}`);
}

export function declareUpload(contentType, sizeBytes, filename, idempotencyKey) {
  return request("/api/v1/food/uploads", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify({
      content_type: contentType,
      size_bytes: sizeBytes,
      filename: filename || null,
    }),
  });
}

export async function uploadBytesToSignedUrl(uploadInfo, fileBlob, contentType) {
  const res = await fetch(uploadInfo.upload_url, {
    method: uploadInfo.method || "PUT",
    headers: { "Content-Type": contentType },
    body: fileBlob,
    credentials: "same-origin",
  });
  if (!res.ok) {
    const body = await parseJsonSafe(res);
    throw new Error(res.status === 401 ? SIGN_IN_MESSAGE : (body?.error?.message || `照片直傳失敗 (${res.status})`));
  }
}

export function createAnalysis(imageRef, idempotencyKey) {
  return request("/api/v1/food/analyses", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify({ image_ref: imageRef, run_inline: true }),
  });
}

export function getAnalysis(analysisId) {
  return request(`/api/v1/food/analyses/${encodeURIComponent(analysisId)}`);
}

export function patchAnalysis(analysisId, expectedVersion, items) {
  return request(`/api/v1/food/analyses/${encodeURIComponent(analysisId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ expected_version: expectedVersion, items }),
  });
}

export function retryAnalysis(analysisId, idempotencyKey) {
  return request(`/api/v1/food/analyses/${encodeURIComponent(analysisId)}/retry`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
  });
}

export function deleteAnalysisImage(analysisId) {
  return request(`/api/v1/food/analyses/${encodeURIComponent(analysisId)}/image`, {
    method: "DELETE",
  });
}

export function createMeal(payload, idempotencyKey) {
  return request("/api/v1/meals", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(payload),
  });
}

export function listMeals(cursor = 0, limit = 20) {
  return request(`/api/v1/meals?cursor=${cursor}&limit=${limit}`);
}

export function deleteMeal(mealId) {
  return request(`/api/v1/meals/${encodeURIComponent(mealId)}`, {
    method: "DELETE",
  });
}
