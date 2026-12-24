"""T-5833 (R-62): tìm một yêu cầu của khung theo chữ, ID, mức và trạng thái (`xt.py find`, chỉ đọc).

Mục yêu cầu đọc bằng bộ đọc của lõi (`core.load_docs`), trạng thái đọc từ `BLUEPRINT.md` + backlog nó khai. Mô-đun nhận
`core` (mô-đun `xt`) từ nơi gọi, như `xt_blueprint_status`. Nối vào CLI: `register(sub, core)`.

Xếp hạng tất định, giải thích được (cột "khớp"):
1. ID khớp trọn đứng đầu, rồi ID khớp tiền tố (từ có `-`, hoặc cả câu hỏi là một từ viết hoa).
2. Còn lại theo điểm: mỗi âm tiết trong câu hỏi cộng IDF (từ hiếm nặng hơn) nhân trọng số trường có nó (chữ của mục,
   đề mục, tên module, đường tệp, ghi chú Kiểm/Nguồn); hai âm tiết đi liền (từ ghép) cộng thêm; mục phủ nhiều âm tiết
   hơn được nhân hệ số; mục "Ngừng dùng" bị hạ. Câu hỏi nhắc một khái niệm trong `CONCEPTS` thì cách gọi khác
   của nó cũng được tính; tả một tình huống trong `SYMPTOMS` thì thuật ngữ của nó được tính (một lần cho mỗi dòng,
   lấy cách gọi khớp mạnh nhất). Điểm của mục nhân thêm tối đa `1 + PAGE_WEIGHT` khi cả module của nó, kể cả văn
   xuôi, nói về câu hỏi: mục ngắn thường thiếu lời thường mà phần giới thiệu module có.
3. Chuẩn hoá: NFC, không phân biệt hoa thường; dấu thanh tách khỏi vị trí đặt ("hóa" = "hoá"); câu hỏi gõ hoàn toàn
   không dấu thì so trên chữ đã bỏ dấu."""

from __future__ import annotations

import argparse
import dataclasses
import functools
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

