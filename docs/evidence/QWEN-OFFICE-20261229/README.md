# Qwen Office · 29/12/2026

Qwen4 nội bộ nhận từng câu thử và schema generate_report_file qua vLLM. Dữ liệu giả lập, chưa duyệt nghiệp vụ. [Nguồn và giấy phép](../../../qwen_chat/office/NOTICE.md).

| Câu thử | Kết quả kiểm tra |
|---|---|
| Tạo báo cáo kế hoạch sản xuất 15 slide quý 1/2027, sinh động, có biểu đồ, số liệu minh họa. | [PPTX](Ke-hoach.pptx) · [PDF](Ke-hoach.pdf) · 15 trang, 5 KPI, 3 biểu đồ có workbook nhúng. |
| Tạo file Excel theo dõi sản lượng 3 máy 3 tháng, có mã máy, đơn vị sản phẩm, tổng, dùng số liệu minh họa. | [Excel](San-luong.xlsx) · 3 sheet, 2 biểu đồ, SUM(D3:D11) khớp phép cộng 81.150 sau tính lại bằng LibreOffice. |
| Soạn file Word quy trình bàn giao ca sản xuất, 4 mục ngắn và bảng kiểm, dữ liệu minh họa. | [Word](Ban-giao-ca.docx) · [PDF](Ban-giao-ca.pdf) · 4 mục Heading 1, 2 trang A4. |

Mẫu PowerPoint đã biên tập số liệu giả lập, mốc thời gian và tiêu đề, mẫu Excel đã sửa ghi chú về tổng. Đây là mẫu sau rà soát thủ công. Chưa đo mức độ tự sửa của model sau khi bổ sung hướng dẫn. Dữ liệu biểu đồ riêng trên Bieu_do là ảnh chụp số liệu theo thời điểm tạo, không tự liên kết với bảng chi tiết.

[Preview slide](preview-pptx.png) · [Preview Excel](preview-xlsx.png). Chromium dùng dữ liệu file đã dựng thật với route giả lập. Kiểm tra khung PDF cho Word, chưa xác nhận hiển thị trong từng trình duyệt. Chưa thử xuyên suốt từ phiên đăng nhập người dùng, lưu DB, quyền tải lại đến chỉnh sửa nhiều lượt.

Chạy kiểm tra tại gốc repo với `python3 -B -m unittest tests.test_qwen_office`. Để chạy đủ thư viện, dùng `docker exec -i open-webui python -B - < tests/test_qwen_office.py`.
