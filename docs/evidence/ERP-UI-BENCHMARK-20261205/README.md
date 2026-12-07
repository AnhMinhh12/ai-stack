# Đối soát bộ câu hỏi Open WebUI ngày 05/12/2026

Chạy trên các chat kiểm thử qua Open WebUI, profile được xác nhận từ yêu cầu trình duyệt là `htmp-erp-agent-staging`. Các câu độc lập được mở chat mới. Hai cặp hỏi nối tiếp giữ nguyên chat theo từng cặp. Chấm kết quả theo câu hỏi người dùng, giữ nguyên các ngày người dùng chỉ định. Với từ “hiện tại”, dùng ngày chạy nếu câu hỏi không quy định ngày khác. Quyền theo tài khoản phòng ban ngoài phạm vi đợt này.

Đối soát các nhóm chỉ tiêu trực tiếp bằng SELECT đọc bảng nguồn, với cùng bộ lọc và cấp dữ liệu. Với báo cáo tra cứu, chạy SQL báo cáo riêng trong giao dịch chỉ đọc để kiểm các trường hiển thị. Kết quả SQL báo cáo xác nhận nội dung giao diện trong phạm vi công thức đã khai báo. Việc xác minh một công thức nghiệp vụ mới cần thêm căn cứ từ 3SERP. Cột bảng, phần diễn giải và trạng thái đầy đủ được đánh giá riêng.

## Phát hiện đã đối soát

- **A10 – So sánh doanh thu hai kỳ.** Bảng tháng 9 có 42 dòng nhóm, cộng được **84.840 PCS / 175.446.405,12 VND**. Bảng tháng 10 có 39 dòng nhóm, cộng được **89.100 PCS / 170.992.971,60 VND**. SQL độc lập trả **170.992.971,592 VND** cho tháng 10. Chênh lệch 0,008 VND xuất phát từ làm tròn từng dòng trong bảng. Phần diễn giải lại ghi **42.000 PCS / 101.744.025.600 VND** và **45.600 PCS / 113.837.200.000 VND**. Xếp sai câu trả lời dù bảng đúng.
- **A08 – Quy cách đóng gói.** Bảng và DB cùng ghi **60 PCS/thùng**, **10 PCS/khay**, trường số thùng/pallet bằng **0**. Văn bản lại ghi **20 thùng/pallet**. Số dư đối chiếu là **9.690 PCS**. Ca này thiếu quy đổi hoàn chỉnh và có giá trị sai.
- **A11 và A15 – Nhãn QC.** Danh mục ERP `sys_listoptions` với `form='OQC'`, `form_type='TYPE_ST'` xác định mã **3 = “3 - OK”**. Bảng Open WebUI dịch cùng mã thành **“3- OQC NG”**. A15 còn gọi số đếm **162 tem** là mã lot. A11 khớp **V1 360 PCS, V2 9.330 PCS** theo `die_no`. Cột mã khuôn ERP rỗng trong kết quả báo cáo, nên chưa xác nhận được mã khuôn đầy đủ từ tập này.
- **A06 và A12 – Bảng dài.** A06 khớp **50/50 dòng xem trước** theo ngày, phiếu, kho nhận, kho xuất, số lượng, đơn vị và người nhập. SQL có **431 dòng, 502.700 PCS**. A12 khớp **50/50 dòng xem trước** theo số đơn, ngày, mã hàng và số lượng. SQL đếm **2.110 dòng**. Các kết luận này áp dụng cho bản xem trước.
- **A16 – Mã hàng thiếu giá chuẩn.** Bảng khớp **22/22 mã**, số dòng và cột giá NULL/0. Văn bản dùng cụm “đơn hàng” cho giá trị đếm dòng.
- **A01 – BOM và nhựa.** SQL khớp mã BOM `QC7-5146-000-1.0`, thành phần `PS-576D` và định mức **0,026 KG**. Văn bản giữ đúng định mức. Bảng hiển thị **0,03 KG** do làm tròn hai chữ số.
- **A02 – Giá và MOQ.** DB ghi **MOQ 1 PCS, 0,0827 USD/PCS**, khách KH0015, hiệu lực 25/11/2026–31/12/2027. Bảng giữ MOQ 1 nhưng cắt giá hiển thị còn 0,08 USD. Văn bản ghi “1.000 PCS” và “82,7 USD/PCS”, gây sai giá theo hệ số 1.000.
- **A03 – Lot giao gần nhất.** Chatbot chọn lot 191026, 540 PCS, lệnh 001-2610-001896. SQL tìm được nhiều lệnh đã hoàn thành và nhiều lot cùng ngày chứng từ 20/10. Cần quy tắc thời điểm xuất thực tế hoặc tiêu chí xử lý đồng hạng trước khi khẳng định một lot duy nhất.
- **A04 – Tổng xuất bán.** Bảng khớp **89.100 PCS và 170.992.971,59 VND** ở độ chính xác hiển thị.
- **A13 – Thời điểm hoàn thành lệnh giao.** Header `ph96` có **một lệnh**, trạng thái **12 – Hoàn thành**, tạo ngày 19/10 và cập nhật ngày 20/10. UI cộng thành “2 đơn hàng” từ hai nhóm ngày giao của dòng chi tiết và hiện ngày **1900-01-01**. Chưa có căn cứ xác nhận thời điểm đổi trạng thái từ hai cột ngày tạo/cập nhật.
- **B02 – Xu hướng theo ngày.** DB có **31 nhóm ngày/đơn vị**. UI hiện 50 dòng chứng từ xem trước trên 10.371 dòng thay vì tổng theo ngày. Không có biểu đồ đường trong lượt chạy.

