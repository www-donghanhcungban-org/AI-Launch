---
title: Gói web-api-ts — API nhiều tenant trên Node 24 + Postgres
kind: index
updated: 2026-12-24
---

# Gói `web-api-ts`

> Stack lấy từ dự án đích hotel-manager (`www-donghanhcungban-org/hotel-manager@30492c9`, đọc 2026-11-05): Node 24, pnpm,
> TypeScript, `pg` + `kysely`, `vitest`, `biome` và PostgreSQL. Giao diện ghi chú cho phép đăng nhập, ghi và xem lại theo tenant.
> Hạn hỗ trợ nằm ở `support_until` trong `pack.json`.

Phiên bản pnpm và các gói npm nằm trong `starter/package.json` ở cây nguồn của gói. Sau khi cài starter, xem
`package.json` ở gốc dự án. Image PostgreSQL của CI nghiệm thu được ghim theo digest trong
`managed/.github/workflows/pack-acceptance.yml` ở cây nguồn và `.github/workflows/pack-acceptance.yml` khi dự án nhận workflow.

## Có gì (starter)

| Phần | File | Bảo đảm (test) |
|---|---|---|
| Cô lập tenant | `src/db.ts` `withTenant`, migration `0001`–`0003`, `0006` | vai trò `app_rw` + `SET LOCAL app.tenant_id`; RLS `ENABLE` + `FORCE`; thiếu ngữ cảnh → lỗi (`slice.test.ts`) |
| Tài khoản DB | `src/roles.ts`, migration `0007` | ứng dụng nối bằng tài khoản riêng: không superuser, không `BYPASSRLS`, không sở hữu bảng, chỉ đủ quyền cho luồng đăng nhập; quên `withTenant` → bị từ chối quyền; server không khởi động khi `DATABASE_URL` là tài khoản quản trị, và không phục vụ `/v1` khi chưa kiểm được tài khoản; `src/roles.ts` khoá database để tài khoản của dự án khác trên cùng cụm không nối vào được (`roles.test.ts`) |
| Đăng nhập | `src/auth.ts` | scrypt N=2^17 r=8 p=1 (tham số ghi trong hash — tăng cost không phá hash cũ), token 32 byte chỉ lưu sha256, sai mật khẩu và email không tồn tại trả giống nhau; tối đa `LOGIN_CONCURRENCY` (mặc định 2) lần chạy scrypt cùng lúc, đầy → 503 `busy` + `retry-after`; phiên hết hạn của user dọn khi đăng nhập, `purgeExpiredSessions` dọn theo lịch (`slice.test.ts`) |
| Đăng xuất | `POST /v1/logout` | xoá đúng phiên của token gửi lên, token đó nhận 401 ngay; gọi lại vẫn 200; phiên khác giữ nguyên (`session.test.ts`) |
| Giới hạn đăng nhập | `src/login-limit.ts`, migration `0008` | đếm theo tài khoản trong PostgreSQL nên đúng khi chạy nhiều tiến trình và khi gửi song song; quá số lần → 429 `too_many_attempts` + `retry-after`; email không có tài khoản nhận đúng phản hồi đó và tốn cùng công băm; khoá có hạn và không bị kéo dài; thiết bị đã từng đăng nhập đúng được đếm riêng nên người lạ không khoá được nó (`session.test.ts`) |
| Nhật ký đăng nhập | `src/audit.ts` | mỗi sự kiện một dòng JSON ra stdout; không có email, mật khẩu, token (`session.test.ts`) |
| API | `src/server.ts`, `contract/openapi.json` | phản hồi khớp contract; không đổi không tương thích so với `contract/baseline.json` (`contract.test.ts`); mọi phản hồi có `x-content-type-options: nosniff` |
| Kết nối DB | `src/db.ts` `createDb` | chờ kết nối (mở mới hoặc pool cạn) tối đa `PG_CONNECT_TIMEOUT_MS` (5 s), `statement_timeout` của phiên `PG_STATEMENT_TIMEOUT_MS` (15 s) — DB treo thì request lỗi nhanh (`db.test.ts`) |
| Migration | `src/migrate.ts` (`up`/`down`/`reset`) | lùi hết rồi tiến lại; lùi từng bước; ảnh cũ hơn DB bị từ chối tới khi migration mới được lùi (`slice.test.ts`) |
| Gửi lại ghi chú | `src/server.ts` `createNote`, migration `0006` | một khoá một ghi chú khi gửi lại, gửi đồng thời và ở mức cô lập cao hơn; khoá không dùng chéo người gửi hay tenant (`note-requests.test.ts`) |
| Sao lưu/khôi phục | `pg_dump`/`pg_restore` (hoặc `PG_TOOLS_CONTAINER`) | dữ liệu, đăng nhập, RLS còn đúng sau khôi phục (`restore.test.ts`) |
| Worker | `src/worker.ts` | khoá ý định chống trùng, lease hết hạn → lấy lại, mỗi lần claim một `lease_token` (lần chạy cũ — kể cả cùng workerId — không hoàn tất/reset được lần chạy mới), crash giữa chừng → bản ghi `job_effects` đúng một lần (tác dụng phụ ra ngoài DB là at-least-once — handler phải lũy đẳng phía nhận), chết ở lần thử cuối → `failed` (không kẹt `running`), `reconcile` (`worker.test.ts`) |
| Artifact | `scripts/build.ts` → `dist/app.tgz` + `.sha256` | cùng commit → cùng digest; `release_artifacts` của `xt.yaml` → hàng `artifacts` của `release-check` |

