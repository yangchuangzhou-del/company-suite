"use strict";

const state = {
  csrfToken: "",
  plans: [],
  selectedPlan: "PRO",
  lastIssued: null,
  pendingInvalidateId: null,
};

const els = {
  keyStatusBadge: document.getElementById("keyStatusBadge"),
  keyFingerprintBadge: document.getElementById("keyFingerprintBadge"),
  statTotal: document.getElementById("statTotal"),
  statMachines: document.getElementById("statMachines"),
  statLifetime: document.getElementById("statLifetime"),
  issueForm: document.getElementById("issueForm"),
  machineInput: document.getElementById("machineInput"),
  btnWildcard: document.getElementById("btnWildcard"),
  customMachineCheck: document.getElementById("customMachineCheck"),
  planCards: document.getElementById("planCards"),
  customerInput: document.getElementById("customerInput"),
  daysInput: document.getElementById("daysInput"),
  daysQuickRow: document.getElementById("daysQuickRow"),
  shopsInput: document.getElementById("shopsInput"),
  usersInput: document.getElementById("usersInput"),
  lanCheck: document.getElementById("lanCheck"),
  lanLabel: document.getElementById("lanLabel"),
  remarkInput: document.getElementById("remarkInput"),
  btnGenerate: document.getElementById("btnGenerate"),
  btnReset: document.getElementById("btnReset"),
  resultStatusTag: document.getElementById("resultStatusTag"),
  resultEmpty: document.getElementById("resultEmpty"),
  resultBody: document.getElementById("resultBody"),
  resCustomer: document.getElementById("resCustomer"),
  resMachine: document.getElementById("resMachine"),
  resPlan: document.getElementById("resPlan"),
  resExpire: document.getElementById("resExpire"),
  tokenOutput: document.getElementById("tokenOutput"),
  btnCopyToken: document.getElementById("btnCopyToken"),
  btnCopyMessage: document.getElementById("btnCopyMessage"),
  btnDownloadLic: document.getElementById("btnDownloadLic"),
  verifyInput: document.getElementById("verifyInput"),
  btnVerify: document.getElementById("btnVerify"),
  btnVerifyClear: document.getElementById("btnVerifyClear"),
  verifyResult: document.getElementById("verifyResult"),
  searchInput: document.getElementById("searchInput"),
  planFilter: document.getElementById("planFilter"),
  btnRefreshHistory: document.getElementById("btnRefreshHistory"),
  historyTbody: document.getElementById("historyTbody"),
  confirmModal: document.getElementById("confirmModal"),
  confirmModalDesc: document.getElementById("confirmModalDesc"),
  btnConfirmCancel: document.getElementById("btnConfirmCancel"),
  btnConfirmOk: document.getElementById("btnConfirmOk"),
  toast: document.getElementById("toast"),
};

let toastTimer = null;

function showToast(message, type) {
  els.toast.textContent = message;
  els.toast.className = "toast " + (type === "err" ? "toast-err" : "toast-ok");
  if (toastTimer) {
    clearTimeout(toastTimer);
  }
  toastTimer = setTimeout(() => {
    els.toast.classList.add("hidden");
  }, 2800);
}

async function apiFetch(url, options) {
  const opts = Object.assign({ credentials: "same-origin" }, options || {});
  const headers = Object.assign({}, opts.headers || {});
  if (opts.method && opts.method.toUpperCase() === "POST") {
    headers["Content-Type"] = "application/json";
    headers["X-CSRF-Token"] = state.csrfToken;
  }
  opts.headers = headers;
  const resp = await fetch(url, opts);
  if (!resp.ok) {
    let msg = "请求失败（HTTP " + resp.status + "）";
    try {
      const data = await resp.json();
      if (data && data.detail) {
        msg = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    } catch (_) {
      // ignore parse failure
    }
    throw new Error(msg);
  }
  return resp;
}

async function copyText(text, okMsg) {
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    showToast(okMsg || "已复制到剪贴板", "ok");
  } catch (_) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    document.body.removeChild(ta);
    showToast(okMsg || "已复制到剪贴板", "ok");
  }
}

