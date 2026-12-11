# Đối soát Top N khi ghép chỉ tiêu ERP/MES ngày 10/12/2026

Profile `htmp-erp-agent-staging`, Qwen nội bộ. Truy vấn PostgreSQL ERP chạy chỉ đọc với danh tính kiểm thử.

## Điểm sai đầu tiên

- Ca Top 5 máy dừng lâu nhất kèm OEE và khả dụng. Qwen đặt OEE bên trái, xếp vế trái theo khả dụng rồi nối trong với thời gian dừng. LIMIT ở vế trái cắt tập máy trước khi truy vấn ngoài xếp theo phút dừng. Lượt tái hiện trả 0 dòng.
- Ca Top 5 kèm sản lượng và OEE. Qwen chọn đúng nguồn phút dừng, nhưng nhóm vế sản lượng theo máy và vật tư. JOIN ở cấp này tạo 29 dòng trước giới hạn hiển thị. Truy vấn chỉ trả năm dòng đầu, rồi lượt tra OEE tiếp theo chỉ lọc ba mã máy.
- Thay đổi dùng chung đặt LIMIT ở truy vấn sau JOIN. Với Top N kèm chỉ tiêu, backend bảo vệ tập gốc và cấp một dòng mỗi khóa. Khi câu hỏi nêu duy nhất một chỉ tiêu xếp hạng khớp tên hoặc alias đã khai báo, backend đặt nguồn đó làm gốc của LEFT JOIN. Khi một kết quả ghép đủ các chỉ tiêu có cùng phạm vi, bảng đó có thể thay thế các bảng tra riêng đã dùng để lập kết quả.

## Kiểm đối chiếu

| Phạm vi | Kết quả |
| --- | --- |
| MES Top 5, ghép 2 và 3 vế | Khớp danh sách, thứ tự và số phút dừng với SQL độc lập. Vế thứ ba khớp sản lượng trong phạm vi PCS. |
| MES Top 3, ghép 2 và 3 vế | Khớp danh sách, thứ tự và số phút dừng. Vế sản lượng khớp trong phạm vi PCS. |
| Bán hàng Top 3 khách theo doanh thu VND tháng 09/2026 kèm số đơn | Khớp thứ tự, doanh thu và số đơn với SQL độc lập từ ph81/ct81 và ph64/ct64. |
| Lượt backend với guard đầu tiên | Ca hai vế đạt đối soát nhưng còn nhiều bảng và ở trạng thái partial. Ca ba vế giữ đúng Top 5 ở bước đầu rồi hết thời gian khi bổ sung chỉ tiêu. |

Các plan xác định được đối soát trong cùng snapshot, có số OEE và khả dụng trên toàn bộ tập máy đã chọn. Tài khoản 3SERP dùng ở lượt này không hiển thị menu MES. Vì vậy giá trị OEE và khả dụng chỉ được kiểm theo sự hiện diện hoặc miền giá trị, công thức trên màn vận hành chưa được đối chiếu. Sản lượng được đối chiếu ở đơn vị PCS. Bộ test giữ riêng giới hạn ĐVT này.

## Lượt Open WebUI với bản sửa JOIN

| Ca | Kết quả hiển thị |
| --- | --- |
| Top 5 phút dừng kèm OEE và khả dụng | `answered`. Bảng phút dừng đúng 5 mã và đúng thứ tự. Bảng OEE có đủ 5 mã, sắp xếp riêng. |
| Top 5 phút dừng kèm sản lượng và OEE | `timeout`. Còn bảng phút dừng đúng 5 mã và thứ tự, thiếu hai chỉ tiêu bổ sung. |
| Top 3 phút dừng kèm OEE và khả dụng | `partial`. Bảng OEE có 3 mã khác tập Top 3 phút dừng. |
| Top 3 khách theo doanh thu VND kèm số đơn | `answered`. Hai bảng cùng đủ 3 mã theo thứ tự SQL. |

Bản tiếp theo bổ sung kiểm tra chỉ tiêu xếp hạng trước truy vấn bổ sung và chỉ dẫn tách ĐVT khi chỉ tiêu không thể gộp về một dòng mỗi thực thể.

Lượt kiểm lại hai ca MES trên bản có chỉ dẫn ĐVT. Ca ba vế chuyển sang `answered`, trả ba bảng có cùng tập năm máy. XLSX của chính lượt này khớp SQL **5/5 số phút dừng** theo đúng thứ tự và **5/5 số lượng hoàn thành** theo mã máy và ĐVT. Bảng sản lượng và OEE có thứ tự riêng. Biến thể Top 3 vẫn chưa giữ đúng tập máy ở lượt đó.

Bản mã cuối đạt **150/150 unit test**, **175/175 Golden dry-run** và kiểm cấu hình **7 role**. Lượt live toàn bộ trên cấu hình này vẫn chờ nghiệm thu các ca trọng tâm.

Sau khi nạp mã cuối, ca biến thể Top 3 hoàn tất `answered` và hiển thị **một bảng ba dòng** với số phút dừng, khả dụng và OEE. **3/3 mã máy đúng thứ tự SQL**. Open WebUI báo healthy. Tài khoản 3SERP đang dùng chưa mở màn OEE, nên chưa xác nhận công thức OEE và khả dụng trên giao diện MES và chưa chạy lại toàn bộ 175 ca live.
