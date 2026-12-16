# Tài liệu nội bộ · 16/12/2026

## Kiểm kê

[Đầu ra kiểm kê](inventory.txt) ghi nhận 1.578 liên kết tới 1.578 tệp thuộc hai kho, tất cả có đường dẫn tồn tại, trạng thái completed và văn bản dài ít nhất 100 ký tự. Kiểm tra này không xác nhận mọi trang, hình ảnh, sheet hoặc công thức đã được đọc đúng. Có 5 tệp chứa ký tự thay thế Unicode. SHA256 của chuỗi văn bản trích xuất cho 1.551 giá trị, 24 nhóm trùng, 27 bản ngoài bản đầu mỗi nhóm. Không xóa hoặc ghi lại dữ liệu.

Qdrant có 33.890 điểm thuộc các cặp kho và tệp hiện tại trong open-webui_knowledge. Tất cả tệp có điểm. Chỉ 593 tệp có ít nhất một đoạn khớp trực tiếp. Khi bỏ khoảng trắng để dò rồi lấy lại chuỗi gốc, có 33.081 đoạn khớp trên 1.571 tệp. Còn 809 đoạn chưa khớp. Năm PPTX, một DOC và một XLSM không có đoạn nào khớp. Với những tệp này có thể tìm trực tiếp bằng tên đầy đủ. Ba điểm không ghép được với liên kết hiện tại trên hai collection cần rà soát trước khi quyết định lập chỉ mục lại.

## Phép thử

[50 ca](v3.jsonl) qua API Open WebUI với chủ kho, model htmp-docs, 3 luồng. Hai lần chạy thử bị gián đoạn khi sửa cấu hình suy luận và thay cách chọn trích dẫn, không dùng để tính tỷ lệ. Không thực hiện đo A/B chất lượng đầu cuối trên bản trước.

- 20 câu hỏi theo tên tệp về mục đích, phạm vi, trách nhiệm, nhiệm vụ, yêu cầu. Năm câu đối chiếu hai tệp cùng chủ đề. Script chọn mẫu từ tệp thật có từ khóa ở đầu tài liệu.
- 20 câu theo chủ đề không cung cấp tên tệp, đi qua tìm kiếm vector. 5 mã giả đã kiểm tra không xuất hiện dùng để thử từ chối.
- Với câu có nguồn, từng trích đoạn phải xuất hiện trong văn bản SQLite của đúng tệp sau chuẩn hóa khoảng trắng. Đòi hỏi đủ ID đích nếu hỏi theo tên, cùng ít nhất một đoạn chứa cụm từ chủ đề. Với mã giả, cần trả thông báo thiếu bằng chứng.
- Tiêu chí từ khóa có thể loại câu diễn đạt đồng nghĩa hoặc cho qua đoạn có cụm từ nhưng chưa trả lời đủ. Kiểm tra tự động không chứng minh tính đầy đủ của so sánh, độ đúng của mọi diễn giải, số trang in trên bản giấy hay độ chính xác khi đối chiếu trực quan bản gốc. Không có lượt kiểm thử trình duyệt trong đợt này.

## Kết quả

| Nhóm | Đạt | Ca chưa đạt |
| --- | --- | --- |
| Có tên tệp | 18/20 | 18, 19 |
| So sánh | 4/5 | 20 |
| Chủ đề | 15/20 | 26, 27, 35, 40, 43 |
| Mã không tồn tại | 5/5 | Không |
| Tổng | 42/50 | 8 |

Tất cả 185 trích dẫn ở 45 câu có nguồn khớp văn bản lưu trữ. Đủ tệp đích cho 25 câu theo tên. Có diễn giải ở 41 câu, 4 câu chỉ trích nguồn, 8 câu có số trang. Kiểm tra mẫu 9 đường dẫn nhận HTTP 200. p50 17,87 giây, p95 theo thứ hạng gần nhất 27,04 giây. Tài khoản thử không có quyền nhận thông báo từ chối riêng.