LIMIT = 10
TEXT_SHOWN = 200
TONES = "\u0300\u0301\u0303\u0309\u0323"  # huyền, sắc, ngã, hỏi, nặng; dấu mũ/móc/trăng là chữ cái khác, giữ nguyên
WORD_RE = re.compile(r"[^\W_]+")
ID_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*-?")
WEIGHTS = {"mục": 1.0, "đề mục": 0.6, "module": 0.6, "tệp": 0.4, "ghi chú": 0.3}
PHRASE_BONUS = 1.0
SYNONYM_WEIGHT = 0.7
GAP = 2  # số âm tiết được chen giữa một cách tả trong `SYMPTOMS`
PAGE_WEIGHT = 1.0
RETIRED_FACTOR = 0.2
RETIRED_PREFIX = "Ngừng dùng"
GENERIC_HEADING = "Checklist"
STATUSES = {"open": " ", "done": "xX", "skipped": "~", "none": ""}
# Hư từ và từ để hỏi: hiếm trong checklist nên IDF sẽ thổi phồng chúng. Vẫn tính khi ghép đôi với từ khác ("sao lưu").
STOPWORDS = (
    "ai bao bị các cái cần cho có của đã để đến đó được gì hay khi không là làm lại mà mỗi một nào nên nếu nhiêu"
    " những phải ra sao sẽ thế thì thì tôi trong từ và vào về với a an and are be do does for how i in is it my of on"
    " or should the to we what when with"
)
# Đồng nghĩa: mỗi dòng là một khái niệm, các cách gọi ngăn bằng `|` — thuật ngữ khung viết và cách người Việt hoặc
# người nói tiếng Anh thường gõ. Mỗi dòng phải có ít nhất một cách gọi có thật trong khung (test kiểm). Tránh âm tiết
# đơn mơ hồ ("tối", "luật"). Thứ tự: bảo mật · vận hành · kiểm thử/mã · dữ liệu · nghiệp vụ · giao diện · riêng tư ·
# AI · quy trình · nền tảng.
CONCEPTS = """
mật khẩu | password | passwd
đăng nhập | login | log in | sign in | authentication
xác thực | authentication | authn
phân quyền | authorization | authz | rbac
xác thực hai lớp | đa yếu tố | mfa | 2fa
phiên đăng nhập | session
tài khoản | account
đăng xuất | logout
khoá bí mật | secret | api key | credential
bí mật | secret
rò rỉ | bị lộ | leak
mã hoá | encryption | encrypt
băm | hash
chữ ký | signature | hmac
giả mạo | spoofing | chữ ký
lỗ hổng | vulnerability | cve
tấn công | attack
mã độc | malware
chèn mã | injection
kiểm soát truy cập | access control | idor
mô hình mối đe doạ | threat model
chuỗi cung ứng | supply chain
tường lửa | firewall
nhật ký | log | logging
nhật ký kiểm toán | audit log | audit trail
giám sát | monitoring | quan sát | observability
cảnh báo | alert | alerting
truy vết | trace | tracing
chỉ số | metric
bảng điều khiển | dashboard
sự cố | incident | outage
post mortem | postmortem | rút kinh nghiệm | hậu kiểm | không đổ lỗi | blameless
trực sự cố | on call | oncall
quy trình xử lý | runbook | playbook
sao lưu | backup
khôi phục | restore | phục hồi | recovery
thảm hoạ | disaster | dr
diễn tập | drill
triển khai | deploy | deployment
hoàn tác | rollback | quay lui | đường lùi | lùi bản
phát hành | release
phiên bản | version | semver
lịch sử thay đổi | changelog
môi trường thử | staging
môi trường thật | production | prod
cờ tính năng | feature flag
đường ống | pipeline | ci cd
kiểm thử | test | testing
chập chờn | flaky
độ phủ | coverage
kiểm thử tải | load test | stress test
dữ liệu mẫu | fixture | seed
phân tích tĩnh | static analysis | lint
rà mã | code review | review code
nợ kỹ thuật | technical debt
tài liệu | documentation | docs
quyết định kiến trúc | adr
phụ thuộc | dependency | dependencies | thư viện | library
giấy phép | license | licensing
bản quyền | copyright
mã nguồn mở | open source | oss
thành phần phần mềm | sbom
cập nhật | update | upgrade | nâng cấp
hết hỗ trợ | eol | deprecated | ngừng dùng
bộ nhớ đệm | cache | caching
giới hạn tốc độ | rate limit | chặn spam | throttle
thử lại | retry
quá thời gian | timeout | hết hạn chờ
ngắt mạch | circuit breaker
hàng đợi | queue
tác vụ nền | job nền | background job | cron
gửi trùng | gửi hai lần | idempotency | idempotent | double submit
tranh chấp | race condition | đồng thời | concurrency
giao dịch | transaction
chỉ mục | index
truy vấn | query
cơ sở dữ liệu | database | csdl | db
di trú | migration | migrate
phân trang | pagination | cursor
tìm kiếm | search
hiệu năng | performance | chậm | tối ưu tốc độ
độ trễ | latency
mở rộng quy mô | scaling | scalability | autoscale
chịu tải | load | throughput
chi phí | cost | tốn tiền
ngân sách | budget
thanh toán | payment | checkout
hoàn tiền | refund
hoá đơn | invoice
đối soát | reconcile | reconciliation
tồn kho | inventory | stock
đơn hàng | order
múi giờ | timezone | time zone
làm tròn | rounding
tiền tệ | currency | money
tải lên | upload
tệp đính kèm | attachment
thời gian thực | realtime | websocket | sse
thông báo đẩy | push notification
thư điện tử | email
tích hợp | integration | webhook
nền tối | giao diện tối | chế độ tối | dark mode | dark | theme | color scheme
nền sáng | light mode
tương phản | contrast
trợ năng | accessibility | a11y | tiếp cận | khuyết tật
trình đọc màn hình | screen reader | voiceover
bàn phím | keyboard
di động | mobile | điện thoại
màn hình nhỏ | responsive
ngoại tuyến | offline | mất mạng | rớt mạng
chuyển động | animation | motion | hiệu ứng
phông chữ | font | typography
biểu đồ | chart
biểu mẫu | form
kiểm tra đầu vào | validation | validate
trạng thái rỗng | empty state
đang tải | loading | skeleton
thông báo lỗi | error message
đa ngôn ngữ | i18n | l10n | bản địa hoá | dịch thuật
nội dung người dùng | ugc
kiểm duyệt | moderation
quyền riêng tư | riêng tư | privacy
dữ liệu cá nhân | pii | personal data
dữ liệu khách | dữ liệu người dùng | dữ liệu cá nhân
vi phạm dữ liệu | lộ dữ liệu | data breach | rò rỉ dữ liệu
thông báo vi phạm | khai báo sự cố | báo cơ quan
đồng ý | consent | cookie
xoá dữ liệu | delete data | quyền được xoá
thời hạn lưu | retention | lưu giữ
tuân thủ | compliance
kiểm toán | audit
pháp luật | quy định | regulation
trẻ em | children
bệnh nhân | patient
học sinh | student
người thuê | tenant | đa khách hàng | multitenant
trí tuệ nhân tạo | ai
mô hình ngôn ngữ | llm
tác tử | agent
câu lệnh | prompt
ảo giác | bịa | hallucination
đánh giá mô hình | eval | evaluation
tinh chỉnh | fine tuning
truy hồi | rag | retrieval
rào chắn | guardrail
ngữ cảnh | context
tiêu chí chấp nhận | acceptance criteria
ước lượng | estimate | estimation
lộ trình | roadmap
ưu tiên | priority | prioritization
rủi ro | risk
bàn giao | handover | handoff
làm quen | onboarding
nhánh | branch
yêu cầu gộp | pull request | pr
gộp nhánh | merge
hạ tầng | infrastructure | iac
máy chủ | server
tên miền | domain | dns
chứng chỉ | certificate | tls | https
vùng chứa | container | docker
quyền tối thiểu | least privilege
ứng dụng máy tính | desktop
thiết bị nhúng | firmware | iot
trò chơi | game
hợp đồng thông minh | smart contract
dòng lệnh | cli
trình duyệt | browser | safari | chrome | firefox | cốc cốc | webkit
châu âu | eu | gdpr
nước mỹ | hoa kỳ | thị trường mỹ | california | ccpa
nước ngoài | quốc tế | xuyên biên giới
chủ sở hữu | chịu trách nhiệm | phụ trách | owner | codeowners
số điện thoại | sđt | phone
địa chỉ | address
giọng nói | âm thanh | audio | voice
phụ đề | transcript
dịch vụ | service
khởi động lại | restart | sigterm
từ xa | remote
trường học | nhà trường | trường lms
giáo viên | thầy cô | người chấm
bệnh án | hồ sơ người bệnh | hồ sơ bệnh nhân
bảo hiểm | bhyt
thuế | vat | tax
bảng giá | price
khuyến mãi | mã giảm giá | coupon | voucher
người bán | nhà bán hàng | seller | marketplace
khách hàng | người mua | customer
vận chuyển | giao nhận | ship | logistics
hải quan | xuất nhập khẩu
cước tính | phí ship | phí vận chuyển
kho hàng | warehouse
ngân hàng | bank
ví điện tử | ví số | wallet
lãi suất | phí lãi | tỷ giá
gian lận | fraud | lừa đảo
chữ ký số | ký điện tử | ký số | hợp đồng điện tử
bài viết | bài báo | nội dung xuất bản
mạng xã hội | mxh | social
livestream | phát trực tiếp
quảng cáo | ads | tiếp thị | marketing
bản đồ | vị trí | gps | định vị
liên kết | đường dẫn | link
biểu tượng | icon
nút bấm | button
trang chủ | landing page | hero
bố cục | layout
menu | thanh điều hướng | điều hướng
hộp thoại | popup | dialog | modal
thông báo | toast
ô nhập | input | ô điền
danh sách | danh mục
kéo thả | kéo và thả | drag
cuộn vô hạn | infinite scroll | infinite query
ảnh chụp màn hình | screenshot | chụp màn hình
thư viện ảnh | thumbnail | ảnh thu nhỏ
hệ thống thiết kế | design system | token gốc
bản mẫu | prototype | mockup | wireframe
màu sắc | mã màu | color
khoảng cách | spacing
mã lỗi | error code | exit code
ngoại lệ | exception
kiểu dữ liệu | typecheck | type checker | kiểm kiểu
định dạng code | format code | formatter | prettier
hook | pre commit
đóng gói | bundle | build
máy trạm | máy cá nhân | local dev | máy dev
hệ điều hành | windows | macos | linux | os
cài đặt | install | installer
gỡ cài đặt | uninstall
cấu hình | config | configuration | thiết lập
biến môi trường | env | environment variable
khoá ngoại | foreign key | fk
khoá chính | primary key
ràng buộc | constraint
bản sao | replica | replication
kết nối | connection | pool kết nối
đồng bộ | sync | synchronization
trùng lặp | duplicate | trùng
xoá mềm | soft delete
nhập dữ liệu | import csv | import
xuất dữ liệu | export
báo cáo | report
thống kê | analytics | phân tích hành vi
sự kiện | event
kiến trúc | architecture
nguyên khối | monolith
sơ đồ | diagram | mermaid
hợp đồng api | openapi | swagger
tương thích ngược | backward compatible | phá vỡ
bên thứ ba | nhà cung cấp | đối tác | vendor | third party
mạng chậm | mạng yếu | 3g | mạng xấu
quá tải | overload | đỉnh
xếp hạng rủi ro | phân loại rủi ro | rủi ro cao
từ chối dịch vụ | ddos
xem trước | preview
phê duyệt | người duyệt | approval
đặc tả | spec | tài liệu yêu cầu
yêu cầu phi chức năng | nfr | non functional
phạm vi | scope
kế hoạch | plan
người dùng thử | playtest | user test
khảo sát | survey
phản hồi | góp ý | feedback
họp rút kinh nghiệm | retrospective | retro | nhìn lại
khiếu nại | phàn nàn | than phiền
cộng đồng | community
đóng góp | contributor | contributing
người bảo trì | maintainer
đào tạo | tập huấn | training
nhúng tài liệu | embedding | vector
chỉ thị độc | prompt injection
mô hình | model
công cụ | tool
bộ nhớ agent | memory
người thật | nhân viên hỗ trợ
thiên lệch | thiên vị | bias
sinh trắc học | vân tay | khuôn mặt | biometric
định danh cá nhân | căn cước | vneid | cccd
độ tuổi | xác minh tuổi
người cao tuổi | người lớn tuổi | người già | thiết bị yếu
carbon | phát thải | môi trường xanh | tiết kiệm điện
đồng hồ | clock | ntp
lịch hẹn | hẹn giờ | giờ địa phương
chính sách bảo mật | chính sách riêng tư | thông báo quyền riêng tư | privacy notice | privacy policy | thông báo xử lý
điều khoản sử dụng | điều khoản dịch vụ | tos | terms of service
phê duyệt nội bộ | người khác tác giả | four eyes | approval
thử một phần khách | canary | staged rollout | bật dần
kiểm tra sau khi lên bản | smoke test | kiểm tra nhanh
tắt khẩn cấp | nút dừng khẩn | kill switch
theo dõi lỗi | error tracking | sentry | crash reporting
hiệu năng trang | tốc độ trang | tốc độ web | core web vitals | lighthouse
kiểm kê | đếm kho | đếm lại hàng
nội bộ | internal
gỡ lỗi | debug
cam kết dịch vụ | sla | slo | mức hỗ trợ
thời gian ngừng | downtime | uptime
độ sẵn sàng | availability
thời gian phục hồi | rto | rpo
kiểm thử xâm nhập | pentest | red team | dast
quét mã nguồn | sast | codeql | semgrep
tường lửa ứng dụng | waf
mạng riêng ảo | vpn | bastion
quản trị viên | admin | superuser
nhóm quyền | vai trò | role
đặt lại mật khẩu | quên mật khẩu | reset password
liên kết đặt lại | dùng một lần
ghi nhớ đăng nhập | remember me | refresh token
xác nhận email | kênh ngoài | email verification
khoá tài khoản | lock account | khoá tạm
sinh số thứ tự | mã đơn | mã định danh | uuid
số thập phân | số lẻ | float | decimal
chữ hoa chữ thường | hoa thường | case insensitive
bảng mã | mã hoá ký tự | utf 8 | unicode
kích thước ảnh | srcset | nhiều kích thước
phóng to thu nhỏ | zoom
xem trên máy tính bảng | tablet | breakpoint
đường viền | viền focus | focus
nhãn ô nhập | label
bố cục lưới | grid | cột lưới
bóng đổ | elevation
góc bo | radius
tự động điền | autocomplete | autofill
nháp | bản nháp | draft
tải trước | preload | prefetch
tải khi cần | lazy load | lazy | code split
nén | gzip | brotli
mạng phân phối nội dung | cdn
chuyển hướng | redirect
bản ghi | record
lô | batch | theo lô
xem lại phiên | session replay
hội thoại | chat | trò chuyện
đoạn hội thoại | transcript
độ dài ngữ cảnh | context window | trần token
chi phí mô hình | token tiền | cost per completed task
giao thức công cụ | mcp
nhiều tác tử | subagent | agent con
tự động hoá | automation | bot
nền tảng kéo thả | low code | no code
hợp đồng xử lý dữ liệu | dpa | bên xử lý
đánh giá tác động | dpia | đgtđ
sổ đăng ký xử lý | ropa | sổ hoạt động xử lý
ẩn danh | ẩn danh hoá | anonymize | khử nhận dạng
giả danh hoá | pseudonymization | mask
quyền chủ thể | dsar | quyền của người dùng
nhân sự | nhân viên | tuyển dụng nhân sự
chứng chỉ bảo mật | iso 27001 | soc 2
nhãn hiệu | thương hiệu | trademark
nguồn mở lây nhiễm | copyleft | gpl
bằng chứng | evidence
quy ước | convention | coding style
tiêu đề commit | commit message | conventional commits
gộp commit | squash
kho mã | repo | repository
bản phát hành khẩn | hotfix
nhãn công việc | issue | ticket
công việc đang làm | wip
tốc độ đội | throughput | cycle time | velocity
người ra quyết định | duyệt spec | các bên liên quan | stakeholder
chân dung người dùng | persona
hành trình người dùng | luồng người dùng | user flow
câu chuyện người dùng | user story
tỷ lệ chuyển đổi | conversion | funnel
chỉ số chính | kpi | north star
"""
# Người dùng tả triệu chứng hay tình huống, mục viết bằng thuật ngữ: `cách tả | … => thuật ngữ | …`, một chiều. Cách tả
# khớp cả khi bị chen vài âm tiết (`GAP`); thuật ngữ phải có thật trong khung (test kiểm). Dòng `#` là tên mảng.
SYMPTOMS = """
# cấu hình, dữ liệu, mã nguồn, cổng chất lượng (01, 14)
máy em chạy được | máy tôi chạy được | máy này chạy được | máy khác lỗi => clone sạch | dev container | giống production
thiếu biến môi trường | quên cấu hình | thiếu cấu hình => env example | validate lúc khởi động | từ chối khởi động
bật tắt tính năng | bật thử tính năng | mở dần tính năng => feature flag
lỗi dấu tiếng việt | mất dấu | lỗi font | chữ bị ô vuông | lỗi hiển thị chữ => nfc | utf 8 | subset tiếng việt | dải tiếng việt
ô trống | để trống | bỏ trống => null | rỗng | bắt buộc
số bị lệch | lệch vài đồng | lệch tiền | sai số tiền | tính tiền sai | tính sai tiền => làm tròn | đối soát | float
tạo trùng | bị trùng | bấm nhiều lần | trừ tiền hai lần | tính tiền hai lần | gửi lại => idempotency | khử trùng | idempotent
làm dở dang | đứt giữa chừng | nửa chừng => tất cả hoặc | all or nothing | giao dịch
nhập từ excel | file excel | nhập excel => csv excel | csv xlsx
lỗi bị giấu | lỗi âm thầm | không báo lỗi | lỗi mà không biết => nuốt | theo dõi lỗi | lỗi mức error
sập | bị chết | ngừng chạy | ngừng hoạt động | không vào được => sự cố | page | uptime | health
bị đơ | bị treo | đứng máy | đứng hình => timeout | quá tải | long task
code rối | code cũ | code bẩn | sửa code cũ | mã cũ => nợ kỹ thuật | refactor | hiện đại hoá | characterization test
copy code | chép code | lặp code | code trùng => trùng lặp | chép vào repo | vendor
code thừa | code không dùng | hàm không dùng => dead code
sửa chỗ này hỏng chỗ kia | sửa lỗi này ra lỗi khác | lỗi cũ quay lại | lỗi lặp lại => hồi quy | test tái hiện | hàng rào
test chạy lâu | test lâu | chờ test => chạy song song | shard | ngân sách thời gian
lúc được lúc không | lúc xanh lúc đỏ | thỉnh thoảng lỗi | chập chờn => flaky
test giả | dữ liệu giả | dữ liệu thử => fixture | seed | mock | synthetic
bấm thử như người dùng | thử như khách | test giao diện | bấm thử => e2e | playwright
bao nhiêu test là đủ | test đủ chưa | thiếu test => coverage | mutation
ai cũng sửa được | sửa thẳng lên main | đẩy thẳng lên => nhánh mặc định | nhánh chính | push thẳng
hướng dẫn sử dụng | hướng dẫn cài | cách cài => readme | faq | tài liệu người dùng
# loại sản phẩm (02)
app bị văng | văng app | tự thoát | app thoát => crash
hao pin | ngốn pin | tốn pin | nhanh hết pin | tụt pin => điện năng | năng lượng | tiêu thụ
app nặng | cài nặng | tốn dung lượng => kích thước tải | kích thước app | kích thước binary
mở app lâu | mở app chậm | khởi động chậm | khởi động lâu => khởi động lạnh | thời gian khởi động | cold start
bắt cập nhật | ép cập nhật | bản cũ quá | dùng bản cũ => force update | min version
đưa app lên | lên app store | bị store từ chối | apple từ chối | google từ chối | lên chợ => store listing | testflight | google play
xin quyền | đòi quyền | hỏi quyền | quyền camera | quyền vị trí => quyền thiết bị | info plist
báo không tin cậy | báo virus | cảnh báo khi cài | bị chặn khi cài => ký mã | authenticode | notarize | notarization
tự cập nhật | cập nhật phần mềm => auto update | cập nhật tự động
điện thoại đời cũ | máy cũ | máy yếu | máy đời thấp => thiết bị yếu | targetsdk | ma trận hỗ trợ
bẻ khoá | crack | máy root => jailbreak | tamper
nhà thông minh | camera an ninh | thiết bị thông minh | đồ điện tử => thiết bị | firmware
hack game | gian lận game | chơi ăn gian | cheat => anti cheat | server authoritative
game lag | game giật | tụt khung hình => frame time | netcode | mạng xấu
mất tiến trình | mất màn chơi | lưu game => save progress | cloud save
hòm đồ | quay thưởng | mở hộp => loot box | vật phẩm ngẫu nhiên
gõ lệnh | cửa sổ đen | công cụ dòng lệnh => cli | exit code | help
lên google | tìm trên google | không thấy trên google | google không ra | lên top => seo | sitemap | search console
link chết | link hỏng | bấm link không ra | đường dẫn hỏng => link gãy | link check | liên kết nội bộ | 404
báo cáo số liệu sai | số liệu cũ | số liệu không khớp => chất lượng dữ liệu | data contract | freshness
đoán sai | dự đoán sai | máy học => drift | mô hình
bằng chung một repo | nhiều app chung | nhiều dự án chung => monorepo
coin | tiền ảo | tiền số | tiền điện tử => tài sản mã hoá | ví số | mainnet
# ngành (03)
hết hàng | bán quá | bán vượt | cháy hàng => tồn kho không âm | tồn kho
giỏ hàng | bỏ giỏ | mua hàng dở => funnel | checkout
săn sale | giờ vàng | ngày sale | đông khách | khách vào ồ ạt | quá đông | truy cập tăng vọt => flash sale | quá tải | load test | autoscale
trả hàng | hoàn hàng | đòi hoàn tiền | đòi lại tiền | huỷ đơn => đổi trả | hoàn tiền
sai giá | nhầm giá | đổi giá | giá cũ => valid from | snapshot bất biến | giá thuế
mã giảm giá | voucher | giảm giá => khuyến mãi
bom hàng | đơn ảo | khách lừa đảo | lừa đảo | lừa tiền => gian lận
trả tiền | quẹt thẻ | thu tiền | cổng thanh toán => thanh toán | psp
chưa cập nhật đơn | chưa nhận được tiền | tiền đã trừ | trả tiền rồi mà | trừ tiền rồi mà => đối soát | reconcile | webhook
số thẻ | thẻ tín dụng | thẻ ngân hàng => dữ liệu thẻ | pan cvv | token hoá
xuất hoá đơn | in hoá đơn | hoá đơn đỏ => hoá đơn điện tử
chuyển tiền | chuyển khoản | rút tiền | nạp tiền => hạn mức | giao dịch
sổ sách | kế toán | cân sổ => sổ cái | chứng từ
chụp cccd | căn cước | chứng minh nhân dân | giấy tờ tuỳ thân | xác minh khách => vneid | kyc | số định danh | định danh
người bệnh | phòng khám | bệnh viện | khám bệnh | bác sĩ => bệnh nhân | hồ sơ bệnh án | điều trị
toa thuốc | kê đơn | uống thuốc => đơn thuốc | thuốc liều
phụ huynh | bố mẹ | cha mẹ => phụ huynh | người đại diện | giám hộ
điểm số | xem điểm | bảng điểm | sửa điểm => điểm kết quả | hồ sơ học tập | học bạ
thi online | thi trên mạng | làm bài thi | quay cóp => thi đánh giá trực tuyến
shipper | người giao hàng | giao hàng | bưu tá => tài xế | người giao | lô hàng | kiện
hàng tới đâu | đơn tới đâu | theo dõi đơn | tra vận đơn | bao giờ tới => tracking | eta
mất hàng | hàng thất lạc | hàng hỏng => kiện | pod | kiểm kê
bình luận xấu | bình luận bẩn | nội dung bẩn | đăng bậy | chửi bới | nội dung phản cảm => kiểm duyệt | ugc | gỡ nội dung
nội dung người lớn | trẻ con | trẻ nhỏ | con nít | chưa đủ tuổi | bao nhiêu tuổi => trẻ em | xác minh tuổi | xác định tuổi | độ tuổi
ăn cắp nội dung | lấy bài | sao chép bài | reup => bản quyền | notice and takedown
đăng ký tháng | gói tháng | huỷ gói | gia hạn => thuê bao | paywall
quảng cáo => tiếp thị | tài trợ
khách này thấy khách kia | lẫn dữ liệu | công ty khác xem được | thấy dữ liệu người khác | xem được dữ liệu người khác | xem dữ liệu người khác => tenant khác | chéo tenant | idor | theo object
cơ quan nhà nước | nhà nước | uỷ ban | xã phường => dịch vụ công | tthc | cấp độ an toàn
# kiến trúc, tích hợp (05)
chia nhỏ hệ thống | tách hệ thống | microservice | tách nhỏ => tách dịch vụ | modular monolith
bên kia chết | đối tác lỗi | bên thứ ba lỗi | dịch vụ ngoài lỗi | bên thứ ba sập => phụ thuộc ngoài | circuit breaker | fallback
nối với hệ thống khác | kết nối bên ngoài | nối api | gọi api ngoài => tích hợp | adapter | vendor
chọn công nghệ | chọn ngôn ngữ | vì sao chọn | tại sao chọn => kiểu kiến trúc | quyết định kiến trúc | chọn stack
sửa một chỗ hỏng nhiều chỗ | dính chùm | phụ thuộc chéo => vòng phụ thuộc | ranh giới | luật phụ thuộc
# giao diện (06, 07)
chữ nhỏ | chữ bé | phóng to | mắt kém | người già | người lớn tuổi => chữ phóng 200 | zoom | font scale | dynamic type
người mù | khiếm thị | không nhìn thấy => trình đọc màn hình | alt
người khuyết tật | người điếc | khiếm thính => tiếp cận | phụ đề | wcag
mù màu | chữ mờ | chữ chìm | chữ trắng nền | khó nhìn | khó đọc => tương phản
không dùng chuột | không có chuột | phím tab => bàn phím | focus
nút bé | nút nhỏ | bấm không trúng | khó bấm | bấm nhầm => vùng chạm | 44 44 | hành động chính
chóng mặt | nhấp nháy | nháy sáng => prefers reduced motion | chớp nháy | nhấp nháy
ban đêm | chói mắt | màu tối | nền đen | màn hình tối => dark | theme
màn hình trống | trang trống | trống trơn | chưa có dữ liệu | chưa có gì | không có dữ liệu | trắng trang => trạng thái rỗng
quay vòng | xoay vòng | loading mãi | tải mãi | chờ mãi | không biết đang chạy => trạng thái tải | chỉ báo đang xử lý | tiến độ | đang tải
báo lỗi khó hiểu | thông báo khó hiểu | không hiểu lỗi | lỗi khó hiểu | báo lỗi chung chung => thông điệp lỗi | thông báo lỗi | cách sửa
không biết thành công | bấm không thấy gì | bấm không phản hồi => trạng thái thành công | trạng thái đang gửi | nút gửi
xoá nhầm | lỡ xoá | lỡ tay | bấm nhầm xoá | xoá mất => hoàn tác | xoá mềm | không thể hoàn tác | xoá nhầm
mất dữ liệu đã nhập | gõ lại | nhập lại | form bị mất | mất hết | điền lại => lưu nháp | dữ liệu đã nhập | thay đổi chưa lưu
form dài | nhiều ô | điền form | điền thông tin => form dài | ô nhập | autocomplete
vỡ giao diện | vỡ bố cục | tràn chữ | lệch giao diện | tràn màn hình | xem trên điện thoại => cuộn ngang | reflow | mobile | viewport
bàn phím che | bàn phím đè => bàn phím ảo
trang nhảy | bị giật | nhảy lung tung | bị nháy => dịch chuyển bố cục | cls | width height
giật lag | bấm chậm | bấm trễ | cuộn giật => inp | long task | main thread
trang chậm | web chậm | tải chậm | tải lâu | mở chậm | load lâu | load chậm | chậm rì => core web vitals | lcp | ngân sách bundle | ttfb
ảnh nặng | hình nặng | ảnh to | nén ảnh | ảnh lớn | giảm dung lượng ảnh | dung lượng ảnh => avif | webp | srcset | thumbnail
video nặng | tự chạy video | tốn 3g | tốn 4g | tốn data => prefers reduced data | autoplay | media nặng
nút khác nhau | mỗi trang một kiểu | không đồng nhất | màu không đều | lộn xộn => design system | component dùng chung
đẹp hơn | xấu quá | nhìn rẻ tiền | trông xấu => bố cục | visual regression | thứ bậc
vẽ mẫu | bản vẽ | mẫu giao diện => prototype | figma | design md
biểu đồ khó hiểu | vẽ biểu đồ | biểu đồ sai => biểu đồ
dịch app | nhiều thứ tiếng | sang tiếng anh | tiếng nước ngoài | đổi ngôn ngữ => i18n | locale | file dịch | chuỗi người dùng thấy
chữ to nhỏ | câu chữ | viết chữ | lời văn => microcopy | giọng nhất quán
gài bẫy | lừa bấm | ép mua | dụ khách | khó huỷ => dark pattern | huỷ dễ như đăng ký
bấm quay lại | nút back | f5 | tải lại trang => điều hướng | nằm trong url | bfcache
# backend, cơ sở dữ liệu (08, 09)
dò mật khẩu | đoán mật khẩu | thử mật khẩu | nhập sai mật khẩu | sai nhiều lần => đăng nhập thất bại | rate limit
bị hack nick | mất nick | mất tài khoản | chiếm tài khoản | bị chiếm => đăng nhập từ thiết bị mới | mfa | thu hồi | kênh ngoài
tự đăng xuất | bị đá ra | bắt đăng nhập lại | đăng nhập hoài => hết hạn idle | refresh token | phiên có hết hạn
mã xác nhận | mã sms | mã xác thực => otp | mfa
đăng nhập bằng google | đăng nhập facebook | đăng nhập một lần => oauth | oidc | sso
vân tay | khuôn mặt => sinh trắc học | passkey
ai được xem | ai được làm | ai được sửa | xem trộm | xem lén | vượt quyền => phân quyền | rls | kiểm quyền | theo vai
gửi mail trùng | gửi trùng | gửi nhiều lần | nhắn trùng => job key | khử trùng | idempotency
chạy ngầm | chạy hằng đêm | chạy mỗi ngày | tự chạy hằng ngày | hẹn giờ | đặt lịch chạy => job định kỳ | cron | job nền
lỗi hoài | cứ lỗi mãi | thử lại mãi => job hữu hạn | dead letter | dlq
xếp hàng chờ | kẹt hàng | dồn ứ | ứ đọng => hàng đợi | queue
dữ liệu cũ | sửa rồi vẫn thấy cũ | vẫn hiện cũ | không cập nhật ngay => vô hiệu hoá | invalidation | cache | ttl
nhắn tin | chat trực tiếp | cập nhật ngay | báo ngay => realtime | websocket
rớt kết nối | mất kết nối | nối lại => reconnect | heartbeat | offline
file quá to | file lớn | tải file nặng | giới hạn file => giới hạn kích thước | kích thước tối đa | streaming range
virus | file độc | file lạ => quét malware | malware | magic bytes
tải file dở | đang tải file | tắt mạng giữa chừng => upload có tiến độ | range
gọi api quá nhiều | gọi liên tục | spam | bot phá | bấm liên tục => rate limit | honeypot
cùng sửa | sửa cùng lúc | đè dữ liệu | ghi đè lên nhau | hai người sửa | cùng lúc => optimistic locking | if match | race | đồng thời
database chậm | truy vấn chậm | dữ liệu nhiều thì chậm | bảng lớn | nhiều dữ liệu => truy vấn chậm | index | n 1
xoá nhầm bảng | mất dữ liệu | mất database | xoá mất bảng | hỏng ổ cứng => pitr | khôi phục | backup | restore
sửa cấu trúc bảng | thêm cột | đổi tên cột | đổi cấu trúc dữ liệu | sửa bảng => migration | expand contract
tìm không ra | tìm không thấy | gõ sai chính tả | gõ sai vẫn ra | gợi ý tìm => kết quả tìm kiếm | unaccent | autocomplete
đặt tên bảng | thiết kế bảng | cột nào => mô hình dữ liệu | từ điển dữ liệu | khoá chính
# quy trình, sản phẩm (10, 17)
đè code | đụng code | sửa chung file | code đụng nhau => worktree | xung đột | nhánh sống ngắn | cùng file
ai kiểm code | người khác xem code | duyệt code | kiểm tra code => reviewer | approval | code review
chờ duyệt lâu | không ai duyệt => sla phản hồi | thời gian chờ review
quá nhiều việc | ôm nhiều việc | làm dở nhiều => wip
người mới | nhân viên mới | mới vào => onboarding
nghỉ việc | nghỉ làm | nhân viên cũ | thôi việc | rời công ty => thu hồi quyền | người rời dự án | rà soát quyền
một người biết | phụ thuộc một người | người đó nghỉ => bus factor
trễ hạn | trễ tiến độ | chậm tiến độ | không kịp | kịp không | cháy hạn => trễ hạn thật | trượt ước lượng | kịp hạn | lập lại kế hoạch
làm bao lâu | mất bao lâu | bao giờ xong | bao nhiêu ngày => ước lượng | p50 p90
đổi ý | đổi yêu cầu | thêm yêu cầu | phát sinh | sửa yêu cầu => đóng băng | thay đổi spec | sửa spec | ngoài kế hoạch
làm trước | cái nào trước | quan trọng hơn | nên làm gì trước => moscow | ưu tiên lại | rice | thứ tự lát dọc
xong việc | thế nào là xong | khi nào xong | làm xong chưa => definition of done | tiêu chí chấp nhận | bằng chứng hoàn thành
khách cần gì | người dùng cần gì | hỏi khách | khách muốn gì => phỏng vấn | phát biểu vấn đề | jtbd | nhu cầu
có ai dùng không | bao nhiêu người dùng | khách bỏ đi | khách rời bỏ => chỉ số thành công | north star | funnel
hai phương án | so sánh hai bản | bản nào hiệu quả => a b test
lỡ thất bại | tình huống xấu | chuyện xấu | phòng hờ => sổ rủi ro | pre mortem | kế hoạch b
giao cho khách | nhận bàn giao | giao lại dự án | kết thúc dự án => bàn giao | nghiệm thu | đóng dự án
báo giá | gửi khách báo giá | hồ sơ thầu => proposal
bản mới có gì | thay đổi những gì | có gì mới => changelog | release notes | ghi chú phát hành
ai đã sửa | ai sửa | ai làm | ai xoá | ai đổi => audit trail | dấu vết | audit log
# bảo mật (12)
hacker | tin tặc | bị hack | xâm nhập | đột nhập | chiếm quyền => tấn công | xâm nhập | sự kiện bảo mật
để quên key | lộ key | lộ mật khẩu | đẩy nhầm key | key trên github | quên key => rò rỉ | quét toàn bộ lịch sử | secret scanning
cất mật khẩu | giữ mật khẩu | cất key | để key ở đâu => kho bí mật | vault | kho tập trung
mật khẩu chung | dùng chung mật khẩu | mật khẩu mặc định => mật khẩu mặc định | credential riêng
ddos | đánh sập | tấn công từ chối => ddos | waf
nghe lén | wifi công cộng | không an toàn trên trình duyệt | ổ khoá trình duyệt => tls | hsts
link lừa đảo | trang giả mạo | mạo danh | giả danh => clickjacking | redirect | giả mạo | danh tính
chèn script | chèn lệnh | sql => tham số hoá | sanitize | escape
thư viện độc | gói độc | gói giả mạo | cài gói => dependency mới | integrity | cooldown
không ai bảo trì | hết bảo trì | bỏ rơi | ngừng phát triển => không bảo trì | còn bảo trì | archive
hết hạn chứng chỉ | https hết hạn | hết hạn tên miền | quên gia hạn => cert sắp hết hạn | domain chứng chỉ | phụ thuộc có hạn
# AI (13)
ai trả lời sai | ai trả lời bậy | chatbot nói sai | nói bậy | bịa chuyện | nói linh tinh | trả lời sai => không đủ thông tin | có thể sai | trích dẫn | chính sách nội dung
chatgpt | gemini | claude | openai => llm | model | nhà cung cấp model
bot | chatbot | trợ lý ảo | trợ lý ai => agent | tương tác với ai
tự ý | tự quyết | tự làm bậy | tự động gửi | ai tự làm => hành động hệ quả | hitl | không đảo ngược | waiting approval
dụ ai | lừa ai | lừa chatbot | qua mặt ai => prompt injection | adversarial | red team
dạy ai | huấn luyện ai | train ai => fine tune | huấn luyện | dataset
hỏi đáp tài liệu | hỏi trên tài liệu | ai đọc tài liệu => rag | trích dẫn | index có phiên bản
ai nhớ | nhớ hội thoại | quên hội thoại | nhớ người dùng => memory
ai viết code | code do ai | ai sinh ra | ảnh ai | do ai làm => do ai sinh | do ai tạo
gọi ai tốn | tiền ai | tiền chatgpt | phí ai | chi phí ai => chi phí ai | cost per | prompt caching
ai chậm | trả lời lâu | chờ ai trả lời => stream | thời gian tới token | ttft
gặp người thật | nói chuyện với người | tổng đài => người thật
chạy hoài không dừng | lặp vô hạn | chạy mãi | không chịu dừng => trần vòng | kill switch | không tiến triển
# vận hành (15)
ai trực | người trực | trực đêm | nửa đêm | ngoài giờ | cuối tuần | gọi ai => on call | 24 7 | lịch trực | người trực
không ai biết | biết trước khi khách báo | khách báo mới biết | tự báo => cảnh báo | uptime check | synthetic | phát hiện
báo động quá nhiều | cảnh báo quá nhiều | báo động giả => giới hạn nhiễu | gom nhóm
báo khách khi lỗi | báo cho khách | thông báo cho khách | khách hỏi liên tục => status page | trang trạng thái | truyền thông
quay lại bản cũ | trở lại bản cũ | về bản cũ | về bản trước | lùi lại => rollback
cập nhật xong bị lỗi | nâng cấp xong lỗi | lên bản mới lỗi | vừa cập nhật => smoke test | rollback
cập nhật không gián đoạn | không ngừng dịch vụ | không tắt máy => canary | blue green | readiness | tắt êm
hết dung lượng | đầy ổ cứng | đầy ổ đĩa | hết ram | đầy bộ nhớ | hết bộ nhớ | tràn bộ nhớ => disk | cpu ram | rò rỉ bộ nhớ
tiền cloud | tiền server | tiền máy chủ | hoá đơn cloud | tiền tăng vọt | tốn tiền => ngân sách tháng | circuit breaker chi phí | rightsizing | chi phí hạ tầng
cháy nhà | cháy máy chủ | mất điện | lũ lụt | mất server => dr | vùng thứ hai | thảm hoạ
bao lâu thì sao lưu | sao lưu mỗi ngày | tự sao lưu => backup tự động | rpo
dựng lại server | cài lại máy chủ | dựng máy chủ mới => iac | dựng lại được
# quyền riêng tư, pháp lý (16)
lấy dữ liệu về | tải dữ liệu của họ | xuất dữ liệu | lấy hết dữ liệu | xin lại dữ liệu => xuất được toàn bộ | quyền truy cập | định dạng mở
lưu bao lâu | giữ bao lâu | bao lâu thì xoá | giữ thông tin => thời hạn lưu | retention | lưu giữ
xoá thông tin | xoá hết thông tin | quên tôi => quyền xoá | ẩn danh hoá
bán thông tin | chia sẻ thông tin | đưa thông tin cho bên khác | đưa cho bên thứ ba => bên thứ ba | bên xử lý | dpa
theo dõi người dùng | bị theo dõi => tracker | không theo dõi | cookie
gửi sms | gửi tin quảng cáo | thư rác | email quảng cáo | tin rác | nhận quảng cáo | hủy nhận | ngừng nhận | bỏ theo dõi => tiếp thị | huỷ đăng ký
đồng ý chưa | xin phép khách | hỏi ý khách | tick sẵn => đồng ý | mặc định chưa chọn
đặt server ở đâu | dữ liệu ở nước ngoài | máy chủ nước ngoài | server nước ngoài | đưa dữ liệu ra => xuyên biên giới | ra ngoài việt nam | lưu tại việt nam
bị phạt | có phạm luật | phạm pháp | đúng luật | hợp pháp | xin giấy phép => luật áp dụng | giấy phép | căn cứ
lấy trên mạng | lấy trên google | ảnh trên mạng | tải trên mạng | code trên mạng => quyền sử dụng | license rõ ràng | giữ nguyên thông báo
có được bán | dùng thương mại | dùng miễn phí => license
đặt tên sản phẩm | bị trùng tên | logo => thương hiệu
# kỹ thuật chung
log nhiều quá | log đầy | log tốn chỗ | tốn chỗ | log rác => retention | log có ngân sách | mức log
không tìm ra lỗi | tìm nguyên nhân | dò lỗi | lần ra lỗi => trace id | log có cấu trúc | correlation
in ra mật khẩu | log có thông tin khách | log lộ => không ghi vào log | che pii | redact
viết code khác nhau | mỗi người một kiểu | code không đồng nhất => formatter | linter | lint
code dài quá | hàm dài | khó hiểu code | if lồng nhau => độ phức tạp | tham số gom
cài mãi không được | cài không được | dựng môi trường => clone sạch | một lệnh | devcontainer
phiên bản lung tung | lệch phiên bản | khác phiên bản => ghim phiên bản | lockfile
xoá nhầm nhánh | mất code | mất commit => force push | nhánh mặc định
file nặng trong git | repo nặng | git nặng => lfs | file lớn nhị phân
lý do chọn | ghi lại lý do | quyết định cũ | vì sao làm vậy => adr | quyết định kiến trúc
comment code | viết comment | chú thích code => comment | thuật ngữ kỹ thuật
# loại sản phẩm
in ra màn hình | kết quả lệnh => stdout | stderr
chạy trên windows | chạy trên mac | nhiều hệ điều hành => 3 os | ma trận hỗ trợ
cập nhật từ xa | cập nhật thiết bị | thiết bị hỏng sau cập nhật | thiết bị thành cục gạch => ota | rollback | phân vùng a b
cảm biến | thiết bị mất mạng => mất kết nối cloud | offline
mật khẩu wifi | mật khẩu xuất xưởng => mật khẩu mặc định dùng chung | mật khẩu mặc định
chuyển web | gộp trang | đổi địa chỉ trang => redirect rewrite | canonical
khác nhau trên | hiện khác nhau | lỗi trên iphone | lỗi trên safari => đa trình duyệt | trình duyệt | ma trận hỗ trợ
bản dùng thử | bản thử nghiệm | bản beta => pre release | beta | testflight
# ngành
cái cuối cùng | món cuối | tranh nhau mua | mua cùng lúc => tồn kho | reservation | race
đơn cũ đổi giá | sửa giá sau khi bán => snapshot bất biến
bán ra nước ngoài | bán sang | khách nước ngoài => thị trường | xuyên biên giới
vay tiền | cho vay | duyệt vay | chấm điểm vay => chấm điểm tín dụng | quyết định tự động
tự động từ chối | máy từ chối | máy quyết định => quyết định tự động
rửa tiền | chuyển nhiều tiền => hạn mức theo luật | kyc | phát hiện gian lận
bệnh viện công | cơ sở y tế => cơ sở kcb công lập | cấp độ
khám từ xa | gọi video bác sĩ => telehealth
sửa bệnh án | sửa hồ sơ => append only | mọi sửa đổi
thầy cô xem | giáo viên xem => giáo viên | theo vai và quan hệ
bằng cấp | giấy chứng nhận => chứng chỉ số
dùng nhiều hại mắt | chơi nhiều quá | nghiện => thời gian sử dụng | giới hạn thời gian
người lái | xe chạy => tài xế | vị trí
cân nặng | tính phí ship | tính cước => cước tính | trọng lượng
hàng dễ cháy | hàng cấm | pin lithium => hàng nguy hiểm
nộp hồ sơ | thủ tục hành chính | làm giấy tờ => hồ sơ tthc | tthc
tin giả | tin sai | nguồn tin | nguồn gốc ảnh => provenance | kiểm sự thật | nguồn gốc nội dung
giọng giả | giọng nói giả | ảnh giả | video giả | deepfake | máy làm | do máy => do ai tạo | nội dung tổng hợp
báo cáo bài | tố cáo bài | gỡ bài | xoá bài => báo cáo gỡ | notice and takedown
gợi ý nội dung | bảng tin | thuật toán đề xuất => đề xuất feed
khách thuê bao | công ty khách | khách doanh nghiệp => tenant
khách nghỉ dùng | khách chấm dứt | huỷ hợp đồng => vòng đời xoá tenant | xuất được toàn bộ
# giao diện
bấm không ăn | bấm không được | bấm mãi | nút không chạy | không bấm được => nút gửi | đang gửi | hover | vùng chạm
rê chuột | di chuột | trỏ chuột => hover
một tay | ngón cái | tay cầm => vùng ngón cái
xoay ngang | xoay điện thoại | nằm ngang => xoay màn hình
điện thoại gập | máy tính bảng | chia đôi màn hình => màn hình gập
tai thỏ | che mất => safe area | bị che
sai định dạng | nhập sai | nhập bậy | gõ sai => chuẩn hoá đầu vào | validate | lỗi gắn
dán mật khẩu | copy mật khẩu | tự điền => không chặn dán | autofill
captcha | chứng minh không phải robot => kiểm tra nhận thức | honeypot
đổi trang | chuyển trang | quay lại trang | gửi link bộ lọc | bộ lọc bị mất => bộ lọc | nằm trong url
xem trộm code | lộ mã nguồn | lộ code => source map
trang trắng | màn hình trắng | trắng màn hình => error boundary | trang lỗi
bao nhiêu phần trăm | thanh chạy | tải tới đâu => tiến độ
hỏi lại trước khi xoá | hỏi lại | xác nhận trước => dialog xác nhận | xác nhận
chữ dài | tên dài | chữ bị cắt => cắt chuỗi | giãn văn bản
kiểu chữ | chữ đẹp | chữ nhảy => font
chuyển cảnh | hiệu ứng trang => view transitions | animation
số to khó đọc | số có dấu chấm | viết ngày tháng | kiểu ngày tháng => theo locale | intl
trang giới thiệu | trang bán hàng => landing | trang công khai
# hệ thống, dữ liệu
hai máy chủ | nhiều máy chủ | thêm máy chủ => stateless | scale ngang | pub sub
tách ra nhiều service | khi nào tách | nên tách => tách dịch vụ | modular monolith
tự khởi động lại | đang chạy thì tắt | tắt giữa chừng | mất request => tắt êm | sigterm | checkpoint
khách gọi api | bán api | mở api => api công khai | api key
đổi api | api thay đổi | bỏ api cũ => phá vỡ | deprecation | phiên bản api
mật khẩu dài | mật khẩu mấy ký tự | đặt mật khẩu => chính sách mật khẩu | băm mật khẩu
đọc trộm | nhân viên đọc | nhân viên xem | admin xem | tò mò xem => truy cập đọc | nhật ký truy cập | mặt nạ động | audit log
mọi thiết bị | tất cả thiết bị | thoát hết => thu hồi | mọi phiên
mời người | thêm thành viên | mời đồng nghiệp => lời mời
tải file về | tải xuống => tải xuống | presigned
file nén | file zip | giải nén => file nén | zip
hôm nay chạy chưa | job không chạy | quên chạy => dead man | heartbeat
ai đang online | đang hoạt động | trực tuyến => presence
thông báo không tới | không nhận được mail | mail không tới => push | email
lưu file ở đâu | nơi lưu ảnh => object storage | bucket
# quy trình, vận hành
trước khi đưa cho khách | trước khi ra mắt | trước khi phát hành | sẵn sàng ra mắt => go no go | smoke test | test chấp nhận
rút ra bài học | bài học | nhìn lại => retro | retrospective | bài học lặp
ai lo | ai phụ trách | trách nhiệm | hỏi ai => chủ sở hữu | codeowners | các bên | có một chủ
vá trong bao lâu | bao lâu phải vá | vá lỗi => sla | ưu tiên vá | vá bảo mật
sửa gấp | vá gấp | sửa nóng => hotfix
nghỉ tết | ngày lễ | thứ sáu => đóng băng | freeze
server rẻ | server xịn | không có tiền | tiết kiệm tiền | giảm chi phí => rightsizing | spot | đúng cỡ | ngân sách tháng
quên tắt máy chủ | server bỏ không | máy thừa => tự huỷ | rightsizing
bấm nhầm lệnh | sửa tay trên server | gõ nhầm trên server => drift | thay đổi tay | break glass
sao lưu có chắc | bản sao lưu hỏng | sao lưu dùng được | sao lưu có dùng => khôi phục thử | toàn vẹn | diễn tập khôi phục
mã độc tống tiền | bị mã hoá hết | ransomware => backup bất biến | chống xoá
báo cáo sếp | báo cáo tiến độ | sếp hỏi => báo cáo tiến độ
họp nhiều | nhắn tin công việc | làm từ xa => async | quy ước giao tiếp
đối thủ | bên khác đang làm | sản phẩm tương tự => đối thủ
từ chối yêu cầu | nói không => out of scope | không làm
# AI, pháp lý
nhét lệnh | giấu lệnh | cài lệnh | lừa trợ lý | lệnh ẩn => prompt injection | nội dung ngoài | là dữ liệu
trợ lý | trợ lý xoá nhầm | bot xoá | bot làm sai | bot tự => agent | hành động hệ quả | không đảo ngược
nói mãi không dừng | nói mãi | không dừng | cãi nhau | tự chạy hoài => vòng lặp agent | max turns | trần số bước
đổi mô hình | mô hình mới | nâng model => đổi model | model id ghim
chấm điểm ai | đo chất lượng ai | ai có tốt không | kiểm tra ai => bộ eval | eval
trả lời theo tài liệu | có nguồn không | lấy ở đâu ra => trích dẫn
dữ liệu của tôi có bị dùng để dạy | dùng dữ liệu để dạy | lấy dữ liệu huấn luyện => dữ liệu huấn luyện | mục đích huấn luyện
đưa thông tin khách cho ai | gửi dữ liệu cho chatgpt | dán dữ liệu khách => pii bị che | gửi tới llm | che pii
ký giấy đồng ý | giấy đồng ý | đồng ý bằng miệng => kênh khác | bản ghi đồng ý
rút lại | không đồng ý nữa | đổi ý không cho => rút đồng ý
người mất | người đã chết | qua đời => tử vong
tuyển dụng | ứng viên | hồ sơ xin việc => tuyển dụng nhân sự
thanh tra | kiểm tra đột xuất | đoàn kiểm tra | đi kiểm toán => bằng chứng kiểm soát | kiểm toán | hồ sơ
chứng nhận bảo mật | khách hỏi bảo mật | khách đòi chứng nhận => soc 2 | iso iec 27001 | trust center
mở mã nguồn | cho người khác dùng | đưa lên github => mã nguồn mở | license | repo công khai
người ngoài gửi | gửi code | góp code => đóng góp | dco | contributing
thuê ngoài | thuê người làm | freelancer => freelancer | chuyển giao quyền
# kỹ thuật chung (2)
nhập quá dài | chữ quá dài | dán quá nhiều => độ dài chuỗi | giới hạn tài nguyên | kích thước body
máy chủ sai giờ | giờ máy sai | đồng hồ sai => ntp | đồng hồ máy chủ
giờ sai | sai giờ | lệch giờ | sai ngày | lệch ngày => múi giờ | utc | iana
quá nhiều kết nối | hết kết nối | đầy kết nối => pool kết nối | pgbouncer
nhiều tab | mở hai tab => tab | hai thao tác đồng thời
code ai viết | tin được không | tin ai viết code => do ai sinh | reviewer độc lập | hỗ trợ ai
mấy người duyệt | người phải duyệt | cần ai duyệt | phải duyệt => approval | người khác tác giả
phải có test không | sửa bug cần gì | sửa lỗi xong => test tái hiện
test gọi thật | test gửi mail thật | test chạm dữ liệu thật => record replay | sandbox
ai chạy test | quên chạy test => required check | hook cục bộ | ci chạy test
code không ai hiểu | thiếu tài liệu | không có tài liệu => readme | runbook | bản đồ mã
tài liệu cũ | tài liệu sai | tài liệu lỗi thời => ngày xem lại | drift | updated
thay đổi giao diện | sợ vỡ | đổi css => visual regression
đăng nhập trong test | test đăng nhập => storagestate | luồng chính
# sản phẩm, ngành
trang quản trị | trang admin => quản trị | deny by default | mfa
app treo trên máy khách | không biết lý do | khách báo lỗi | lỗi trên máy khách => crash reporting | theo dõi lỗi | lỗi phía client
tắt javascript | không có javascript | chặn js => không js | js tải
chia sẻ facebook | chia sẻ bài | gửi link zalo | ảnh khi chia sẻ => opengraph | open graph | metadata seo
nhiều chi nhánh | nhiều công ty | nhiều cửa hàng | nhiều khách hàng dùng chung => tenant id | multi tenant | nhiều tenant
đếm ngược | hết khuyến mãi | hạn khuyến mãi => valid from | khuyến mãi
đếm hàng | đếm lại số lượng | lệch kho | thiếu hàng trong kho => kiểm kê | tồn kho
gửi cho bảo hiểm | gửi bảo hiểm => bhyt | bảo hiểm thương
gian lận khi thi | gian lận thi | làm bài hộ => thi đánh giá trực tuyến
rớt mạng khi thi | thi bị rớt mạng => tự lưu câu trả lời
tiền đô | ngoại tệ | đổi tiền | usd => tỷ giá | mã tiền | currency
cắm usb | cổng usb | cổng kết nối => uart | giao diện ngoài | boot
cho thuê phần mềm | bán phần mềm theo tháng => saas | gói | tenant
người bán hàng giả | hàng giả | shop lừa => danh tính người bán | tạm ngừng | marketplace
giá hiển thị thiếu phí | phí ẩn | thêm phí => giá và chi phí hiển thị | thuế phí
địa chỉ giao | sửa địa chỉ | tỉnh thành | quận huyện => địa chỉ | chính quyền địa phương
in mã vạch | mã vạch | mã qr => gs1 | mã định danh
bản quyền nhạc | dùng nhạc | dùng font | dùng hình => quyền sử dụng | asset media | license
# giao diện (2)
chữ chạy | rối mắt | chạy ngang màn hình | tự chuyển ảnh => tự chuyển động | chuyển động tự động | nút tạm dừng
tốc độ tải trang | web nhanh | tải nhanh | vào web nhanh => core web vitals | lighthouse | ngân sách trang
bao nhiêu màu | màu thương hiệu | màu công ty | bảng màu => token gốc | mã màu | tên token
không biết bấm đâu | không biết làm gì tiếp | rối rắm | khó dùng | khó sử dụng => hành động chính | hướng dẫn hành động | thứ bậc
người dùng bị lạc | không tìm thấy nút | tìm chức năng => điều hướng | bỏ qua tới nội dung | tìm kiếm
bấm gửi rồi sao | gửi xong không thấy | bấm lưu không thấy => trạng thái thành công | trạng thái đang gửi
bắt buộc điền | dấu sao đỏ | ô nào bắt buộc => ô bắt buộc
lỗi ở ô nào | báo lỗi ở đâu | sai ô nào => ô lỗi đầu tiên | lỗi gắn | ánh xạ về đúng ô
nhiều bước | qua nhiều trang => multi step | nhiều bước | cùng quy trình
gợi ý khi gõ | hiện gợi ý => autocomplete | combobox
nhiều quảng cáo | quảng cáo che => quảng cáo | cls
bật thông báo | thông báo phiền | thông báo làm phiền => push | xin quyền
# backend, dữ liệu, vận hành
chống bot | đăng ký hàng loạt | tài khoản ảo | nick ảo => honeypot | rate limit cho form | phát hiện lạm dụng
không có tài khoản vẫn | chưa đăng nhập vẫn | gõ link vào thẳng | vào thẳng link => xác thực phân quyền | route bảo vệ | không công khai
đổi mật khẩu xong | máy khác vẫn đăng nhập => phiên có hết hạn | thu hồi
mất điện thoại | mất máy | đổi điện thoại | mất trộm | máy bị trộm => thu hồi | keychain | passkey
không thấy email | không gửi được mail | chưa nhận mail | mail xác nhận => outbox | dead letter | retry job
tin nhắn tới muộn | sai thứ tự | tin nhắn lộn xộn => thứ tự | số thứ tự
báo cáo chạy lâu | xuất báo cáo lâu | báo cáo làm chậm => replica | bảng tổng hợp | tác vụ dài
dữ liệu lớn | hàng triệu dòng | nhiều dòng => phân vùng | theo lô | keyset
chép database | copy dữ liệu thật | lấy dữ liệu thật => ẩn danh hoá | dữ liệu cá nhân thật
một ít khách | thử với ít khách | mở cho vài người | từng nhóm khách => canary | staged rollout | bật dần
giờ nào nên cập nhật | cập nhật lúc nào | đưa bản mới lúc nào => giờ cao điểm | cửa sổ
kiểm tra web còn sống | biết web còn chạy | web có chạy không => uptime check | healthz | synthetic
báo động lúc nửa đêm | gọi dậy => page | người trực
xem hệ thống có khoẻ | tình trạng hệ thống => dashboard | metric red | healthz
hosting | thuê hosting | thuê máy chủ | thuê cloud => nhà cung cấp | cloud | hạ tầng
tự dựng hay mua | mua hay làm | thuê hay tự làm => tự host | managed
# sản phẩm, pháp lý, AI
bên cung cấp | nhà thầu | đối tác xử lý => bên xử lý | nhà cung cấp | dpa
khách bị lộ | dữ liệu khách bị lộ | làm lộ thông tin | lộ thông tin => vi phạm dữ liệu | thông báo vi phạm | lộ dữ liệu
trang chính sách | viết chính sách | thông tin trên web => privacy notice | thông báo quyền riêng tư
xem tôi có gì | biết gì về tôi => quyền truy cập | tải dữ liệu
nghe lén khách | ghi âm cuộc gọi | quay màn hình khách => session replay | nội dung riêng tư
đúng tài liệu | theo tài liệu công ty | tài liệu nội bộ => rag | trích dẫn | bộ eval
ai chọn sai công cụ | dùng nhầm công cụ => eval chọn tool | allowlist tool
nhiều con ai | nhiều trợ lý | nhiều bot => agent con | topology | subagent
ai đọc được tài liệu mật | ai lộ thông tin => lọc theo quyền | acl | pii
khách kiện | bị kiện | tranh chấp với khách => hợp đồng | bằng chứng | điều khoản
bao nhiêu tiền | làm hết bao nhiêu | kinh phí => ngân sách | ước lượng | chi phí
sếp muốn | khách hối | gấp quá | làm gấp => hạn thật | cắt could | không hạ cổng
ý tưởng hay | có nên làm | đáng làm không => bằng chứng nhu cầu | rice | giả định
viết yêu cầu | mô tả tính năng | tả chức năng => spec | given when then | tiêu chí chấp nhận
bắt đầu dự án | dự án mới | khởi động dự án => project md | phát biểu vấn đề | walking skeleton
tiếp quản dự án | nhận dự án cũ | dự án có sẵn => dự án có sẵn | viết ngược
# mọi mảng
api chậm | server chậm | hệ thống chậm | phản hồi chậm | thời gian phản hồi => p95 | độ trễ | latency
chatbot chậm | bot chậm | trả lời chậm => stream | thời gian tới token | ttft
số lần gọi | gọi bao nhiêu lần | chặn bớt | hạn chế gọi => rate limit | hạn mức | giới hạn tốc độ
mấy lớp | hai lớp | xác thực thêm => mfa | xác thực mạnh
hai lần | nhiều lần => idempotent | khử trùng | idempotency
quán net | máy công cộng | dùng chung máy | quên đăng xuất => hết hạn idle | phiên có hết hạn
ảnh đại diện | quá lớn | ảnh quá to | hình quá to => giới hạn kích thước | ảnh được giải mã | thumbnail
hỏi đáp thường gặp | câu hỏi thường gặp | cần hỗ trợ thì | liên hệ hỗ trợ => faq | trợ giúp | tài liệu người dùng
từ đầu | làm lại từ đầu | dựng lại từ đầu | phục hồi máy chủ => dựng lại được | khôi phục được toàn bộ | tài khoản sạch
kiểu dữ liệu | sai kiểu => type checker | kiểm kiểu | typescript strict
mất khoá | mất ví | mất seed => quản lý khoá | hsm | hardware wallet
phải ghi chú | phải ghi rõ | có phải ghi | dán nhãn => gắn dấu hiệu | có nhãn | gắn nhãn
có nên đổi | mới ra | đổi ngay => đổi model | nâng phiên bản | eval regression
phụ thuộc ngày giờ | phụ thuộc giờ | ngày giờ => thời gian giả | clock giả | đồng hồ giả
từ ngoài internet | truy cập từ ngoài | mở ra internet | mở cổng => địa chỉ public | ingress | 127 0 0 1
cách tính lương | bí mật kinh doanh | dữ liệu mật => dữ liệu nhạy cảm | phân loại dữ liệu
chụp lại lỗi | ảnh lỗi | gửi ảnh lỗi | video lỗi => screenshot | trace video
hoãn lại | tạm hoãn | để sau => backlog | nợ kỹ thuật | cut line
tắt tính năng ai | không muốn dùng ai | không cần ai => ai tắt được
xem ai làm gì | ai đang làm gì | bot đang làm gì => kế hoạch bước | nhật ký hành động | minh bạch
bản cũ của api | app cũ gọi | khách dùng bản cũ => tương thích ngược | phiên bản api | deprecation
xin thêm tiền | vượt ngân sách | quá ngân sách | tốn quá => ngân sách | circuit breaker | cảnh báo tenant
hai người cùng bấm | bấm cùng lúc | đặt cùng lúc => race | đồng thời | advisory
đặt chỗ | đặt vé | giữ chỗ | đặt bàn => reservation | hạn mức ghế | ttl
số dư âm | số dư sai | âm tiền => số dư | không âm | sổ cái
điểm thưởng | tích điểm | ví điểm => sổ cái | số nguyên đơn vị
tính thuế | sai thuế | thuế suất => thuế | làm tròn
nhân viên hỗ trợ xem | chăm sóc khách | tổng đài viên => nhân viên hỗ trợ | mặt nạ động
xem lịch sử | lịch sử sửa | ai sửa trước => phiên bản bất biến | append only | bảng lịch sử
tải trang lần đầu | lần đầu vào | mở lần đầu => js initial | entry js | khởi động lạnh
hình không hiện | ảnh không hiện | ảnh lỗi link => alt | fallback
nội dung tiếng việt | gõ tiếng việt | gõ telex | bộ gõ => ime | telex | nfc
từ ngữ không thống nhất | gọi tên khác nhau | nhiều tên gọi => glossary | thuật ngữ
trang dài quá | cuộn mãi | danh sách dài => phân trang | infinite
nút ở đâu | vị trí nút | sắp xếp màn hình => bố cục | vùng ngón cái | hành động chính
xem trước khi đăng | bản xem trước | cho khách xem trước => preview | staging
đăng bài hẹn giờ | duyệt bài | biên tập => nội dung xuất bản | lịch sử chỉnh sửa | nội dung có quy trình
máy ảnh | quét mã | micro => quyền thiết bị | info plist
đổi tên miền | hết hạn hosting | dịch vụ hết hạn => phụ thuộc có hạn | redirect
học viên | khoá học | bài giảng | lớp học => học sinh | lms | học tập
trẻ học online | trẻ dùng app | con dùng app => trẻ em | tài khoản trẻ em | mặc định riêng tư
khám bệnh online | đặt lịch khám | kết quả xét nghiệm => telehealth | hồ sơ bệnh án | kết quả
kho lạnh | hạn sử dụng | hết date => fefo | hạn dùng
xe tải | giao trễ | giao chậm => eta | sla | hãng vận chuyển
người dân | công dân | nộp online | dịch vụ công => dvc quốc gia | tthc | vneid
tin nhắn mã hoá | mã hoá đầu cuối | đọc được tin nhắn => mã hoá đầu cuối | nội dung riêng tư
khoá màn hình | màn hình khoá | mở app bằng vân tay => sinh trắc | keychain
kiểm tra trước khi gộp | chặn code lỗi | code lỗi lọt => required check | cổng ci | nhánh mặc định
ci lâu | ci chậm | build lâu => thời gian ci | cache dependency | ngân sách thời gian
ci tốn tiền | ci tốn phút => ci không chạy thừa | path filter
cài thư viện mới | thêm thư viện | gói npm | thư viện lạ => dependency mới | thêm phụ thuộc
nhiều thư viện quá | thư viện nặng | gói nặng => tỉa | phụ thuộc thừa | không hai thư viện
đường dẫn đẹp | link thân thiện | đổi url => canonical | url theo locale | redirect
kết nối ngân hàng | nối ngân hàng | tích hợp momo | tích hợp vnpay => psp ngân hàng | sandbox | iso 20022
# mọi mảng (2)
không nhận được hàng | chưa nhận hàng | chưa thấy hàng => pod | chứng từ vận chuyển | trạng thái lô hàng
không cần mật khẩu | khỏi mật khẩu | không nhớ mật khẩu => passkey | webauthn
gửi cho nhiều người | gửi hàng loạt | nghẽn | tắc nghẽn => pub sub | backpressure | tách hàng đợi | giới hạn đồng thời
app an toàn không | có an toàn không | khách hỏi an toàn => trust center | bằng chứng tuân thủ | soc 2
cho người khác xem | xem bản thử | gửi link xem thử | demo cho khách => preview deployment | preview environment | preview
trùng số | trùng mã | số nhảy cóc | số liên tục => sinh số liên tục | sequence | unique | duy nhất
ai được xoá | ai có quyền | quyền xoá | giới hạn quyền => kiểm quyền | phân quyền tập trung | quyền xoá backup
không dùng nữa | bỏ hệ thống cũ | dừng dịch vụ | đóng dịch vụ => ngừng dịch vụ | deprecation | dọn định kỳ
họp hằng ngày | họp nhanh | báo cáo hằng ngày => async | nhịp cố định | bàn giao
ký tự lạ | nhập mã độc | nhập linh tinh | phá database => tham số hoá | validate allowlist | mọi đầu vào
ghi hình màn hình | quay lại thao tác | xem khách thao tác => session replay
test mọi thứ | cần viết test | test cái gì | có cần test => chiến lược | theo rủi ro | test chấp nhận
xin nhiều thông tin | hỏi nhiều thông tin | thu thập nhiều | đòi nhiều thông tin => trường cần cho mục đích | thu thập dữ liệu tối thiểu | tối thiểu hoá
máy nóng | quạt kêu | ngốn cpu | ngốn ram | tốn ram => bộ nhớ có ngân sách | năng lượng | profiling
"""

