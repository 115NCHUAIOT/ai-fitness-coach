import * as api from "../api/food.js?v=demo-access-v1";

const MAX_BYTES = 10 * 1024 * 1024;
const ALLOWED_MIME = new Set(["image/jpeg", "image/png", "image/webp"]);
const MAIN_AUTH = window.location.pathname.startsWith("/food/");
const AUTH_REQUIRED_MESSAGE = MAIN_AUTH
  ? "請先在主頁確認 email 白名單以啟用 DEMO；所有獲准訪客共用資料，請勿上傳敏感照片。"
  : "請先登入後再查看飲食資料或上傳圖片。";

const state = {
  user: null,
  selectedBlob: null,
  selectedMime: null,
  selectedName: null,
  cameraStream: null,
  currentAnalysis: null,
  pollTimer: null,
  pollingCancelled: false,
  confirmKey: null,
};

const el = (id) => document.getElementById(id);

// The standalone food service uses port 8002; return to the main UI on 8001.
const coachUrl = new URL('/', window.location.href);
if (coachUrl.port === '8002') coachUrl.port = '8001';
el('coach-home').href = coachUrl.href;
el('coach-map').href = new URL('/map.html', coachUrl).href;

function showAlert(message, type = "info") {
  const box = el("global-alert");
  box.textContent = message;
  box.className = `alert ${type}`;
}

function clearAlert() {
  el("global-alert").className = "alert hidden";
}

function fmtVal(val, unit = "") {
  return val === null || val === undefined ? "缺值" : `${val}${unit}`;
}

function setSelectedFile(blob, mime, name) {
  const normalized = (mime || "").toLowerCase();
  if (normalized === "image/heic" || normalized === "image/heif" || /\.heic$/i.test(name || "")) {
    showAlert("目前不支援 HEIC 格式，請先轉為 JPEG、PNG 或 WebP。", "error");
    return;
  }
  if (!ALLOWED_MIME.has(normalized)) {
    showAlert("僅支援 JPEG、PNG 或 WebP 圖片。", "error");
    return;
  }
  if (blob.size > MAX_BYTES) {
    showAlert("單張照片不可超過 10 MB。", "error");
    return;
  }
  clearAlert();
  state.selectedBlob = blob;
  state.selectedMime = normalized;
  state.selectedName = name;

  const img = el("selected-preview");
  img.src = URL.createObjectURL(blob);
  img.classList.remove("hidden");
  el("btn-upload-analyze").disabled = !state.user;
}

function renderAuth() {
  const badge = el("user-badge");
  const logoutBtn = el("btn-logout");
  if (state.user) {
    badge.textContent = `已登入：${state.user.display_name}`;
    logoutBtn.classList.remove("hidden");
    el("btn-upload-analyze").disabled = !state.selectedBlob;
  } else {
    badge.textContent = "未登入";
    logoutBtn.classList.add("hidden");
    el("btn-upload-analyze").disabled = true;
  }
}

let authRefreshVersion = 0;
async function refreshUserAndData() {
  const version = ++authRefreshVersion;
  try {
    const user = await api.getMe();
    if (version !== authRefreshVersion) return;
    state.user = user;
  } catch (error) {
    if (version !== authRefreshVersion) return;
    state.user = null;
    showAlert(error.status === 401 ? AUTH_REQUIRED_MESSAGE : error.message, "error");
  }
  renderAuth();
  if (state.user) {
    clearAlert();
    await Promise.all([loadReferences(), loadMeals()]);
  } else {
    stopPolling();
    state.currentAnalysis = null;
    el("analysis-editor").classList.add("hidden");
    el("job-status-box").classList.add("hidden");
    el("meals-list").innerHTML = '<div class="empty-state">登入後可查看已保存的飲食紀錄。</div>';
  }
}

async function loadReferences() {
  const version = authRefreshVersion;
  try {
    const refs = await api.listFoodReference();
    if (version !== authRefreshVersion || !state.user) return;
    const list = el("food-ref-list");
    list.innerHTML = "";
    for (const r of refs) {
      const opt = document.createElement("option");
      opt.value = r.name;
      list.appendChild(opt);
    }
  } catch {
    // Non-fatal
  }
}

function stopPolling() {
  state.pollingCancelled = true;
  if (state.pollTimer) {
    clearTimeout(state.pollTimer);
    state.pollTimer = null;
  }
  el("btn-stop-poll").classList.add("hidden");
}

