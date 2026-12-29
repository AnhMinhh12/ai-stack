---
name: spreadsheet
description: Excel workbook
license: Apache-2.0
modified: HTMP Vietnamese adaptation for Python
---
Excel (format=xlsx). Dùng tables, mỗi bảng một chủ đề và tên tab ngắn, headers ghi đơn vị. Đặt một bản ghi mỗi dòng, cùng kiểu dữ liệu trong cột.
Giữ nguyên mã có số 0 đầu. Dùng số thật, tỷ lệ như "12.5%", ô thiếu để trống. Tách tỷ lệ khỏi số lượng.
Không chèn dòng tổng cộng thủ công vào bảng chi tiết. Backend tự tính SUM với cột cộng được. Không nhập công thức thô vào rows.
Nếu cần công thức tùy biến hoặc sửa workbook có sẵn, dùng công cụ Python cô lập, tham chiếu ô, kiểm tra chia cho 0, vùng tham chiếu và lỗi công thức.
Ghi nguồn dữ liệu được cung cấp và giả định ở summary, không tự tạo nguồn.
SUM mặc định chỉ tạo dòng cuối cộng toàn bộ cột phù hợp. Không mô tả tổng theo nhóm, cột tính toán, liên kết động hoặc tính năng khác khi chưa thực sự tạo.
