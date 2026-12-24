---
title: Gu theo ngành
kind: method
updated: 2026-12-23
---

# Gu theo ngành

> Dùng trong `/ui-design` khi dựng **màn mới hoặc đổi hướng**. Sửa nhỏ và mở rộng màn theo hệ sẵn có thì bỏ qua.
> Nguyên tắc: **quen ở cấu trúc, riêng ở biểu đạt**. Người dùng thấy trang lạ kiểu là xấu hơn dù trang đơn giản [1],
> nên giữ quy ước màn của ngành và tạo nét riêng bằng chữ, hình, màu, chuyển động. Dự án đã có thương hiệu thì thương hiệu thắng.

**Mục lục:** [Cách dùng](#1-cách-dùng) · [Bảng ngành](#2-bảng-ngành) · [Chuyển động](#3-chuyển-động-theo-ngành) · [Ngành chưa có](#4-ngành-chưa-có-trong-bảng) · [Nguồn](#nguồn).

## 1. Cách dùng

1. Lấy dòng ngành ở §2 vào [brief](../templates/DESIGN-BRIEF.md) làm gợi ý. Xem thêm ảnh màn cùng loại việc trên bản chạy hoặc
   tài liệu chính chủ (`/ui-reference`); bảy mẫu cho kết quả tốt hơn một hoặc ba mẫu [2]. Chỉ học, không chép.
2. Chọn hướng theo [quy trình thiết kế giao diện](interface-design-workflow.md) §3. Khi cần chọn gu, **hỏi người dùng hoặc
   người đánh giá**, đừng thay bằng lựa chọn của agent.
3. Chạy `verify-render.mjs` ở 1280, 375 và 320 px. Ở 375 px, nút của việc chính phải thấy ngay ở màn đầu hoặc dính đáy.
4. Thêm chuyển động theo §3, nếu thao tác chính cần.

**Không bắt buộc dựng ba hướng rồi giao agent chọn.** Cách đó đã thử trên 12 ngành và chỉ thắng cách cũ 6/12 theo người đánh giá, trong khi
agent chọn nó 12/12 (ADR-0179, `docs/ops/INDUSTRY-TASTE-PREREG.md` của repo khung). Các nhà thiết kế cũng chỉ chọn trùng nhau 62,4 % số cặp [3].

## 2. Bảng ngành

Bốn trục gu theo thứ tự: mật độ (dày/vừa/thoáng) · nền (sáng/tối) · chủ đạo (chữ/ảnh) · một hay nhiều việc trên màn. Đây
là bốn điểm nhà thiết kế bất đồng nhiều nhất [4]. Cột trục, nét riêng và chuyển động là **suy luận**, dùng làm điểm xuất phát.

Cột nguồn nói về hai cột quy ước và màu: **Đ** là đã đếm trên sản phẩm thật (thấy/số đã tra) [5]; **M** là đọc mã website mẫu,
chưa xem bản chạy [6]; **S** là suy luận, phải tra lại trước khi dựa vào. Màu là hiện trạng thị trường, không phải lệnh chọn.

### Ứng dụng vận hành

| Ngành | Giữ quen | Màu thị trường | Trục gu | Nét riêng nên thử · nên tránh | Chuyển động riêng của ngành | Nguồn |
|---|---|---|---|---|---|---|
| Khách sạn, nhà trọ | Lưới phòng × ngày, mỗi đặt phòng một thanh (5/6); nợ hiện ngay trên lịch hoặc danh sách hôm nay (4/6) | Hồng đỏ, cam, đỏ tím, xanh dương | dày · sáng · chữ · nhiều | Tông ấm, thanh phòng như thẻ chìa khoá · tránh hero trong màn trực ca | Trả phòng: thanh khách trượt về thẻ chìa; giao phòng thì trượt ra | Đ |
| Tài chính, kế toán | Nợ tách quá hạn và chưa đến hạn (4/4); số dư và cờ đối soát (4/4) | Xanh dương, chàm 5/8 | dày · sáng · chữ · nhiều | Chữ số bảng làm nhân vật chính · tránh tô xanh đỏ mọi con số | Dòng đã đối soát khép vào cặp chứng từ của nó | Đ |
| Giá vàng, giao dịch | Biểu đồ nến lớn, giá hiện tại luôn thấy, đổi khung giờ một chạm | Chưa đo | dày · tối · chữ · nhiều | Một màu nhấn ngoài cặp tăng/giảm · tránh hiệu ứng nhấp nháy theo giá | Nến cuối lớn lên theo giá thật; số chỉ đổi màu một nhịp ngắn | S |
| Y tế, phòng khám | Lịch ngày mỗi bác sĩ một cột (4/5); đổi trạng thái vắng, huỷ ngay trên lịch (5/5) | Xanh dương, xanh ngọc | vừa · sáng · chữ · nhiều | Khoảng thở quanh cảnh báo · tránh màu cảnh báo cho trang trí | Người bệnh đã đến: ô hẹn chuyển sang hàng chờ của đúng bác sĩ | Đ |
| Nhà hàng, bếp | Bàn tô theo tình trạng kèm thời gian mở (3/3); thẻ đơn có đồng hồ (3/3) | Đỏ, đỏ cam 3/3 | dày · tối ở bếp · chữ · một | Chữ đọc được từ hai mét · tránh nút nhỏ cho tay ướt | Món xong: phiếu rút khỏi thanh kẹp, phiếu sau dồn lên | Đ |
| Spa, làm đẹp, đặt lịch | Lịch ngày mỗi nhân viên một cột (4/6); bấm ô trống để tạo hẹn (4/6) | Không có quy ước | vừa · sáng · chữ · nhiều | Bảng màu theo không gian tiệm · tránh hồng mặc định | Kéo hẹn, khối bắt vào vạch giờ và ghế trống | Đ |
| Bán hàng tại quầy | Lưới ô hàng chạm là vào giỏ (3/5); lưu đơn dở (3/5) | Xanh dương 4, xanh lá 2 trên 6 | dày · sáng · chữ · một | Ô hàng có nhịp theo nhóm · tránh chuyển trang giữa lúc bán | Dòng hàng mới đẩy băng hoá đơn lên một nấc | Đ |
| Bất động sản cho thuê | Tổng quan là ô việc phải xử lý (3–4/7); sổ phí theo hợp đồng (3/7) | Xanh dương, xanh than 3/4 | vừa · sáng · chữ · nhiều | Mặt bằng nhỏ làm biểu tượng căn · tránh KPI không bấm được | Thu tiền xong: ô căn trên mặt bằng đổi trạng thái tại chỗ | Đ |
| Điều phối giao hàng, kho | Bản đồ lớn cạnh danh sách (4/5); đơn chưa phân công ở mục riêng (4/5) | Xanh dương 3/5 | dày · sáng · chữ · nhiều | Màu trạng thái giống nhau ở mọi nơi · tránh bản đồ trang trí | Gán đơn: thẻ rời hàng chờ, vào đúng vị trí trong tuyến | Đ |
| Nhân sự, chấm công | Ca trống ở hàng riêng (4/5); gom ngoại lệ chấm công (3/5) | Tím 2, xanh dương 1 trên 3 | dày · sáng · chữ · nhiều | Ngoại lệ nổi, phần ổn lùi xuống · tránh giọng giám sát | Ca được nhận trượt từ hàng trống vào hàng người nhận | Đ |
| CRM, bán hàng B2B | Bảng cột theo giai đoạn (6/6); tổng giá trị mỗi cột (5/6) | Không có quy ước | vừa · sáng · chữ · nhiều | Thẻ khách có tính cách riêng · tránh mười nhãn màu một thẻ | Thả thẻ sang cột, tổng tiền hai cột đổi cùng lúc | Đ |
| Quản lý mạng xã hội | Hộp thư ba cột; lịch đăng theo tuần; xem trước bài | Chưa đo | vừa · sáng · chữ · nhiều | Kênh phân biệt bằng biểu tượng · tránh mượn màu của từng mạng làm nền | Bài nháp rơi vào khung giờ trên lịch; tin đã xử lý rời hộp thư | S |
| Thi công, MEP | Hạng mục theo khu vực và tầng; trạng thái nghiệm thu; ảnh hiện trường | Chưa đo | dày · sáng · chữ · một ở điện thoại | Ký hiệu bản vẽ, chữ đậm đọc ngoài nắng · tránh xám nhạt | Nghiệm thu: dấu đóng xuống đúng khu vực trên mặt bằng | S |
| Sản xuất, chất lượng | Trạng thái dây chuyền trên một màn; lỗi theo công đoạn | Chưa đo | dày · tối ở xưởng · chữ · một | Đèn trạng thái kèm chữ · tránh biểu đồ không có ngưỡng | Lô qua công đoạn dời sang trạm kế; lỗi giữ nó đứng lại | S |
| Trung tâm đào tạo | Lớp theo tuần, điểm danh nhanh, công nợ học viên | Chưa đo | dày · sáng · chữ · nhiều | Màu theo cấp lớp · tránh dùng lại giao diện của học viên | Điểm danh: tên lật sang có mặt, sĩ số cập nhật ngay | S |
| Quản trị cộng tác, SaaS | Danh sách cạnh chi tiết; tìm nhanh; quyền rõ | Chưa đo | vừa · theo hệ điều hành · chữ · nhiều | Một chi tiết tương tác đáng nhớ · tránh bộ thẻ KPI mặc định | Mục mở ra từ chính dòng vừa bấm, đóng thì về lại dòng đó | S |

### Sản phẩm cho người dùng cuối

| Ngành | Giữ quen | Màu thị trường | Trục gu | Nét riêng nên thử · nên tránh | Chuyển động riêng của ngành | Nguồn |
|---|---|---|---|---|---|---|
| Học tập, khoá học | Học tiếp đúng chỗ dừng (3/7); tiến độ từng khoá (4/7) | Xanh dương 3/4 | thoáng · sáng · ảnh · một | Bộ minh hoạ riêng, lời động viên cụ thể · tránh phạt chuỗi ngày | Xong bài: đoạn đường nối tới bài kế được vẽ tiếp | Đ |
| Trẻ em, game học | Nút lớn, phản hồi tức thì, ít chữ | Chưa đo | thoáng · sáng · ảnh · một | Một thế giới có nhân vật riêng · tránh quảng cáo và đếm ngược | Vật được chạm phản ứng theo tính cách của nó; sai thì gợi ý, không rung phạt | S |
| Đặt món | Theo dõi đơn có giờ dự kiến (4/4); đặt ngay hoặc hẹn giờ (3/4) | Đỏ, đỏ cam 3/3 | vừa · sáng · ảnh · một | Ảnh món thật cùng ánh sáng · tránh nút chính đỏ cạnh nút xoá | Món vào giỏ từ đúng ảnh vừa chạm; trạng thái đơn đi theo chặng thật | Đ |
| Gọi xe | Bản đồ nền, điểm đón và giá ở tấm dưới | Xanh lá 3/9, còn lại rải rác | thoáng · sáng · chữ · một | Chuyển động theo xe có mục đích · tránh che bản đồ | Xe đi theo vị trí thật, bản đồ dời để giữ xe và điểm đón trong khung | Đ (màu), S |
| Thương mại điện tử | Lưới hàng, bộ lọc, giỏ dạng ngăn kéo, giá rõ | Chưa đo | vừa · sáng · ảnh · một | Thẻ hàng theo đặc tính sản phẩm · tránh khan hiếm giả | Ảnh ở lưới lớn thành ảnh chi tiết, quay lại đúng chỗ cũ | M |
| Thời trang | Ảnh lớn, chọn cỡ rõ, ảnh thứ hai khi rê | Trung tính ấm ở mẫu đã đọc | thoáng · sáng · ảnh · một | Cách cắt ảnh và phối đồ riêng · tránh trang trí lấn ảnh | Đổi màu hay cỡ: ảnh thay tại chỗ theo dáng mặc, không trượt băng chuyền | M |
| Du lịch | Ô tìm ngay dưới ảnh đầu trang; kết quả kèm bộ lọc | Hồng đỏ, cam, đỏ tím, xanh dương | vừa · sáng · ảnh · một | Ảnh có địa danh và mùa cụ thể · tránh ảnh kho chung chung | Chọn ngày: đường hành trình trên bản đồ kéo dài thêm một chặng | M, Đ (màu) |
| Bất động sản bán | Bộ ảnh, mặt bằng, tiện ích quanh nhà, liên hệ ở cột bên | Xanh dương, xanh than 3/4 | vừa · sáng · ảnh · một | Mặt bằng tương tác · tránh giấu diện tích và giá | Chạm phòng trên mặt bằng, ảnh chuyển sang đúng góc phòng đó | M, Đ (màu) |
| Sức khoẻ, thể dục | Mục tiêu hôm nay, tiến độ, lớp và huấn luyện viên | Không có quy ước rõ | vừa · tuỳ · ảnh · một | Nhịp chữ mạnh · tránh so sánh cơ thể | Đếm hiệp theo nhịp thật của người tập, nghỉ thì chậm lại | Đ (màu), M |
| Thiền, ngủ, sách nói | Nút phát lớn, hẹn giờ tắt, nghe tiếp | Không có quy ước | thoáng · tối · ảnh · một | Màu theo thời điểm trong ngày · tránh thông báo dồn dập | Một hình nở và thu theo nhịp thở, tắt được, tối dần khi hẹn giờ | Đ (màu), S |
| Việc làm, hồ sơ | Bộ lọc nằm trên URL; thẻ có trạng thái; bản in được | Chưa đo | vừa · sáng · chữ · một | Thẻ nhấn vào điều ứng viên cần quyết · tránh giấu mức lương | Hồ sơ nộp xong chuyển sang mốc kế trên thanh trạng thái | M |

### Trang giới thiệu và nội dung

| Ngành | Giữ quen | Màu thị trường | Trục gu | Nét riêng nên thử · nên tránh | Chuyển động riêng của ngành | Nguồn |
|---|---|---|---|---|---|---|
| Dịch vụ công | Một việc mỗi trang, nhãn theo hành động, bước rõ | Theo hệ nhận diện cơ quan | thoáng · sáng · chữ · một | Lời văn dễ hiểu là nét riêng · tránh mọi trang trí | Gần như không: bước kế thay bước cũ, tiêu điểm về tiêu đề mới | M |
| SaaS, startup | Lời hứa cụ thể, ảnh sản phẩm thật, bảng giá, hỏi đáp | Chưa đo | thoáng · tuỳ · ảnh · một | Sản phẩm chạy thật ngay đầu trang · tránh ba thẻ giống nhau | Đầu trang chạy đúng một thao tác thật của sản phẩm rồi dừng | M |
| Tài liệu lập trình | Cột mục lục, tìm kiếm, trước/sau, sáng và tối | Xanh dương ở mẫu đã đọc | vừa · theo hệ điều hành · chữ · một | Ví dụ chạy được · tránh hero dài | Bấm chạy thì kết quả hiện dưới ví dụ; mục lục theo vị trí đọc | M |
| Tin tức, blog | Cột đọc hẹp, ngày và tác giả rõ | Chưa đo | thoáng · sáng · chữ · một | Cặp chữ tiếng Việt có cá tính · tránh chèn khối giữa câu | Không trong lúc đọc; chỉ biểu đồ hoặc bản đồ đổi theo đoạn đang đọc | M |
| Portfolio, studio | Tác phẩm đứng trước, giới thiệu ngắn | Chưa đo | thoáng · tuỳ · ảnh · một | Bố cục sinh ra từ chính tác phẩm · tránh lưới giống mọi studio | Tác phẩm phóng từ danh sách thành trang, theo cách riêng của studio | M |
| Game, esports | Ảnh hoặc video đầu trang; giải và đội; nút chơi | Chưa đo | vừa · tối · ảnh · một | Khung cắt hình theo thế giới game · tránh nặng máy yếu | Nút và khung cắt chuyển theo vật liệu của thế giới game | M |
| Sự kiện, hội nghị | Ngày giờ có múi giờ, lịch, diễn giả, vé | Chưa đo | vừa · tuỳ · chữ · một | Lịch là hình ảnh chính · tránh phân luồng chỉ bằng màu | Vạch bây giờ nhích trên lịch; buổi đang diễn ra nổi lên | M |
| Phi lợi nhuận | Kêu gọi ngay đầu trang; tiến độ và chi tiêu công khai | Chưa đo | thoáng · sáng · ảnh · một | Con số có tên việc thật · tránh gợi thương hại | Góp xong: phần việc được tài trợ đầy thêm đúng số tiền đó | M |
| Nội thất, kiến trúc | Lưới công trình so le, ảnh giữ tỉ lệ | Màu nhấn ấm ở mẫu đã đọc | thoáng · sáng · ảnh · một | Vật liệu thật làm bảng màu · tránh chữ đè ảnh công trình | Kéo để so trước và sau, hoặc đổi vật liệu ngay trên ảnh phòng | M |
| Bảo tàng, văn hoá | Chương theo thời gian, nhãn hiện vật, nguồn trích | Chưa đo | thoáng · tuỳ · ảnh · một | Kể theo hiện vật · tránh chuyển động không tắt được | Phóng vào chi tiết hiện vật theo lời kể, người xem điều khiển | M |
| Cưới | Lời mời, giờ và nơi, bản đồ, xác nhận tham dự | Chưa đo | thoáng · sáng · ảnh · một | Câu chuyện và ảnh của hai người · tránh nhạc tự phát | Mở thiệp một lần khi chạm; vào lại thì thiệp đã mở | M |
| Khoa học, học thuật | Công bố kèm trích dẫn, tác giả, tải tệp | Chưa đo | vừa · sáng · chữ · một | Hình kết quả làm điểm nhấn · tránh hoạt ảnh che số liệu | Hình kết quả đổi theo tham số người đọc kéo | M |
| Nông nghiệp | Nguồn gốc, quy trình từng bước, chứng nhận | Xanh lá ở mẫu đã đọc | thoáng · sáng · ảnh · một | Ảnh mùa vụ thật · tránh lá cây trang trí | Dòng thời gian mùa vụ đổi ảnh ruộng theo tháng đang chọn | M |

## 3. Chuyển động theo ngành

Màn mới nào có thao tác cũng cần chuyển động, nhưng nó phải kể **một việc có thật của ngành**. Phép thử: chuyển nguyên hiệu
ứng sang ngành khác mà vẫn hợp thì đó là hiệu ứng chung, bỏ đi. Vòng đời, ngắt giữa chừng và cử chỉ theo
[phương pháp motion](interaction-motion-workflow.md).

1. **Một chuyển động riêng** lấy từ cột của ngành, đặt ở thao tác chính. Phần còn lại chỉ là phản hồi ngắn.
2. **Chỉ chạy khi có nguyên nhân:** người dùng thao tác hoặc dữ liệu đổi. Mở trang và cuộn trang không tự kích hoạt.
3. **Nối đúng vật:** thứ di chuyển là chính đối tượng, từ chỗ cũ sang chỗ mới. Dữ liệu đổi trước, chuyển động diễn sau.
4. **Nhịp theo nhóm:** đặt vào token motion của dự án.

| Nhóm | Phản hồi | Dời chỗ | Khoảnh khắc riêng |
|---|---|---|---|
| Ứng dụng vận hành, lặp cả trăm lần mỗi ca | 70–110 ms | 150–240 ms | Không quá 240 ms, không chặn thao tác kế |
| Người dùng cuối | 70–150 ms | 150–300 ms | Đến 400 ms khi xong một việc đáng mừng |
| Trang giới thiệu | 70–150 ms | 240–400 ms | Một lần mỗi trang, đến 700 ms |

Mốc lấy từ thang của Carbon [7], cách chia nhóm là quyết định của khung. Carbon cũng khuyên chuyển động dứt khoát, tránh nảy và giãn.

**Dấu hiệu chuyển động rập khuôn** [8], gặp thì bỏ hoặc nêu lý do trong brief: mọi khối trượt lên và hiện dần khi cuộn; các
khối con trễ đều nhau; thẻ không bấm được vẫn nhấc lên khi rê; số đếm chạy từ 0; nút nhấp nháy mời bấm; nền trôi vô hạn;
chiếm quyền cuộn. Trễ tuần tự không giúp mắt theo dõi tốt hơn, có khi còn kém đi [9].

**Kiểm:** chụp trước, giữa và sau thao tác chính, ở khung giữa vật đang chạy không được đè lên số hay nút; bấm dồn và đảo chiều; chạy lại với `prefers-reduced-motion: reduce` thì
kết quả vẫn đủ mà không còn dời chỗ; `xt.py static-check motion`. Không gọi thêm lượt agent cho chuyển động.

## 4. Ngành chưa có trong bảng

Tra 4–7 sản phẩm phổ biến, chỉ ghi quy ước thấy ở từ ba sản phẩm trở lên, kèm số đếm và ngày. Thêm **một dòng** vào bảng
hợp với màn đang làm. Dòng nào được dự án thật kiểm lại thì nâng mức từ S lên Đ và ghi số đếm; không sửa theo trí nhớ.
Chuyển động thì viết một câu có động từ của ngành. Không thêm tệp riêng cho từng ngành và không dùng bảng này thay việc hỏi người trong ngành.

## Nguồn

Đọc ngày 2026-12-23. Nội dung viết lại, không nhập mã, ảnh hay bảng màu của nguồn.

1. Google Research, *Users love simple and familiar designs* (đọc đoạn trích): <https://research.google/blog/users-love-simple-and-familiar-designs-why-websites-need-to-make-a-great-first-impression/>
2. *Zero-Shot Prompting Approaches for LLM-based GUI Generation*, khoảng 100 người chấm: <https://arxiv.org/pdf/2412.11328>
3. *Efficient Personalization of Generative User Interfaces*, 20 nhà thiết kế, giao diện mobile: <https://arxiv.org/html/2604.09876v1>
4. *DesignPref*: <https://arxiv.org/html/2511.20513>
5. evondevKit, MIT, © 2026 Tuấn Trần, `5a892ce`, `industry-patterns.md` và `brand-tokens.md`: <https://github.com/evondev/evondevKit/tree/5a892ceac93d1bb286391663eb01cbd011706886/skills/ui-ux/references>
6. Kho mẫu `stored`, `bd85b34`, 245 website, mức `code-read`: <https://github.com/www-donghanhcungban-org/stored/tree/bd85b34/exemplars>
7. Carbon Design System, *Motion*: <https://carbondesignsystem.com/elements/motion/overview/>
8. Tổng hợp từ Brafton <https://www.brafton.com/blog/graphics/weve-seen-this-website-before-ai-design-and-development/> và Impeccable, Apache-2.0 <https://github.com/pbakaus/impeccable/blob/main/skill/reference/animate.md>. Là ý kiến người làm nghề, chưa phải số đo.
9. Chevalier và cộng sự, *The Not-so-Staggering Effect of Staggered Animated Transitions*, IEEE TVCG 2014 (đọc tóm tắt): <https://hal.archives-ouvertes.fr/hal-01054408v1>