function renderAnalysis(detail) {
  state.currentAnalysis = detail;
  state.confirmKey = crypto.randomUUID();

  const statusBox = el("job-status-box");
  statusBox.classList.remove("hidden");
  const statusMap = {
    pending: "排隊等待辨識中",
    running: "正在辨識食物與份量…",
    completed: "辨識完成",
    failed: "辨識失敗",
  };
  el("job-status-text").textContent = `${statusMap[detail.status] || detail.status}（第 ${detail.attempt}/${detail.max_attempts} 次）`;

  if (detail.status === "failed") {
    el("job-error-row").classList.remove("hidden");
    el("job-error-msg").textContent = detail.error_message || "辨識失敗";
    el("btn-retry-job").disabled = !detail.can_retry;
  } else {
    el("job-error-row").classList.add("hidden");
  }

  if (detail.status !== "completed") {
    el("analysis-empty").classList.remove("hidden");
    el("analysis-editor").classList.add("hidden");
    el("analysis-version-badge").classList.add("hidden");
    return;
  }

  el("analysis-empty").classList.add("hidden");
  el("analysis-editor").classList.remove("hidden");
  const vBadge = el("analysis-version-badge");
  vBadge.textContent = `版本 v${detail.version}${detail.image_deleted ? " · 原圖已刪除" : ""}`;
  vBadge.classList.remove("hidden");
  el("btn-delete-image").disabled = detail.image_deleted;

  const notice = el("analysis-notice");
  notice.textContent = detail.uncertainty_note || "照片辨識僅供估計參考，建議修正實際份量後再保存。";

  const t = detail.totals;
  el("analysis-totals").innerHTML = `
    <span>總熱量：${fmtVal(t.total_kcal, " kcal")}</span>
    <span>蛋白質：${fmtVal(t.total_protein_g, " g")}</span>
    <span>碳水：${fmtVal(t.total_carbs_g, " g")}</span>
    <span>脂肪：${fmtVal(t.total_fat_g, " g")}</span>
    ${t.has_missing_nutrients ? "<span>⚠️ 含缺值項目，未計入缺漏欄位</span>" : ""}
  `;

  const container = el("analysis-items-list");
  container.innerHTML = "";
  for (const item of detail.items) {
    container.appendChild(createEditorRow(item));
  }
}

function createEditorRow(item) {
  const row = document.createElement("div");
  row.className = "food-item-row";
  row.dataset.itemId = item.id || "";
  row.dataset.foodCode = item.food_code || "";

  const grams = item.corrected_grams ?? item.estimated_grams ?? 100;
  const unit = item.corrected_unit || item.estimated_unit || "g";
  const top = document.createElement("div");
  top.className = "food-item-inputs";

  const nameInput = document.createElement("input");
  nameInput.type = "text";
  nameInput.value = item.name || "";
  nameInput.setAttribute("list", "food-ref-list");
  nameInput.className = "edit-name";
  nameInput.placeholder = "食物名稱";

  const gramsInput = document.createElement("input");
  gramsInput.type = "number";
  gramsInput.min = "1";
  gramsInput.max = "5000";
  gramsInput.step = "1";
  gramsInput.value = grams;
  gramsInput.className = "edit-grams";
  gramsInput.title = `份量 (${unit})`;

  const removeBtn = document.createElement("button");
  removeBtn.type = "button";
  removeBtn.className = "btn btn-ghost";
  removeBtn.textContent = "移除";
  removeBtn.addEventListener("click", () => row.remove());

  top.append(nameInput, gramsInput, removeBtn);
  row.appendChild(top);

  const meta = document.createElement("div");
  meta.className = "helper-text";
  meta.textContent = `估計 ${fmtVal(item.kcal, " kcal")} ｜ 蛋白 ${fmtVal(item.protein_g, "g")} · 碳水 ${fmtVal(item.carbs_g, "g")} · 脂肪 ${fmtVal(item.fat_g, "g")} ｜ 來源：${item.nutrient_source}`;
  row.appendChild(meta);

  if (item.is_missing_nutrition) {
    const missingLabel = document.createElement("div");
    missingLabel.className = "error-text";
    missingLabel.textContent = "此項目查無標準營養資料，可選填每 100g 數值進行換算：";
    const missingGrid = document.createElement("div");
    missingGrid.className = "missing-inputs";
    for (const [cls, ph] of [
      ["edit-kcal-100", "每100g kcal"],
      ["edit-pro-100", "蛋白 g/100g"],
      ["edit-carb-100", "碳水 g/100g"],
      ["edit-fat-100", "脂肪 g/100g"],
    ]) {
      const inp = document.createElement("input");
      inp.type = "number";
      inp.min = "0";
      inp.step = "0.1";
      inp.placeholder = ph;
      inp.className = cls;
      missingGrid.appendChild(inp);
    }
    row.append(missingLabel, missingGrid);
  }
  return row;
}