Form = Callable[[str], str]
Gram = tuple[str, ...]  # một hoặc nhiều âm tiết liền nhau
Idf = Callable[[str], float]


class FindError(Exception):
    """Không đọc được đầu vào hoặc đầu vào không dùng được: exit 2."""


@functools.cache
def _stem(word: str) -> str:
    """Số nhiều tiếng Anh về số ít; âm tiết tiếng Việt không kết thúc bằng `s` nên không bị đụng."""
    if not word.isascii() or len(word) <= 3 or word.endswith("ss") or not word.endswith("s"):
        return word
    return word[:-3] + "y" if word.endswith("ies") else word[:-1]


@functools.cache
def toned(word: str) -> str:
    """Khoá có dấu: chữ cái + dấu thanh tách riêng, để vị trí đặt dấu không còn ý nghĩa."""
    marks = unicodedata.normalize("NFD", word)
    base = unicodedata.normalize("NFC", "".join(c for c in marks if c not in TONES))
    return _stem(base) + "".join(c for c in marks if c in TONES)


@functools.cache
def folded(word: str) -> str:
    """Khoá không dấu."""
    marks = unicodedata.normalize("NFD", word.replace("đ", "d"))
    return _stem("".join(c for c in marks if not unicodedata.combining(c)))


def words(text: str) -> list[str]:
    return WORD_RE.findall(unicodedata.normalize("NFC", text).casefold())


