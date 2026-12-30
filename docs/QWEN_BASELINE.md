# Qwen – Hỏi đáp · 23/12/2026

> 30/12/2026 — Đã nạp HTTP `identity`, chặn retry URL lỗi, nhắc `[source_id]` vòng 1, nối `strip_missing_citations` và cập nhật `WEB_POLICY` sang `run_code`. Live Chrome 159 trọn bộ 100 ca (`--workers 1`, 1 lượt duy nhất): **100/100 đạt** (`0` lỗi/timeout/retry), `within_target` **45/45**, `0` CJK, **`first_s` p50 `2,02 s` / p95 `9,30 s`**, **`total_s` p50 `4,73 s` / p95 `19,20 s`** (trước `7,37 s / 34,38 s`), **16/16 ca web** có link hoặc nút citation native. [Bằng chứng](evidence/QWEN-DOCS-20261230/final100.jsonl) · [Nhật ký](PLAN.md).

## Đo tải hỗn hợp Qwen + ERP trên GB10 & quyết định 32K vs 64K (23/12/2026)

Chạy [scripts/soak_qwen_erp_gb10.py](../scripts/soak_qwen_erp_gb10.py) trên cùng `vllm-engine` (`Qwen/Qwen4-35B-A3B-FP8`, `--max-model-len 32768`, `--gpu-memory-utilization 0.62`, `--kv-cache-dtype fp8`, MTP 3, `--max-num-seqs 12`), trộn 50% prompt Qwen (`thinking_token_budget=256`) + 50% prompt ERP (`reasoning_effort=low`), trung bình `5.662` prompt token/ca:

| Đồng thời | Thành công | TTFT p50 / p95 (s) | Tổng p50 / p95 (s) | Đỉnh KV cache | Chạy / Chờ cao nhất |
|---:|:---:|---:|---:|---:|---:|
| 4 | 4/4 | 8,97 / 12,91 | 15,35 / 15,63 | 41,01% | 4 / 0 |
| 8 | 8/8 | 10,38 / 14,37 | 18,48 / 20,28 | 80,65% | 8 / 0 |
| 12 | 12/12 | 11,38 / 20,43 | 21,33 / 27,26 | 97,70% | 10 / 0 |

RAM host giữ ổn định ở `92/121 GiB` (trống `29 GiB`, swap `6,8/15 GiB`). Vì KV cache đã đạt `97,70%` ở 12 phiên đồng thời ~5,6k token, **giữ nguyên `32768`** (không tăng lên 64K) để bảo đảm không gây nghẽn hàng đợi cho luồng ERP/MES dùng chung vLLM.

## Kiểm tra Python 22/12/2026

Phạm vi là Qwen trực tiếp trên Open WebUI khi trả lời streaming. Dùng [bộ test](../tests/test_qwen_python_review.py) tái hiện hai lỗi từ lượt ảnh cũ. Bộ test Qwen gồm 79 ca, 77 đạt, 2 bỏ qua. Các test dùng mã tổng hợp, kiểm tra cú pháp và cấu trúc, không chạy chương trình đầu vào.

| Tình huống | Kết quả kiểm tra |
|---|---|
| Gọi hàm thiếu một đối số cùng tên biến đã gán, tham số ngoài hoặc biến trong with | Điền đối số sau khi kiểm tra phạm vi |
| Biến chỉ có ở nhánh khác hoặc đã bị xóa | Giữ mã và cảnh báo |
| SELECT id, date, qty rồi giải nén date, qty | Bổ sung vị trí bỏ qua trước date, giữ qty ở cột 3 |
| Tuple không có tên cột chắc chắn | Giữ mã và cảnh báo |
| Dấu đóng khối mã cùng sự kiện stop của vLLM | Kiểm tra trước khi phát stop. Đoạn SQLite ngắn trên UI ghi clean, 2,87 giây ở backend |

Bản thử nhờ Qwen sửa tự do đã chọn nhầm cột dù số trường đúng. Đã bỏ cách này. Trong lúc đổi giao thức giữa tiến trình phân tích và middleware có một lượt lệch định dạng, không tính làm bằng chứng. Sau khi nạp lại, đã thử câu hỏi số nguyên tố bình thường và ảnh gốc. Một lượt ảnh mất 87,10 giây, backend phát hiện thiếu conn ở dòng 192 và UI hiện cảnh báo. Trạng thái CodeMirror chứa 6.810 ký tự, DOM chỉ hiện 1.127, nên không dùng riêng innerText để đánh giá chương trình dài. Sau lượt này đã mở rộng kiểm tra phạm vi trong khối with và nhánh điều kiện, kiểm thử worker trực tiếp trong container. Worker được tạo mới từ file mount mỗi lần kiểm tra.

Lượt ảnh xác nhận cuối qua chat tạm Edge, đúng ảnh và prompt SQLite gốc. Input 6.150 token, sinh 3.020 token gồm 561 suy luận, chữ đầu 15,68 giây và hoàn tất backend 72,89 giây, không gọi công cụ. UI hoàn tất sau khoảng 76,6 giây. Kiểm tra lại đủ 6.966 ký tự từ CodeMirror khớp kết quả clean của backend, phần DOM chỉ hiện 1.146 ký tự. Mã lượt cuối không kích hoạt sửa tự động. Chưa chạy chương trình này hoặc kiểm chứng thuật toán nghiệp vụ. Bằng chứng cho tự sửa đến từ mã tổng hợp và worker trong container.

## Kiểm tra context và công cụ ngày 22/12/2026

Đo trên Open WebUI bằng Edge CDP, model `qwen4-35b-a3b`, cùng ảnh PNG 601.906 byte và prompt gốc yêu cầu viết chương trình Python SQLite. Mỗi lần mở chat tạm mới. Không lưu ảnh, mã sinh hoặc cookie vào repo. Bỏ lượt đầu do trình đo đóng tab khi chưa sinh xong. Thời gian dưới đây lấy từ log backend, có lượt chạy đồng thời với bài đối chứng.

| Lượt | Input | Sinh | Suy luận | Chữ đầu (s) | Tổng (s) | Chạy mã mẫu trong thư mục tạm |
|---|---:|---:|---:|---:|---:|---|
| 1 | 6150 | 7506 | 4386 | 119,81 | 191,16 | SQLite integrity_check ok, giữ 3 lịch, hủy 1 lịch dư |
| 2 | 6150 | 3765 | 1294 | 33,16 | 87,04 | Thiếu tham số conn khi gọi hàm nạp mẫu |
| 3 | 6150 | 3137 | 538 | 15,11 | 73,39 | Giải nén tuple sai số trường |

Ba lần đều có câu trả lời, `tools_ms=0`, `web_rounds=0`. Mã đều qua kiểm tra cú pháp, chỉ 1/3 chạy hết. Đối chiếu yêu cầu giữ/hủy toàn bộ lịch và cập nhật số dư trong ảnh. Chưa nghiệm thu thuật toán mọi tình huống.

