# Hồi quy định tuyến tồn kho ngày 11/12/2026

Đánh giá backend staging dùng `qwen2.5-14b`, 69 hợp đồng semantic, 21 báo cáo và grant kiểm thử đích danh trong tiến trình đánh giá. SQL tham chiếu chạy chỉ đọc với cùng phạm vi quyền ERP. Các câu hỏi gốc lấy từ [lượt 175 ca ngày 10/12](../ERP-STAGING-69-21-LIVE-20261210/README.md).

## Tái hiện và sửa

- Lượt baseline trong ngày đạt 0/2 ca. Ca tổng tồn theo kho và ĐVT gọi `warehouse_stock_detail_ledger`. Ca KHOTP02 dừng ở `insufficient_evidence`. Lượt ngày 10/12 đã ghi nhận ca KHOTP02 gọi báo cáo Tồn theo vị trí.
- Khi tái hiện cục bộ, cơ chế khớp metadata đề xuất báo cáo Tồn theo vị trí cho câu hỏi số dư hiện hành có mã kho. Báo cáo nay yêu cầu cụm nhận diện đã khai báo trước khi xuất hiện trong danh sách tool. Phạm vi quyền và SQL báo cáo giữ nguyên.
- Sau khi chọn đúng `inventory_stock_lots`, ca tổng tồn vẫn trả 4.491 dòng chi tiết. Bộ nhận diện chiều nhóm dùng chung nay cắt phần mô tả nguồn ở cuối câu và kiểm chỉ tiêu được gọi bằng tên đã khai báo. Dữ liệu chuẩn bị cho Excel ở lượt kế tiếp khớp đủ 89 nhóm với SQL.
- Ca KHOTP02 khớp hai dòng nhưng phát cảnh báo thiếu chỉ tiêu. Bộ nhận diện đọc `tổng số lượng` thành một chỉ tiêu khác khi tập đề xuất cũng có hợp đồng dùng trường `quantity`. Tên đầy đủ `số lượng tồn kho hiện hành` trong từ điển chỉ tiêu giúp cơ chế ưu tiên cụm dài nhận diện đúng `stock_qty`.

## Đối soát sau bản sửa định tuyến ban đầu

| Ca | Kết quả |
| --- | --- |
| Tổng tồn theo kho và ĐVT | Chọn `inventory_stock_lots`, thấy trước 50/89 nhóm. Lượt hồi quy thiếu dữ liệu đầy đủ trong bảng. Lượt chạy lại chuẩn bị đủ 89/89 nhóm cho Excel, khớp SQL và 50 dòng đầu. |
| Tổng tồn KHOTP02 theo ĐVT | Chọn `inventory_stock_lots`, trả `answered`, khớp đủ 2/2 nhóm. |
| Tồn theo vị trí KHOTP00 | Chọn đúng báo cáo; 50 dòng xem trước khớp SQL, tổng đối chứng 9.376 dòng. |
| Sổ phát sinh kho theo mã NX và ĐVT | Chọn `warehouse_stock_detail_ledger`, khớp đủ 23/23 nhóm. |

[Lượt hồi quy 3/4](hoi-quy.jsonl) · [Lượt chạy lại ca tổng tồn](chay-lai-tong-ton.jsonl) · [Dấu phiên bản định tuyến](version-dinh-tuyen.sha256)

Qdrant đã nạp 69 điểm. Open WebUI đã restart, xác nhận profile staging trỏ đúng Pipe ERP. Bản này đạt 151/151 unit, 175/175 dry-run và kiểm cấu hình 7 role. Lượt live dừng ở 74 ca để nạp bản sửa tiếp theo sau khi tái hiện model gọi sổ phát sinh với khoảng ngày tự chọn. Kiểm tra mới dựa trên chiều nhóm, chỉ tiêu và cụm nhận diện cấp dữ liệu trong các nguồn được phép. Chưa có nghiệm thu phiên trình duyệt do tunnel CDP chưa mở. Tài khoản phòng ban cần nghiệm thu riêng.

## Kiểm tra nguồn trước SQL

[Lượt live dừng ở 74 ca](live-truoc-kiem-tra-nguon.jsonl) có 70 ca đạt. [Trace tái hiện](trace-sai-nguon.jsonl) cho thấy sổ phát sinh trả dữ liệu sau khi model tự thêm kỳ. Ở [lượt có kiểm tra nguồn](trace-kiem-tra-nguon.jsonl), yêu cầu này bị từ chối trước SQL và model gọi lại đúng `inventory_stock_lots.stock_qty`. Truy vấn xuất trả 92 nhóm nhưng 50 dòng đầu không khớp phần xem trước đã xác minh. Backend giữ phần xem trước theo quy tắc hiện hành. Cấu hình cuối giới hạn kiểm tra khi có cụm nhận diện cấp dữ liệu đã khai báo. Đã khởi chạy lại bộ 175 ca live. [Dấu phiên bản cuối](version.sha256)

## Kết quả live của cấu hình cuối

Đã chạy đủ **175 ca, đạt 162/175 (92,6%)**. Golden đạt 16/17, random 62/65, holdout 70/79, role 14/14. SQL tham chiếu đạt **93/104**, với thêm một ca tổng tồn theo kho và ĐVT có SQL đối chứng. P50 là 29,965 giây và P95 là 68,869 giây. [Kết quả từng ca](live175.jsonl)

- **Đạt thêm 4 ca** gồm yêu cầu kho, tồn hiện hành KHOTP02, dự báo tồn bán thành phẩm và giá bán hiện hành.
- **Chuyển sang trượt 4 ca** gồm khuôn và forecast K425, báo cáo dòng phiếu nhập, dòng nhập mua và phối liệu nhựa. Đây là thay đổi quan sát qua hai lượt live.
- **Tổng tồn theo kho và ĐVT** đi đúng nguồn `inventory_stock_lots`, trả 50/92 nhóm xem trước và trượt tiêu chí đối soát toàn tập. **KHOTP02** khớp 2/2 nhóm và trả `answered`. **Tồn theo vị trí KHOTP00** khớp 50 dòng xem trước trong tập đối chứng 9.376 dòng. **Sổ phát sinh theo mã NX và ĐVT** khớp 23/23 nhóm.

Bản cuối đạt 151/151 unit, 175/175 dry-run và kiểm cấu hình 7 role. Kiểm thử 175 ca chạy ở backend. Tunnel CDP chưa kết nối tại thời điểm chốt, nên phần thao tác trên Open WebUI và tải Excel thật vẫn mở.