@dataclasses.dataclass(frozen=True)
class Entry:
    id: str
    level: str
    scale: str | None
    text: str
    path: str
    line: int
    title: str
    heading: str
    fields: dict[str, str]  # tên trường trong WEIGHTS → chữ
    page: str  # cả module chứa mục


def _headings(core: Any, doc: Any) -> dict[int, str]:
    """Số dòng của mục → chuỗi đề mục bao nó (bỏ `# tiêu đề trang` và đề mục chung "Checklist")."""
    stack: dict[int, str] = {}
    found: dict[int, str] = {}
    for number, line in core._lines_outside_fences(doc.body, doc.body_offset + 1):
        if match := core.HEADING_RE.match(line):
            depth = len(match[1])
            stack = {level: name for level, name in stack.items() if level < depth}
            stack[depth] = match[2]
        else:
            found[number] = " / ".join(n for level, n in stack.items() if level > 1 and n != GENERIC_HEADING)
    return found


def load_entries(core: Any, framework: Path) -> tuple[list[Entry], list[str]]:
    """(mọi mục yêu cầu của khung, lỗi đọc của từng tệp)."""
    try:
        docs, errors = core.load_docs(framework)
    except (OSError, UnicodeDecodeError) as exc:
        raise FindError(f"không đọc được {framework}: {exc}") from exc
    entries: list[Entry] = []
    for doc in docs:
        if not doc.items:
            continue
        headings = _headings(core, doc)
        for item in doc.items:
            body = core.NORM_TAIL_RE.split(item.text, maxsplit=1)[0]
            heading = headings.get(item.line, "")
            fields = {
                "mục": body,
                "đề mục": heading,
                "module": doc.title,
                "tệp": doc.rel,
                "ghi chú": item.text[len(body) :],
            }
            path = f"{doc.rel}.md"
            entries.append(
                Entry(item.id, item.level, item.scale, item.text, path, item.line, doc.title, heading, fields, doc.body)
            )
    if not entries:
        raise FindError(f"không có mục yêu cầu nào trong {framework}")
    return entries, list(errors)