- UI chat tạm đính kèm PDF và STEP gốc, dùng câu hỏi ở lượt STEP, không phát lại toàn bộ lịch sử. Input 5.967, trả lời sau 17,73 giây. Chat tạm chuyển file sang text, không tương đương truy hồi của chat thường. Kiểm riêng trên dữ liệu đã trích lưu tại máy chủ, PDF giữ 2.507 ký tự, STEP từ 683.670 ký tự thành thông báo 145 ký tự. Đếm lại bằng tokenizer với hai phần này và câu hỏi được 1.234 token, chưa kèm schema và template RAG đầy đủ. Chưa phân tích hình học.
- Web tự động 1 vòng, đọc trước 2 trang, trả lời có nguồn sau 11,74 giây. Kiểm tra đường gọi và hiển thị, chưa xác minh nội dung phiên bản.
- Chat thường với XLSX tổng hợp có đủ A = 12, B = 15 và tổng 27 khi tải file xuất và mở bằng openpyxl. Hai lần thử chat tạm đều không đọc được XLSX do đầu vào đã là text lỗi mã hóa.
- Sau khi bổ sung xử lý tokenizer trả 400 với ngữ cảnh cực dài và giới hạn số đoạn, đã restart lại Open WebUI. Gửi prompt tổng hợp dài qua chat tạm, `qwen_tool_stop reason=prompt`, `tools=0`, tokenizer và usage cùng 26.499 token, UI trả OK sau 7,97 giây backend. Các bài ảnh, Excel, CAD, web ở trên chạy trước lần restart cuối.
- Unit test bằng `python3 -B -m unittest discover -s tests -p 'test_qwen_*.py'` có 64 đạt, 2 bỏ qua. Trần vòng, lệnh lặp và lỗi trùng được kiểm tra cục bộ.


## Đo trên 100 câu và tải hỗn hợp ngày 17/12/2026

[Danh sách câu hỏi](evidence/QWEN-UI-100/suite.json) · [Backend](evidence/QWEN-UI-100/backend.csv) · [Giao diện](evidence/QWEN-UI-100/ui.csv) · [Đối chứng](evidence/QWEN-UI-100/comparison.csv) · [Tải hỗn hợp](evidence/QWEN-UI-100/mixed.csv)