function updateLanLabel() {
  els.lanLabel.textContent = els.lanCheck.checked ? "已开启（支持局域网访问）" : "已关闭";
}

function selectPlan(code) {
  state.selectedPlan = code;
  const plan = state.plans.find((p) => p.code === code);
  Array.from(els.planCards.children).forEach((card) => {
    card.classList.toggle("active", card.dataset.plan === code);
  });
  if (plan) {
    els.shopsInput.value = String(plan.max_shops);
    els.usersInput.value = String(plan.max_users);
    els.lanCheck.checked = Boolean(plan.allow_lan);
    updateLanLabel();
    if (plan.default_days !== undefined) {
      els.daysInput.value = String(plan.default_days);
      syncDaysChips(plan.default_days);
    }
  }
}

function syncDaysChips(daysVal) {
  const target = String(daysVal);
  Array.from(els.daysQuickRow.querySelectorAll(".chip")).forEach((chip) => {
    chip.classList.toggle("active", chip.dataset.days === target);
  });
}

function renderPlanCards() {
  els.planCards.replaceChildren();
  state.plans.forEach((plan) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "plan-card" + (plan.code === state.selectedPlan ? " active" : "");
    btn.dataset.plan = plan.code;

    const titleRow = document.createElement("div");
    titleRow.className = "plan-title";
    const nameSpan = document.createElement("span");
    nameSpan.textContent = plan.name;
    const codeSpan = document.createElement("span");
    codeSpan.className = "plan-code";
    codeSpan.textContent = plan.code;
    titleRow.appendChild(nameSpan);
    titleRow.appendChild(codeSpan);

    const meta = document.createElement("div");
    meta.className = "plan-meta";
    meta.textContent =
      "店铺 " +
      plan.max_shops +
      " · 账号 " +
      plan.max_users +
      " · " +
      (plan.allow_lan ? "含局域网协同" : "单机本地");

    btn.appendChild(titleRow);
    btn.appendChild(meta);
    btn.addEventListener("click", () => selectPlan(plan.code));
    els.planCards.appendChild(btn);
  });
}

function showIssuedResult(data) {
  state.lastIssued = data;
  els.resultEmpty.classList.add("hidden");
  els.resultBody.classList.remove("hidden");
  els.resultStatusTag.textContent = "签发成功";
  els.resultStatusTag.className = "pill pill-ok";

  els.resCustomer.textContent = data.customer || "未填写";
  els.resMachine.textContent = data.machine_id;
  els.resPlan.textContent =
    data.plan_name +
    "（" +
    data.max_shops +
    "店 / " +
    data.max_users +
    "账号" +
    (data.allow_lan ? " / 局域网" : "") +
    "）";
  els.resExpire.textContent =
    data.days <= 0 ? "永久有效" : data.days + " 天（至 " + data.expire_at_str + "）";
  els.tokenOutput.value = data.token;
}

function buildCustomerMessage(item) {
  const lines = [
    "【景芯智ERP 正版授权激活码】",
    "客户名称：" + (item.customer || "授权客户"),
    "套餐版本：" + item.plan_name + "（最多 " + item.max_shops + " 店 / " + item.max_users + " 账号" + (item.allow_lan ? " / 含局域网协同" : "") + "）",
    "绑定机器码：" + item.machine_id,
    "有效期：" + (item.days <= 0 ? "永久有效" : item.days + " 天（到期：" + item.expire_at_str + "）"),
    "",
    "激活方式：打开软件 -> 点击左下角「授权状态」-> 粘贴下方整串激活码并点击「立即验证并激活」：",
    item.token,
  ];
  return lines.join("\n");
}

