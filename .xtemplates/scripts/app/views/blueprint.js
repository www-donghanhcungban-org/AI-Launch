// F-004 Tiến độ blueprint (SPEC-app §4): tiến độ tổng và theo module, mục MUST/SHOULD chưa đạt lọc ở máy chủ, lệnh
// kiểm để chép.
function bar(h, done, total, label) {
  return h("div", { class: "meter" }, h("span", null, label + ": " + done + "/" + total),
    h("progress", { max: String(total || 1), value: String(done), "aria-label": label }));
}

function notes(h, title, lines, role) {
  return lines.length ? h("div", { class: role ? "state error" : "state", role }, h("p", null, title), h("ul", null, lines.map((x) => h("li", null, x)))) : null;
}

export async function render(main, { api, h, fill, loading, empty, error }) {
  const body = h("div", null);
  fill(main, h("h1", null, "Tiến độ blueprint"), body);

  // Bộ lọc đứng yên (không mất focus); mỗi lần đổi hỏi lại máy chủ, chỉ vẽ lại phần kết quả.
  function openList(first) {
    const level = h("select", { id: "bp-level" },
      ["MUST", "SHOULD"].map((v) => h("option", { value: v, selected: v === first.level }, v)));
    const filter = h("input", {
      type: "search", id: "bp-filter", maxlength: "200", placeholder: "ID, module, chữ",
    });
    const form = h("form", { class: "toolbar", role: "search", "aria-label": "Lọc mục chưa đạt" },
      h("label", { for: "bp-level" }, "Mức ", level), h("label", { for: "bp-filter" }, "Lọc ", filter));
    const count = h("p", { id: "bp-count", role: "status" });
    const results = h("div", { id: "bp-results" });
    let turn = 0; // chỉ phản hồi của lượt mới nhất được vẽ
    let timer = null;

    function draw(d) {
      const items = d.items || []; // dự án vừa mất BLUEPRINT.md: phản hồi rỗng
      const all = d.q ? " (lọc từ " + d.open_total + " mục mở)" : "";
      const more = d.truncated ? " Gõ thêm vào ô lọc để thấy phần còn lại." : "";
      count.textContent = "Đang hiện " + items.length + "/" + d.matched + " mục " + d.level + " chưa đạt" + all + "." + more;
      if (!items.length) {
        empty(results, d.open_total ? "Không có mục khớp bộ lọc." : "Không còn " + d.level + " mở.");
        return;
      }
      fill(results, h("ul", { class: "items" },
        items.map((it) => h("li", null, h("strong", null, it.id), " · " + it.module + " — " + it.text))));
    }

    async function search() {
      clearTimeout(timer);
      const mine = ++turn;
      count.textContent = "";
      loading(results);
      try {
        const d = await api("/api/blueprint?" + new URLSearchParams({ level: level.value, q: filter.value }));
        if (mine === turn) draw(d);
      } catch (e) {
        if (mine === turn) error(results, e, search);
      }
    }

    filter.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(search, 250);
    });
    level.addEventListener("change", search);
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      search();
    });
    draw(first);
    return [form, count, results];
  }

  async function load() {
    loading(body);
    try {
      const d = await api("/api/blueprint");
      if (!d.path) {
        empty(body, "Chưa có BLUEPRINT.md — ghép ở màn Ghép blueprint.");
        body.append(h("p", null, h("a", { href: "#/compose" }, "Sang màn Ghép blueprint")));
        return;
      }
      // Cộng theo module, không lấy `levels`: ở đó miễn trừ không hợp lệ vẫn nằm trong `waived`.
      const sum = (key) => d.modules.reduce((n, x) => n + x[key], 0);
      fill(body,
        h("p", { class: "muted" }, d.path),
        bar(h, sum("must_done"), sum("must_total"), "MUST đã giải quyết"),
        bar(h, sum("should_done"), sum("should_total"), "SHOULD đã giải quyết"),
        h("p", null, "Kiểm: ", h("code", null, d.check_cmd)),
        notes(h, "Dòng lỗi:", d.bad_lines, "alert"),
        notes(h, "Miễn trừ không hợp lệ, tính là chưa đạt:", d.bad_waivers, "alert"),
        notes(h, "Miễn trừ cần bổ sung (chỉ cảnh báo):", d.waiver_warnings, null),
        h("h2", null, "Theo module"),
        h("div", { class: "table-wrap" }, h("table", null,
          h("thead", null, h("tr", null, h("th", null, "Module"), h("th", null, "MUST"), h("th", null, "SHOULD"))),
          h("tbody", null, d.modules.map((x) => h("tr", null, h("td", null, x.module),
            h("td", { class: "num" }, x.must_done + "/" + x.must_total), h("td", { class: "num" }, x.should_done + "/" + x.should_total)))))),
        h("h2", null, "Mục chưa đạt"),
        ...openList(d),
      );
    } catch (e) {
      if (e.status === 404) {
        empty(body, "Chưa có BLUEPRINT.md — ghép ở màn Ghép blueprint.");
        body.append(h("p", null, h("a", { href: "#/compose" }, "Sang màn Ghép blueprint")));
        return;
      }
      error(body, e, load);
    }
  }
  await load();
}
