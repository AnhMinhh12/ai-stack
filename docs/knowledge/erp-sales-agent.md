# Phiếu xuất kho bán hàng — lát cắt agent staging

## Nguồn và hạt dữ liệu
Bảng header public.ph81 và chi tiết public.ct81 nối bằng stt_rec. Mỗi dòng
được nhận diện bằng stt_rec + ln. so_ct là số hiển thị, không phải khóa join.
Nguồn tham chiếu trong repo: manifest
config/erp-reports/bang-ke-phieu-xuat-kho-ban-hang.json và SQL cùng tên.
Lệnh giao hàng ph96/ct96 khác phiếu xuất bán; không dùng thay thế nhau.

## Ngày, trạng thái và số lượng
Báo cáo tra cứu `sales_lines` lọc ngày lập chứng từ `ngay_lct`, chênh lệch ngày tối đa 62 theo cấu hình backend và áp `ma_gd <> 4`. Hợp đồng semantic `sales_delivery_lines` dùng `ngay_ct` làm ngày mặc định. Chốt loại ngày theo nghiệp vụ trước khi đối chiếu. Không tự loại trạng thái nháp/hủy: trả status gốc,
chưa đủ căn cứ để gọi số lượng là “đã giao thực tế” hoặc “đã ghi sổ”.
so_luong là số lượng từng dòng trong dvt của dòng; không cộng các đơn vị khác nhau.
Khi has_more=true, bảng chỉ gồm một phần số dòng. Dùng chỉ tiêu tổng toàn kỳ do backend tính trên tập dữ liệu đầy đủ nếu kết quả có chỉ tiêu đó và cùng đơn vị. Giữ nguyên kỳ khi truy vấn rỗng.

## Quyền và giới hạn kiểm chứng
Backend yêu cầu grant báo cáo theo user ID đăng nhập, rồi kiểm tra userinfo
và giao của ds_branchs với ds_stocks. Danh sách rỗng bị chặn trừ is_super=1.
Đây là chính sách staging bảo thủ; khác logic cho phép rỗng trong một số handler
cũ. Cần xác nhận ý nghĩa ds_stocks và đối chiếu ERP UI trước khi triển khai.
Cấu hình báo cáo tra cứu `sales_lines` còn ghi `pending_ui_validation`. Trên luồng semantic ngày 08/12, ca QM4 qua Open WebUI khớp Excel 133/133 và ca Top 5 → Top 1 đã khớp SQL ở kỳ kiểm thử. [Bằng chứng](../ERP_MES_COVERAGE.md)

## Phạm vi dataset và ranh giới nghiệp vụ
Luồng semantic hiện hành dùng `sales_delivery_lines` để phân tích dòng xuất bán. Báo cáo tra cứu `sales_lines` qua `query_allowed_records` phục vụ mã vật tư cụ thể và khoảng ngày khi được chọn theo cấu hình.
Tra cứu hợp đồng và báo cáo của các phân hệ khác trong [bản đồ ERP/MES](../ERP_MES_COVERAGE.md#bản-đồ-đối-chiếu-69-hợp-đồng-semantic-và-20-báo-cáo-tra-cứu). Dòng xuất bán mô tả phát sinh. Tồn sổ sách dùng số dư theo ngày chốt.