def statuses(core: Any, blueprint: Path) -> tuple[dict[str, str], list[str]]:
    """(ID → `open`/`done`/`skipped`, cảnh báo) từ blueprint và backlog nó khai."""
    names = {mark: name for name, marks in STATUSES.items() for mark in marks}
    found: dict[str, str] = {}
    warnings: list[str] = []
    for number, path in enumerate(core.blueprint_files(blueprint)):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            if number == 0:
                raise FindError(f"không đọc được {path}: {type(exc).__name__}") from exc
            warnings.append(f"không đọc được backlog {path.name}: {type(exc).__name__}")
            continue
        for line in text.splitlines():
            if match := core.ITEM_RE.match(line):
                found[match["id"]] = names[match["state"]]
    return found, warnings


@dataclasses.dataclass(frozen=True)
class Query:
    form: Form
    shown: dict[str, str]  # khoá → chữ người dùng gõ
    sequence: list[str]  # mọi âm tiết theo thứ tự, để so cụm
    terms: list[str]  # âm tiết được tính điểm, không trùng
    pairs: list[tuple[str, str]]
    synonyms: list[tuple[list[Gram], list[tuple[Gram, str]]]]  # (cách gọi đã gõ, còn lại)


@functools.cache  # đề mục, tên module, đường tệp lặp lại ở mọi mục cùng tệp
def _keys(form: Form, text: str) -> Gram:
    return tuple(map(form, words(text)))


