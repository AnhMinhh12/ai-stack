# Tồn theo vị trí kho KHOTP00 ngày 10/12/2026

Đối soát kỳ 01–07/12/2026 theo vật tư, vị trí và đơn vị tính. Phạm vi kế thừa [mẫu đã kiểm trên 3SERP chính](../ERP-PRIMARY-MENU-AUDIT/README.md#phát-hiện-ưu-tiên). Lượt này chạy SQL trong cùng snapshot PostgreSQL, với giao dịch `REPEATABLE READ READ ONLY`. Đối chiếu toàn bộ bộ khóa và bốn cột tồn đầu, nhập, xuất, tồn cuối.

| SQL | Dòng | Thời gian |
| --- | ---: | ---: |
| SQL tham chiếu đã đối chiếu với 3SERP | 9.376 | 20,94 giây |
| SQL chuyên cho toàn kho, bỏ bộ lọc vị trí tùy chọn | 9.376 | 16,13 giây |

Hai tập kết quả khớp từng dòng. SHA-256 của tập đã sắp xếp bắt đầu bằng `e72164f3ac124790b` ở cả hai truy vấn. Hai phép thử trước của nhánh toàn kho trả 9.376 dòng trong 16,49 và 15,51 giây. Ba biến thể dùng hash join, tập chứng từ phân biệt hoặc tra khóa qua lateral đều bị hủy ở ngưỡng 20 giây.

Truy vấn ban đầu có điều kiện vị trí tùy chọn và ước lượng 2.163 dòng qua nhánh `ct70bsp`. Bỏ điều kiện tùy chọn cho yêu cầu toàn kho nâng ước lượng lên khoảng 408 nghìn dòng và bỏ phép quét bitmap index chỉ theo kho trong plan thử. Kiểm tra chứng từ `ct70` theo `stt_rec` và chi nhánh được giữ trong phép `EXISTS`. Tồn đầu vẫn kết hợp số dư năm tài chính và phát sinh trước kỳ.

[SQL đã chạy](candidate.sql) nhận tham số bind theo thứ tự mã kho, ngày đầu, ngày cuối, ERP user ID do server xác định, mã kho cho số dư đầu, mã kho cho phát sinh và giới hạn dòng. Cả ba tham số kho phải đến từ cùng mã kho đã chuẩn hóa. Lượt đối soát dùng giới hạn 10.000 dòng và xác nhận không cắt kết quả.

Mẫu đã khớp cho một kho, một chi nhánh và kỳ 01–07/12. Ca 01–08/12 có chênh lệch tồn cuối đã ghi ở biên bản 3SERP và cần đối chiếu riêng. Ngưỡng adapter là 20 giây. Thời gian đã đo còn khoảng 3,5–4,5 giây dự phòng, với các lần chạy tuần tự. Ở thời điểm thử SQL, báo cáo chưa được cấu hình trên chatbot. Xem mục nghiệm thu dưới đây để biết kết quả Excel sau tích hợp. Chưa đo tải đồng thời.

## Tạo tệp Excel lớn

Với fixture 9.376 dòng và 7 cột, thời gian tạo XLSX giảm từ **12,925 giây** xuống **0,293 giây** trong cùng lần đo cục bộ. Trình tạo file dùng trực tiếp số hàng và số cột khi đánh dấu ô văn bản, tránh dò lại phạm vi sheet mỗi lần nối dòng. Đã đọc lại cả hai file, khớp đầy đủ 9.376 dòng và xác nhận chuỗi giống công thức vẫn là ô văn bản. Bộ kiểm thử export đạt 12/12 ngoài sandbox để LibreOffice tạo PDF. Open WebUI đã nạp mã mới và báo healthy. Đây là kiểm tra tầng tạo tệp trước khi tích hợp báo cáo.

Sau khi nạp bản sửa, một chat mới theo profile `htmp-erp-agent-staging` tạo XLSX tải được từ nội dung báo cáo. Hai bảng xem trước có 3 và 5 dòng, hai sheet có số dòng tương ứng. Ca hỏi ba kho trả trạng thái `partial` và có thêm bảng 5 dòng, nên chỉ xác nhận cơ chế tạo file và số dòng từng sheet. Phiên 3SERP chính chuyển về trang đăng nhập khi mở báo cáo từ menu. Chưa có lượt đối soát 3SERP mới trong phiên này.

## Nghiệm thu 3SERP và Open WebUI sau khi kết nối lại

- Trên 3SERP chính, báo cáo `TonTheoViTriAPI/GetData` trả HTTP 200 với kho KHOTP00, ngày 01–07/12, trạng thái vị trí *Tất cả*, tùy chọn điều chuyển *Có* và mẫu *Tổng hợp nhập xuất tồn theo vị trí*. Cả **9.376 dòng chi tiết** khớp truy vấn ERP chỉ đọc về vật tư, vị trí, đơn vị tính và bốn chỉ tiêu. Truy vấn SQL của lượt này mất **16,91 giây**.
- Báo cáo staging `warehouse_stock_by_location` dùng cùng truy vấn tham số hóa với quyền đích danh. Profile `htmp-erp-agent-staging` trả `answered`, xem trước **50 dòng** và tạo Excel **9.376/9.376 dòng**. Đã đọc file do giao diện sinh, kiểm thứ tự, khóa và bốn chỉ tiêu, sai số số học cho phép tối đa 0,000001. Grant tạm đã được thu hồi. Open WebUI healthy và xác nhận không còn grant đích danh.
- Báo cáo cho phép một mã kho, kỳ tối đa 31 ngày trong cùng năm, và Excel tối đa 10.000 dòng khi yêu cầu xuất đủ. Backend kiểm quyền, tham số, số dòng và phần xem trước khi dùng tập mở rộng. Nghiệm thu lần này giới hạn ở một kho, một kỳ và danh tính kiểm thử. Ca kỳ đến 08/12, quyền phòng ban và tải đồng thời vẫn mở.
- Bộ kiểm thử đạt **149/149 unit**, **175/175 dry-run** và kiểm tra **7** cấu hình role hợp lệ. Ca Golden live mới đạt **1/1** với 9.376 dòng tham chiếu. Lượt live toàn bộ 162/174 thuộc cấu hình 20 báo cáo trước thay đổi.
