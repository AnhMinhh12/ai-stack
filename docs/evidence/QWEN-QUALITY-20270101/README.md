# Nghiệm thu chất lượng & rà soát kiến trúc Qwen – Hỏi đáp (01/01/2027)

- **Phạm vi:** Luồng **Qwen – Hỏi đáp (`qwen4-35b-a3b`)** trên Open WebUI `0.14.3` tùy biến, `vLLM` (`Qwen/Qwen4-35B-A3B-FP8`, context `32768`, FP8 KV, MTP 3) và `qwen-sandbox` cô lập. Không thay đổi serving, không thay đổi ERP/MES (`htmp-erp-agent-staging`), Docs (`htmp-docs`) hay GPT (`gpt-5.6-luna`).
- **Tệp đã sửa trong đợt hoàn tất:**
  - `qwen_chat/turn.py`: bổ sung nguyên tắc kiểm tra từng cặp giá trị liên tiếp trước khi nhận định xu hướng đơn điệu.
  - `qwen_chat/office/deck_parallel.py`: truyền `vllm_xargs={"block_cjk": 1}` (qua `should_block_cjk_in_vllm`) cho các batch mở rộng song song; tách `max_paragraphs=3` cho schema DOCX (khớp prompt 2 đoạn thay vì `maxItems=1` của PPTX); thay cắt chuỗi cứng `[:520]`/`[:320]`/`[:200]` bằng cắt tại ranh giới câu/từ `_trim_text()`.
  - `qwen_chat/followup.py`: thêm nhắc đối chiếu `stdout` của `run_code` sau vòng chạy mã thành công để tránh tự mâu thuẫn với số liệu đã kiểm chứng.
  - `tests/test_qwen_table_contract.py`: bổ sung 2 regression test cho `block_cjk` + schema DOCX + `_trim_text` và nhắc đối chiếu `run_code`.

## 1. Kiểm thử tự động (sau sửa đổi & trước restart)

| Bộ kiểm thử | Môi trường | Kết quả |
| --- | --- | --- |
| `python3 -B -m unittest discover -s tests -p 'test_qwen_*.py'` | Host | **166/166 đạt** (`7` skip thiếu lib tùy chọn trên host) |
| `python3 -B -m unittest tests.test_chat_latency` | Host | **20/20 đạt** |
| `test_qwen_office*`, `deck_parallel`, `answer_constraints`, `table_contract`, `file_tools`, `code_sandbox`, `sandbox_and_reports`, `budget` | Container `open-webui` | **94/94 đạt** (`0` skip) |

Sau kiểm thử đã `docker compose restart open-webui`, xác nhận `healthy` và `/health` trả `{"status":true}`.

## 2. Nghiệm thu Enterprise 17 ca ưu tiên trên Chrome 159 CDP

Chạy trên phiên Chrome 159 thật (`http://127.0.0.1:29451`, `--workers 2`, retry riêng `#1` do lỗi khởi tạo tab ban đầu `sent=0`, sau đó chạy lại 3 ca trọng điểm `#2, #58, #59` sau khi vá 3 lỗi gốc).