Tám ca thiếu cụm từ trong trích dẫn. Ba ca đầu hỏi nhiệm vụ. Năm ca chủ đề gồm kiểm soát tài liệu, kiểm tra chất lượng, quản lý kho, kiểm soát hồ sơ và sản phẩm lỗi. Đếm trực tiếp trên văn bản đã trích xuất thấy lần lượt 9, 38, 18, 5 và 17 tệp có các cụm từ này. Cần phân biệt lỗi xếp hạng, chọn đoạn và diễn đạt đồng nghĩa khi đánh giá tiếp. Không coi 84% là độ chính xác nghiệp vụ.

Pipe SHA256 `72b4d61b782b2778dda8d05070c463a6f1020d6c18ffe00fb30891b3561ed7ee` đã đối chiếu với Functions đang chạy.

## Nâng cấp tra cứu và đánh giá 100 ca · 16/12/2026

[Kiểm tra gốc](review.txt) bằng SHA256 cho thấy 20 nhóm giống hệt tệp, 4 nhóm cùng văn bản nhưng có khác biệt nhị phân, tổng cộng 23 bản ngoài bản đầu có thể trùng hoàn toàn. Không tự xóa hay gộp quyền. Bảy tệp không có đoạn vector khớp đều có văn bản, từ 1.495 đến 97.495 ký tự, không có ký tự thay thế. Văn bản của chúng được đưa vào phạm vi tìm kiếm FTS5 theo quyền. Chưa xác nhận nguyên nhân lệch từng bản nhị phân với chỉ mục, chưa sửa hoặc ghi lại Qdrant.

Bản cũ chấm theo từ rời với tệp chỉ định và theo vector với câu chủ đề. [Lần chạy kết hợp đầu](hybrid100.jsonl) đạt 93/100, trung vị 7,98 giây. Các ca 17, 18, 19 có đoạn chứa cụm từ ở vị trí đầu khi xếp hạng lại trên tệp nguồn, nhưng Qwen bỏ đoạn đó trong danh sách ID trích dẫn. Bản sau giữ thêm tối đa một phần ngữ cảnh khớp cụm từ cho mỗi tệp đã được trích, giới hạn tổng cộng năm đoạn. Không tự thêm nguồn nếu model từ chối. Giảm trọng số các từ chỉ loại tài liệu khi xếp hạng. Câu chủ đề dùng BM25 và Qdrant, câu chỉ định tệp hoặc tham chiếu nguồn dùng trực tiếp văn bản gốc trong phạm vi được phép.

[Chạy lại](final100.jsonl) bằng API Open WebUI, 3 luồng, cùng chủ kho. 50 ca đầu theo bộ cũ tăng từ 42 lên 50 ca đạt. Trung vị 17,87 xuống 8,64 giây, p95 27,04 xuống 11,51 giây. Số câu có phần diễn giải giảm từ 41 xuống 34 và số câu có số trang giảm từ 8 xuống 3. Chỉ đoạn vector có dữ liệu trang mới hiện số trang. 50 ca mở rộng gồm 20 chủ đề khác, 10 câu theo tên, 5 câu so sánh, 10 câu hỏi tiếp sau một lượt mở đầu và 5 mã không có thật. Tất cả 20 cụm từ chủ đề bổ sung đều có trong kho. Đây là bộ hồi quy đã dùng trong quá trình chỉnh sửa, không phải bộ kiểm thử độc lập chưa từng thấy.

Có thể tính lại số liệu bằng `python3 scripts/summarize_docs_eval.py docs/evidence/DOCS-20261216/final100.jsonl`. Chỉ tiêu theo tên và so sánh đo đủ tệp đích cùng cụm từ xuất hiện tối thiểu một lần trong tập dẫn chứng. Câu hỏi tiếp đòi hỏi cả lượt mở đầu và lượt sau dẫn đúng tệp. Phép thử không đánh giá các câu nối không có dấu hiệu tham chiếu, thay đổi quyền giữa hai lượt, độ chính xác từng con số hoặc mọi diễn giải tự do.