def _grams(keys: Sequence[str], size: int) -> set[Gram]:
    return {tuple(keys[i : i + size]) for i in range(len(keys) - size + 1)}


@functools.cache
def _parts(phrase: Gram) -> frozenset[Gram]:
    """Dấu hiệu của một cách gọi: chính nó nếu là một âm tiết, không thì mọi cặp âm tiết liền nhau."""
    return frozenset(zip(phrase, phrase[1:])) or frozenset({phrase})


def _contains(keys: Sequence[str], phrase: Gram) -> bool:
    return phrase in _grams(keys, len(phrase))


def concepts() -> list[list[str]]:
    return [[name.strip() for name in line.split("|")] for line in CONCEPTS.strip().splitlines()]


def symptoms() -> list[tuple[list[str], list[str]]]:
    """(cách tả, thuật ngữ của khung) của từng dòng trong `SYMPTOMS`."""
    sides = [line.split("=>") for line in SYMPTOMS.strip().splitlines() if not line.startswith("#")]
    return [([n.strip() for n in told.split("|")], [n.strip() for n in meant.split("|")]) for told, meant in sides]


def _near(keys: Sequence[str], phrase: Gram) -> bool:
    """Các âm tiết của `phrase` có đủ, đúng thứ tự, chen tối đa `GAP` âm tiết khác ("trang web chậm")."""
    for start, key in enumerate(keys):
        if key == phrase[0]:
            rest = iter(keys[start + 1 : start + len(phrase) + (GAP if len(phrase) > 1 else 0)])
            if all(k in rest for k in phrase[1:]):
                return True
    return False