async function downloadLic(token, customer, plan) {
  try {
    const resp = await apiFetch("/api/download-lic", {
      method: "POST",
      body: JSON.stringify({ token, customer: customer || "", plan: plan || "PRO" }),
    });
    const blob = await resp.blob();
    const cd = resp.headers.get("Content-Disposition") || "";
    const match = cd.match(/filename="([^"]+)"/);
    const filename = match ? match[1] : "license.lic";
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    showToast("已导出授权文件：" + filename, "ok");
  } catch (err) {
    showToast(err.message || "导出失败", "err");
  }
}

function renderVerifyResult(res) {
  els.verifyResult.classList.remove("hidden", "verify-ok", "verify-err");
  els.verifyResult.classList.add(res.valid ? "verify-ok" : "verify-err");
  els.verifyResult.replaceChildren();

  const title = document.createElement("div");
  const strong = document.createElement("strong");
  strong.textContent = (res.valid ? "✓ " : "✗ ") + (res.message || "");
  title.appendChild(strong);
  els.verifyResult.appendChild(title);

  if (res.detail) {
    const d = res.detail;
    const grid = document.createElement("div");
    grid.className = "verify-detail-grid";
    const pairs = [
      ["客户名称", d.customer || "未填写"],
      ["绑定机器码", d.machine_id],
      ["套餐版本", d.plan_name + " (" + d.plan + ")"],
      ["配额权限", d.max_shops + " 店 / " + d.max_users + " 账号 / " + (d.allow_lan ? "允许局域网" : "仅本机")],
      ["签发时间", d.issued_at_str],
      ["到期时间", d.expire_at_str + (d.days_remaining < 9999 ? "（剩余 " + d.days_remaining + " 天）" : "")],
    ];
    pairs.forEach(([k, v]) => {
      const box = document.createElement("div");
      const label = document.createElement("span");
      label.className = "meta-k";
      label.textContent = k;
      const val = document.createElement("span");
      val.textContent = String(v);
      box.appendChild(label);
      box.appendChild(val);
      grid.appendChild(box);
    });
    els.verifyResult.appendChild(grid);
  }
}