Khi chạy cục bộ, đặt `DATABASE_URL=postgres://…/postgres` rồi chạy `pnpm test`. Khi môi trường đã có
`MIGRATION_DATABASE_URL`, bộ test dùng tài khoản đó và bỏ qua `DATABASE_URL`, vì lúc này `DATABASE_URL` là tài khoản của ứng dụng.
Tài khoản mà bộ test dùng phải là superuser của một PostgreSQL dành riêng cho test, ví dụ `postgres` của container mặc định: mỗi file test tạo cơ sở dữ liệu và tài khoản ứng dụng riêng, còn `test/roles.test.ts` đọc `pg_authid`, cấp vai trò `pg_*` và đổi chủ database. Tài khoản chỉ có `CREATEDB` và `CREATEROLE` làm bộ test đỏ với lỗi 42501. Trên GitHub Actions, dự án mới tự cài Node và pnpm
theo phiên bản đã ghim, cài phụ thuộc theo lockfile và dùng PostgreSQL 17. Nếu dự án chưa cấp biến nào trong hai biến đó,
bộ test tạo container tạm trên loopback rồi xóa khi kết thúc, kể cả khi test đỏ.

## Sửa và thử trong lúc viết mã

Từ repo sản phẩm:

```bash
pnpm install --frozen-lockfile
pnpm db:dev
pnpm dev
```

`pnpm db:dev` chạy PostgreSQL 17 trong Docker, chỉ nghe loopback, rồi chạy migration, tạo tài khoản DB cho ứng dụng và hai tài khoản demo. Chuỗi kết nối và mật khẩu ngẫu nhiên nằm trong `.env` (đã có trong `.gitignore`): `MIGRATION_DATABASE_URL` là tài khoản quản trị, `DATABASE_URL` là tài khoản của ứng dụng. Đăng nhập bằng `owner@example.test` với mật khẩu ở dòng `XT_DEMO_OWNER_PASSWORD`. Chạy lại lệnh thì dùng lại container và dữ liệu cũ. Dừng bằng `docker stop` với tên ở dòng `XT_DEV_DB_CONTAINER`.

Máy đã có PostgreSQL thì đặt `MIGRATION_DATABASE_URL` tới tài khoản quản trị trước khi chạy `pnpm db:dev`: lệnh không dùng Docker, tạo database nếu thiếu, chạy migration rồi ghi `DATABASE_URL` của ứng dụng vào `.env`. Đổi sang máy chủ hay database khác thì dòng đó được ghi lại theo; `DATABASE_URL` bạn tự viết thì lệnh dừng và nêu hai nơi đang lệch nhau. Mật khẩu quản trị không được ghi lại, nên giữ biến đó trong môi trường khi chạy `pnpm migrate`. Tài khoản demo chỉ được tạo cho database `xt_preview` trên máy này. Biến đặt trong môi trường thắng giá trị ở `.env`.

- `pnpm dev` phục vụ cây đang sửa ở <http://127.0.0.1:3000/> (đổi bằng `PORT`). Trước khi mở, lệnh kiểm cổng, kết nối và migration; thiếu gì thì in một câu kèm lệnh sửa rồi thoát. Lưu TypeScript thì Node khởi động lại. Lưu HTML, CSS hoặc JavaScript của giao diện ghi chú rồi tải lại trang để thấy thay đổi.
- `pnpm migrate up` khi có migration mới.
- `GET /healthz` cho biết tiến trình còn chạy. `GET /readyz` trả 200 khi nối được database bằng tài khoản đúng quyền, đổi sang được `app_rw` và đủ migration, ngược lại 503.
- `pnpm test:watch` chạy bộ test lần đầu rồi chạy lại các test chịu ảnh hưởng theo đồ thị import. Dùng `pnpm test:watch test/slice.test.ts` để tập trung vào một file. Khi đổi migration hoặc tài sản đọc từ đĩa, chạy `pnpm test` trước khi trình. Hai lệnh test không đọc `.env`.

Khi trình MVP, dùng bản dev đã đóng gói và nghiệm thu dưới đây.

## Prototype giao diện trước khi có backend

Để duyệt bố cục và luồng trước khi dựng PostgreSQL và API:

```bash
pnpm prototype
```

Mở <http://127.0.0.1:4173/> (đổi cổng bằng `PORT`). Lệnh không cần `DATABASE_URL` và chỉ nghe trên loopback. Trang dùng đúng `index.html`, `app.css`, `app.js` của sản phẩm. Riêng các lời gọi `/v1` được bộ giả lập `prototype/mock-api.js` trả lời ngay trong trình duyệt theo `contract/openapi.json`, nên không có request API nào đi ra mạng. Tài khoản demo điền sẵn ở màn hình đăng nhập. Ghi chú demo lưu trong localStorage của trình duyệt đang mở; nút **Đặt lại demo** trả về dữ liệu mẫu. Không nhập dữ liệu cá nhân hay mật khẩu thật.

Thêm `?scenario=` để xem từng trạng thái:

| Địa chỉ | Trạng thái |
|---|---|
| `/` | hai ghi chú mẫu |
| `/?scenario=empty` | danh sách rỗng |
| `/?scenario=error` | lần tải đầu lỗi, bấm **Tải lại** thì được |
| `/?scenario=slow` | mỗi yêu cầu chậm 1,2 giây để xem trạng thái đang tải |

`pnpm test:prototype` đối chiếu bộ giả lập với hợp đồng và kiểm server prototype mà không cần PostgreSQL; `pnpm test` cũng chạy hai tệp này. `python tests_e2e/pack_prototype.py --evidence THU_MUC_MOI` đi hết luồng bằng Chromium ở 1280 và 390 px, lưu ảnh từng trạng thái cùng `manifest.json` để đính vào bản trình duyệt thiết kế.

