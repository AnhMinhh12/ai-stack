# Bảng kê phiếu nhập kho

## Nguồn và dữ liệu
Dữ liệu nhập kho và điều chuyển lưu tại bảng `public.ct70` với chiều nhập `nxt = 1`.
Người tạo bản ghi lưu tại `userinfo.user_name` qua `user_id0`. Kho xuất điều chuyển lưu tại `src.ma_kho` qua liên kết điều chuyển `stt_rec_dc`.

## Quy tắc nghiệp vụ
Tra dòng phiếu nhập từ `ct70` theo mã và kỳ được yêu cầu. Với câu hỏi “lần gần nhất”, chọn dòng gần nhất trong phạm vi tra cứu.
Người tạo bản ghi (nguoi_nhap) là tài khoản ghi nhận chứng từ trên hệ thống.

## Tình trạng đơn hàng mua

`POStatus` đối chiếu dòng lịch nhận `ctkhnh` với phiếu nhận `ct77`. Bộ lọc ngày và giờ chứng từ dựa trên `ph94.date0` và giờ tạo, còn khoảng ngày yêu cầu nhận dựa trên `ctkhnh.ngay_hua_nh`. Mẫu đã khớp 118 dòng về đặt, nhập, đóng và còn nhận khi dùng đúng biên giờ. [Biên bản đối soát](../evidence/ERP-PRIMARY-MENU-AUDIT/README.md#phát-hiện-ưu-tiên)
