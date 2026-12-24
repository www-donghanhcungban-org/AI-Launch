// F-003 Ghép blueprint (SPEC-app §4): form mở bằng cấu hình của dự án → xem trước; tải .md; ghi BLUEPRINT.md có xác nhận.
// Sắp mất trạng thái (409): liệt kê ID và lý do, chỉ ghi khi người dùng xác nhận đúng danh sách đó.
const DEFAULTS = { industry: [], add: [], feature: [], include_may: false, layout: "split", scale: "S" };
const LAYOUTS = [["split", "Hai tệp: BLUEPRINT.md và backlog"], ["single", "Một tệp (--full)"]];

// Giá trị của dự án không có trong danh sách của khung (vd mẫu `--add`, ngành đã bỏ) vẫn thành một lựa chọn: không im
// lặng rơi mất.
function choices(h, values, chosen) {
  const known = values.map((v) => (typeof v === "string" ? { slug: v } : v));
  const extra = chosen.filter((c) => !known.some((v) => v.slug === c)).map((c) => ({ slug: c }));
  return [...known, ...extra].map((v) =>
    h("option", { value: v.slug, selected: chosen.includes(v.slug) }, v.title ? v.title + " (" + v.slug + ")" : v.slug));
}

function multi(h, id, label, values, chosen) {
  const sel = h("select", { id, multiple: true, size: "5" }, choices(h, values, chosen));
  return [h("label", { for: id }, label), sel];
}

function single(h, id, label, values, chosen) {
  const sel = h("select", { id }, choices(h, values, chosen ? [chosen] : []));
  return [h("label", { for: id }, label), sel];
}

// Thứ tự của dự án đứng trước (ghép lại ra đúng thứ tự cũ), lựa chọn mới theo sau.
function picked(sel, before) {
  const now = Array.from(sel.selectedOptions).map((o) => o.value);
  return [...before.filter((v) => now.includes(v)), ...now.filter((v) => !before.includes(v))];
}

function intro(h, opts) {
  if (opts.current_error) {
    return h("p", { class: "state error", role: "alert" },
      "Không đọc được cấu hình của BLUEPRINT.md: " + opts.current_error + ". Form đang dùng giá trị mặc định, không phải của dự án.");
  }
  return h("p", null, opts.current ? "Form đang dùng cấu hình của BLUEPRINT.md." : "Dự án chưa có BLUEPRINT.md. Form dùng giá trị mặc định.");
}