Mã giả lập nằm ở `prototype/`, ngoài `src/` và ngoài bản dựng của `scripts/build.ts`, nên bản phát hành không có đường nào bật chế độ này. Khi đổi API, sửa `contract/openapi.json`, bộ giả lập và test trong cùng một thay đổi: `test/prototype.test.ts` đỏ khi hợp đồng có đường mà bộ giả lập chưa biết. Sổ ghi chú là màn hình mẫu; thay màn hình và dữ liệu mẫu theo SPEC của sản phẩm trước khi trình duyệt.

Prototype chỉ chứng minh giao diện và luồng. Xác thực, phân quyền, cô lập tenant, migration và độ bền dữ liệu vẫn nghiệm thu trên bản dev ở mục dưới. Quy trình đầy đủ: [Design-First](../../../06-design-ux/design-first-prototype-workflow.md).

## Chạy thử bản dev

Trong repo sản phẩm mới, dùng Node 24, CPython 3.13 trở lên và Docker Engine cục bộ với Compose v2. Lần đầu dựng ảnh cần mạng. Mỗi dự án có hai tài khoản demo và một volume PostgreSQL riêng. Cổng 4317 trên loopback cần trống.

```bash
node scripts/build.ts
python3 .xtemplates/scripts/xt.py deploy run --env dev --json
node scripts/dev-preview.mjs credentials
```

Mở <http://127.0.0.1:4317/> trên máy chạy Docker. Lấy tài khoản `owner` từ đầu ra lệnh cuối để đăng nhập, tạo ghi chú rồi tải lại trang. Chỉ xem mật khẩu demo ở terminal riêng. Lệnh triển khai thử đăng nhập, ghi/đọc lại ghi chú, kiểm tenant thứ hai nhận 404 và so digest phục vụ với artifact. Bằng chứng được ghi vào `docs/ops/DEPLOYS.json`. Sau khi đổi mã, chạy lại hai lệnh đầu để cập nhật bản dùng thử.