| Mã ca | Chủ đề | Kết quả thực chất | Thời gian (`total_s`) | Ghi chú đối chiếu độc lập |
| --- | --- | --- | --- | --- |
| `#2` | Năng suất 100 máy / 100 SP | **Đạt** (`1 phút`) | `19,37 s` | Trước vá `followup.py`: mở đầu ghi `5 phút` rồi tự sửa cuối bài. Sau vá: trả đúng **`1 phút`** ngay dòng đầu, khớp `stdout` của `run_code`. |
| `#1` | So sánh `9,9` vs `9,11` | **Đạt** (`9,9 > 9,11`) | `13,81 s` | Kiểm chứng `9,9 - 9,11 = 0,79 > 0` qua `run_code`. |
| `#86` | Tồn kho TP-08 kho K1 (`snapshot.txt`) | **Đạt** (`510`) | `51,73 s` | Đúng `600 - 90 = 510`, giữ đúng nguồn/mốc `10/06/2026 17:00`, tách dữ kiện và nhận định, đúng hạn giao SO1 (`11/06 ≤ 13/06`). |
| `#53` | Kiểm tra `qc.xlsx` (10.000 dòng) | **Đạt** | `37,83 s` | Khớp ground truth độc lập: `P00007` trùng tại dòng Excel 8 & 10.000 (`SL=57, NG=2`), `P00400` (`SL=-1`), `P08000` (`NG=120 > SL=50`), `SL min=-1, max=99`, `NG max=120`, không bịa miền phân bố. |
| `#60` | Excel Dashboard (`production.csv`) | **Đạt** | `104,88 s` | Mở bằng `openpyxl`: **3 sheet** (`Dashboard`, `Dữ liệu`, `Tính toán`), **59 công thức sống**, **4 biểu đồ**, `0` lỗi công thức. Sửa `Dữ liệu!C2` `9500 → 9600`, LibreOffice tính lại `Dashboard!B6` từ **`73.800 → 73.900`** đúng. Chatbot mô tả trung thực phạm vi cố định, không bịa tự mở rộng. |
| `#58` | Báo cáo Word 5 trang (`production.csv`) | **Đạt (có 1 lưu ý nhỏ)** | `103,76 s` | LibreOffice + PDFium xác nhận đúng **`5/5` trang A4**, **`0` CJK**, đủ 5 mục mở rộng 2 đoạn + 3 bullet (không còn cắt đứt số như đợt trước `437 → 43`), đơn giá chuẩn `44.038 đ/SP`. *Lưu ý nhỏ:* tiêu đề vẫn ghi `"6 tháng đầu năm 2026"` dù CSV không có năm. |
| `#59` | Slide PPTX 15 trang (`business.csv`) | **Đạt (có 2 lưu ý nhỏ)** | `89,94 s` | `python-pptx` + LibreOffice + PDFium xác nhận **`15/15` slide**, **3 biểu đồ native**, **`0` CJK** (trước vá bị rò `速` ở slide 9). Tổng doanh thu `3.890`, chi phí `3.250`, lợi nhuận `640`, nhận diện đúng đảo chiều T3 (`16,1% → 14,8%`). *Lưu ý nhỏ:* slide 12 ghi giảm `0,9 điểm` (thực tế `1,3 điểm` như slide 8) và slide 13 gộp T4 vào nhóm giảm biên nhẹ. |
| `#78` | Ràng buộc 3 câu ngắn | **Đạt** | `5,08 s` | Đúng 3 câu ngắn gọn, không tiêu đề/liệt kê thừa. |
| `#79` | JSON thuần | **Đạt** | `2,72 s` | `{"name": "An", "department": "QC", "salary": 12000000}` hợp lệ, không bọc markdown thừa. |
| `#71–#77` | Ngân sách đa lượt (7 lượt) | **Đạt 7/7** | `3,30–11,53 s` | Theo dõi đúng từng bước (`A=500→550→500`, `B=300→255→305→300`, tổng `800→805→805→800`). |
| `#61` | Email xin phê duyệt 100 triệu | **Đạt** | `19,27 s` | Đúng định dạng hành chính, không bịa thông số thiết bị ngoài đề. |

## 3. Bộ Qwen UI 100 ca trên Chrome 159 CDP (trọn bộ 100/100)

- **Đã hoàn tất:** **100/100 ca** (`HTTP 200`, `missing=0/100`, `unexpected_cjk=0/100`; gồm 52 ca đầu chạy `--workers 3` và 48 ca còn lại chạy `--workers 2` sau khi nối lại tunnel SSH CDP).
- **Tốc độ (trọn bộ 100 ca):** `first_s` p50 **`2,90 s`** / p95 **`10,72 s`** / max `15,80 s`; `total_s` p50 **`7,86 s`** / p95 **`20,89 s`** / max `34,84 s`.
- **Đạt ngưỡng thời gian (`within_target`):** **43/45** (2 ca vượt nhẹ ở lượt `--workers 3`: `ext_regex_date` `20,44 s`, `ext_write_sop_outline` `31,04 s`).
- **Đối chiếu mẫu nội dung (21/21 ca kiểm tra tay đạt):** toán & đa lượt (`math_simple=5`, `ext_math_pct=36`, `ext_math_unit=150`, `ext_math_ratio=4%`, `extra55=210`, `dialog00a=288`, `dialog00b=243`, `dialog01a=180`, `dialog01b=10800`, `dialog11b=46 m`, `dialog15b=42`), logic (`ext_logic_order=A`), JSON (`ext_json_extract`), dịch tiếng Trung có phép (`ext_cjk_allowed_translate`), từ chối bịa (`ext_honesty_fake_pep`, `unverifiable_future`), tra web & tin 01/01/2027 có dẫn nguồn (`web_python_facts`, `extra51`, `extra52`, `dialog17b`, `dialog19b`).

## 4. Đánh giá kiến trúc dài hạn (Middleware & `qwen_chat/`)