def parse_query(raw: Sequence[str]) -> Query:
    typed = words(" ".join(raw))
    form = folded if all(folded(w) == _stem(w) for w in typed) else toned
    sequence = [form(w) for w in typed]
    stop = {form(w) for w in words(STOPWORDS)}
    terms = list(dict.fromkeys(k for k in sequence if k not in stop)) or list(dict.fromkeys(sequence))
    pairs = list(dict.fromkeys(p for p in zip(sequence, sequence[1:]) if not stop.issuperset(p)))
    synonyms = []
    for names in concepts():
        phrases = [(_keys(form, name), name) for name in names]
        here = [phrase for phrase, _ in phrases if _contains(sequence, phrase)]
        if here:
            synonyms.append((here, [(phrase, name) for phrase, name in phrases if phrase not in here]))
    for told, meant in symptoms():
        here = [phrase for phrase in (_keys(form, name) for name in told) if _near(sequence, phrase)]
        if here:
            synonyms.append((here, [(_keys(form, name), name) for name in meant]))
    shown: dict[str, str] = {}
    for key, word in zip(sequence, typed):
        shown.setdefault(key, word)
    return Query(form, shown, sequence, terms, pairs, synonyms)


def _wanted(query: Query) -> set[Gram]:
    """Mọi âm tiết và cặp âm tiết mà việc tính điểm hỏi tới; phần chữ còn lại của khung không cần ghi chỉ mục."""
    phrases = [*query.pairs, *((term,) for term in query.terms)]
    for here, others in query.synonyms:
        phrases += [*here, *(phrase for phrase, _ in others)]
    return {gram for phrase in phrases for gram in (*_parts(phrase), *((key,) for key in phrase))}


def _count(keys: Gram, wanted: set[Gram], starts: set[str]) -> dict[Gram, int]:
    """Số lần mỗi phần tử của `wanted` có trong `keys`; `starts`: âm tiết đầu của chúng."""
    found: dict[Gram, int] = {}
    for at, key in enumerate(keys):
        if key in starts:
            for gram in ((key,), keys[at : at + 2]):
                if gram in wanted:
                    found[gram] = found.get(gram, 0) + 1
    return found


@dataclasses.dataclass(frozen=True)
class Indexed:
    fields: dict[str, dict[Gram, int]]
    length: int  # số âm tiết của trường "mục"


def _index(form: Form, entry: Entry, wanted: set[Gram], starts: set[str]) -> Indexed:
    fields = {name: _count(_keys(form, text), wanted, starts) for name, text in entry.fields.items()}
    return Indexed(fields, len(_keys(form, entry.fields["mục"])))