## Kết quả toàn bộ lượt chạy

Đã có phản hồi trên đúng profile cho **50/50 lượt**, gồm hai cặp hỏi nối tiếp. Đánh giá nghiêm theo dữ liệu, diễn giải và phần người dùng yêu cầu cho kết quả **14 khớp, 19 đúng một phần, 16 sai và 1 chưa đủ căn cứ**. Mã A/B/C/D/E lần lượt chỉ nhóm 18 câu gốc, tổng hợp, Rich UI, nối tiếp và câu kiểm tra giới hạn. [Kết quả từng lượt](ket-qua.csv)

- **Rich UI.** 7/8 ca có bảng và 6/8 có đủ nút XLSX/DOCX/PDF. C06 trả thiếu bằng chứng và không có bảng. C08 hết thời gian xử lý, vẫn hiện 50 dòng xem trước nhưng thiếu nút tải. C07 có bảng và ba nút, không có biểu đồ và chỉ lấy lát cắt PND.
- **Xuất tệp.** Kiểm tra thao tác nút trong iframe ở C03 và A12 cho thấy nút thực sự tạo dữ liệu XLSX, DOCX và PDF hợp lệ. Lần dùng công cụ tự động lưu xuống máy kiểm thử nhận trạng thái cancelled. Kiểm tệp từ dữ liệu nút tạo cho thấy XLSX của A12 chứa 50 dòng dữ liệu, so với 2.110 dòng theo SQL. Chưa nghiệm thu tải đủ danh sách.
- **Ngữ cảnh.** D01b đổi nhầm khách từ KH0034 thành KH001. DB có 10 mã của KH0034 với 59 dòng giá chuẩn bằng 0. D02b đổi đúng tháng nhưng chuyển cách nhóm từ tên lỗi sang mã lỗi và thêm đơn vị kg chưa có trong tập nguồn.
- **Hạt dữ liệu và đơn vị.** B01 trả 5 nhóm khách×đơn vị, chỉ có 4 khách phân biệt. B04 gọi 178 dòng là 178 đơn PO, trong khi DB có 50 đơn phân biệt. E11 lọc tiền gốc VND, bỏ các phát sinh gốc USD dù đã có số Nợ quy đổi VND. TK 131 đối soát được **23.777.754.399,91 VND** khi lấy Nợ quy đổi theo tài khoản.

Tên trạng thái “answered” hoặc bảng đã hiển thị chỉ là tín hiệu hoàn tất xử lý. Kết luận nghiệp vụ ở đây xét thêm phạm vi kỳ, đúng đối tượng, cấp gom nhóm, đơn vị, độ đầy đủ và độ nhất quán giữa bảng với văn bản. Bản CSV ghi ca có nhãn hoặc số liệu còn thiếu căn cứ. Ca top OEE được kiểm theo công thức hợp đồng đang chạy trên DB. Công thức và cách chia ca theo màn MES chính vẫn là phạm vi nghiệm thu riêng.