function collectEditorItems() {
  const rows = [...document.querySelectorAll("#analysis-items-list .food-item-row")];
  return rows.map((row) => {
    const payload = {
      id: row.dataset.itemId || null,
      food_code: row.dataset.foodCode || null,
      name: row.querySelector(".edit-name").value.trim(),
      corrected_grams: Number(row.querySelector(".edit-grams").value),
      corrected_unit: "g",
    };
    const k100 = row.querySelector(".edit-kcal-100")?.value;
    const p100 = row.querySelector(".edit-pro-100")?.value;
    const c100 = row.querySelector(".edit-carb-100")?.value;
    const f100 = row.querySelector(".edit-fat-100")?.value;
    if (k100 !== undefined && k100 !== "") payload.kcal_per_100g = Number(k100);
    if (p100 !== undefined && p100 !== "") payload.protein_per_100g = Number(p100);
    if (c100 !== undefined && c100 !== "") payload.carbs_per_100g = Number(c100);
    if (f100 !== undefined && f100 !== "") payload.fat_per_100g = Number(f100);
    return payload;
  });
}

async function pollAnalysis(analysisId, delayMs = 600) {
  state.pollingCancelled = false;
  el("btn-stop-poll").classList.remove("hidden");

  const tick = async (waitMs) => {
    if (state.pollingCancelled) return;
    try {
      const detail = await api.getAnalysis(analysisId);
      if (state.pollingCancelled || !state.user) return;
      renderAnalysis(detail);
      if (detail.status === "pending" || detail.status === "running") {
        const nextDelay = Math.min(4000, Math.round(waitMs * 1.4));
        state.pollTimer = setTimeout(() => tick(nextDelay), waitMs);
      } else {
        stopPolling();
      }
    } catch (err) {
      stopPolling();
      showAlert(err.message, "error");
    }
  };
  await tick(delayMs);
}

async function loadMeals() {
  const version = authRefreshVersion;
  const container = el("meals-list");
  try {
    const res = await api.listMeals();
    if (version !== authRefreshVersion || !state.user) return;
    if (!res.items.length) {
      container.innerHTML = '<div class="empty-state">目前尚無已保存的飲食紀錄。</div>';
      return;
    }
    container.innerHTML = "";
    for (const meal of res.items) {
      const card = document.createElement("div");
      card.className = "meal-card";
      const t = meal.totals;
      const top = document.createElement("div");
      top.className = "meal-card-top";
      const title = document.createElement("strong");
      title.textContent = `${meal.local_day} · ${meal.meal_type}（${meal.source}）`;
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn btn-ghost";
      delBtn.textContent = "刪除";
      delBtn.addEventListener("click", async () => {
        try {
          await api.deleteMeal(meal.meal_id);
          await loadMeals();
        } catch (err) {
          showAlert(err.message, "error");
        }
      });
      top.append(title, delBtn);

      const summary = document.createElement("div");
      summary.textContent = `熱量 ${fmtVal(t.total_kcal, " kcal")} ｜ 蛋白 ${fmtVal(t.total_protein_g, "g")} · 碳水 ${fmtVal(t.total_carbs_g, "g")} · 脂肪 ${fmtVal(t.total_fat_g, "g")}`;

      const itemsMeta = document.createElement("div");
      itemsMeta.className = "helper-text";
      itemsMeta.textContent = meal.items.map((i) => `${i.name} (${i.confirmed_grams ?? "?"}${i.confirmed_unit})`).join("、")
        + ` ｜ 營養模組同步：${meal.nutrition_sync_status}`;

      card.append(top, summary, itemsMeta);
      container.appendChild(card);
    }
  } catch (err) {
    if (version === authRefreshVersion) container.innerHTML = `<div class="error-text">${err.message}</div>`;
  }
}