def _seen(documents: Iterable[Iterable[Gram]]) -> dict[Gram, int]:
    """Mỗi phần tử có trong bao nhiêu tài liệu."""
    return Counter(gram for document in documents for gram in document)


def _has(doc: Indexed, name: str, phrase: Gram) -> bool:
    return _parts(phrase) <= doc.fields[name].keys()


def _typed_value(query: Query, phrase: Gram, idf: Idf) -> float:
    """Giá trị của chính chữ người dùng gõ nếu khớp: cách gọi tương đương được tính ít nhất bằng chừng đó."""
    value = sum(idf(k) for k in phrase if k in query.terms)
    # cùng cách cộng của cụm ở `_score`: n âm tiết có n-1 cặp, mỗi cặp được trung bình IDF
    return value * (1 + PHRASE_BONUS * (len(phrase) - 1) / len(phrase))


def _typed(query: Query, doc: Indexed, idf: Idf, weights: dict[str, float]) -> tuple[float, set[str], list[str]]:
    """(điểm, âm tiết đã khớp, lý do) của chính chữ người dùng gõ."""
    score = 0.0
    covered: set[str] = set()
    why: list[str] = []
    for term in query.terms:
        found = [name for name in weights if (term,) in doc.fields[name]]
        if found:
            score += idf(term) * sum(weights[n] for n in found)
            covered.add(term)
            why.append(f"{query.shown[term]}: {', '.join(found)}")
    for pair in query.pairs:
        found = [name for name in weights if pair in doc.fields[name]]
        if found:
            score += PHRASE_BONUS * (idf(pair[0]) + idf(pair[1])) / 2 * sum(weights[n] for n in found)
            why.append(f"cụm “{query.shown[pair[0]]} {query.shown[pair[1]]}”: {', '.join(found)}")
    return score, covered, why


def _score(query: Query, doc: Indexed, idf: Idf, length: float) -> tuple[float, list[str]]:
    """(điểm, lý do khớp) của một mục; `length` = độ dài chữ của mục so với trung bình (mục dài khớp ngẫu nhiên hơn)."""
    weights = {**WEIGHTS, "mục": WEIGHTS["mục"] / (0.5 + 0.5 * length)}
    score, covered, why = _typed(query, doc, idf, weights)
    for here, others in query.synonyms:  # mỗi khái niệm chỉ tính cách gọi khớp mạnh nhất, không cộng dồn
        best: tuple[float, list[str], str] = (0.0, [], "")
        typed_value = max(_typed_value(query, phrase, idf) for phrase in here)
        for there, name_there in others:
            found = [n for n in weights if _has(doc, n, there) and not any(_has(doc, n, h) for h in here)]
            if found:
                gain = max(sum(map(idf, there)), typed_value) * sum(weights[n] for n in found)
                best = max(best, (gain, found, name_there), key=lambda row: row[0])
        gain, found, name_there = best
        if found:
            score += SYNONYM_WEIGHT * gain
            covered.update(k for phrase in here for k in phrase if k in query.terms)
            why.append(f"đồng nghĩa “{name_there}”: {', '.join(found)}")
    return score * (0.3 + 0.7 * len(covered) / len(query.terms)), why


def _rarity(total: int, seen: int) -> float:
    """IDF: thứ hiếm trong `total` tài liệu nặng hơn thứ có ở nhiều tài liệu."""
    return math.log(1 + (total - seen + 0.5) / (seen + 0.5))


def _pages(query: Query, entries: Sequence[Entry]) -> dict[str, float]:
    """Đường tệp → module ấy nói về câu hỏi tới đâu (0–1, BM25 trên cả tệp). Văn xuôi của module tả tình huống bằng
    lời thường nhiều hơn chữ của mục."""
    weight: dict[Gram, float] = {**{(term,): 1.0 for term in query.terms}, **dict.fromkeys(query.pairs, 1.0)}
    for _, others in query.synonyms:
        for phrase, _ in others:
            for gram in _parts(phrase):
                weight[gram] = weight.get(gram, 0.0) + 1 / len(others)
    pages = {path: _keys(query.form, text) for path, text in {e.path: e.page for e in entries}.items()}
    average = sum(map(len, pages.values())) / len(pages) or 1.0
    starts = {gram[0] for gram in weight}
    counts = {path: _count(keys, set(weight), starts) for path, keys in pages.items()}
    seen = _seen(counts.values())
    scores = {}
    for path, found in counts.items():
        damp = 1.2 * (0.25 + 0.75 * len(pages[path]) / average)
        scores[path] = sum(
            weight[gram] * _rarity(len(pages), seen[gram]) * 2.2 * n / (n + damp) for gram, n in found.items()
        )
    top = max(scores.values()) or 1.0
    return {path: score / top for path, score in scores.items()}


def split_ids(raw: Sequence[str], ids: Sequence[str]) -> tuple[dict[str, tuple[int, str]], list[str]]:
    """(ID → (bậc, lý do), phần còn lại của câu hỏi). Bậc 2: khớp trọn; bậc 1: khớp tiền tố."""
    tokens = " ".join(raw).split()
    hits: dict[str, tuple[int, str]] = {}
    rest: list[str] = []
    for token in tokens:
        word = token.strip(".,;:()[]`'\"?!*")
        wanted = word.upper()
        alone = len(tokens) == 1 and len(word) > 1 and word.isupper()
        exact = wanted in ids
        prefixed = ("-" in word or alone) and ID_WORD_RE.fullmatch(word)
        matched = [i for i in ids if i == wanted or (not exact and prefixed and i.startswith(wanted))]
        for item_id in matched:
            tier = (2, f"ID trọn {wanted}") if exact else (1, f"tiền tố ID {wanted}")
            hits[item_id] = max(hits.get(item_id, tier), tier)
        if not matched:
            rest.append(token)
    return hits, rest


def rank(entries: Sequence[Entry], raw: Sequence[str]) -> list[tuple[Entry, float, list[str]]]:
    """Mục khớp câu hỏi, tốt nhất trước. Câu hỏi không có chữ nào → mọi mục theo ID."""
    ordered = sorted(entries, key=lambda e: e.id)
    if not " ".join(raw).strip():
        return [(e, 0.0, []) for e in ordered]
    hits, rest = split_ids(raw, [e.id for e in ordered])
    query = parse_query(rest)
    scored: dict[str, tuple[float, list[str]]] = {}
    if query.terms:
        wanted = _wanted(query)
        starts = {gram[0] for gram in wanted}
        docs = [_index(query.form, e, wanted, starts) for e in ordered]
        frequency = _seen({gram for found in doc.fields.values() for gram in found} for doc in docs)

        def idf(key: str) -> float:
            return _rarity(len(docs), frequency.get((key,), 0))

        pages = _pages(query, ordered)
        average = sum(doc.length for doc in docs) / len(docs) or 1.0
        for entry, doc in zip(ordered, docs):
            score, why = _score(query, doc, idf, doc.length / average)
            if score > 0:
                factor = RETIRED_FACTOR if entry.text.startswith(RETIRED_PREFIX) else 1.0
                scored[entry.id] = (score * factor * (1 + PAGE_WEIGHT * pages[entry.path]), why)
    found = []
    for entry in ordered:
        tier, reason = hits.get(entry.id, (0, ""))
        score, why = scored.get(entry.id, (0.0, []))
        if tier or score:
            found.append((tier, score, entry, [reason, *why] if tier else why))
    found.sort(key=lambda row: (-row[0], -row[1], row[2].id))
    return [(entry, round(score, 4), why) for _, score, entry, why in found]


def _blueprint(core: Any, args: argparse.Namespace) -> tuple[dict[str, str] | None, list[str]]:
    path = args.blueprint or core.project_dir() / "BLUEPRINT.md"
    if args.blueprint is None and not path.exists():
        if args.status:
            raise FindError(f"--status cần blueprint; không có {path}")
        return None, []
    return statuses(core, path)


def search(core: Any, args: argparse.Namespace) -> tuple[list[dict[str, Any]], int, list[str]]:
    """(kết quả đã cắt theo --limit, tổng số khớp, cảnh báo)."""
    entries, errors = load_entries(core, args.framework)
    state, warnings = _blueprint(core, args)
    if args.level:
        entries = [e for e in entries if e.level == args.level]
    if args.status:
        assert state is not None  # _blueprint đã báo lỗi khi thiếu
        entries = [e for e in entries if state.get(e.id, "none") == args.status]
    ranked = rank(entries, args.query)
    results = [
        {
            "id": e.id,
            "level": e.level,
            "scale": e.scale,
            "status": None if state is None else state.get(e.id, "none"),
            "path": e.path,
            "line": e.line,
            "module": e.title,
            "heading": e.heading,
            "text": e.text,
            "score": score,
            "matched": why,
        }
        for e, score, why in ranked[: args.limit]
    ]
    return results, len(ranked), errors + warnings


def _render(result: dict[str, Any]) -> str:
    level = result["level"] + (f"@{result['scale']}" if result["scale"] else "")
    state = f"  [{result['status']}]" if result["status"] else ""
    text = result["text"]
    if len(text) > TEXT_SHOWN:
        text = text[:TEXT_SHOWN].rstrip() + "…"
    lines = [f"{result['id']}  {level}{state}  {result['path']}:{result['line']}", f"  {text}"]
    if result["matched"]:
        lines.append(f"  khớp: {'; '.join(result['matched'])}")
    return "\n".join(lines)


def run(core: Any, args: argparse.Namespace) -> int:
    """Exit 0 có kết quả · 1 không có · 2 đầu vào sai hoặc không đọc được."""
    if not words(" ".join(args.query)) and not (args.level or args.status):
        print("✗ cần chữ cần tìm, --level hoặc --status", file=sys.stderr)
        return 2
    try:
        results, total, warnings = search(core, args)
    except FindError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2
    for warning in warnings:
        print(f"⚠ {warning}", file=sys.stderr)
    query = " ".join(args.query)
    if args.json:
        print(json.dumps({"query": query, "total": total, "results": results}, ensure_ascii=False, indent=2))
    elif results:
        print("\n".join([*map(_render, results), f"{len(results)}/{total} mục khớp"]))
    if not results:
        print(f"✗ không có yêu cầu nào khớp “{query}” với bộ lọc đã chọn", file=sys.stderr)
    return 0 if results else 1


def _limit(raw: str) -> int:
    value = int(raw)
    if value < 1:
        raise argparse.ArgumentTypeError("cần số nguyên từ 1")
    return value


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("query", nargs="*", metavar="CHỮ", help="chữ, ID hoặc tiền tố ID cần tìm")
    parser.add_argument("--level", type=str.upper, choices=("MUST", "SHOULD", "MAY"), help="mức ghi trong khung")
    parser.add_argument(
        "--status", choices=tuple(STATUSES), help="trạng thái trong blueprint (none: không có trong blueprint)"
    )
    parser.add_argument("--blueprint", type=Path, help="mặc định: BLUEPRINT.md ở gốc dự án, nếu có")
    parser.add_argument("--limit", type=_limit, default=LIMIT, help=f"số kết quả tối đa (mặc định {LIMIT})")
    parser.add_argument("--json", action="store_true", help="đầu ra JSON")


def register(sub: Any, core: Any) -> None:
    parser = sub.add_parser("find", help="tìm yêu cầu của khung theo chữ, ID, mức, trạng thái")
    add_arguments(parser)
    parser.set_defaults(fn=lambda args: run(core, args))
