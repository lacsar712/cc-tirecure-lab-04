/* 轮胎硫化台 · 硫变仪读点 */
(function () {
  const api = "/api/rheos";
  const title = "硫变仪读点";
  async function refresh() {
    const rows = await TC.get(api);
    TC.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await TC.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }
  function bind() {
    TC.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => TC.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await TC.post(api, body);
        TC.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) { TC.flash(ex, true); }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await TC.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        TC.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { TC.flash(ex, true); }
    };
    const rd = (id) => document.getElementById(id).value.trim();
    const out = () => document.getElementById("tc04-out");
    const payload = () => ({
      curve_no: rd("tc04-curve"),
      batch_no: rd("tc04-batch"),
      rheo_no: rd("tc04-rheo"),
      tc90_s: rd("tc04-tc90"),
    });
    const btnDirect = document.getElementById("btn-tc04-direct");
    if (btnDirect) btnDirect.onclick = async () => {
      try {
        const r = await TC.post("/api/tc04/direct", payload());
        out().textContent = JSON.stringify(r, null, 2);
        TC.flash("甲侧已落主行与边", false);
        await refresh();
      } catch (ex) { TC.flash(ex, true); out().textContent = String(ex.message || ex); }
    };
    const btnShadow = document.getElementById("btn-tc04-shadow");
    if (btnShadow) btnShadow.onclick = async () => {
      try {
        const r = await TC.post("/api/tc04/shadow", payload());
        out().textContent = JSON.stringify(r, null, 2);
        TC.flash("乙侧未闭意图已入旁路账册", false);
      } catch (ex) { TC.flash(ex, true); out().textContent = String(ex.message || ex); }
    };
    const btnPromote = document.getElementById("btn-tc04-promote");
    if (btnPromote) btnPromote.onclick = async () => {
      try {
        const r = await TC.post("/api/tc04/promote", { curve_no: rd("tc04-curve") });
        out().textContent = JSON.stringify(r, null, 2);
        TC.flash("未闭意图已升正", false);
        await refresh();
      } catch (ex) { TC.flash(ex, true); out().textContent = String(ex.message || ex); }
    };
    const btnAudit = document.getElementById("btn-audit");
    if (btnAudit) btnAudit.onclick = async () => {
      try {
        const ref = rd("tc04-batch") || document.getElementById("cross-ref").value.trim();
        const audit = await TC.get("/api/tc04/audit?ref=" + encodeURIComponent(ref));
        TC.renderAudit(document.getElementById("audit-box"), audit);
      } catch (ex) { TC.flash(ex, true); }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try { await TC.boot(title); await refresh(); }
      catch (e) { TC.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
