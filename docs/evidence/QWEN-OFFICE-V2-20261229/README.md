# Qwen Office · 29/12/2026

Mẫu minh họa dùng dữ liệu thử của [đợt đầu](../QWEN-OFFICE-20261229/README.md), đã biên tập. Đây là mẫu kỹ thuật có logo lấy từ assets/htmp-logo.png, chưa được duyệt làm chuẩn nhận diện hay quy trình công ty.

| Định dạng | Bản đầu industrial | Bản sửa HTMP | Kết quả |
|---|---|---|---|
| PowerPoint | [v1](Mau-v1.pptx) | [v2](Mau-v2.pptx) · [PDF](pptx.pdf) | 15 trang, đổi tiêu đề slide 3, thay mẫu, 3 liên kết số. Công suất 191 nghìn, nhu cầu 168 nghìn, tỷ lệ 87,96%. |
| Excel | [v1](Mau-v1.xlsx) | [v2](Mau-v2.xlsx) · [PDF](xlsx.pdf) | Sửa D3 từ 12.500 lên 13.000. Tổng từ 81.150 lên 81.650. Bieu_do!B2 tham chiếu D3. |
| Word | [v1](Mau-v1.docx) | [v2](Mau-v2.docx) · [PDF](docx.pdf) | Sửa heading đầu, thêm logo trên header, 2 trang. |

## Kiểm chứng

- Bộ dựng trong container dùng LibreOffice, PDFium và vLLM nội bộ. Đánh giá bố cục trên ảnh thu nhỏ theo nhóm tối đa 4 trang. Qwen trả mã cho 15/15 trang PowerPoint, 3/3 trang Excel khi in và 2/2 trang Word. Các mã không phát hiện lỗi trên mẫu này. Không dùng kết quả làm xác nhận đúng nghiệp vụ hay tự ghi đè nội dung.
- Lượt thử riêng với model Qwen4 thật và hai schema tạo/sửa. Yêu cầu đổi tiêu đề slide 3 và chọn mẫu HTMP. Model gọi edit_office_file để xem, sau đó chọn sections.1.heading và theme. Bộ mẫu v2 dùng thay đổi chỉ định trong kịch bản thử để dễ tái hiện.
- Gọi publish và edit thật với kho Files giả lập trong thư mục tạm. Tệp v1 giữ nguyên từng byte. Kiểm tra từ chối tài khoản khác và nguồn không thuộc danh sách. Chromium với API tệp giả lập dùng dữ liệu kết xuất thật để mở từng preview, xem Kiểm tra, quay lại v1 và đóng. [Ảnh PowerPoint](check-v2-pptx.png) · [Ảnh Excel](check-v2-xlsx.png).
- Chạy lại bằng lệnh `docker exec -i open-webui python -B - < tests/test_qwen_office_versions.py` và `docker exec -i open-webui python -B - < tests/test_qwen_office.py`. Unit test không gọi model. Chưa chạy trọn phiên qua trình duyệt có tài khoản thật, chưa kiểm tra phân quyền chia sẻ đầu cuối.

## Phạm vi sử dụng

Chọn Qwen – Hỏi đáp. Yêu cầu “Tạo báo cáo kế hoạch quý 1/2027 gồm 15 slide, dùng mẫu HTMP và số liệu minh họa”. Tiếp tục trong cùng hội thoại bằng “Đổi tiêu đề slide 3 thành Mục tiêu quý I” hoặc “Chuyển sang mẫu tối giản”. Phần xem trước có nút Kiểm tra và nút quay lại bản cha. Bấm link gốc trong chat để mở lại bản mới.

Mỗi lần sửa tạo tệp riêng. Đường dẫn đánh số từ 1, ví dụ sections.1.paragraphs.2, charts.1.chart_type, tables.1.rows.1.4. Phiên bản tăng theo bản cha, hai nhánh có thể cùng số và khác ID. Chỉ sửa trường có sẵn trong tệp do generate_report_file tạo sau nâng cấp, khi còn link trong lịch sử gửi model. Chưa hỗ trợ thêm, xóa hoặc đảo trang bằng công cụ sửa, đọc sửa file Office bất kỳ hay cập nhật thay đổi người dùng thực hiện ngoài chat.

Số trong nội dung được tính khi có liên kết rõ ràng. Ví dụ `{{sum:2:1}}` là tổng chuỗi 1 của biểu đồ 2, `{{ratio:1:1:2}}` là tổng chuỗi 1 chia tổng chuỗi 2 của biểu đồ 1 dưới dạng %. Biểu đồ Excel chỉ nối đến ô nguồn khi khớp duy nhất các khóa, nhãn, chuỗi và giá trị. Thay đổi độc lập ở bảng khó xác định nguồn hoặc số viết tự do có thể cần người dùng đối chiếu.