`node scripts/dev-preview.mjs verify` dựng lại artifact trong thư mục tạm, so với receipt và `/healthz`, rồi kiểm trang HTML. `python3 .xtemplates/scripts/xt.py deploy rollback --env dev --json` nạp ảnh ứng dụng đã lưu của lần triển khai trước. Giữ migration tương thích ngược với ảnh cũ vì rollback ứng dụng dùng lại volume dữ liệu; ảnh cũ còn chạy `migrate up` lúc khởi động nên lùi qua một migration mới cần thêm bước ở [mục Lùi](#lùi). `node scripts/dev-preview.mjs stop` dừng dịch vụ và giữ volume. Các bản ảnh dùng để quay lui được lưu cục bộ trong thư mục Git, cùng thông tin truy cập dev.

Để dựng và nghiệm thu bằng Chromium từ gốc repo sản phẩm, chạy `bash tests_e2e/preview.sh`. Kết quả ở `dist/preview-browser.json` sau khi một phiên mới đọc lại ghi chú đã tạo. Workflow `dev-preview` của starter chạy cùng lệnh trên PR và khi chọn **Run workflow**. Mã bài kiểm thuộc dự án. Xem hướng dẫn đổi đường dẫn bằng chứng trong `tests_e2e/README.md` của repo sản phẩm.

## Quét phụ thuộc

Workflow `pack-acceptance` quét `pnpm-lock.yaml` bằng `pnpm audit --audit-level moderate` rồi kiểm ngoại lệ bằng
`pnpm audit:exceptions` trước khi cài phụ thuộc.
Cảnh báo từ mức vừa hoặc lỗi truy cập registry làm job đỏ. Chạy cùng lệnh tại gốc dự án để kiểm tra cục bộ.

Để bật PR cập nhật tự động, kiểm tra phiên bản pnpm của dự án với bảng hỗ trợ của Dependabot. Nếu được hỗ trợ,
thêm một mục `package-ecosystem: npm`, `directory: /` và lịch vào `updates` trong `.github/dependabot.yml`.
Quét registry của workflow chạy độc lập với cấu hình Dependabot.

Ngoại lệ hẹp theo từng GHSA nằm ở `starter/pnpm-workspace.yaml` (`auditConfig.ignoreGhsas`) và phải có dòng cùng id trong
`starter/audit-exceptions.json` (`cve`, lý do, người duyệt, hạn). Hết hạn thì xét lại hoặc bỏ; không hạ `--audit-level`.
`pnpm audit:exceptions` (`scripts/check-audit-exceptions.ts`) đỏ khi ngoại lệ hết hạn, thiếu khoá, hay `ignoreGhsas`/
`ignoreCves` lệch với file ngoại lệ; workflow `pack-acceptance` chạy bước này ngay sau `pnpm audit`, trước khi cài phụ thuộc.
Danh sách bị bỏ qua lấy từ chính pnpm (`pnpm config list --json`, gồm cả `audit.ignore` của pnpm 12) nên dạng viết YAML
nào pnpm áp dụng thì bộ kiểm cũng thấy; pnpm lỗi hay đầu ra không đọc được thì đỏ.
[Xem phiên bản được hỗ trợ](https://docs.github.com/en/code-security/reference/supply-chain-security/supported-ecosystems-and-repositories).

## Ca sai cố ý (`mutants.json`)

`tenant-leak` (policy RLS `true`) · `broken-down` (`down` không xoá bảng) · `contract-runtime` (phản hồi thiếu trường bắt buộc) ·
`contract-static` (contract bỏ trường bắt buộc) · `contract-request-type` (contract đổi kiểu trường request) ·
`retry-lookup` (tra khoá gửi lại sai cột) · `retry-cross-user` (tra khoá gửi lại không lọc người gửi) ·
`logout-keeps-session`, `logout-everywhere` (đăng xuất không huỷ phiên, hoặc huỷ quá tay) · `audit-ref-unkeyed`,
`audit-raw-header` (log dò ngược được, hoặc chép dữ liệu người gửi) · `login-limit-off`, `login-limit-race`,
`login-lock-extends`, `login-limit-reveals-account`, `login-time-reveals-account` (giới hạn không chặn, bị lách, khoá vô
hạn, lộ tài khoản qua phản hồi hoặc thời gian) · `login-device-ignored`, `login-device-forged`,
`login-device-outlives-password` (người lạ khoá được máy quen, tự chế mã để đoán thêm, hoặc dùng mã phát từ trước khi đổi
mật khẩu) · `login-outlives-password` (đăng nhập đang chạy dở mở được phiên bằng mật khẩu vừa bị đổi) · `app-role-bypass-rls`, `app-role-inherits-data`, `start-as-owner`,
`serve-as-owner`, `app-role-takes-owner`, `app-role-of-other-database`, `app-role-lost-grants` (tài khoản ứng dụng thừa quyền;
lệnh tạo tài khoản đổi mật khẩu của tài khoản migration hay của database khác, hoặc báo sẵn sàng khi bản khôi phục đã mất
quyền) · `database-open-to-cluster`, `database-close-cuts-users` (tài khoản của dự án khác trên cùng cụm vẫn nối vào được,
hoặc khoá database cắt luôn tài khoản đang dùng) — mỗi ca phải làm đỏ đúng test ghi ở `expect_fail`.

## Giới hạn đã biết

- Lệnh `up` trong `src/migrate.ts` của starter dùng Kysely để áp dụng mọi migration còn thiếu trong cùng một giao dịch
  PostgreSQL (DB-MIG-006). Cổng từ chối `CREATE INDEX CONCURRENTLY` trong migration và index thường trên bảng có sẵn,
  kể cả `IF NOT EXISTS`. Ngoại lệ đã phát hành là `0005_sessions_expiry` với hai index trên `sessions` (AUD-DATA-011).
  Gói chưa có luồng dựng index ngoài giao dịch. Khi bổ sung luồng đó, kiểm định nghĩa và trạng thái hợp lệ của index trước
  khi tiếp tục migration (AUD-DATA-013).

- `app_runtime` và `app_rw` là vai trò của cả cụm PostgreSQL. Hai dự án hay hai môi trường dùng chung cụm thì mỗi database phải
  khoá quyền nối, xem [Khoá quyền nối](#khoá-quyền-nối): chỉ cần một database chưa khoá là tài khoản của dự án kia đọc được
  `users` ở đó. Mỗi database cần tên tài khoản ứng dụng riêng: `src/roles.ts` ghi
  tên database vào ghi chú của tài khoản và từ chối đổi mật khẩu khi tài khoản đang thuộc database khác còn tồn tại. Muốn chuyển
  hẳn tài khoản sang database mới thì chạy `COMMENT ON ROLE <tài khoản> IS NULL` trước, và thu hồi quyền nối của nó ở database
  cũ (`REVOKE CONNECT ON DATABASE <cũ> FROM <tài khoản>`). Tài khoản tạo tay không có ghi chú nên
  không được bảo vệ. Tài khoản đã mang ghi chú do người khác viết cũng vậy: lệnh giữ nguyên ghi chú đó và in một dòng cảnh báo.
  Muốn được bảo vệ thì chuyển nội dung ghi chú sang chỗ khác, xoá nó bằng câu trên rồi chạy lại `node src/roles.ts`. Bản dev Compose vẫn dùng `postgres` làm tài khoản migration.
- Contract tĩnh: ở repo khung, CI `pack-web-api.yml` (job `contract-baseline`, `tests/pack_baseline.py`) chỉ cho
  `baseline.json` khác nhánh gốc khi PR tăng `VERSION` (AUD-SEC-502); ở dự án đích (starter đã là của dự án) baseline vẫn
  sửa được cùng PR — review xem diff `contract/`. `job_effects.job_id`, `note_requests.user_id` và
  `note_requests.note_id` có FK không kèm tenant (RLS vẫn lọc theo tenant; mã ứng dụng luôn ghi trong `withTenant`).
- Danh sách ghi chú xếp theo `created_at` rồi `id` để thứ tự ổn định, còn index `notes_tenant_created` không chứa `id`.
  Ghi chú tạo từng cái một thì truy vấn vẫn đọc 5 buffer. Một lô 100 000 ghi chú cùng thời điểm tạo trong một tenant thì
  mỗi lần liệt kê đọc cả lô (đo 2026-12-18, PostgreSQL 16: 22,6 ms và 1 317 buffer, so với 0,05 ms khi chỉ xếp theo
  `created_at`). Dự án thêm nhập theo lô cần index `(tenant_id, created_at DESC, id DESC)` dựng ngoài giao dịch.
- Lùi ứng dụng qua ranh một migration mới: ảnh cũ không khởi động khi DB đã áp migration nó không biết. Bản dev chưa có
  lệnh lùi migration trước `deploy rollback`, và `tests_e2e` mới thử rollback giữa hai ảnh cùng bộ migration. Các bước
  tay ở [mục Lùi](#lùi).
- Contract so bằng tập con của OpenAPI (giới hạn ghi ở đầu `contract.test.ts`): không bắt đổi thuộc tính tuỳ chọn,
  `enum`, ràng buộc — cần bộ so chuyên dụng ở CI của dự án.
- Người gửi sai đều đặn, khoảng mười lần mỗi 15 phút, vẫn giữ được một tài khoản ở trạng thái khoá **đối với thiết bị mới**: máy
  chưa từng đăng nhập, trình duyệt ẩn danh, hay đã xoá dữ liệu trang. Nhịp đó thấp hơn mọi giới hạn theo IP dùng được, nên
  giới hạn ở proxy không chặn. Dự án cần đóng nốt khe này thì thêm đường vào không dùng mật khẩu (liên kết qua email, passkey).
  Trình duyệt chỉ nhớ mã của tài khoản đăng nhập gần nhất.
- Giới hạn tính theo thời gian, không theo số lần sai liên tiếp: mặc định tối đa 960 lần đoán mỗi ngày trên một tài khoản, thêm
  chừng đó cho mỗi mã thiết bị bị lộ, tới khi mật khẩu đổi. Mã không có hạn dùng riêng. NIST SP 800-63B-4 và `BE-AUTH-003` đặt trần 100 lần sai liên tiếp; gói chưa đạt phần này
  nên không khai ID đó trong `pack.json`; lý do ở ADR-0186. Mật khẩu đủ dài và MFA là lớp bù.
- Nhật ký chỉ có đăng nhập, khoá và đăng xuất. `SEC-LOG-001` còn đòi sự kiện cho yêu cầu bị từ chối quyền, dữ liệu vào không hợp
  lệ, đổi mật khẩu hay quyền, cấp và thu hồi token, cùng bảng `docs/security/security-events.md`. Dự án bổ sung các phần đó, nên gói
  không khai ID này trong `pack.json`.
- Chưa có giới hạn đăng nhập theo IP (đặt ở proxy, chống một nguồn thử nhiều tài khoản). Chưa có thao tác đăng xuất mọi thiết bị; `purgeExpiredSessions` chưa được lên lịch sẵn;
  không có MFA. Bản Compose chỉ dành cho dev trên loopback. Staging và production cần đích triển khai riêng.

## Đăng xuất, giới hạn đăng nhập và tài khoản DB (ADR-0186)

### Cấu hình

| Biến | Dùng cho | Mặc định |
|---|---|---|
| `DATABASE_URL` | tài khoản của ứng dụng | bắt buộc |
| `MIGRATION_DATABASE_URL` | tài khoản sở hữu bảng, chỉ cho `src/migrate.ts` và `src/roles.ts`; không đưa vào môi trường của server | `src/migrate.ts` dùng `DATABASE_URL` khi thiếu |
| `LOGIN_MAX_ATTEMPTS` | số lần thử của một tài khoản trước khi khoá (3…40) | 10 |
| `LOGIN_LOCK_SECONDS` | thời gian đếm và thời gian khoá, tính bằng giây (260…3600) | 900 |

Hai biến giới hạn được kiểm cùng nhau: cặp nào cho quá 1000 lần đoán mỗi ngày thì server không khởi động.

Triển khai chạy ba lệnh theo thứ tự: `node src/migrate.ts up`, `node src/roles.ts`, rồi mở server chỉ với `DATABASE_URL`. Lệnh giữa
tạo tài khoản ghi trong `DATABASE_URL`, hoặc đặt lại mật khẩu theo URL khi tài khoản đã có, rồi khoá quyền nối vào database. Mật
khẩu cần từ 16 ký tự ASCII. Nền tảng tự quản tài khoản thì bỏ lệnh đó, tạo tài khoản, chạy `GRANT app_runtime TO <tài khoản>` và
hai câu ở mục [Khoá quyền nối](#khoá-quyền-nối). Tài khoản đó không được là chủ
database, chủ bảng hay thành viên của các vai trò `pg_*` đọc ghi toàn bộ dữ liệu hoặc tệp trên máy chủ: server kiểm và từ chối.

### Khoá quyền nối

PostgreSQL mặc định cho mọi tài khoản nối vào mọi database của cụm. Vì `app_runtime` là vai trò của cả cụm, để nguyên thì tài khoản
ứng dụng của dự án bên cạnh đọc được `users`, ghi chú của khách hàng và tự ghi phiên vào database này. `node src/roles.ts` khoá lại:

```sql
GRANT CONNECT ON DATABASE <database> TO <tài khoản ứng dụng>, <tài khoản migration>, pg_monitor, pg_read_all_data;
REVOKE CONNECT ON DATABASE <database> FROM PUBLIC, app_rw, app_runtime;
```

Làm tay thì chạy cả hai câu, theo thứ tự đó. Hai vai trò `pg_*` giữ cho giám sát và sao lưu vẫn nối được. Superuser và chủ database
luôn nối được; đổi chủ database sau khi khoá thì cấp lại cho chủ cũ nếu còn cần. Phiên đang mở không bị ngắt.

Lệnh nêu tên các tài khoản không còn nối được (trừ tài khoản có ghi chú thuộc database khác mà không dùng gì ở đây), và tài khoản được cấp quyền riêng vì ghi chú của nó nói thuộc database này (thường là
tài khoản ứng dụng cũ). Hãy xem danh sách sau: ai tạo được vai trò trên cụm cũng viết được ghi chú đó, và tài khoản của một database cùng
tên đã xoá vẫn mang ghi chú cũ. Không cần thì `REVOKE CONNECT … FROM <tài khoản>` rồi xoá nó.

Lệnh **không khoá**, chỉ in lý do kèm việc cần làm rồi vẫn thoát 0, khi:

| Khi nào | Làm gì |
|---|---|
| Có tài khoản không rõ của ai đang nối, hoặc có quyền riêng trên database hay bảng ở đây | cấp `GRANT CONNECT` cho tài khoản cần dùng rồi chạy lại lệnh; không cái nào cần thì chạy hai câu đã in |
| Tài khoản migration không phải chủ database | nhờ chủ database chạy hai câu đã in |
| Ứng dụng nằm trong database `postgres` | chuyển sang database riêng, vì công cụ quản trị của cả cụm nối vào `postgres` |
| Giao dịch khác giữ quyền của database, làm lệnh chờ quá 3 giây hoặc đụng nhau liên tục | đợi, hoặc nhờ quản trị cụm ngắt phiên mà lệnh nêu tên, rồi chạy lại. Tài khoản mới mà database đã khoá thì chưa nối được, nên khi đó lệnh thoát 1 |
| Một tài khoản khác đã cấp quyền nối chung | thu hồi bằng chính tài khoản mà lệnh nêu tên, hoặc bằng chủ database theo câu đã in. Quyền cấp qua nhiều tầng thì thu ở tầng đầu, nơi chủ database cấp |

Tài khoản chỉ có `app_runtime` hay `app_rw` bị cắt, trừ khi đang nối: ai trên cụm cũng có thể có hai vai trò đó nên chúng không cho biết
tài khoản thuộc database nào. Tài khoản tạo tay của một ứng dụng đang chạy mà nhóm kết nối đang rảnh cũng rơi vào đây, nên cấp quyền
cho nó trước. Khi database đã khoá mà vẫn còn tài khoản có vai trò của gói vào được bằng đường khác, lệnh cảnh báo ở mọi lần chạy.
Tài khoản đó đúng là của database này thì đánh dấu bằng `COMMENT ON ROLE <tài khoản> IS 'xt-app-db=<database>'`. Thành viên của các vai
trò `pg_*` khác, như `pg_write_all_data` hay `pg_maintain`, bị cắt nếu đang rảnh, có nêu tên.
Tài khoản có quyền riêng trên database thì phải thu hồi (`REVOKE CONNECT ON DATABASE … FROM …`) trước khi `DROP ROLE`.

### Mã thiết bị

Đăng nhập đúng trả thêm `deviceToken`. Client lưu lại, kể cả sau khi đăng xuất, và gửi kèm lần đăng nhập sau; giao diện mẫu để ở
`localStorage`. Mã gắn với một tài khoản và có chữ ký của server. Nó không thay mật khẩu và không mở được phiên, chỉ cho thiết bị
đó một bộ đếm riêng. Client không gửi mã vẫn đăng nhập được như thiết bị mới.

Mã được ký kèm chuỗi băm mật khẩu hiện tại. Đổi mật khẩu thì mọi mã cũ của tài khoản đó mất hiệu lực và được tính như người lạ; lần
đăng nhập đúng kế tiếp nhận mã mới. Nâng tham số băm rồi ghi lại chuỗi băm cũng có tác dụng này. Muốn huỷ mã của mọi tài khoản thì
xoay khoá trong `login_ref_key`. Đổi mật khẩu không tự xoá phiên đang mở, xem mục dưới.

### Đổi mật khẩu

Gói chưa có màn hình đổi mật khẩu. Dự án tự viết thì thêm migration cấp quyền cho `app_runtime` (`GRANT UPDATE (password_hash) ON
users`), băm mật khẩu mới trước, rồi chạy giao dịch sau ở mức `READ COMMITTED` (mặc định của PostgreSQL):

```sql
BEGIN;
LOCK TABLE sessions IN SHARE ROW EXCLUSIVE MODE;
UPDATE users SET password_hash = <chuỗi băm mới> WHERE id = <người dùng>;
DELETE FROM sessions WHERE user_id = <người dùng>;
COMMIT;
```

`login` chỉ mở phiên khi mật khẩu vừa so vẫn là mật khẩu hiện tại, nên lần đăng nhập đang chạy dở bằng mật khẩu cũ nhận 401. Câu
`LOCK` chặn nốt khe còn lại: thiếu nó, một phiên có thể mở sau `DELETE` mà trước `COMMIT` và sống tới 12 giờ. Trong lúc giao dịch
chạy, đăng nhập và đăng xuất của mọi người phải chờ, nên không gọi mạng hay băm mật khẩu ở giữa.

### Quyền của tài khoản migration

Migration `0007` tạo vai trò nên cần `CREATEROLE`, và cần quyền quản trị trên `app_rw` nếu vai trò đó do người khác tạo. Thiếu quyền thì
`0007` dừng với lỗi 42501, không để lại gì dở dang. Khi đó nhờ quản trị chạy trước; `0007` và `src/roles.ts` bỏ qua phần đã có:

```sql
CREATE ROLE app_runtime NOLOGIN;
GRANT app_rw TO app_runtime WITH INHERIT FALSE, SET TRUE;
-- Tài khoản migration có CREATEROLE: cho nó quyền chạy src/roles.ts.
GRANT app_runtime TO <tài khoản migration> WITH ADMIN TRUE, INHERIT FALSE, SET FALSE;
-- Không có CREATEROLE: quản trị tạo luôn tài khoản ứng dụng, bỏ qua src/roles.ts.
CREATE ROLE <tài khoản ứng dụng> LOGIN PASSWORD '<mật khẩu>';
GRANT app_runtime TO <tài khoản ứng dụng>;
-- Rồi khoá database: hai câu ở mục Khoá quyền nối.
```

Database mới tinh thì chạy thêm `CREATE ROLE app_rw NOLOGIN;` ở đầu.

### Khôi phục sang cụm mới

Vai trò là của cụm nên `pg_dump` không mang theo. Tạo database trống, chạy `node src/roles.ts` để dựng vai trò và tài khoản ứng
dụng, rồi mới `pg_restore --no-owner --exit-on-error`.

Lỡ khôi phục khi chưa có vai trò thì **khôi phục lại từ đầu**: tạo một database trống khác, chạy `node src/roles.ts`, rồi `pg_restore`
lần nữa. `pg_restore` đã bỏ qua mọi câu `GRANT` cho vai trò còn thiếu, mà migration ghi là đã áp nên không cấp lại. Trong trường hợp đó
`node src/roles.ts` dừng với thông báo thay vì tạo tài khoản, và `/readyz` trả 503.

Migration mới tạo bảng có `tenant_id` vẫn cấp quyền cho `app_rw`. Bảng mà mã đọc ngoài `withTenant` mới cấp cho `app_runtime`.

### Dòng nhật ký

| `event` | Khi nào | `outcome`, `reason` |
|---|---|---|
| `auth.login` | mọi lần đăng nhập đi tới bước đếm | `success`; `denied` kèm `invalid_credentials` hoặc `locked` |
| `auth.lockout` | một lần, khi khoá bắt đầu | `denied`, có `lock_seconds` |
| `auth.logout` | phiên thật sự bị huỷ | `success` |

Trường chung: `timestamp`, `actor` (id nội bộ, chỉ khi đã xác thực), `account_ref`, `known_device` (lần thử được đếm riêng theo thiết bị), `source_ip`, `user_agent` (chỉ giữ dạng
`Tên/phiên.bản`), `request_id`. `account_ref` là HMAC của email với khoá trong bảng `login_ref_key`. Tìm mã của một email khi điều
tra: gọi `accountRef` trong `src/login-limit.ts` bằng tài khoản ứng dụng. `source_ip` là địa chỉ kết nối TCP, tức địa chỉ proxy
nếu có proxy phía trước.

### Nâng dự án đã chép starter

Từ bản 3.49.0. Danh sách ở bước 1 và 2 là mọi tệp starter đã đổi.

1. Chép `src/audit.ts`, `src/login-limit.ts`, `src/roles.ts` và hai migration `0007_app_runtime`, `0008_login_attempts`. Dự án đã
   có migration riêng từ `0007` thì lấy hai số kế tiếp còn trống, đổi tên tệp và khoá đăng ký. Không sửa migration đã áp.
2. Gộp `src/auth.ts`, `src/server.ts`, `src/db.ts`, `src/migrate.ts`, `src/notes-ui/app.js`, `contract/openapi.json`,
   `prototype/`, `package.json` (kèm `pnpm-lock.yaml` khi phụ thuộc đổi), `vitest.config.ts`, `scripts/dev.ts`, `scripts/dev-check.ts`, `scripts/dev-db.ts`,
   `scripts/db-target.ts`, `scripts/test-with-postgres.sh`, `tests_e2e/pack_preview.py`, `tests_e2e/pack_prototype.py`,
   `tests_e2e/pack_ui_matrix.py` và `test/`. Trong `package.json`, ba script đổi là `db:dev` (mới), `dev` và `migrate`:
   thiếu chúng thì không có lệnh `pnpm db:dev`, còn `pnpm dev` và `pnpm migrate up` không đọc `.env`. `login` nay nhận thêm
   `LoginPolicy` cùng mã thiết bị và trả `outcome` thay cho `null`; `freshDatabase` trong test trả thêm `owner`.
3. Tìm truy vấn chạy ngoài `withTenant` trong mã của dự án, ví dụ đăng ký tài khoản hay trang quản trị. Thêm migration cấp đúng
   quyền chúng cần cho `app_runtime`; chưa cấp thì PostgreSQL trả lỗi 42501.
4. Dự án đã tự viết phần đổi mật khẩu thì đổi sang giao dịch ở mục “Đổi mật khẩu”. Thiếu khoá bảng ở đó, lần đăng nhập đang chạy
   dở bằng mật khẩu cũ vẫn có thể mở phiên mới.
5. Đặt `MIGRATION_DATABASE_URL` bằng giá trị `DATABASE_URL` hiện tại, chạy migration, chọn `DATABASE_URL` mới rồi chạy
   `node src/roles.ts`. Tài khoản đó không có `CREATEROLE` thì làm trước mục “Quyền của tài khoản migration”. Trên máy dev, bỏ `DATABASE_URL` cũ khỏi môi trường và `.env`, rồi `pnpm db:dev` với `MIGRATION_DATABASE_URL` làm cả các bước này.
   Lệnh này cũng khoá quyền nối vào database: đọc các dòng nó in ra, nhất là khi có tài khoản sao lưu hay giám sát riêng.
6. Triển khai mã mới. Server từ chối khởi động nếu `DATABASE_URL` còn là tài khoản sở hữu bảng. Hai migration chỉ thêm bảng và
   quyền, nên bản cũ chạy tiếp được trong lúc chuyển; phiên đang đăng nhập không bị ngắt.

Phần managed (`ops/dev/compose.yaml`, `ops/dev/seed.mjs`, `scripts/dev-preview.mjs`) nâng theo khung và vẫn chạy với starter cũ: chưa
có `src/roles.ts` của gói thì bản dev dùng tài khoản `postgres` như trước, kể cả khi dự án có tệp cùng tên cho việc khác. Trường hợp
đó, khi gộp hãy đặt `ensureAppLogin` và các hàm của gói vào chính tệp ấy, vì bản dev chạy `node src/roles.ts`. Dự án đã sửa một trong ba tệp thì gộp cả ba cùng lúc.

## Gửi lại ghi chú và hết phiên (D-884…D-888)

Áp migration `0006_note_requests` trước server rồi mới cập nhật client. Trên repo đã cài, đối chiếu cả
`src/migrations`, registry, DB, auth, server, UI, hợp đồng, mock và test. Không thay migration đã áp.
Dự án đã có migration riêng từ `0006` trở lên thì không chép nguyên tên: lấy số kế tiếp còn trống, đổi tên tệp và
khoá đăng ký tương ứng. Kysely từ chối chạy migration mới có tên đứng trước migration đã áp
(`corrupted migrations`); lỗi này dừng an toàn, không mất dữ liệu.

### Hợp đồng của khoá

`POST /v1/notes` nhận header `Idempotency-Key` là một UUID. Dạng chuẩn là String có ngoặc kép của Structured Fields
(RFC 9651) theo `draft-ietf-httpapi-idempotency-key-header-09` (tra 2026-12-18, chưa thành RFC), và client của gói gửi
dạng đó; server nhận thêm dạng trần, không phân biệt hoa thường, rồi đưa về chữ thường trước khi tra và lưu (D-888).
Client cũ thiếu header vẫn tạo mỗi lần gửi.

| Lần gửi | Phản hồi |
|---|---|
| Khoá sai dạng, hoặc header lặp | 400 `invalid_key` |
| Khoá đã lưu, cùng nội dung | 201 kèm đúng ghi chú đã lưu, không tạo thêm |
| Khoá đã lưu, khác nội dung | 422 `key_reused` |
| Lần gửi khác cùng khoá chưa xong | 409 `in_progress` kèm `retry-after` |
| Nội dung có U+0000 hoặc nửa cặp thay thế | 422 `invalid_body` (PostgreSQL không lưu nguyên vẹn được) |

Khoá gắn với tenant và người gửi, ghi cùng transaction với ghi chú. Server tra khoá trước, nên lần gửi lại của yêu cầu
đã xong luôn nhận lại kết quả. Chưa có thì lấy advisory lock của transaction theo tenant, người gửi và khoá, tra lại rồi
mới chèn. Khoá chính của `note_requests` là rào cuối khi hai lần gửi vẫn lọt qua; bên thua nhận 409 và ghi chú của nó
được lùi cùng transaction. Chi tiết ở `contract/openapi.json`, test ở `test/note-requests.test.ts`.

Ghi chú mẫu bất biến. Liên kết khoá sống suốt đời ghi chú và không nhân đôi nội dung, nên gói **không có thời hạn lưu
khoá** (lệch có chủ ý so với `ARC-INT-001` và mức 24 giờ của `BE-API-008`), và header không bắt buộc để client cũ còn
chạy. Nếu mở thêm sửa/xoá ghi chú, thiết kế lại thời hạn lưu và snapshot phản hồi trước khi bật. Mock đọc khoá như
server nhưng chỉ mô phỏng gửi tuần tự; cạnh tranh đo trên PostgreSQL.

### Client

Client giữ cùng khoá cho lần thử lại cùng nội dung trong tab và chỉ nhớ một lần lưu chưa xác nhận. Sửa nội dung rồi
gửi, hoặc xoá trống ô nhập, là ý định mới với khoá mới. Mỗi yêu cầu chờ tối đa 30 giây; hết hạn chờ hay mất mạng lúc
lưu thì báo chưa xác nhận được và giữ khoá cho lần bấm lại. Nơi không có `crypto.randomUUID()` (trang mở qua HTTP
thường) khoá sinh từ `crypto.getRandomValues()`. Không hứa chống lặp xuyên lần đóng tab, client cũ, hoặc lúc còn
server cũ trong cụm.

Phản hồi đăng nhập thêm `draftScope`: nhãn ổn định theo tenant và user, giống nhau ở mọi phiên của cùng tài khoản. Nó
không phải bí mật và không dùng cấp quyền, chỉ để client đối chiếu trong RAM. 401 xoá nội dung khỏi biểu mẫu, khôi
phục sau khi cùng tài khoản đăng nhập lại trong tab. Đăng xuất chủ động, đổi tài khoản, tải lại trang hoặc phản hồi
đăng nhập thiếu `draftScope` thì bỏ nháp. Không ghi nháp vào storage. Thông báo nằm cạnh biểu mẫu đang hiện (một vùng
`role="status"` cho khung đăng nhập, một cho khung ghi chú). Dữ liệu demo của mock vẫn là tổng hợp.

### Lùi

`0006` chỉ thêm bảng, nên mã cũ đọc ghi được trên lược đồ mới. Nhưng bản dev chạy `migrate up` trước khi mở server,
và bộ chạy migration từ chối cơ sở dữ liệu có migration mà ảnh không biết (`corrupted migrations: previously executed
migration 0006_note_requests is missing`). Vì vậy `deploy rollback` về ảnh có trước `0006` **không khởi động được**
chừng nào `0006` còn trong DB (`slice.test.ts` ghim hành vi này). Thứ tự lùi qua ranh migration:

1. Hạ client về bản không gửi khoá, hoặc dừng nhận lần lưu mới.
2. Bằng mã mới, chạy `node src/migrate.ts down` với `MIGRATION_DATABASE_URL` của database đó. Lệnh chỉ lùi migration mới nhất: nếu dự án
   đã thêm migration sau migration này (hoặc đã đổi số), lùi lần lượt từ migration mới nhất tới đúng migration
   `note_requests`, không dừng sớm. Mỗi migration lùi thêm làm mất đúng những gì `down` của nó xoá (bảng, cột và dữ
   liệu trong đó): sao lưu và đọc `down` của từng migration trước khi chạy. Riêng `note_requests` bị xoá: mất lịch sử
   khoá, ghi chú giữ nguyên, và lần gửi lại của yêu cầu cũ sẽ tạo ghi chú thứ hai.
3. Sau đó mới `deploy rollback`.

Bản dev chưa có lệnh gói bước 2 và bài `tests_e2e` chưa lùi qua ranh migration (xem Giới hạn đã biết).
