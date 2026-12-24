// X-Templates app: router hash + helper DOM. Chỉ createElement/textContent (không HTML động, CSP không inline).
const TOKEN_KEY = "xt-token";
const ROUTES = {
  "": ["overview", "Tổng quan"],
  catalog: ["catalog", "Thư viện yêu cầu"],
  compose: ["compose", "Ghép blueprint"],
  blueprint: ["blueprint", "Tiến độ blueprint"],
  plan: ["plan", "Kế hoạch"],
  loop: ["loop", "Vòng tự động"],
  pr: ["pr", "PR"],
  registry: ["registry", "Registry sản phẩm"],
};

// Con vẽ được: bỏ null/undefined/false; chữ và số thì `append`/`replaceChildren` tự tạo nút chữ.
function shown(children) {
  return children.flat().filter((c) => c !== null && c !== undefined && c !== false);
}

// Đường duy nhất thay nội dung một phần tử: `replaceChildren` của DOM in `null` thành chữ "null".
export function fill(el, ...children) {
  el.replaceChildren(...shown(children));
}

export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    const k = String(key).toLowerCase();
    if (k.startsWith("on") || k.startsWith("style")) {
      throw new Error("thuộc tính không được phép: " + key);
    }
    if (value === false || value === null || value === undefined) continue;
    el.setAttribute(key, value === true ? "" : String(value));
  }
  el.append(...shown(children));
  return el;
}

export function captureToken() {
  const m = /(?:^#|&)t=([^&]+)/.exec(location.hash);
  if (m) {
    sessionStorage.setItem(TOKEN_KEY, decodeURIComponent(m[1]));
    history.replaceState(null, "", location.pathname);
  }
  return sessionStorage.getItem(TOKEN_KEY);
}

export async function api(path, opts = {}) {
  const token = sessionStorage.getItem(TOKEN_KEY) || "";
  const headers = { ...(opts.headers || {}), "X-XT-Token": token };
  const init = { ...opts, headers };
  if (opts.body !== undefined && typeof opts.body !== "string") {
    init.body = JSON.stringify(opts.body);
    headers["Content-Type"] = "application/json";
  }
  let res;
  try {
    res = await fetch(path, init);
  } catch {
    throw Object.assign(new Error("không kết nối được máy chủ"), { status: 0, error: "không kết nối được máy chủ" });
  }
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    const msg = (data && data.error) || "lỗi " + res.status;
    throw Object.assign(new Error(msg), { status: res.status, error: msg, data });
  }
  return data;
}

export function loading(el, msg = "Đang tải…") {
  // Trong vùng `aria-live` (xem trước compose) thì không thêm `role=status`: live lồng nhau bị đọc hai lần.
  fill(el, h("p", { class: "state loading", role: el.closest("[aria-live]") ? null : "status" }, msg));
}

export function empty(el, msg) {
  fill(el, h("p", { class: "state empty" }, msg));
}

export function error(el, err, retry) {
  const msg = (err && (err.error || err.message)) || "lỗi không rõ";
  const box = h("div", { class: "state error", role: "alert" }, h("p", null, "Lỗi: " + msg));
  if (typeof retry === "function") {
    box.append(h("button", { type: "button" }, "Thử lại"));
    box.lastChild.addEventListener("click", retry);
  }
  fill(el, box);
}

function routeName() {
  const m = /^#\/([\w-]*)/.exec(location.hash);
  return m ? m[1] : "";
}

// `moveFocus`: chuyển màn do người dùng (hashchange, nút Thử lại) → focus vào main; lần tải đầu thì không, để điểm Tab
// đầu tiên vẫn là link "Bỏ qua tới nội dung" (WCAG 2.4.1/2.4.3, E2E tests_e2e).
let turn = 0; // lượt chuyển màn mới nhất; lượt cũ về muộn thì thoát
async function route(moveFocus = true) {
  const mine = ++turn;
  const main = document.getElementById("main");
  const status = document.getElementById("status");
  const name = routeName();
  const entry = ROUTES[name];
  status.textContent = ""; // xoá trước: trùng chữ vẫn là thay đổi mới cho trình đọc màn hình
  for (const a of document.querySelectorAll("nav a")) {
    const target = a.getAttribute("href").replace(/^#\//, "");
    if (entry && target === name) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  if (!sessionStorage.getItem(TOKEN_KEY)) {
    fill(main, h("p", { class: "state error", role: "alert" }, "Mở lại bằng URL in ở terminal."));
    return;
  }
  if (!entry) {
    document.title = "Không tìm thấy — X-Templates";
    empty(main, "Không có màn này.");
    return;
  }
  document.title = entry[1] + " — X-Templates";
  loading(main);
  try {
    const view = await import("./views/" + entry[0] + ".js");
    if (mine !== turn) return;
    fill(main);
    await view.render(main, { api, h, fill, loading, empty, error });
    if (mine !== turn) return;
    status.textContent = "Đã mở màn " + entry[1];
  } catch (e) {
    if (mine !== turn) return;
    error(main, e, route);
  }
  if (moveFocus) main.focus();
}

captureToken();
window.addEventListener("hashchange", () => {
  if (location.hash.startsWith("#/")) route(true); // `#main` (bỏ qua tới nội dung) không phải màn
});
if (!location.hash) history.replaceState(null, "", location.pathname + "#/");
route(false);