export async function render(main, { api, h, fill, loading, empty, error }) {
  const form = h("form", { class: "compose" });
  const preview = h("section", { "aria-live": "polite" });
  fill(main, h("h1", null, "Ghép blueprint"), form, preview);
  let opts;
  try {
    opts = await api("/api/compose/options");
  } catch (e) {
    return error(form, e, () => render(main, { api, h, fill, loading, empty, error }));
  }
  const cur = { ...DEFAULTS, ...opts.current };
  const [profL, profile] = single(h, "cp-profile", "Hồ sơ", opts.profiles, cur.profile);
  const [scaleL, scale] = single(h, "cp-scale", "Quy mô", opts.scales, cur.scale);
  const [indL, ind] = multi(h, "cp-industry", "Ngành (chọn nhiều)", opts.industries, cur.industry);
  const [addL, add] = multi(h, "cp-add", "Module thêm", opts.modules, cur.add);
  const [featL, feat] = multi(h, "cp-feature", "Fact (--feature)", opts.features, cur.feature);
  const may = h("input", { id: "cp-may", type: "checkbox", checked: cur.include_may });
  const layout = h("select", { id: "cp-layout" }, LAYOUTS.map(([v, t]) => h("option", { value: v, selected: v === cur.layout }, t)));
  const run = h("button", { type: "submit" }, "Xem trước");
  fill(form,
    intro(h, opts), profL, profile, scaleL, scale, indL, ind, addL, add, featL, feat,
    h("label", { for: "cp-may" }, may, " Gồm mục MAY (--include-may)"),
    h("label", { for: "cp-layout" }, "Số tệp"), layout, run);

  function params() {
    return {
      profile: profile.value, scale: scale.value, industry: picked(ind, cur.industry), add: picked(add, cur.add),
      feature: picked(feat, cur.feature), include_may: may.checked, layout: layout.value,
    };
  }

  function query(p) {
    const u = new URLSearchParams({ profile: p.profile, scale: p.scale, include_may: p.include_may, layout: p.layout });
    for (const k of ["industry", "add", "feature"]) for (const v of p[k]) u.append(k, v);
    return u.toString();
  }

  // Khung xác nhận cho một phản hồi 409. `confirm` rỗng: máy chủ không biết đã mất gì → không có nút ghi.
  function conflict(p, btn, out, data, changed) {
    const n = data.removed.length;
    const title = h("h2", { id: "cp-drop-title", tabindex: "-1" },
      data.confirm ? "Ghi sẽ mất trạng thái của " + n + " mục" : "Không ghi được: không biết đủ thứ sẽ mất");
    const reasons = data.losses.flatMap((loss, i) => [
      h("p", null, loss.why + (loss.ids.length ? " (" + loss.ids.length + " mục)" : "")),
      loss.ids.length
        ? h("ul", { class: "drop", tabindex: "0", "aria-label": "Mục sắp mất, nhóm " + (i + 1) }, loss.ids.map((id) => h("li", null, h("code", null, id))))
        : null,
    ]);
    const cancel = h("button", { type: "button" }, data.confirm ? "Huỷ, không ghi" : "Đóng");
    cancel.addEventListener("click", () => {
      fill(out, h("p", { role: "status" }, "Chưa ghi gì."));
      btn.focus();
    });
    const box = h("div", { class: "state error", role: "group", "aria-labelledby": "cp-drop-title" },
      title, h("p", null, (changed ? "Danh sách đã đổi, hãy xem lại. " : "") + "Chưa ghi gì."), reasons);
    if (data.confirm) {
      const agree = h("input", { id: "cp-drop-agree", type: "checkbox" });
      const go = h("button", { type: "button", disabled: true }, "Ghi và bỏ " + n + " mục");
      agree.addEventListener("change", () => { go.disabled = !agree.checked; });
      go.addEventListener("click", () => send(p, btn, out, data.confirm));
      box.append(h("label", { for: "cp-drop-agree" }, agree, " Tôi đã xem danh sách và chấp nhận mất " + n + " mục này."), go, " ", cancel);
    } else {
      box.append(h("p", null, "Khôi phục tệp bị thiếu hoặc sửa dòng lỗi (xem git), rồi ghi lại."), cancel);
    }
    fill(out, box);
    title.focus();
  }

  async function send(p, btn, out, confirm) {
    btn.disabled = true;
    loading(out, "Đang ghi…");
    try {
      const body = { ...p, out: "BLUEPRINT.md", ...(confirm ? { confirm } : {}) };
      const r = await api("/api/blueprint", { method: "POST", body });
      const done = h("p", { role: "status", tabindex: "-1" },
        "Đã ghi " + r.written.join(", ") + " — giữ " + r.kept + " mục, đặt lại " + r.stale + ", mất ghi chú " + r.dropped +
        ", bỏ " + r.removed.length + (r.removed.length ? ": " + r.removed.join(", ") : "") + ".");
      fill(out, done);
      done.focus();
    } catch (e) {
      if (e.status === 409 && e.data && e.data.losses) conflict(p, btn, out, e.data, Boolean(confirm));
      else error(out, e, () => send(p, btn, out, confirm));
    } finally {
      btn.disabled = false;
    }
  }

  async function show() {
    const p = params();
    loading(preview);
    try {
      const d = await api("/api/compose?" + query(p));
      const blob = URL.createObjectURL(new Blob([d.markdown], { type: "text/markdown" }));
      const save = h("button", { type: "button" }, "Ghi BLUEPRINT.md");
      const out = h("div", null);
      save.addEventListener("click", () => {
        if (window.confirm("Ghi BLUEPRINT.md trong dự án? Tick đã có được giữ theo ID.")) send(p, save, out);
      });
      fill(preview,
        h("p", null, "MUST " + d.counts.MUST + " · SHOULD " + d.counts.SHOULD + " · MAY " + d.counts.MAY + (d.truncated ? " · xem trước bị cắt ở 512 KB" : "")),
        h("p", null, h("a", { href: blob, download: "BLUEPRINT.md" }, "Tải .md"), " · ", save),
        out,
        h("p", null, "Lệnh tương đương, chạy ở gốc dự án (bash): ", h("code", { class: "cmd" }, d.command)),
        // Vùng cuộn được phải nhận focus bàn phím (axe scrollable-region-focusable, WCAG 2.1.1) — có tên vùng.
        h("pre", { class: "md", tabindex: "0", role: "region", "aria-label": "Xem trước BLUEPRINT.md" }, d.markdown),
      );
    } catch (e) {
      error(preview, e, show);
    }
  }

  form.addEventListener("submit", (ev) => { ev.preventDefault(); show(); });
  empty(preview, "Chọn hồ sơ và quy mô rồi bấm Xem trước.");
}
