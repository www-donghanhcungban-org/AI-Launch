# PROGRESS.md — AI-Launch

> Giai đoạn hiện tại: đã cài công cụ quy trình, đang nâng X-Templates 3.48.0 lên 3.50.0 · Cập nhật: 2026-12-24

## Đang làm
- Nâng công cụ quy trình (nhánh `chore/xtemplates-3.50.0`), chờ chủ dự án duyệt.

## Tiếp theo
1. Chạy `/blueprint` để chọn yêu cầu theo hồ sơ và quy mô dự án.
2. Lập `docs/autopilot/PLAN.md` cho việc kế tiếp.

## Quyết định
- 2026-12-23 Dùng chính sách `safe`: người merge mọi PR; đổi ở `xt.yaml` khi muốn máy merge.

## Bàn giao phiên
- Đã cài 3.48.0 (PR #1, commit `ac0444f`). Muốn lùi bản 3.50.0 thì `git revert` commit nâng, không cài lại bản cũ.
- Máy phát triển cần CPython 3.13 trở lên với tên `python3` trong PATH; thiếu thì hook chặn lệnh thay vì cho qua.