function bindEvents() {
  if (MAIN_AUTH) {
    el("btn-login-yunrou").textContent = "確認 DEMO 白名單";
    el("btn-login-yunrou").addEventListener("click", () => {
      if (window.parent !== window) window.parent.postMessage({type: 'demo-access-request'}, window.location.origin);
      else window.location.href = '/';
    });
    el("btn-login-runner2").classList.add("hidden");
  } else {
    el("btn-login-yunrou").addEventListener("click", async () => {
      await api.loginDemo("yunrou", "demo-password-yunrou");
      await refreshUserAndData();
      showAlert("已登入展示帳號：允柔", "success");
    });
    el("btn-login-runner2").addEventListener("click", async () => {
      await api.loginDemo("runner2", "demo-password-runner2");
      await refreshUserAndData();
      showAlert("已切換帳號：跑者二號（用於驗證資料隔離）", "success");
    });
  }
  el("btn-logout").addEventListener("click", async () => {
    await api.logout();
    if (MAIN_AUTH) window.parent.postMessage({type: "demo-access-revoked"}, window.location.origin);
    await refreshUserAndData();
  });

  el("btn-open-camera").addEventListener("click", async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
      state.cameraStream = stream;
      const video = el("camera-preview");
      video.srcObject = stream;
      await video.play();
      video.classList.remove("hidden");
      el("btn-capture-photo").classList.remove("hidden");
      el("btn-close-camera").classList.remove("hidden");
    } catch {
      showAlert("無法存取相機或權限遭拒，請改用「選擇圖片檔」上傳。", "error");
    }
  });

  const closeCamera = () => {
    if (state.cameraStream) {
      state.cameraStream.getTracks().forEach((t) => t.stop());
      state.cameraStream = null;
    }
    el("camera-preview").classList.add("hidden");
    el("btn-capture-photo").classList.add("hidden");
    el("btn-close-camera").classList.add("hidden");
  };
  el("btn-close-camera").addEventListener("click", closeCamera);

  el("btn-capture-photo").addEventListener("click", () => {
    const video = el("camera-preview");
    const canvas = el("camera-canvas");
    canvas.width = video.videoWidth || 640;
    canvas.height = video.videoHeight || 480;
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
    canvas.toBlob((blob) => {
      if (blob) {
        setSelectedFile(blob, "image/jpeg", "camera-capture.jpg");
        closeCamera();
      }
    }, "image/jpeg", 0.9);
  });

  el("food-file-input").addEventListener("change", (ev) => {
    const file = ev.target.files?.[0];
    if (file) setSelectedFile(file, file.type, file.name);
  });

  el("btn-stop-poll").addEventListener("click", stopPolling);

  el("btn-upload-analyze").addEventListener("click", async () => {
    if (!state.selectedBlob || !state.user) return;
    clearAlert();
    try {
      const uploadDecl = await api.declareUpload(
        state.selectedMime,
        state.selectedBlob.size,
        state.selectedName,
        crypto.randomUUID(),
      );
      await api.uploadBytesToSignedUrl(uploadDecl.upload, state.selectedBlob, state.selectedMime);
      const accepted = await api.createAnalysis(uploadDecl.image_ref, crypto.randomUUID());
      await pollAnalysis(accepted.analysis_id);
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  el("btn-retry-job").addEventListener("click", async () => {
    if (!state.currentAnalysis) return;
    try {
      await api.retryAnalysis(state.currentAnalysis.analysis_id, crypto.randomUUID());
      await pollAnalysis(state.currentAnalysis.analysis_id);
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  el("btn-add-editor-item").addEventListener("click", () => {
    el("analysis-items-list").appendChild(
      createEditorRow({ name: "", corrected_grams: 100, corrected_unit: "g", nutrient_source: "待重算" })
    );
  });

  el("btn-recalculate").addEventListener("click", async () => {
    if (!state.currentAnalysis) return;
    try {
      const updated = await api.patchAnalysis(
        state.currentAnalysis.analysis_id,
        state.currentAnalysis.version,
        collectEditorItems(),
      );
      renderAnalysis(updated);
      showAlert("已依最新份量重算營養數值。", "success");
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  el("btn-delete-image").addEventListener("click", async () => {
    if (!state.currentAnalysis) return;
    try {
      await api.deleteAnalysisImage(state.currentAnalysis.analysis_id);
      const refreshed = await api.getAnalysis(state.currentAnalysis.analysis_id);
      renderAnalysis(refreshed);
      showAlert("原圖已刪除，分析數值已保留。", "success");
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  el("btn-confirm-meal").addEventListener("click", async () => {
    if (!state.currentAnalysis) return;
    try {
      await api.createMeal(
        {
          analysis_id: state.currentAnalysis.analysis_id,
          meal_type: el("meal-type-select").value,
          note: el("meal-note-input").value.trim() || null,
        },
        state.confirmKey || crypto.randomUUID(),
      );
      showAlert("已保存為正式飲食紀錄。", "success");
      await loadMeals();
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  el("manual-meal-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!state.user) {
      showAlert("請先登入再新增紀錄。", "error");
      return;
    }
    const item = {
      name: el("manual-name").value.trim(),
      confirmed_grams: Number(el("manual-grams").value),
      confirmed_unit: "g",
    };
    for (const [elId, field] of [
      ["manual-kcal", "kcal"],
      ["manual-protein", "protein_g"],
      ["manual-carbs", "carbs_g"],
      ["manual-fat", "fat_g"],
    ]) {
      const v = el(elId).value;
      if (v !== "") item[field] = Number(v);
    }
    try {
      await api.createMeal({ meal_type: "meal", manual_items: [item] }, crypto.randomUUID());
      ev.target.reset();
      el("manual-grams").value = "150";
      showAlert("已保存手動飲食紀錄。", "success");
      await loadMeals();
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  el("btn-refresh-meals").addEventListener("click", loadMeals);
}

bindEvents();
refreshUserAndData();

window.addEventListener('message', event => {
  if (!MAIN_AUTH || event.origin !== window.location.origin || event.source !== window.parent) return;
  if (event.data?.type === 'demo-access-refresh') void refreshUserAndData();
});