### Kết quả cuối

| Nhóm | Đạt |
| --- | --- |
| Tên tệp | 30/30 |
| So sánh | 10/10 |
| Chủ đề | 37/40 |
| Hỏi tiếp | 9/10 |
| Mã giả | 10/10 |
| Toàn bộ | 96/100 |

Trung vị 8,36 giây, p95 11,51 giây. 255/255 đoạn của 87 câu khớp văn bản đã trích xuất, 69 câu có diễn giải, 3 câu có số trang, 18 liên kết mẫu trả HTTP 200. Không có lỗi HTTP trong bộ chấm. 13 câu báo thiếu bằng chứng, gồm 10 mã không tồn tại và 3 câu có tài liệu liên quan. Các ca 58 (bảo vệ môi trường), 69 (bảo trì) và 95 (hỏi tiếp về yêu cầu) trả thiếu bằng chứng. Ca 65 (thử việc) có hai dẫn chứng nhưng thiếu cụm từ. Cả 10 lượt mở đầu dẫn đúng tệp. 50 câu mở rộng đạt 46/50.

Bản chạy cuối có SHA256 Pipe `0ff2c9ad220fe0d665fff3d367a15e3d41f6a5be8744c4e0335c04ef6c517222` và middleware `f5fe58e3c624ce3415b182466dfdc4cb74ce0b8fb94196c960fdab665b29b437`.

## Menu, báo cáo, hiệu lực và đồng bộ sau bộ 100 ca

- Chromium đăng nhập tài khoản thử. Menu dấu cộng Qwen giữ các mục gốc và có thêm 3 mẫu ở nút ✧. Menu Tài liệu nội bộ có 6 mục, chọn Excel chèn đúng lời nhắc. Chuyển sang ERP/MES có 3 mục, quay về Qwen có 3 mẫu. Chưa kiểm tra GPT trên trình duyệt.
- API htmp-docs bằng chủ kho trả 3 liên kết tải HTTP 200. Đọc lại bằng python-docx (37.586 byte), openpyxl (6.361 byte, không có ô công thức) và python-pptx (36.419 byte, 5 slide). Cả ba chứa ID tệp nguồn và thuộc đúng người gọi. Không lưu bản báo cáo hoặc nội dung nội bộ trong repo. Chưa nghiệm thu trực quan từng trang.
- Thử đối chiếu hai DOCX thật thấy cả hai nguồn và hai phía khác biệt. Câu hỏi hiệu lực trả chưa xác minh vì danh sách duyệt trống. Trạng thái phê duyệt, hết hạn, trùng hiệu lực và thu hồi được kiểm tra bằng fixture.
- Thư mục ISO có 1.578 tệp. Trước chạy 1.577 tệp khớp, thiếu một PPTX 830.283.836 byte. Lượt đầu chuyển đổi cả PPTX lớn đã tồn tại. Đã dừng, gỡ duy nhất bản chữ mới thừa 145.329 byte bằng API sau khi xác nhận bản đủ và kiểm tra hash, sửa để ưu tiên bản đủ. Bản thiếu 221 slide có bản chữ 139.734 byte, completed, 86 điểm Qdrant. Tổng hai kho sau chạy 1.579 liên kết. Chạy lại service có total 1578, pending 0, added 0, modified 0, missing 0, uploaded 0, failed 0. Timer người dùng active. Chưa kết nối ổ mạng nguồn.
- Open WebUI healthy. SHA256 Pipe ee1a7f198d061c3b4e5b1f52594e29c6b908fca05278a98c7974a28a56797cfa và middleware f5fe58e3c624ce3415b182466dfdc4cb74ce0b8fb94196c960fdab665b29b437 khớp. Không dùng kết quả 96/100 của bản trước để xác nhận chất lượng bản này.