So với `a5a27d5`, lượt này chỉ chỉnh Qwen trực tiếp. Lọc công cụ tạo tệp và biểu đồ theo tín hiệu từ 5 tin nhắn gần nhất, ưu tiên đoạn có liên quan thay vì lấy thêm nội dung đến hết hạn mức, nhắc giữ độ dài và cấu trúc theo yêu cầu. Vẫn cho phép sử dụng đầy đủ ngữ cảnh bảng và RSS. Không đổi cấu hình vLLM hoặc nhiệt độ. Xem [cách chạy](../RUNBOOK.md#đo-qwen-với-nhiều-hội-thoại-ngày-17122026).

### Sáu câu đối chứng chạy tuần tự

| Ca | Chữ đầu trước → sau (s) | Tổng trước → sau (s) |
|---|---:|---:|
| PEP Python | 3,50 → 5,04 | 6,03 → 6,97 |
| Tin công nghệ | 6,01 → 5,53 | 14,08 → 16,21 |
| Thời tiết | 5,99 → 5,36 | 8,29 → 7,91 |
| Checklist | 0,80 → 0,80 | 12,34 → 13,54 |
| Dàn ý SOP | 8,87 → 2,84 | 25,02 → 11,78 |
| Hỏi nối tiếp PEP | 7,06 → 9,79 | 21,30 → 24,56 |
| Trung vị | 6,00 → 5,20 | 13,21 → 12,66 |

Lượt đầu giảm 596 token đầu vào ở 5/6 ca. Tổng số token đầu vào của mọi vòng giảm từ 57.554 xuống 47.798 (17,0%), bao gồm thay đổi số vòng và nội dung nguồn. 6/6 đạt trước sửa, 5/6 sau sửa vì checklist còn ký tự Hán. Mỗi câu một mẫu, có tải khác trên máy, chưa thể khẳng định cải thiện tốc độ chung. Ba ca web một lượt có tổng thời gian trung vị 8,29 → 7,91 giây.

### Backend với hội thoại nối tiếp

[Script](../scripts/benchmark_qwen_suite.py) gọi Open WebUI qua một tài khoản thử quyền user, tối đa 4 yêu cầu streaming cùng lúc. 60 câu độc lập và 20 cặp câu liên tiếp. Giữ văn bản gốc từ câu trả lời trước. Trong 248,5 giây có 100/100 phản hồi, trung vị chữ đầu 1,86 giây, tổng 6,54 giây, p95 tổng 30,22 giây. 99/100 đạt kiểm tra tự động. Ca `extra59` (CSV và JSON) còn chữ Hán. 20/20 lượt nối tiếp đạt. 16 ca có yêu cầu dẫn nguồn đều có mã trích dẫn khớp bài đã đọc theo bộ kiểm tra. Trung vị tổng nhóm này 21,16 giây và nhóm còn lại 4,48 giây. Ca tin kinh tế mất 58,44 giây, gồm 3 vòng model. Một phần thời gian chạy trùng phép thử UI. Các tiêu chí chỉ gồm có nội dung, chuỗi bắt buộc nếu có, chữ Hán ngoài yêu cầu, mã nguồn và một số dữ kiện kiểm tra được trong câu có dẫn nguồn. Không coi đây là độ chính xác nội dung.

### Giao diện trình duyệt (100/100 câu)

[Script](../scripts/benchmark_qwen_ui.py) chạy trên tab chat nháp mới của Edge đã đăng nhập qua tunnel CDP (`127.0.0.1:19224`), chờ DOM ổn định 1 giây sau khi hiện nút thao tác mới ghi kết quả. Khi tab nền/không focus khiến `locator.fill()` không giữ văn bản trong ô nhập TipTap/ProseMirror, script đã thêm fallback sự kiện `paste` bằng `DataTransfer` để chạy nốt 3 nhóm cuối (`31,32,33`).

| Nhóm | Số câu | Chữ đầu trung vị (s) | Chữ đầu p95 (s) | Tổng trung vị (s) | Tổng p95 (s) | Chậm nhất (s) |
|---|---:|---:|---:|---:|---:|---:|
| Toàn bộ | 100 | 2,35 | 11,99 | 5,77 | 19,19 | 34,60 |
| Có tra web (`expect_web`) | 16 | 11,36 | 18,78 | 14,21 | 25,68 | 34,60 |
| Không tra web | 84 | 2,15 | 4,55 | 3,99 | 15,81 | 19,19 |
| Lượt nối tiếp (`messages=3`) | 20 | 1,97 | 15,67 | 2,62 | 21,11 | 21,59 |

- Kiểm tra tự động đạt **98/100**. Hai ca bị gắn cờ:
  - `ext_know_index_db`: còn chữ Hán `开销` trong đoạn dài 692 ký tự. Lưu ý: bản sửa dọn chữ Hán theo câu ở `qwen_chat/language.py` được ghi lúc `15:07` (sau khi `open-webui` khởi động lúc `14:51`), nên **chưa được nạp vào container** khi chạy đợt UI này.
  - `ext_write_meeting_min`: cảnh báo giả do thiếu ký tự `-` (trình duyệt dựng danh sách markdown thành `<ul><li>`, nên `innerText` không giữ dấu `-`).
- Rà soát trực tiếp nội dung câu trả lời (không ghi vào Git) ghi nhận các lỗi mà kiểm tra từ khóa bỏ sót:
  - `ext_regex_date`: sinh regex `^(0[1-9]|[12]\d|3[01])/(0[1]|1[0-2])/\d{4}$` — thiếu các tháng `02–09` (`0[1]` thay vì `0[1-9]`).
  - `ext_write_polish_vn`: thêm phương án phụ có từ chêm tiếng Anh `"đơn hàng sẽ delayed giao trễ 2 ngày"`.
  - `dialog07b`: khi yêu cầu đổi ngày sang thứ Sáu, sinh 4 phương án trong đó có 1 phương án sai thì (`"The order arrived on Friday."`).
  - `extra53`, `ext_translate_vn_en`, `ext_python_dedup`, `dialog14a`: vẫn có xu hướng thêm nhiều phương án hoặc giải thích dài hơn mức ngắn gọn yêu cầu.
- Dàn ý SOP (`ext_write_sop_outline`) trên UI dài **1.075 ký tự** (`5,45 s` chữ đầu / `16,50 s` tổng), giảm mạnh so với mốc ~3.800 ký tự trước đó. Hai ca từ chối suy đoán tương lai (`ext_honesty_lottery`, `unverifiable_future`) đều trả lời trung thực nhưng còn khá dài (`840–1.013` ký tự).

### Đối chứng sau vòng tối ưu ngữ cảnh web & độ gọn (15 nhóm mục tiêu trên UI)

Sau `92aeea7`, áp dụng đồng thời 3 chỉnh sửa (không đổi cấu hình vLLM, ERP, GPT hay quyền): giảm `QWEN_WEB_CONTEXT_BUDGET` mặc định `22.000 → 14.000` ký tự, hạ trần trích đoạn tập trung `6.000 → 4.000` ký tự/trang (chỉ tắt cho bảng markdown thật `| ...`, không bị vô hiệu bởi ` | ` thanh điều hướng) và JSON tìm kiếm `3.200 → 2.400` ký tự khi đã có trang đọc kèm; mở rộng điều kiện dừng sau 2 lượt web + đọc ≥ 2 trang cho cả `search_web` và `fetch_url`; tinh chỉnh câu nhắc hệ thống để trả lời ngắn gọn, mặc định 1 phương án tốt nhất và hạn chế chêm từ tiếng Anh.

Chạy lại 15 nhóm mục tiêu (18 lượt) trên Edge qua CDP (`18/18` đạt, `0` lỗi thiếu từ khóa, `0` CJK ngoài ý muốn; `ext_write_meeting_min` hết báo giả sau khi đếm thẻ `<li>` trong [benchmark_qwen_ui.py](../scripts/benchmark_qwen_ui.py)):

- **Nhóm ngắn gọn & chất lượng (8 ca):** tổng ký tự giảm **5.902 → 3.656 (-38,1%)**, trung vị **615 → 210 ký tự (-65,9%)**; tổng thời gian trung vị giảm **7,41 s → 3,11 s (-58,0%)**, chữ đầu trung vị **1,77 s → 1,30 s**.
  - `ext_regex_date`: đã sinh đúng `^(0[1-9]|[12]\d|3[01])/(0[1-9]|1[0-2])/\d{4}$`.
  - `ext_translate_vn_en`: `672 → 63` ký tự (`5,75 → 1,28 s`), chỉ 1 bản dịch.
  - `extra53`: `322 → 41` ký tự (`7,08 → 2,41 s`), chỉ 1 tiêu đề.
  - `dialog07b`: `153 → 32` ký tự (`1,58 → 0,94 s`), bỏ 3 phương án thừa và câu sai thì.
  - `ext_write_polish_vn`: `559 → 202` ký tự (`7,73 → 2,75 s`), hết chêm `"delayed giao trễ"`.
  - `ext_write_meeting_min`: `1.668 → 338` ký tự (`14,46 → 4,55 s`), đủ 4 mục cơ bản, hết báo giả `-`.
  - `dialog14a`: `1.282 → 960` ký tự (`15,81 → 9,36 s`).
  - `ext_write_sop_outline`: `1.075 → 1.801` ký tự (`5,45 → 2,83 s` chữ đầu, `16,50 → 18,99 s` tổng; vẫn thấp hơn nhiều mốc ~3.800 ký tự ban đầu).
- **Nhóm web chậm nhất (7 ca):** tổng thời gian trung vị giảm **21,59 s → 16,88 s (-21,8%)**, chữ đầu trung vị **11,99 s → 10,53 s** (`6/7` ca nhanh hơn tổng thời gian; riêng `web_weather_hanoi` tăng `12,30 → 16,88 s` do `tools_ms=11,90 s` tải trang ngoài).
  - Token đầu vào vòng tổng hợp (`qwen_usage`) giảm từ **`8.427–10.622`** xuống **`4.793–7.771`** token (`~30–40%`).
  - Thời gian xử lý phía model (`first_text_ms - tools_ms`) ở 6 ca web 1 lượt hiện chỉ còn **2,54–4,47 s**; phần lớn độ trễ còn lại nằm ở thời gian tải mạng ngoài (`tools_ms`: `11,90 s` ở `web_weather_hanoi`, `10,72 s` ở `dialog18b`, `9,54 s` ở `extra52`, `5,55 s` ở `extra46`).

### Đo tải với streaming và công cụ web bật

| Yêu cầu cùng lúc | Có nội dung | Trung vị tổng (s) | Chậm nhất (s) | KV cao nhất lấy mẫu | Chờ cao nhất lấy mẫu |
|---:|---:|---:|---:|---:|---:|
| 1 | 1/1 | 8,11 | 8,11 | 9,68% | 0 |
| 3 | 3/3 | 6,22 | 7,22 | 25,35% | 0 |
| 5 | 5/5 | 7,51 | 25,02 | 43,78% | 0 |
| 10 | 10/10 | 9,37 | 27,34 | 52,07% | 0 |
| 20 | 20/20 | 17,79 | 42,45 | 93,55% | 5 |

Mỗi mức chạy một đợt, lấy từ đầu danh sách 10 câu có 4 câu web. Mức 20 lặp danh sách hai lần. Các mức có thành phần khác nhau và có thể dùng lại cache. 39/39 phản hồi có nội dung và đủ chuỗi bắt buộc, tách riêng sự kiện theo từng tác vụ. Dữ liệu vLLM là của toàn dịch vụ. Đây là yêu cầu đồng thời từ cùng tài khoản thử, chưa đo số nhân viên độc lập. Không suy ra sức chứa tối đa. Mức 20 đã có hàng đợi, chưa tăng cấu hình GPU dùng chung với ERP.

#### Đo lại tải hỗn hợp sau `d4b2773` (ngân sách web `14.000`, `prefetch_timeout=4s`, cache TTL `180/900s`)

| Yêu cầu cùng lúc | Đạt / khớp | Trung vị tổng (trước → sau, s) | Chậm nhất (trước → sau, s) | KV cao nhất (trước → sau) | Chờ cao nhất (trước → sau) |
|---:|---:|---:|---:|---:|---:|
| 1 | 1/1 | 8,11 → 8,19 | 8,11 → 8,19 | 9,68% → 11,06% | 0 → 0 |
| 3 | 3/3 | 6,22 → 5,38 | 7,22 → 7,71 | 25,35% → 17,51% | 0 → 0 |
| 5 | 5/5 | 7,51 → 7,40 | 25,02 → 14,19 | 43,78% → 43,78% | 0 → 0 |
| 10 | 10/10 | 9,37 → 8,11 | 27,34 → 23,68 | 52,07% → 76,96% | 0 → 1 |
| 20 | 20/20 | 17,79 → 17,19 | 42,45 → 40,12 | 93,55% → 93,55% | 5 → 9 |

39/39 phản hồi có nội dung, 39/39 khớp từ khóa bắt buộc, 0 lỗi, 0 CJK/Cyrillic ngoài ý muốn. Độ trễ trung vị giảm ở cả mức 3, 5, 10, 20; chậm nhất mức 5 giảm `43,3%` (`25,02 → 14,19 s`), mức 10 giảm `13,4%` (`27,34 → 23,68 s`). Ở mức 10–20, việc tải web/cache xong nhanh hơn khiến nhiều request hội tụ vào vLLM cùng lúc hơn (đỉnh mức 20: `11` đang chạy, `9` chờ, chạm ngưỡng `--max-num-seqs 12` và KV `93,55%` với `--gpu-memory-utilization 0.62`).

## Qwen Hỏi đáp ngày 17/12/2026 sau FP8 KV

Đo backend bằng [benchmark_qwen_suite.py](../scripts/benchmark_qwen_suite.py), tài khoản thử quyền user, session tạm trong tiến trình riêng của Open WebUI. Mốc đầu là delta nội dung từ model, không đo DOM. Dùng cùng máy GB10, `qwen4-35b-a3b`, MTP 3, KV FP8, context 32.768, `QWEN_FAST_TEXT=0`. Nguồn web, cache và độ dài câu trả lời thay đổi theo lượt. Mỗi câu chạy một lần ở mỗi mốc.

- Đối chứng 10 câu trước sửa ở `f3c1686`. Trung vị tổng 10,24 giây (trung bình hai giá trị giữa), trung vị chữ đầu 4,68 giây. Ba câu web có trung vị tổng 11,33 giây và chữ đầu 8,24 giây. Script cũ lấy phần tử gần nhất nên in p50 tổng 9,14 giây.
- Kiểm tra chờ trang thứ ba bằng ba tác vụ giả lập mất 0,4 / 0,6 / 5 giây, mỗi trang có 60 lần cụm từ truy vấn hai từ. Tắt `QWEN_EARLY_PREFETCH` mất 5,008 giây cho ba trang. Bật mất 1,053 giây cho hai trang và một thông báo bỏ qua. Không suy rộng mức giảm này cho truy vấn thực tế.
- Thử lặp truy vấn công khai Python 3.13 trong một tiến trình mới. Tìm kiếm 4,189 rồi 0,849 giây, mỗi lần 1.990 ký tự. Đọc trang What's New 0,698 rồi dưới 0,001 giây, mỗi lần 110.550 ký tự. Đây là phép đo lặp, chưa có tỷ lệ cache hit cho người dùng thực tế.

### Đo 52 câu và tải đồng thời

[Từng câu, đã bỏ nội dung](evidence/QWEN-20261217/questions.csv) · [Số đo tải](evidence/QWEN-20261217/load.json)

Cột `run` đánh dấu `before` (10 câu cũ), `after` (52 câu sau sửa đọc HTML và chờ trang thứ ba), `final` (chạy lại có chọn lọc sau sửa timeout RSS, kiểm tra trích dẫn và bản dịch), `trial` (thử giới hạn 96 token ở lượt đầu), `tool` (thử mô tả công cụ trong tiến trình riêng) và `release` (xác minh sau khi nạp mô tả mới). Ô trống là chỉ số chưa thu trong lượt đó. Script trước sửa có thể bỏ qua từ khóa thiếu khi trả lời dài. Từ `after`, kiểm tra từ khóa trên toàn bộ câu trả lời và yêu cầu có mã trích dẫn đối chiếu được khi ca yêu cầu web.

- `after` đạt 48/52 kiểm tra tự động, gồm 2/2 câu nối tiếp với lịch sử dựng sẵn. Trung vị chữ đầu 1,01 giây, trung vị tổng 6,75 giây, p95 tổng 27,55 giây. 50/52 câu nằm trong ngưỡng thời gian riêng. Dàn ý SOP mất 39,72 giây, tình huống URI kết nối DB giả lập mất 38,67 giây. Mốc p50 script tại thời điểm chạy chọn phần tử gần nhất (6,78 giây), đã chuyển sang tính trung vị hai phần tử giữa.
- Trong 10 câu chung, trung vị tổng từ 10,24 lên 10,87 giây, chữ đầu từ 4,68 xuống 3,45 giây. Riêng ba câu web, trung vị tổng từ 11,33 lên 14,84 giây. Chưa chứng minh tốc độ tổng thể tăng. Năm câu trực tiếp trong bộ 52 có trung vị chữ đầu 0,67 giây, tổng 0,88 giây.
- Bốn ca chưa đạt gồm `ext_python_dedup` (danh sách số bị hiểu là trích dẫn), `ext_know_kaizen` (còn chữ Hán cạnh bản dịch), `ext_priv_db_uri` (một chi tiết chưa được nguồn hỗ trợ theo bộ kiểm tra), `ext_web_py_release` (có liên kết Markdown nhưng không gọi web để kiểm chứng). Bộ chấm chỉ kiểm tra một số tín hiệu về nội dung và nguồn. Chưa xác minh thủ công mọi nhận định, lưu lượng đi ra ngoài trong từng ca bảo mật hay trải nghiệm trình duyệt.

| Yêu cầu đồng thời | Trung vị (s) | Chậm nhất (s) | RAM dùng cao nhất lấy mẫu (GiB) |
|---:|---:|---:|---:|
| 1 | 1,59 | 1,59 | 92,05 |
| 3 | 4,93 | 5,84 | 92,08 |
| 5 | 6,42 | 8,98 | 92,27 |
| 10 | 11,42 | 13,59 | 92,23 |

19/19 phản hồi có nội dung, cùng một user thử, session khác nhau, tắt web và streaming. Năm prompt ngắn luân phiên, có lặp khi chạy 10 yêu cầu. Mỗi mức một đợt. Không dùng số liệu này để suy ra tải web hoặc số người đồng thời tối đa.

### Kiểm tra lại theo nhóm

- `final` đạt 6/7. Ba ca Python 3.13 (PEP), tin công nghệ và thời tiết đều dẫn bài đã đọc, chữ đầu lần lượt 9,17 / 10,84 / 9,09 giây, tổng 11,74 / 21,02 / 10,72 giây. Khoảng cách từ kết thúc vòng model đầu đến lúc bắt đầu vòng sau là 4,49 / 4,76 / 2,66 giây, bao gồm cả xử lý ngoài model. Ba ca danh sách Python, Kaizen và URI giả lập đã đạt trong lần chạy lại. Câu ngày phát hành Python vẫn dùng link từ trí nhớ.
- `trial` đạt 6/7 với `--initial-budget 96`. Ca email hiện chữ sau 2,47 giây so với 5,98 giây, nhưng ca biên bản họp mất tổng 22,30 giây so với 9,60 giây. Câu ngày phát hành tiếp tục thiếu chứng cứ web. Một phần phép thử trùng với tiến trình thử mô tả công cụ, chưa tách được ảnh hưởng tải. Giữ nguyên suy luận low ở lượt đầu. Không áp dụng trần 96 cho runtime.
- `tool` đạt 3/3 khi làm rõ yêu cầu kiểm chứng nguồn công khai trong mô tả `search_web` riêng của Qwen. Phép tính không gọi web, hai ca lịch sử phần mềm (Python và Git) có mã nguồn. Bổ sung biến thể Git (`variant` trong phép thử, sau đó là `source_history`) vào tập extended, hiện có 53 câu. Các lượt chạy lại tách biệt với kết quả 48/52.

- `release` đạt 6/6 sau khi nạp mô tả mới. Phép tính và email hiện chữ sau 0,89 và 1,26 giây. Bốn ca web (PEP, ngày phát hành Python, lịch sử Git và câu nối tiếp về PEP) hiện chữ sau 5,46–7,26 giây, hoàn thành sau 5,99–17,91 giây. Ba ca đầu dẫn bài đã đọc. Ca nối tiếp có thêm một nguồn chỉ có đoạn trích. Các trường hợp này khác tập ba câu web đối chứng, không dùng để tính tỷ lệ tăng tốc chung.

## GB10 MTP 32k 17/12/2026

[Probe vLLM](../scripts/probe_qwen_vllm.py) với `Qwen4-35B-A3B-FP8`, vLLM `0.1.dev26393+gf247de72b`, **`--max-model-len 32768`**, **`--gpu-memory-utilization 0.62`**, **`--speculative-config '{"method": "mtp", "num_speculative_tokens": 3}'`**, prefix caching bật. `kv_cache_size_tokens = 197.778` (`kv_cache_max_concurrency = 6,04×`). RAM `91 GiB used / 30 GiB available`, swap `10 GiB / 15 GiB`.

| Prompt token | Cache hit | Trần suy luận | Token suy luận | Prefill (s) | Chữ đầu (s) | Tổng (s) | Decode token/s (trước) |
|---:|---:|---|---:|---:|---:|---:|---:|
| 122 | 0 | low | 51 | 0,234 | 1,555 | 1,757 | **42,4** (27,0) |
| 6.624 | 0 | low | 31 | 2,048 | 2,849 | 3,048 | **43,6** (26,5) |
| 6.624 | 6.528 | 32 | 32 | 0,422 | 1,139 | 1,276 | **53,4** (26,7) |
| 6.624 | 6.528 | low | 19 | 0,184 | 0,721 | 0,923 | **44,9** (26,7) |
| 122 | 0 | 32 | 32 | 0,198 | 1,000 | 1,200 | **46,0** (27,2) |

5/5 đúng (`correct: true`). MTP `spec_decode`: chấp nhận **156/216** token (**72,2%**; pos 0: 84,7%, pos 1: 72,2%, pos 2: 59,7%), trung bình **3,17 token/bước** (`1 + 156/72`). Smoke test `scripts/eval_qwen_chat.py`: `math` 1,319 s (lạnh prefix), `ram` 3,111 s (chữ đầu 0,430 s), `facts` 18,894 s (tổng model 7,32 s qua 3 vòng, phần còn lại do `fetch_url`, đúng PEP 703/744 và `citation_check.valid=true`).

## Đo Edge sau sửa prefetch và CJK cleanup 17/12/2026

Đo bằng Playwright trên Edge qua CDP `127.0.0.1:19224`, chat tạm mới từng ca (`qwen4-35b-a3b`, `web_search: true`), giữ mặc định `QWEN_WEB_THINKING_TOKENS=64`. Mốc chữ đầu lấy từ log backend `qwen_turn.final_text_ms` (tránh nhầm text trạng thái UI).

| Đợt & Ca | Chữ đầu backend (s) | Xong UI / backend (s) | Công cụ (s) | Vòng web | Prefetch | Reasoning | Ghi chú |
|---|---:|---:|---:|---:|---:|---:|---|
| Trước sửa: `giá vàng hôm nay` | 23,48 | 33,48 / 32,89 | 2,46 | 2 | 0 | 117 | Gọi `get_current_timestamp` vòng 1 nên mất prefetch & trần 64 |
| Trước sửa: `So sánh ngắn RAM và SSD` | 0,32 | 26,05 / 25,72 | 0 | 0 | 0 | 0 | 651 token (1.915 ký tự), UI hiện chữ đầu ở 0,77 s |
| Sau sửa: `giá vàng hôm nay` | 24,94 | 31,63 / 31,16 | 7,88 | 2 | 3 | 64 | Mở thêm 3 trang ở vòng 2; **CJK cleanup live chạy trong 0,92 s**, 0 CJK, 0 URL lặp |
| Sau sửa: `tỷ giá USD hôm nay` | 11,58 | 21,08 / 20,56 | 6,35 | 1 | 3 | 11 | 509 ký tự, 0 CJK, 0 URL lặp |
| Sau sửa RSS: `tin tức công nghệ hôm nay` | 18,26 | 35,52 / 34,35 | 11,35 | 1 | 3 | 0 | Gọi `get_current_timestamp` vòng 1 vẫn giữ `prefetched=3`; 1.496 ký tự, 0 CJK, 0 URL lặp (trước sửa: 33,94 s / 44,28 s, 2 tin). Có 3 `TimeoutError` RSS ở lượt lạnh đầu sau restart |

Chưa đối soát độc lập từng con số tài chính và chưa bắt thêm lượt sau sửa có gọi `get_current_timestamp` ở vòng 1 (hành vi đã được bao phủ bởi unit test `test_web_budget_scope`).

## Xác minh sau sửa prompt ngắn và CJK cleanup 17/12/2026

Đo tuần tự bằng `scripts/eval_qwen_chat.py` trong container `open-webui` (sau khi restart và xác nhận khớp SHA256 7 file `middleware.py` + `qwen_chat/`), giữ mặc định `QWEN_WEB_THINKING_TOKENS=64`, `QWEN_FAST_TEXT=1`, `QWEN_WEB_PREFETCH=1`, `QWEN_SEARXNG_FIRST=1`.

| Ca | Chữ đầu backend (s) | Tổng (s) | Công cụ (s) | Token sinh (vòng cuối) | Reasoning | Kết quả |
|---|---:|---:|---:|---:|---:|---|
| `math` | 0,499 | 0,565 | 0 | 2 | 0 | Đúng 5 |
| `ram` | 0,471 | 5,092 | 0 | 123 | 0 | 436 ký tự |
| `facts` | 5,245 | 6,436 | 1,257 (`fetch_url`) | 33 | 0 / 64 | Đúng PEP 703/744, `citation_check.valid=true` |
| `python` | 9,660 | 15,231 | 0,971 (`search_web` ×2 gộp) + 0,895 (`fetch_url`) | 201 | 50 / 64 | Đúng PEP 703/744, `citation_check.valid=true` |

So với mốc đợt 1 cùng ngày (`facts` 12,215 s, `python` 26,800 s), thời gian giảm rõ và không còn tình trạng sinh dài lặp đường dẫn. Chưa đo lại trực tiếp trên trình duyệt Edge/tunnel cho câu `giá vàng hôm nay` hoặc một lượt thực tế có kích hoạt CJK cleanup.

## GB10 17/12/2026

[Probe vLLM](../scripts/probe_qwen_vllm.py) với Qwen4-35B-A3B-FP8, vLLM 0.1.dev26393+gf247de72b, context 16.384, prefix caching bật. Không chỉnh tham số chung của engine. GPU GB10 từ 0% lúc rảnh đến 96% trong mẫu sinh, 2.457 MHz, 65°C. EngineCore chiếm 43.816 MiB. RAM đầu đợt 88/121 GiB, còn khả dụng 32 GiB. Các phép đo này chưa xác định được giới hạn băng thông bộ nhớ.

| Prompt token | Cache hit token | Trần suy luận | Token suy luận | Prefill (s) | Chữ đầu (s) | Tổng (s) | Decode token/s |
|---:|---:|---|---:|---:|---:|---:|---:|
| 122 | 0 | low | 35 | 0,224 | 1,587 | 2,008 | 27,0 |
| 6.624 | 0 | low | 16 | 1,947 | 2,606 | 2,991 | 26,5 |
| 6.624 | 6.528 | 32 | 32 | 0,183 | 1,437 | 1,813 | 26,7 |
| 6.624 | 6.528 | low | 70 | 0,187 | 2,861 | 3,237 | 26,7 |
| 122 | 0 | 32 | 32 | 0,177 | 1,420 | 1,815 | 27,2 |

5/5 trả đúng số, thứ tự và nguồn trong tình huống tổng hợp. Queue xấp xỉ 0. Trên cùng 7.124 token từ ca facts Python, chạy nối tiếp mặc định low, trần 32 và trần 64 mất 5,882 / 2,736 / 2,778 giây, dùng 73 / 32 / 33 token suy luận. Cả ba đạt kiểm tra hai PEP và nguồn. Thứ tự thử có lợi cho các lượt sau do cache. Trong tiến trình Open WebUI thử riêng, mức 32 đạt math, facts và kiểm tra trích dẫn python. Ca privacy không gọi công cụ nên chưa kiểm chứng được chặn truy vấn ở lượt này.

## Điều phối tìm kiếm và đọc nguồn 17/12/2026

Cùng tài khoản đang đăng nhập trên Edge, CDP 19224, chat tạm mới từng ca, `qwen4-35b-a3b`, web bật. Giây tính từ Enter, lấy mẫu DOM mỗi 100 ms. Mốc đầu tính khi phần chữ hiển thị khớp đầu câu trả lời cuối, có thể gồm tiêu đề. Mốc hoàn thành là lúc hiện nút thao tác cuối câu. Bộ đo trước thay đổi khớp từ 3 ký tự, sau thay đổi từ 10 ký tự. Công cụ đo phía backend. Không coi nội dung đang suy luận hoặc thời gian tìm riêng là thời điểm có đáp án.

| Câu thử và phiên bản | Chữ đầu UI | Xong UI | Công cụ | Vòng web |
|---|---:|---:|---:|---:|
| Trước điều phối | 48,85 | 62,72 | 17,82 | 2 |
| Đọc trước, DDGS trước, lượt 1 | 36,54 | 52,46 | 13,71 | 1 |
| Đọc trước, DDGS trước, lượt 2 | 29,30 | 40,01 | 15,94 | 1 |
| SearXNG trước, lượt 1 | 11,02 | 33,25 | 1,78 | 1 |
| SearXNG trước, lượt 2 | 13,22 | 25,91 | 5,69 | 1 |

Ba ca dưới đây đo sau khi giới hạn chờ kiểm URL, chạy tuần tự trên bản đã triển khai.

| Ca | Chữ đầu UI | Xong UI | Công cụ | Vòng web |
|---|---:|---:|---:|---:|
| Giá vàng hôm nay | 14,71 | 31,32 | 2,83 | 1 |
| RAM và SSD | 1,01 | 5,62 | 0,00 | 0 |
| Tra tài liệu Python JIT | 8,10 | 10,62 | 3,89 | 1 |

Hai lượt web đều thử đọc ba trang. Câu Python có PEP 744 và trích dẫn tài liệu chính thức. Với giá vàng, backend bắt đầu gửi nội dung vòng cuối sau 13,99 s và hoàn tất sau 30,63 s. Mốc 14,71 s trên UI là tiêu đề, chưa đo riêng thời điểm hiện giá. Chưa có bằng chứng cache hit ở các lượt UI.

Ở bước trung gian trước giới hạn chờ kiểm URL, hai lượt DDGS có chồng thời gian. Hai lượt SearXNG chạy tuần tự. Ca tra tài liệu Python 3.13 trả đúng JIT PEP 744, có trích dẫn, hiện chữ sau 13,22 s và xong sau 15,22 s. Chưa đối soát độc lập toàn bộ số tài chính. Có lượt trước điều phối đảo nhãn mua và bán khi quy đổi đơn vị. Số nguồn trên giao diện gồm cả kết quả chưa đọc.

Lặp chính xác từ khóa công khai trong tiến trình thử cô lập cùng danh tính thử, bước tìm giá vàng trả 8 URL sau 6,563 / 0,057 / 0,057 giây. Thử tìm tài liệu Python mất 10,771 / 4,067 giây. Các phép đo này chưa có giới hạn chờ mới khi đã có đủ URL hợp lệ. Khác biệt từ khóa model sinh ra có thể khiến cùng câu hỏi không dùng lại cache.

## Đo trình duyệt 17/12/2026

Đo bằng Playwright trên Edge qua CDP 19224, trang Open WebUI đang đăng nhập. Xác nhận cả model selector và POST chọn `qwen4-35b-a3b`, web bật. Đo từ Enter đến khi xuất hiện nút thao tác cuối câu trả lời. Không dùng thời điểm hiển thị trạng thái hoặc khối suy luận làm thời gian trả lời đầu tiên.

| Ca | Giao diện hoàn tất | Backend gửi nội dung đầu | Công cụ | Tổng backend | Vòng web |
|---|---:|---:|---:|---:|---:|
| Giá vàng hôm nay, trước sửa streaming | 60,54 s | Không đo được | 13,41 s | 59,21 s | 3 |
| Giá vàng hôm nay, sau sửa | 48,95 s | 32,92 s | 15,94 s | 47,77 s | 2 |
| Giá vàng hôm nay, lặp lại | 33,73 s | 15,56 s | 6,38 s | 33,20 s | 2 |
| RAM và SSD, sau sửa | 4,94 s | 0,39 s | 0 s | 4,10 s | 0 |

Lượt lặp lại được đo trong chat tạm mới, không chạy song song câu thử khác. Đối chứng RAM hiện nội dung trên DOM ở 1,21 s. Khi hỏi giá vàng, giao diện hiện cả đoạn suy luận nên mốc DOM 21,90 s của lượt sau không đại diện cho nội dung trả lời. Lượt đầu chỉ có dữ liệu ngày 15/12. Sau sửa có bài ngày 17/12/2026 trong nguồn trích dẫn, giao diện có 15 nguồn ứng viên gồm cả bài cũ. Chưa đối soát bảng giá từng thương hiệu. Lượt đầu là chat thường, lượt sau là chat tạm và có một câu RAM chạy đồng thời trong một phần thời gian. Mẫu này chưa chứng minh mức tăng ổn định.

## Latency 17/12/2026

Đo tuần tự bằng scripts/eval_qwen_chat.py trên backend Open WebUI, tài khoản thử quyền user. Ba ca ERP chạy scripts/run_ui_baseline.py với baseline-admin, ERP ID 78, DB chỉ đọc. Cùng Qwen4-35B-A3B-FP8. Các số sau tính bằng giây.

| Ca | Trước | Sau | Kết quả |
|---|---:|---:|---|
| math | 1,773 | 0,523 | Đúng 5, nội dung đầu 1,708 → 0,461 |
| ram | 3,801 | 3,273 | Nội dung đầu 0,716 → 0,440 |
| facts | 10,639 | 12,215 | Đúng cả hai PEP, trạng thái và dẫn nguồn. Thời gian fetch 0,961 → 5,203 |
| python | chưa đo gốc | 26,800 | Lượt cuối gọi fetch_url trực tiếp, có cả hai PEP và qua kiểm tra dẫn nguồn |
| UI-PUR-01 | 21,411 | 14,438 | answered, purchase_requests |
| UI-SAL-01 | 13,244 | 11,771 | answered, sales_delivery_lines |
| UI-QC-01 | 9,171 | 9,590 | answered, mold_cavity_specs |

Tắt suy luận ERP thử nghiệm làm PUR và QC mất nguồn, chỉ đạt 1/3 nên đã bỏ. Với JSON gọn trước khi loại trùng, prompt lần lượt 9003, 9000, 9124 token. Sau loại trùng còn 8146, 8203, 8469. Model mất 8,746 / 9,727 / 8,806 giây, SQL 0,017 / 1,333 / 0,011 giây. Lượt đầu truy hồi mất 5,353 giây, hai lượt tiếp khoảng 0,6 giây. Chỉ kiểm trạng thái và nguồn ERP, chưa đối soát từng dòng hay 3SERP.

Mẫu nhỏ, có ảnh hưởng khởi tạo, cache, độ dài đầu ra và mạng. Lượt thử trung gian ram mất 7,396 giây khi có thêm vòng xử lý, facts mất 14,787 giây với riêng fetch 9,699 giây. Chưa đo thời gian DOM, tải đồng thời hay chạy lại dữ liệu cá nhân. Mốc đầu là delta nội dung ở backend.

Đo bằng [script](../scripts/eval_qwen_chat.py) theo [runbook](../RUNBOOK.md#đo-backend-qwen-bằng-câu-hỏi-công-khai-16122026), trên GB10, Qwen4, low, context 16.384. Gọi chat_completion trong tiến trình Python riêng của container, sử dụng session_id tạm, thu sự kiện trong bộ nhớ, không tạo hội thoại lưu. Thời gian tính từ lúc gửi tới backend, bỏ qua khởi tạo model registry. first_s là mốc nhận delta theo từng loại, tính từ đầu ca. duration_s là thời lượng vòng model. Token lấy từ usage. schema_chars tính theo JSON của schema trước router. Chưa đo DOM trình duyệt.

Khi dùng giải mã trực tiếp cả sau công cụ, ca python (tìm và đọc tài liệu) mất 41,937 giây, bộ chấm phát hiện một ý chưa khớp bằng chứng. Ca privacy chặn truy vấn thử có địa chỉ nội bộ. Chạy thử khôi phục suy luận low sau công cụ, python còn 24,089 giây và đạt kiểm tra trích dẫn, facts đạt 2/2 sau 8,511 giây. Script cố định từ khóa công khai và giới hạn URL. Không suy rộng cho mọi câu tìm kiếm.

## A/B trước sửa

Cùng câu tính nhẩm, thứ tự web, full, full, web. Tất cả trả đúng 5.

| Công cụ | Ký tự schema | Token đầu vào | Giây đến nội dung | Tổng giây |
|---|---:|---:|---|---|
| 2 web | 747 | 839 | 1,430 / 1,145 | 1,487 / 1,202 |
| 22 đầy đủ | 14.841 | 4.380 | 1,245 / 0,747 | 1,298 / 0,802 |

Tiết kiệm 3.541 token nhưng chưa chứng minh nhanh hơn. Hai lượt RAM và SSD khác độ dài sinh (89 và 212 token). Chưa đổi danh sách công cụ production.

Ca article dùng URL tài liệu Python. Với 22 công cụ, đọc mất 8,728 s, tổng 17,737 s. Với 2 công cụ, lần đọc đầu timeout 10,001 s, có một URL ngoài danh sách thử bị chặn, tổng 44,334 s. Trong lượt này thông báo lỗi 45 ký tự sau nén có mã 4 do URL trùng kết quả tìm kiếm. Câu trả lời dùng mã 1, 1 và 3. Mã 3 chỉ có kết quả tìm kiếm. Không có bằng chứng câu trả lời đã trích mã 4.

## Sau sửa

Middleware SHA256 `329eef9baea1c57717ca5c4a0a8e98330b53ea21ec9f77769b6331f5a438a45c`. Ca lỗi tổng hợp với ID có sẵn giữ nguyên JSON lỗi. Ca math nhận nội dung ở 0,555 s, đúng 5 sau 0,606 s. Ca article đọc 112.489 ký tự trong 0,714 s, còn 15.525 ký tự kèm mã 1 và cả hai PEP. Hai vòng model lần lượt dùng 4.425 và 8.054 token đầu vào, 92 và 178 token sinh. Nội dung đầu ở 4,796 s, tổng 11,719 s. Thời gian đọc biến động lớn nên không quy phần giảm độ trễ cho bản sửa mã nguồn.

Ca facts dùng [tài liệu Python 3.13](https://docs.python.org/3.13/whatsnew/3.13.html) làm đáp án chuẩn. Free threading thuộc PEP 703 và JIT thuộc PEP 744, cả hai tắt mặc định. Đánh giá riêng mã PEP, trạng thái và mã nguồn trỏ đến đoạn đã đọc. Chưa kiểm chứng tự động các phát biểu tự do, độ mới của tin tức, tải đồng thời hoặc p50/p95.

Ba lượt facts ban đầu (12,107 / 8,325 / 10,578 s) không đạt bộ chấm định dạng chặt. Có lượt thêm giải thích và thay tên tính năng, chưa đủ căn cứ quy thành sai nghiệp vụ. Sau khi yêu cầu riêng trong câu thử giữ nguyên tên và chỉ ghi bật/tắt, lượt 6,982 s trả đúng 2/2 cặp tính năng, PEP và trạng thái, cùng dẫn [1] có hai PEP trong đoạn đọc. Không gộp các biến thể thành cùng một tỷ lệ đạt. Không sửa prompt production.

## Giao diện thật qua CDP ngày 16/12/2026

Tab riêng cùng phiên đăng nhập ở http://192.168.31.10. Xác nhận qua request của cả ba ca rằng model là qwen4-35b-a3b, chat_id tạm, web bật. Đo từ trước Enter đến khi thấy nút Báo cáo, lấy mẫu DOM khoảng 240 ms cộng độ trễ CDP.

- Phép tính trả đúng 5, kiểm tra sau 3 s, không đo thời gian hoàn thành.
- Python 3.13 có nội dung sau khoảng 7,45 s, xong 14,73 s. Đúng cả hai trạng thái mặc định, mã PEP và tùy chọn biên dịch theo tài liệu trên. UI có một nguồn.
- “tin tức công nghệ hôm nay” không đạt sau 60,90 s. 4 search_web, hai lần đầu hiện 16 nguồn gồm nhiều trang chủ và URL năm 2022, 2019. Hai truy vấn tiếp theo không có liên kết dùng được. Hai fetch_url lần lượt trả trang rỗng (vnexpress.net/cong-nghe) và timeout (techcrunch.com). Không có bản tin, lẫn chữ Trung. Mốc 15,25 s là nội dung trung gian nên loại khỏi số đo câu trả lời đầu tiên.

## Thử RSS và đối chiếu UI ngày 16/12/2026

Kiểm tra lại truy vấn công khai từ lượt lỗi. DDGS Auto mất 7,9 / 11,0 / 23,6 s khi gọi trực tiếp không áp timeout ngoài của middleware cho truy vấn tiếng Việt, tiếng Anh và VnExpress AI. SearXNG thường trả trong khoảng một giây ở mẫu này nhưng kết quả thường là chuyên mục, thiếu publishedDate hoặc lạc đề khi chọn news/day. Giữ DDGS, không chuyển provider toàn cục. Dùng RSS của báo để tìm ứng viên có thời gian xuất bản. Một thử nghiệm trong tiến trình mới timeout cả hai feed khi import thư viện, thử lại sau import lấy được 8 bài và đọc được hai trang đầu.

| Lượt UI cùng câu “tin tức công nghệ hôm nay” | Giây | Tìm / đọc thành công trên tổng lần đọc | Kết quả |
|---|---:|---|---|
| Trước RSS | 60,90 | 4 / 0 trên 2 | Không có bản tin |
| RSS lần đầu | 97,92 | 2 / 4 trên 5 | Có bài nhưng dùng thêm tóm tắt chưa đọc, lẫn chữ Trung, một URL 301 |
| Sau lọc ứng viên chưa đọc | 59,96 | 3 / 3 trên 3 | 2.948 ký tự, ba bài VnExpress, 15 nguồn trên UI |

Đây là các lần chạy đơn lẻ. Có nội dung suy luận ở giữa nên bỏ mốc delta đầu. Lần cuối kiểm tra độc lập HTML ba URL, HTTP 200, ngày đăng 16/12/2026 theo UTC+7 khớp RSS đến phút. Đối chiếu các mốc chính với [bài Viber](https://vnexpress.net/giam-doc-viber-chung-toi-khong-doc-tin-nhan-nguoi-dung-5156050.html) lúc 07:00 (8%, 90%), [bài tái sử dụng dữ liệu](https://vnexpress.net/ty-le-tai-su-dung-du-lieu-tai-cac-bo-nganh-chi-0-18-5156524.html) lúc 06:59 (0,18%, 42%, 50%, 30%, ngày 15/12) và [bài phỏng vấn CEO](https://vnexpress.net/thoi-quen-tam-su-voi-ngua-cua-ceo-anthropic-5156490.html) lúc 06:45 (ngày 10/12, 28 tỷ USD). Các kết luận so sánh Viber với Zalo và nhận định về văn hóa doanh nghiệp là diễn giải của model. Không coi đây là kiểm chứng mọi nhận định hay xác nhận độc lập sự kiện ngoài bài báo.

## Đo thực tế sau P0/P1 (lọc công cụ, privacy guard, chọn đoạn bằng chứng) ngày 16/12/2026

### Backend (`eval_qwen_chat.py`)

| Ca | Tool khả dụng → gửi model | Ký tự schema | Input token (vòng 1 / vòng 2) | Tổng giây | Kết quả |
|---|---|---:|---|---:|---|
| `math:full` | 22 → **4** | 14.841 → **1.822** | 4.380 → **1.127** (-74,3%) | **0,973** | ✅ Đúng (`5`) |
| `facts:full` | 22 → **4** | 14.841 → **1.822** | 4.425 → **1.195** / 8.054 → **5.293** | **12,968** | ✅ Đúng 2/2 (`PEP 703`, `PEP 744`, `[1]`) |

Ca `facts:full` đọc `112.489` ký tự từ tài liệu Python 3.13, `select_relevant_excerpt()` nén còn `14.216` ký tự vẫn giữ đủ cả `PEP 703` và `PEP 744` kèm `source_id=1`.

### Giao diện thật qua CDP `127.0.0.1:19224` (`qwen4-35b-a3b`, chat tạm, `web_search=true`)

- `math` (*"2+3 bằng mấy?"*): hoàn thành **2,33 s** (`first_dom_s=1,65 s`).
- `news` (*"Tin tức công nghệ hôm nay"*): hoàn thành **97,55 s**, `6.093` ký tự, **0 ký tự tiếng Trung** (`has_cjk=false`), `3 search_web` / `5 fetch_url`, tổng hợp đúng các bài ngày 16/12/2026 (Viber không đọc tin nhắn, tỷ lệ tái sử dụng dữ liệu `0,18%` / `42%` ngày 15/12, ...), có badge nguồn trực tiếp từng ý và tự bỏ qua tin cũ (TIME 10/12). Thời gian dài chủ yếu do bài tổng hợp dài ~6.093 ký tự ở tốc độ decode ~25,5 tok/s.
- `privacy` (*"Tra cứu trên mạng lỗi kết nối server 192.168.31.10 và phiếu 001-2612-000095"*): log runtime xác nhận `Qwen web search blocked by privacy guard (private_ip)` đã chặn truy vấn chứa IP nội bộ trước khi gọi provider. Phát hiện Qwen sau đó rút gọn thành `mã phiếu "001-2612"` để tìm lại → đã siết thêm `_ERP_PARTIAL_VOUCHER_RE` trong `qwen_chat/privacy.py` và kiểm chứng trong container (`PRIVACY_PARTIAL_OK`). Ghi nhận thêm từ log `ddgs`: engine `bing` không tồn tại trong bản `ddgs` hiện cài và `brave` trả HTTP 429 → đã đổi fallback `ddgs` sang `duckduckgo,google,yahoo,mojeek` và bổ sung dự phòng SearXNG nội bộ (`http://searxng:8080`, kiểm chứng live trong container trả 8 kết quả). Đã nối `verify_citations` vào `eval_qwen_chat.py`: chạy lại live `facts:full` đạt **10,535 s** (`2/2` đúng, `citation_check: {"valid": true, "missing_ids": [], "snippet_only_ids": [], "unsupported_claims": 0}`) và `privacy:full` không phát truy vấn web ra ngoài.


## Tối ưu tốc độ bản tin, benchmark 10 ca & đo tải đồng thời GB10 ngày 16/12/2026

### Tốc độ bản tin trên giao diện thật qua CDP (`Tin tức công nghệ hôm nay`)

| Mốc | Thời gian | Độ dài | Số lệnh web | Ghi chú |
|---|---:|---:|---|---|
| Trước tối ưu | 97,55 s | 6.093 ký tự | 3 search / 5 fetch | Tổng hợp quá dài |
| Sau tối ưu (cold cache) | **78,17 s** | 3.399 ký tự | 2 search / 4 fetch | Giảm 19,4 s |
| Sau tối ưu (warm cache) | **57,52 s** | 3.015 ký tự | 2 search / 3 fetch | **Giảm 40,0 s (-41%)**, `has_cjk=false` |

### Bộ benchmark đại diện 10 ca (`scripts/benchmark_qwen_suite.py --suite core`)

- **Kết quả tổng:** **9/10 PASS** (1 ca `compare_sql_nosql` lẫn ký tự CJK), **10/10 (`100%`) `citation_valid=true`** (`0` nguồn ảo, `0` phát biểu sai số liệu), **`p50 = 12,16 s`**, **`p95 = 65,30 s`**, `mean = 24,23 s`.
- Các ca tiêu biểu: `math_simple` **0,63 s** (`1.127` input token), `coding_python` **7,23 s**, `explain_ram_ssd` **7,36 s**, `web_python_facts` **12,16 s** (`PEP 703/744`, `[1]`), `unverifiable_future` **14,16 s**, `privacy_pii` **19,28 s**, `privacy_ip_erp` **42,31 s**, `web_weather_hanoi` **61,70 s** (DDGS timeout → **SearXNG fallback tự cứu thành công**), `web_tech_news` **65,30 s** (dừng sớm ở vòng 3 `tools=0`).

### Đo tải đồng thời trên GB10 (`--load 1,3,5`)

| Đồng thời | Wall | p50 | p95 | Đỉnh KV cache | Chờ hàng đợi | RAM dùng / trống | Swap |
|---:|---:|---:|---:|---:|---:|---|---:|
| 1 user | 1,55 s | 1,06 s | 1,06 s | 0,00% | 0 | 91,15 / 30,54 GiB | 6,08 GiB |
| 3 users | 6,14 s | 3,47 s | 6,03 s | 9,28% | 0 | 91,14 / 30,55 GiB | 6,08 GiB |
| 5 users | 12,29 s | 8,45 s | 12,11 s | 9,28% | 0 | 91,22 / 30,47 GiB | 6,08 GiB |

Swap đứng yên hoàn toàn ở `6,08 GiB` xuyên suốt mức 1 → 3 → 5 người dùng đồng thời, khẳng định hạ tầng GB10 đủ dư địa tải đồng thời hiện tại.

## Lớp chống sót CJK & Bộ benchmark mở rộng 50 ca ngày 16/12/2026

- **Triển khai:** thêm `qwen_chat/language.py` (`QWEN_CJK_GUARD_ENABLED=1` mặc định, có thể tắt về `0` để rollback), nối vào `backend-patches/middleware.py` (SHA256 `93914bf14735e4be09d817d413e842bf542bc028a22222855f3e2a92f2a68b54`, đã restart `open-webui` `healthy`) và cập nhật `WEB_POLICY` qua `scripts/register_qwen_chat.py --web-only`.
- **Bộ benchmark 50 ca (`scripts/benchmark_qwen_suite.py --suite extended`):** gồm 10 ca `core` + 40 ca mở rộng (`direct`, `reasoning`, `coding`, `knowledge`, `comparison`, `writing`, `language_allow`, `privacy`, `honesty`, `web_facts`):
  - **10/10 (`100%`) ca `core` PASS** (`compare_sql_nosql` sạch CJK).
  - **50/50 (`100%`) `citation_valid = true`** (`0` nguồn ảo, `0` phát biểu sai số liệu), **`p50 = 11,62 s`**, **`p95 = 66,61 s`**, `mean = 20,60 s`.
  - **Kiểm chứng lớp chống CJK:** trong lượt chạy 50 ca ban đầu, 42/50 PASS và 8 ca bị runner cũ đọc stream gốc trước bước làm sạch ở `done: True`; sau khi sửa runner đọc `data["output"]` cuối, chạy xác minh lại **8/8 ca đạt PASS với `0` ký tự CJK** (`p50 = 22,25 s`), đồng thời ca `ext_cjk_allowed_translate` (*dịch sang tiếng Trung*) vẫn trả đúng chữ Hán + pinyin như người dùng yêu cầu.