async function loadHistory() {
  const params = new URLSearchParams();
  const q = els.searchInput.value.trim();
  const plan = els.planFilter.value.trim();
  if (q) params.set("q", q);
  if (plan) params.set("plan", plan);
  params.set("page_size", "50");

  try {
    const resp = await apiFetch("/api/history?" + params.toString(), { method: "GET" });
    const data = await resp.json();

    if (data.stats) {
      els.statTotal.textContent = String(data.stats.total_issued || 0);
      els.statMachines.textContent = String(data.stats.unique_machines || 0);
      els.statLifetime.textContent = String(data.stats.lifetime_count || 0);
    }

    els.historyTbody.replaceChildren();
    if (!data.items || data.items.length === 0) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 7;
      td.className = "table-empty";
      td.textContent = "暂无发卡记录";
      tr.appendChild(td);
      els.historyTbody.appendChild(tr);
      return;
    }

    data.items.forEach((item) => {
      const tr = document.createElement("tr");

      const tdTime = document.createElement("td");
      tdTime.textContent = item.create_time;
      tr.appendChild(tdTime);

      const tdCustomer = document.createElement("td");
      tdCustomer.textContent = item.customer || "-";
      tr.appendChild(tdCustomer);

      const tdMachine = document.createElement("td");
      tdMachine.className = "mono";
      tdMachine.textContent = item.machine_id;
      tr.appendChild(tdMachine);

      const tdPlan = document.createElement("td");
      tdPlan.textContent =
        item.plan_name +
        " (" +
        item.max_shops +
        "店/" +
        item.max_users +
        "号" +
        (item.allow_lan ? "/LAN" : "") +
        ")";
      tr.appendChild(tdPlan);

      const tdExpire = document.createElement("td");
      if (item.days <= 0) {
        const badge = document.createElement("span");
        badge.className = "badge-life";
        badge.textContent = "永久买断";
        tdExpire.appendChild(badge);
      } else {
        const span = document.createElement("span");
        span.textContent = item.days + "天 · " + item.expire_at_str;
        tdExpire.appendChild(span);
        if (item.is_expired) {
          const ex = document.createElement("span");
          ex.className = "badge-expired";
          ex.textContent = "已过期";
          tdExpire.appendChild(ex);
        }
      }
      tr.appendChild(tdExpire);

      const tdRemark = document.createElement("td");
      tdRemark.textContent = item.remark || "-";
      tr.appendChild(tdRemark);

      const tdOps = document.createElement("td");
      tdOps.className = "col-actions";

      const bCopy = document.createElement("button");
      bCopy.type = "button";
      bCopy.className = "btn-link";
      bCopy.textContent = "复制码";
      bCopy.addEventListener("click", () => copyText(item.token, "已复制该条激活码"));

      const bMsg = document.createElement("button");
      bMsg.type = "button";
      bMsg.className = "btn-link";
      bMsg.textContent = "话术";
      bMsg.addEventListener("click", () => copyText(buildCustomerMessage(item), "已复制客户交付话术"));

      const bLic = document.createElement("button");
      bLic.type = "button";
      bLic.className = "btn-link";
      bLic.textContent = ".lic";
      bLic.addEventListener("click", () => downloadLic(item.token, item.customer, item.plan));

      const bDel = document.createElement("button");
      bDel.type = "button";
      bDel.className = "btn-link btn-link-danger";
      bDel.textContent = "作废";
      bDel.addEventListener("click", () => openInvalidateModal(item));

      tdOps.appendChild(bCopy);
      tdOps.appendChild(bMsg);
      tdOps.appendChild(bLic);
      tdOps.appendChild(bDel);
      tr.appendChild(tdOps);

      els.historyTbody.appendChild(tr);
    });
  } catch (err) {
    showToast(err.message || "加载发卡台账失败", "err");
  }
}

function openInvalidateModal(item) {
  state.pendingInvalidateId = item.id;
  els.confirmModalDesc.textContent =
    "确定要将客户「" +
    (item.customer || item.machine_id) +
    "」的这条发卡记录标记为作废归档吗？（仅作废本地台账显示，不会物理删除记录）";
  els.confirmModal.classList.remove("hidden");
}

function closeInvalidateModal() {
  state.pendingInvalidateId = null;
  els.confirmModal.classList.add("hidden");
}

async function bootstrap() {
  try {
    const resp = await apiFetch("/api/bootstrap", { method: "GET" });
    const data = await resp.json();
    state.csrfToken = data.csrf_token || "";
    state.plans = data.plans || [];

    if (data.key_ready && data.pub_matches) {
      els.keyStatusBadge.textContent = "Ed25519 私钥就绪";
      els.keyStatusBadge.className = "pill pill-ok";
    } else if (data.key_ready) {
      els.keyStatusBadge.textContent = "警告：公私钥文件不一致";
      els.keyStatusBadge.className = "pill pill-err";
    } else {
      els.keyStatusBadge.textContent = data.key_error || "私钥未就绪";
      els.keyStatusBadge.className = "pill pill-err";
      els.btnGenerate.disabled = true;
    }
    els.keyFingerprintBadge.textContent = "公钥指纹: " + (data.key_fingerprint || "-");

    renderPlanCards();
    selectPlan("PRO");
    await loadHistory();
  } catch (err) {
    els.keyStatusBadge.textContent = "初始化失败";
    els.keyStatusBadge.className = "pill pill-err";
    showToast(err.message || "初始化失败", "err");
  }
}

els.btnWildcard.addEventListener("click", () => {
  els.machineInput.value = "*";
  showToast("已填入通用机器码 *（仅建议内部测试使用）", "ok");
});

els.lanCheck.addEventListener("change", updateLanLabel);