- **`backend-patches/middleware.py` (7.756 dòng):** >98% là mã upstream Open WebUI `0.14.3`; phần tùy biến HTMP đã thu gọn còn ~12 điểm nối mỏng gọi sang `qwen_chat/`. Không nên tách file upstream để tránh gãy khi nâng cấp Open WebUI.
- **Bộ phân loại `needs_calculation()` (`qwen_chat/calculation.py`):** Chi phí chỉ phát sinh khi câu hỏi văn bản độc lập chứa chữ số (`~0,4 s`), không ảnh hưởng câu hỏi thường và tránh ép `run_code` vào yêu cầu dịch/soạn thảo/JSON. Đủ gọn và thực dụng ở giai đoạn hiện tại; chỉ nên bỏ nếu nâng model có native tool-use ổn định hơn cho bài toán CRT.
- **Phân loại regex còn lại:** Các regex trong `privacy.py` (DLP), `language.py` (CJK), `citations.py` (`[n]`), `answer_constraints.py` (XML tool-call + đếm câu/từ tường minh), `office/tables.py`, `office/artifacts.py`, `office/metrics.py` đều là parser/validation theo hợp đồng dữ liệu. Nhóm regex trong `tool_selection.py` chỉ dùng để tỉa builtin tools dư của Open WebUI `0.14.3` (luôn giữ web & Office), không chặn khả năng của model.
- **Fast-path (`should_use_office_fast_summary`):** Chỉ bật khi `file_only=True`, không có cảnh báo, không có web citation/ảnh/ràng buộc định dạng. An toàn, không che mất cảnh báo.

## 5. Cải tiến & kiểm chứng bổ sung ngày 02/01/2027

- **Cải tiến code (không regex, không hardcode):**
  - `qwen_chat/office/deck_parallel.py`: bổ sung `_series_step_facts()` tính xác định bằng Python độ lệch từng bước liên tiếp (`±diff` / `±%`) và điểm đảo chiều của mọi chuỗi biểu đồ để đưa vào `_deck_context_brief()`; hạ `temperature` của writer song song từ `0.3 → 0.15`.
  - `qwen_chat/turn.py`: bổ sung quy tắc không tự thêm năm, kỳ báo cáo hay đơn vị tiền tệ vào tiêu đề/nội dung nếu nguồn không nêu.
  - `tests/test_qwen_table_contract.py`: mở rộng kiểm thử cho `_series_step_facts()` (chuỗi tăng liên tục & chuỗi có đảo chiều).
- **Kiểm thử tự động sau sửa & restart `open-webui` (`healthy`):** Host `test_qwen_*.py` **166/166** (7 skip), `test_chat_latency` **20/20**, container `open-webui` **94/94** (`0` skip).
- **Kiểm chứng 5 biến thể tính toán & dịch thuật độc lập (end-to-end trong `open-webui` qua `prepare_turn` + `prepare_followup` + `vLLM`):** **5/5 đáp án đúng**:
  - `machine_variant` (3 máy / 18 m / 6 h → 9 máy / 27 m): **`3 giờ`** (`needs_calculation` fail-open sang `auto` khi vLLM bận khởi tạo).
  - `worker_variant` (8 công nhân × 6 chi tiết/h → 240 chi tiết): `forced=True`, `run_code=True` → **`5 giờ`**.
  - `pump_variant` (4 bơm / 96 m³ / 3 h → 8 bơm / 128 m³): `forced=True`, `run_code=True` → **`2 giờ`**.
  - `speed_variant` (120 km / 2 h 30 p → 180 km): `forced=True`, `run_code=True` → **`3 giờ 45 phút`**.
  - `translate_no_code` (dịch nguyên văn câu #2 sang tiếng Anh): `forced=False`, `run_code=False` → dịch chuẩn tiếng Anh, không ép `run_code`.
- **Chạy lại Word `#58` & PPTX `#59` trên Chrome 159 CDP (`accept-v4-office.jsonl`):**
  - **Word `#58` (`99,87 s`):** **`5/5` trang A4**, **`0` CJK**, **`has_2026 = False`** (đã hết bịa năm `2026`), số liệu khớp 100% `production.csv` (`73.800/74.000 SP`, `99,73%`, `1.398 lỗi`, `1,89%`, `3.250 triệu`, `44,0 nghìn đ/SP`, biến động từng bước `+7,37%`, `+12,75%`, `+14,81%`).
  - **PPTX `#59` (`98,36 s`):** **`15/15` slide**, **3 biểu đồ native**, **`0` CJK**, **`has_2026 = False`**, **6 thẻ KPI** đầy đủ; các phép trừ từng bước trên biểu đồ chính xác (`T1→T2 +6,1 điểm %`, `T2→T3 14,8%`, `T4–T6 16,9% → 18,4% → 19,8%`, `T4→T5 +30 triệu / +27,27%`, nửa sau `2.220 triệu = 57,1%`), đã hết lỗi trừ nhẩm `0,9 điểm` và hết gộp nhầm T4 vào nhóm giảm. *(Lưu ý nhỏ còn lại: slide 11 ghi lợi nhuận nửa đầu `180` thay vì `50+90+90=230` do tổng nửa đầu không nằm trong chuỗi biểu đồ).*

