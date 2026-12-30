# Prompt tiếp quản Qwen và tài liệu nội bộ HTMP · 30/12/2026

Bạn là agent tiếp quản trực tiếp repo /home/admin/ai-stack trên máy chủ 192.168.31.10. Hãy làm tiếp đến khi có bằng chứng kiểm thử, trao đổi bằng tiếng Việt. Tôi muốn tối ưu chất lượng trả lời và độ trễ của Qwen – Hỏi đáp (qwen4-35b-a3b) và Tài liệu nội bộ (htmp-docs, Pipe htmp_docs_pipe). Giữ Qwen4 local, không thay model, không tác động GPT, ERP/MES, quyền Knowledge, dữ liệu người dùng hoặc giới hạn an toàn. Không commit/push. Đừng chỉ lập kế hoạch. Tìm nguyên nhân dùng chung, loại bỏ logic thừa, không thêm luật vá theo từng câu.

## Điểm dừng đã chốt

Tiến trình post đã kết thúc. post.jsonl đủ 100 bản ghi, có 96 kết quả và 4 timeout chưa gửi ở nhóm 1,2,7,16. Chạy lại bốn nhóm đó. Trên 96 kết quả, p50 6,34 s và p95 25,57 s. Có 38/45 đạt ngưỡng thời gian nếu tính timeout là trượt. 7/16 câu web chưa thấy link HTTP trong DOM. Chưa nạp bản sửa identity. Không dùng số liệu này để kết luận tốc độ đã cải thiện vì tập hoàn thành và tải khác nhau.

## Trước khi sửa

- Đọc AGENTS.md, README.md, RUNBOOK.md, docs/PLAN.md và các skill chatbot-debug, chatbot-eval, sql-review khi đụng SQL. Kiểm tra git status và diff trước. Nhánh main, HEAD d1f945c lúc bàn giao. Rất nhiều thay đổi chưa commit từ các phiên trước, kể cả ERP, vLLM, file DB. Không reset, checkout đè, dọn working tree hoặc in .env.
- Open WebUI 0.14.3, digest ứng dụng trong release-image.env bắt đầu 7232c9ba. Backend và qwen_chat dùng bind mount. Sau sửa Python phải restart riêng open-webui khi không còn benchmark đang chạy. Kiểm tra health, /api/version và SHA-256 bên trong container. Pipe Docs lưu bản sao trong bảng function của webui.db. Chỉ cập nhật content, updated_at của htmp_docs_pipe sau khi so hash với bản trước và dùng điều kiện so khớp nội dung cũ. Không chạy đăng ký lại grant. SHA-256 phiên đã triển khai 1f06d65120e75c3992d41485f121d57c87038a2755c6b6c8bbff2b531ad0b215.
- Đầu tiên xem /tmp/owbench30/post.log, tiến trình benchmark_qwen_ui.py và các file trong docs/evidence/QWEN-DOCS-20261230/. Không khởi động trùng. Nếu bị ngắt, so ID với docs/evidence/QWEN-UI-100/suite.json (80 nhóm, 100 lượt), chạy lại cả nhóm có lượt thiếu, lỗi hoặc timeout. Đừng ghi đè kết quả cũ. Tổng dòng gồm cả lỗi. Mã nhóm CLI tính từ 0.
- Đang có Chrome đăng nhập tại http://192.168.31.10 qua CDP http://127.0.0.1:29452. Kiểm tra /json/version timeout 5 giây trước khi yêu cầu mở lại. Trên Windows, Chrome nghe [::1]:19225, Antigravity IDE chiếm IPv4 19225. Nếu tunnel mất dùng PowerShell:
  `ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -R "127.0.0.1:29452:[::1]:19225" admin@192.168.31.10`
  Giữ tab ban đầu và tab Excel của người dùng. Chỉ dùng tab thử riêng, chat tạm, không xóa hội thoại. Không sao chép cookie, token, câu trả lời nội bộ hay tên tài liệu vào log. Thư viện Playwright trên host ở /tmp/htmp-playwright-python. Chrome 159 từng lỗi Failed to fetch với page.route. Harness đã chuyển sang guard fetch cục bộ và quan sát request/response. Khởi tạo nhiều tab từng gặp HTTP 429. Không nới giới hạn nginx. Thử một worker trước. Bản guard kiểm tra nội dung trước gửi vừa chỉnh sau khi chạy post, cần chạy thử.

## Đã thực hiện