els.daysQuickRow.addEventListener("click", (e) => {
  const btn = e.target.closest(".chip");
  if (!btn) return;
  const d = Number(btn.dataset.days);
  els.daysInput.value = String(d);
  syncDaysChips(d);
});

els.daysInput.addEventListener("input", () => {
  syncDaysChips(els.daysInput.value);
});

els.btnReset.addEventListener("click", () => {
  els.issueForm.reset();
  selectPlan("PRO");
  els.machineInput.focus();
});

els.issueForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const machineId = els.machineInput.value.trim().toUpperCase();
  if (!machineId) {
    showToast("请先输入客户硬件机器码", "err");
    els.machineInput.focus();
    return;
  }

  els.btnGenerate.disabled = true;
  els.btnGenerate.textContent = "正在签名...";
  try {
    const resp = await apiFetch("/api/issue", {
      method: "POST",
      body: JSON.stringify({
        machine_id: machineId,
        allow_custom_machine: els.customMachineCheck.checked,
        plan: state.selectedPlan,
        days: Number(els.daysInput.value || 0),
        max_shops: Number(els.shopsInput.value || 0),
        max_users: Number(els.usersInput.value || 0),
        allow_lan: els.lanCheck.checked,
        customer: els.customerInput.value.trim(),
        remark: els.remarkInput.value.trim(),
      }),
    });
    const data = await resp.json();
    showIssuedResult(data);
    showToast("正版激活码签发成功", "ok");
    await loadHistory();
  } catch (err) {
    showToast(err.message || "签发失败", "err");
  } finally {
    els.btnGenerate.disabled = false;
    els.btnGenerate.textContent = "立即签发激活码";
  }
});

els.btnCopyToken.addEventListener("click", () => {
  if (!state.lastIssued) return;
  copyText(state.lastIssued.token, "已复制完整激活码");
});

els.btnCopyMessage.addEventListener("click", () => {
  if (!state.lastIssued) return;
  copyText(buildCustomerMessage(state.lastIssued), "已复制客户交付话术");
});

els.btnDownloadLic.addEventListener("click", () => {
  if (!state.lastIssued) return;
  downloadLic(state.lastIssued.token, state.lastIssued.customer, state.lastIssued.plan);
});

els.btnVerify.addEventListener("click", async () => {
  const token = els.verifyInput.value.trim();
  if (!token) {
    showToast("请粘贴需要校验的激活码", "err");
    return;
  }
  try {
    const resp = await apiFetch("/api/verify", {
      method: "POST",
      body: JSON.stringify({ token }),
    });
    const data = await resp.json();
    renderVerifyResult(data);
  } catch (err) {
    showToast(err.message || "验签失败", "err");
  }
});

els.btnVerifyClear.addEventListener("click", () => {
  els.verifyInput.value = "";
  els.verifyResult.classList.add("hidden");
  els.verifyResult.replaceChildren();
});

let searchTimer = null;
els.searchInput.addEventListener("input", () => {
  if (searchTimer) clearTimeout(searchTimer);
  searchTimer = setTimeout(loadHistory, 250);
});

els.planFilter.addEventListener("change", loadHistory);
els.btnRefreshHistory.addEventListener("click", loadHistory);

els.btnConfirmCancel.addEventListener("click", closeInvalidateModal);
els.confirmModal.addEventListener("click", (e) => {
  if (e.target === els.confirmModal) closeInvalidateModal();
});

els.btnConfirmOk.addEventListener("click", async () => {
  const id = state.pendingInvalidateId;
  if (!id) return;
  try {
    await apiFetch("/api/history/invalidate", {
      method: "POST",
      body: JSON.stringify({ id }),
    });
    closeInvalidateModal();
    showToast("已作废该条发卡台账记录", "ok");
    await loadHistory();
  } catch (err) {
    showToast(err.message || "作废失败", "err");
  }
});

bootstrap();