- Qwen đã dùng Config.get_many, tách prefetch và backfill, giữ số nguồn giữa kết quả tìm kiếm đã xác thực và đọc trang. Kiểm tra UI trước đây xác nhận nguồn, sandbox, Excel v1/v2 và bất biến tệp cũ. Phiên này đã tận dụng lại kết quả get_attached_knowledge, tránh phân tích thiếu dữ liệu. Tệp bị từ chối quyền, không đọc được, trùng tên sau chuẩn hóa, quá 10 tệp hoặc quá 15 MiB phải báo lỗi. Live hai CSV cho 270, kiểm tra lỗi trùng, thiếu và quá số lượng. Đã triển khai xử lý ValueError khi đọc web, nhưng còn bản sửa HTTP bên dưới.
- Docs đã lọc quyền từng kho trước khi truy vấn metadata, bỏ tải nguyên nội dung 1.579 liên kết, gộp tính điểm lexical và neural, giảm chuẩn hóa lặp, chặn dùng số trang để xác thực số liệu và so sánh thiếu nguồn. Đo riêng SQLite 6 lần median 123,03 → 63,15 ms, không phải latency trọn luồng. Đã triển khai. 11/11 ca trước và sau qua API phiên thật, thêm 2 ca hỏi tiếp và 1 ca so sánh đều đạt. Chỉ đối chiếu nguồn, trích đoạn, từ khóa và từ chối. Chưa đảm bảo đúng nghĩa mọi câu. scripts/benchmark_docs_session.py dùng chính phiên Chrome, không cần tự tạo JWT. Hai lần đầu dùng /tmp/owdocsbench.py đo cả tải nguồn, script trong repo đo riêng thời gian chat. Không trộn hai chỉ số.
- Trước thay đổi HTTP cuối, host 348 ca gồm 341 đạt, 7 skip, image cách ly 161/161. Qwen trước tối ưu đạt 96/100 lượt đầu theo tiêu chí tự động. Ba lỗi chưa gửi và một lỗi trả HTML. Chạy lại bốn ca đạt, gộp 100/100, p50 7,37 s, p95 34,38 s, chỉ 41/45 đạt thời gian mục tiêu. 3/16 ca yêu cầu web không thấy thẻ a HTTP. Kiểm tra cả nút citation native, không đồng nhất số link với độ đúng. Lần post chưa gồm thay đổi Accept-Encoding. Không tuyên bố 100% đúng hoặc nhanh hơn chỉ vì đủ từ khóa.

## Ưu tiên làm tiếp

1. Chốt lỗi đọc trang và RSS. Qwen dùng session requests mặc định quảng bá gzip trong khi adapter 0.14.3 chỉ chấp nhận identity. Log có Blocked compressed response body. Thử trực tiếp docs.python.org/3.13/whatsnew/3.13.html và www.python.org trả gzip với header mặc định, identity khi yêu cầu. Đã sửa qwen_chat/page_fetch.py (file mới), news.py, web.py và tests/test_qwen_web_contract.py. Test riêng 3/3 đạt. CHƯA restart nạp thay đổi cuối này, chưa chạy lại full test sau nó. Giữ SSRF, giới hạn kích thước, timeout, không tự giải nén để vượt kiểm tra.
2. Chạy host và image, sau đó nạp thay đổi, kiểm tra lại 16 ca web và mọi nhóm lỗi, đo cùng cấu hình. Nhóm có yêu cầu web là 4,5,6,41,44,45,46,47,48,49,50,51,52,77,78,79. Đặc biệt kiểm tra web_python_facts, tin thời sự, nguồn bị chặn, backfill, số nguồn, nội dung thật, độ trễ đầu/cuối. Tách kết quả sau retry khỏi lượt đầu. Nếu đủ thời gian chạy lại trọn bộ 100 ca trên phiên bản cuối. Ghi rõ khi chạy cùng tải Docs.
3. Kiểm tra sâu Docs theo chủ đề, cặp tài liệu, hỏi tiếp, phiên bản, bảng, file scan và câu thiếu bằng chứng. Log có docs summary dropped khi số liệu hoặc URL không được xác nhận. Xác định có trường hợp bỏ nhầm tóm tắt hợp lệ không. Không hạ tiêu chuẩn bằng chứng. Rà toàn bộ luồng Qwen đọc nhiều file, xử lý hội thoại dài, chọn công cụ và các nhánh còn trùng trong middleware. Ưu tiên sai lệch quan sát thật.
4. Đo lại, cập nhật docs/PLAN.md đúng ngày và bốn phần theo AGENTS.md, README/RUNBOOK/AGENTS, docs/QWEN_BASELINE.md và evidence. Nêu rõ phần đã xác minh, còn thiếu và chưa triển khai.

## Lệnh tham khảo từ gốc repo

```bash
python3 -B -m unittest discover -s tests
bash scripts/check_webui_image.sh "$(sed -n 's/^HTMP_OPEN_WEBUI_IMAGE=//p' release-image.env)"
docker compose restart open-webui
docker compose ps
export PYTHONPATH=/tmp/htmp-playwright-python
python3 -Bu scripts/benchmark_qwen_ui.py --cdp http://127.0.0.1:29452 --host 192.168.31.10 --workers 1 --groups 4,45
python3 -Bu scripts/benchmark_docs_session.py --cdp http://127.0.0.1:29452 --host 192.168.31.10 --groups follow,compare
```

Các lệnh là từng bước riêng, chỉ restart sau kiểm thử và khi các tác vụ trước đã dừng. Không lưu log nhạy cảm. /tmp/owbench30 chỉ là tạm thời, file *.answers dành cho xem tại chỗ. Các dòng số liệu đã lọc trong repo đủ để tìm các ca cần chạy lại.
