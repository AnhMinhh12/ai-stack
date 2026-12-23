# PROMPT BÀN GIAO — TỐI ƯU QWEN4-35B-A3B TRÊN OPEN WEBUI

## 1. Bối cảnh dự án

Tôi đang phát triển hệ thống chatbot AI nội bộ doanh nghiệp HTMP.

- Repository: `/home/admin/ai-stack`
- Hệ điều hành: Ubuntu.
- Phần cứng: NVIDIA GB10, khoảng 121 GiB RAM unified memory.
- Frontend/backend: Open WebUI tùy biến.
- Inference engine: vLLM.
- Model: `Qwen/Qwen4-35B-A3B-FP8`.
- Model ID: `qwen4-35b-a3b`.
- Context window: `32768` tokens.
- Native function calling.
- Docker Compose.
- Ngôn ngữ người dùng chủ yếu là tiếng Việt.
- Mốc công việc gần nhất: 22/12/2026.

Hệ thống hiện có ba luồng độc lập:

| Luồng | Model/Profile | Mục đích |
|---|---|---|
| Qwen – Hỏi đáp | `qwen4-35b-a3b` | Chat tổng quát, lập trình, phân tích ảnh, tài liệu, web, tạo file |
| ERP/MES | `htmp-erp-agent-staging` | Truy vấn nghiệp vụ ERP/MES thông qua backend riêng |
| GPT | `gpt-5.6-luna` | Chat GPT thông qua API riêng |

**Phạm vi công việc lần này chỉ liên quan Qwen – Hỏi đáp.**

Không thay đổi logic ERP/MES hoặc GPT. Mặc dù ERP sử dụng cùng model vật lý Qwen4, đường xử lý backend và profile khác nhau, cần phân biệt rõ.

Tôi muốn giữ model local vì miễn phí, dữ liệu nội bộ và khả năng chủ động vận hành. Không đề xuất thay toàn bộ bằng API thương mại.

---

## 2. Mục tiêu sản phẩm

Tôi muốn xây dựng chatbot Qwen nội bộ có trải nghiệm sử dụng gần với ChatGPT/Gemini.

Người dùng có thể nhập yêu cầu tự nhiên và chatbot tự hiểu cần làm gì, ví dụ:

- Trả lời kiến thức tổng quát.
- Tự tìm kiếm web khi cần thông tin bên ngoài.
- Đọc và phân tích ảnh.
- Đọc tài liệu PDF, Word, Excel.
- Phân tích dữ liệu, tính toán.
- Viết chương trình Python, SQL, HTML, JavaScript...
- Phân tích yêu cầu nghiệp vụ và đề xuất giải pháp.
- Tạo file Excel, Word, PowerPoint, PDF.
- Vẽ biểu đồ.
- Kết hợp nhiều khả năng trong cùng cuộc hội thoại.
- Hiểu ngữ cảnh nhiều lượt.

Yêu cầu quan trọng:

1. Không bắt người dùng bấm nút Web Search mỗi lần cần tra cứu.
2. Không bắt người dùng biết tên công cụ hoặc lựa chọn tool thủ công.
3. Không để model gọi công cụ khi không cần.
4. Không để model lặp vô hạn hoặc tiêu tốn hàng trăm nghìn token cho một câu hỏi.
5. Không để vượt context gây HTTP 400.
6. Câu trả lời phải có chất lượng thực tế, đặc biệt là lập trình và phân tích dữ liệu.
7. Khi sinh chương trình, cần hạn chế lỗi cú pháp, lỗi runtime và lỗi logic.
8. Phải bảo đảm an toàn khi xử lý mã do AI sinh.
9. Giữ dữ liệu nội bộ và quyền truy cập hiện có.
10. Không xây dựng hệ thống bằng quá nhiều rule đặc thù hoặc regex vá từng câu hỏi.

---

## 3. Các file cần đọc trước khi đánh giá

Đọc các tài liệu sau để hiểu hệ thống hiện tại:

```text
/home/admin/ai-stack/AGENTS.md
/home/admin/ai-stack/README.md
/home/admin/ai-stack/RUNBOOK.md
/home/admin/ai-stack/docs/PLAN.md
/home/admin/ai-stack/docs/QWEN_BASELINE.md
/home/admin/ai-stack/docker-compose.yml
```

Các file code quan trọng:

```text
backend-patches/middleware.py
backend-patches/openai.py

qwen_chat/tool_selection.py
qwen_chat/context.py
qwen_chat/budget.py
qwen_chat/python_check.py
qwen_chat/python_review.py

qwen_chat/sandbox.py
qwen_chat/reports.py
qwen_chat/web.py
qwen_chat/news.py
qwen_chat/cache.py
qwen_chat/citations.py
qwen_chat/language.py
qwen_chat/privacy.py
qwen_chat/visibility.py

scripts/register_qwen_chat.py
scripts/benchmark_qwen_suite.py
scripts/benchmark_qwen_ui.py
scripts/eval_qwen_chat.py
scripts/probe_qwen_vllm.py
```

Các test quan trọng:

```text
tests/test_qwen_chat.py
tests/test_qwen_citations_and_tools.py
tests/test_qwen_budget.py
tests/test_qwen_python_review.py
tests/test_qwen_prefetch.py
tests/test_qwen_cache_and_early_stop.py
tests/test_qwen_privacy_and_context.py
```

Ngoài ra, kiểm tra toàn bộ:

```bash
git status --short
git diff
```

Hiện repo có các thay đổi chưa commit từ nhiều công việc khác nhau. Phải giữ nguyên thay đổi của người dùng, đặc biệt các file database runtime và giao diện không liên quan.

Không tự ý reset, checkout hoặc discard thay đổi.

---

## 4. Sự cố ban đầu dẫn đến công việc này

### 4.1. Sự cố ảnh SQLite

Chat ID:

```text
8cf566d6-e6f9-4451-9970-de2a6e059b48
```

Người dùng gửi một ảnh:

```text
image.png
601.906 byte
2560 × 1506
```

Kèm prompt:

> em phân tích và đề xuất, viết giúp anh chương trình này, chương trình python, lưu dữ liệu ở sqlite

Ảnh chứa yêu cầu nghiệp vụ xây dựng chương trình kiểm tra và hủy lịch cấp linh kiện CVN.

Bản chất yêu cầu gồm:

- Có lịch nhu cầu linh kiện theo ngày, số lượng.
- Có lịch linh kiện CVN cấp theo ngày, số lượng.
- CVN chỉ cho phép hủy bớt lịch cấp, không cho sửa lịch.
- Ưu tiên xét theo ngày thiếu hàng tăng dần.
- Chỉ được hủy toàn bộ một lịch cấp.
- Không hủy một phần.
- Mỗi lần thử hủy phải tính lại ảnh hưởng đến toàn bộ các ngày phía sau.
- Nếu có ngày thiếu sau khi hủy thì giữ lịch.
- Nếu tất cả các ngày đều không thiếu thì có thể hủy lịch.
- Sau mỗi lần xét phải cập nhật số dư trước khi xét lịch tiếp theo.

Người dùng muốn Qwen phân tích yêu cầu và viết chương trình Python sử dụng SQLite.

#### Lỗi thực tế

Sau khoảng 541,24 giây, chatbot trả về:

```text
HTTP 400

Input length (33526) exceeds model's maximum context length (32768)
```

Thống kê:

```text
Tổng token xử lý: 180.979
first_text_ms=None
```

Người dùng chờ khoảng 9 phút nhưng không nhận được nội dung trả lời hữu ích.

#### Điều tra log

Đã kiểm tra:

```text
qwen_usage
qwen_turn
```

Vòng đầu:

```text
prompt_tokens=7927
completion_tokens=10197
reasoning_tokens=7619
```

Sau đó model tiếp tục gọi công cụ nhiều vòng:

| Vòng | Prompt tokens |
|---:|---:|
| 1 | 7.927 |
| 2 | 10.538 |
| 3 | 11.823 |
| 4 | 13.635 |
| 5 | 15.899 |
| 6 | 18.445 |
| 7 | 21.927 |
| 8 | 25.310 |
| 9 | 29.158 |
| 10 | 33.526 |

Kết quả là vượt giới hạn 32.768 token.

Đã xác minh riêng bằng tokenizer thực tế của vLLM, ảnh gốc và câu hỏi chỉ chiếm khoảng 3.807 token khi chưa thêm system prompt, tool schemas và lịch sử.

Do đó nguyên nhân chính là quá trình gọi tool và tích lũy context.

### 4.2. Sự cố PDF/STEP

Chat ID:

```text
15e7eca1-e35f-4c69-ba24-54b698735f5f
```

Một ca riêng khác bị:

```text
53606 > 32768
```

Ca này liên quan đến PDF và file CAD `.step`.

Dữ liệu tài liệu bị chèn vào prompt quá lớn ngay từ request đầu tiên.

Đã kiểm tra file gốc trong Open WebUI:

| Loại file | Kích thước gần đúng |
|---|---:|
| PDF | 170.636 byte |
| STEP | 683.671 byte |

Nội dung đã trích xuất lưu trong hệ thống:

```text
PDF: 2.507 ký tự
STEP: 683.670 ký tự
```

Đây là một nguyên nhân khác với ca ảnh SQLite.

---

## 5. Nguyên nhân gốc đã xác định

### 5.1. Giới hạn vòng lặp tool quá lớn

Open WebUI trước đó sử dụng:

```text
CHAT_RESPONSE_MAX_TOOL_CALL_ITERATIONS=256
```

Trong `backend-patches/middleware.py`, Qwen có cơ chế dừng lặp đối với:

```python
search_web
fetch_url
```

Nhưng trước đây chưa có giới hạn đủ chặt cho các công cụ khác như:

```python
execute_code
analyze_attached_files
generate_report_file
```

Không có kiểm soát ngân sách token chính xác trước mọi request.

### 5.2. Phân loại ảnh và file dữ liệu chưa rõ ràng

File ảnh được Open WebUI biểu diễn dưới dạng:

```json
{
  "type": "file",
  "content_type": "image/png",
  "name": "image.png"
}
```

Logic cũ sử dụng `has_attached_files()` để bật nhóm công cụ:

- Files.
- Code.
- Python sandbox.
- Output tools.
- Analyze attached files.

Dẫn đến trường hợp chỉ cần nhìn ảnh và viết code nhưng AI lại được cung cấp quá nhiều công cụ phân tích dữ liệu.

### 5.3. Sandbox không phù hợp với yêu cầu viết ứng dụng Python

Trong:

```text
qwen_chat/sandbox.py
```

Sandbox được thiết kế để phân tích dữ liệu an toàn, không phải môi trường lập trình ứng dụng tổng quát.

Nó hạn chế nhiều chức năng như:

```python
sqlite3
open
to_sql
read_sql
```

Model có thể cố gắng chạy chương trình SQLite trong sandbox, gặp lỗi, thử lại nhiều lần.

Không nên giải quyết bằng cách tùy tiện mở toàn bộ quyền sandbox hiện tại.

### 5.4. Web luôn xuất hiện trong danh sách công cụ

Trước đây:

```python
allowed_groups = {"web", "time"}
```

`search_web` mặc định được cung cấp cho mọi yêu cầu.

Description cũ chủ yếu nói khi nào cần tra web, chưa nói rõ khi nào nên trả lời trực tiếp.

### 5.5. Logic nhận diện yêu cầu xuất file bị bắt nhầm

Trong:

```text
qwen_chat/tool_selection.py
```

Hàm:

```python
offer_output_tools()
```

Có các vấn đề:

- `content` dạng danh sách multimodal làm hàm trả `True`.
- Từ “lưu” trong “lưu dữ liệu ở SQLite” bị hiểu thành yêu cầu tạo file tải xuống.
- Từ “xuất” trong “đề xuất” cũng bị hiểu thành yêu cầu xuất file.

Mặc dù đã phân loại ảnh riêng, logic trên vẫn có thể kích hoạt sandbox và report tools.

### 5.6. Cách tính token ban đầu chưa chính xác

Middleware từng sử dụng:

```python
usage.get("prompt_tokens") + usage.get("completion_tokens")
```

Đã kiểm tra trực tiếp source Open WebUI trong container và xác nhận:

```python
merge_usage()
```

cộng dồn usage của nhiều lần gọi model.

Giá trị này phù hợp để thống kê tổng chi phí xử lý, nhưng không phản ánh chính xác độ dài context sắp gửi.

Ngoài ra, kiểm tra sau khi model trả lời không bảo vệ được request đầu tiên và chưa tính các tool results vừa bổ sung.

---

## 6. Những thay đổi đã triển khai

### 6.1. Cải thiện Tool Selection

File:

```text
qwen_chat/tool_selection.py
```

Đã bổ sung:

```python
_is_image_file_entry()
has_non_image_files()
```

Giữ:

```python
has_attached_files()
```

cho các nhu cầu vision/reasoning hiện có.

Bổ sung tham số:

```python
has_data_files: bool | None = None
```

vào:

```python
select_qwen_builtin_tools()
```

Mục đích:

- Ảnh đơn lẻ không tự kích hoạt nhóm file dữ liệu.
- Ảnh đơn lẻ không tự kích hoạt code và sandbox.
- Excel, CSV và file dữ liệu vẫn có thể kích hoạt công cụ phù hợp.
- Không làm mất quyền truy cập công cụ tùy chỉnh đã được cho phép.

Đã sửa `offer_output_tools()` để:

- Trích xuất phần chữ từ tin nhắn multimodal.
- Chỉ xét tín hiệu từ ba lượt người dùng gần nhất.
- Loại bỏ các trường hợp bắt nhầm “lưu dữ liệu”.
- Loại bỏ trường hợp bắt nhầm “đề xuất”.

Đã thêm routing nhẹ:

```python
_LOCAL_TASK
_EXTERNAL
```

Hướng xử lý:

- Một số yêu cầu viết code, sửa code, dịch, mô tả ảnh có thể được ẩn web.
- Yêu cầu tìm kiếm, tra cứu, thông tin hiện hành, tài liệu mới vẫn giữ web.
- Các trường hợp chưa rõ giữ quyền cho model tự quyết định.

Lưu ý rằng hiện cơ chế này vẫn sử dụng regex. Cần đánh giá lại liệu đây có phải kiến trúc đủ tổng quát và bền vững hay chưa.

### 6.2. Giới hạn vòng lặp tool

File:

```text
backend-patches/middleware.py
```

Đã bổ sung:

```text
QWEN_MAX_TOOL_CALL_ITERATIONS=4
```

Giá trị mặc định 4, giới hạn cấu hình trong khoảng 1–12.

Giữ trần web:

```text
3 vòng
```

Hiện tính cả vòng trộn công cụ web với công cụ khác.

Khi chạm giới hạn, backend loại:

```python
tools
tool_choice
```

để model chuyển sang trả lời trực tiếp.

Log:

```text
qwen_tool_stop
```

### 6.3. Cơ chế phát hiện gọi tool trùng

File mới:

```text
qwen_chat/budget.py
```

Class:

```python
ToolGuard
```

Các chức năng:

- Theo dõi tên tool và tham số đã gọi.
- Phát hiện gọi trùng một số công cụ.
- Phát hiện cùng một lỗi lặp lại.
- Yêu cầu dừng vòng công cụ khi có dấu hiệu lặp.

Các công cụ được kiểm tra gồm:

```text
search_web
fetch_url
analyze_attached_files
execute_code
query_chat_files
view_file
generate_report_file
```

Cần đánh giá thêm cơ chế này có dừng quá sớm đối với các tác vụ nhiều bước hợp lệ hay không.

### 6.4. Context Budget Manager

File:

```text
qwen_chat/budget.py
```

Các hàm chính:

```python
prompt_limit()
stop_tools()
compact_sources()
fit_payload()
```

Đã chuyển kiểm soát token về đúng điểm chuẩn bị gửi request thực tế sang vLLM.

Tích hợp tại:

```text
backend-patches/openai.py
```

Chỉ áp dụng khi:

```python
requested_model == "qwen4-35b-a3b"
```

và đi qua Chat Completions.

Đã xác minh endpoint:

```text
http://vllm:8000/tokenize
```

hoạt động trong Docker network.

Trước khi gửi sang vLLM, backend sử dụng tokenizer nội bộ để tính số token với:

- Messages.
- Tool schemas.
- Chat template.
- Hình ảnh multimodal.
- Các tham số liên quan.

Giới hạn:

```text
Context window                32768
QWEN_MAX_TOOL_PROMPT_TOKENS   24000
Dự phòng                      512
Mục tiêu dành cho sinh        8192
Tối thiểu cho đầu ra           1024
```

`QWEN_MAX_TOOL_PROMPT_TOKENS` cho phép cấu hình trong khoảng 12.000–30.000.

Logic hiện tại:

1. Đếm token payload thực tế.
2. Nếu vượt ngưỡng tool thì loại tools và tool_choice.
3. Đếm lại token.
4. Nếu quá lớn thì thu gọn tool results.
5. Nếu vẫn lớn thì giảm lịch sử hội thoại cũ.
6. Giữ system instructions và lượt hội thoại đang xử lý trong phạm vi logic hiện tại.
7. Tính giới hạn đầu ra phù hợp cho request.
8. Nếu vẫn không đủ context thì trả lỗi có hướng dẫn người dùng.

Các mã lỗi được thiết kế:

```text
413: Nội dung vẫn quá dài sau khi thu gọn.
503: Không đo được context do tokenizer không khả dụng.
```

Đã xử lý trường hợp chính endpoint tokenizer từ chối input vượt context native của model, khoảng 131.072 token, bằng cách chuyển sang nhánh thu gọn trước khi đo lại.

Log mới:

```text
qwen_context
qwen_tool_stop
qwen_tokenize_failed
```

Cần review thêm:

- Chi phí gọi `/tokenize` trước mỗi generation.
- Độ trễ tăng thêm.
- Khả năng chịu tải nhiều người dùng.
- Những trường hợp có thể thu gọn mất thông tin quan trọng.
- Việc trả 503 khi tokenizer tạm thời lỗi.
- Phạm vi bảo vệ các đường gọi khác ngoài Chat Completions trực tiếp.

### 6.5. Giảm context RAG và xử lý STEP

Đã thêm:

```python
compact_sources()
```

trong `qwen_chat/budget.py`.

Tích hợp trước khi tạo RAG template trong middleware.

Hiện tại:

- Lấy tối đa 100 đoạn đầu.
- Phân bổ khoảng 24.000 ký tự.
- Sử dụng cơ chế có sẵn:

```python
select_relevant_excerpt()
```

để lấy đoạn liên quan.

Với `.step`, `.stp` hoặc nội dung có header:

```text
ISO-10303-21;
```

sẽ thay dữ liệu hình học thô bằng thông báo giới hạn hỗ trợ.

Lưu ý rất quan trọng:

**Chưa triển khai parser CAD thực sự.**

Hiện hệ thống mới ngăn dữ liệu STEP thô làm tràn context.

Nếu muốn hỗ trợ CAD chính xác thì có thể nghiên cứu:

- OpenCascade.
- PythonOCC.
- FreeCAD headless.
- Trích xuất thông số hình học.
- Render nhiều góc nhìn.
- Bounding box.
- Volume.
- Surface area.
- Assembly.
- Solid và face.
- Đơn vị kích thước.

Không được để AI tự đoán kích thước hoặc khối lượng khi chưa có dữ liệu.

---

## 7. Công việc tiếp theo đã thực hiện — kiểm tra mã Python tự động

Sau khi xử lý lỗi context, đã dùng lại chính ảnh SQLite ban đầu để test thực tế nhiều lần.

Phát hiện chất lượng code do Qwen sinh còn vấn đề.

### 7.1. Kết quả ba lần đầu

Cả ba lần đều trả lời thành công, không lỗi HTTP 400 và không gọi công cụ ngoài nhu cầu.

| Lượt | Input | Generated | Reasoning | Chữ đầu | Tổng thời gian |
|---|---:|---:|---:|---:|---:|
| 1 | 6.150 | 7.506 | 4.386 | 119,81s | 191,16s |
| 2 | 6.150 | 3.765 | 1.294 | 33,16s | 87,04s |
| 3 | 6.150 | 3.137 | 538 | 15,11s | 73,39s |

Đã lấy chương trình Python từ câu trả lời và kiểm thử trong thư mục tạm cô lập.

Kết quả:

#### Chương trình 1

Chạy thành công với dữ liệu mẫu.

```text
SQLite integrity_check = ok
Keep = 3
Cancel = 1
```

Chưa nghiệm thu đầy đủ mọi trường hợp nghiệp vụ.

#### Chương trình 2

Lỗi:

```python
TypeError: seed_du_lieu_mau() missing 1 required positional argument: 'conn'
```

Nguyên nhân dạng:

```python
def seed_du_lieu_mau(conn):
    ...
```

Nhưng model gọi:

```python
seed_du_lieu_mau()
```

#### Chương trình 3

Lỗi:

```python
ValueError: too many values to unpack (expected 2)
```

Model có dữ liệu dạng:

```python
(id, date, qty)
```

nhưng giải nén:

```python
for date, qty in schedules:
    ...
```

Cả ba chương trình đều có thể qua kiểm tra cú pháp thông thường.

Chỉ 1/3 chương trình chạy hết với dữ liệu mẫu.

Đây là lý do cần thêm khả năng tự kiểm tra mã.

---

### 7.2. Bộ kiểm tra Python mới

Đã tạo hai file:

```text
qwen_chat/python_check.py
qwen_chat/python_review.py
```

Tích hợp vào:

```text
backend-patches/middleware.py
```

Tại luồng streaming Qwen trực tiếp.

#### `python_check.py`

Sử dụng Python AST:

```python
ast.parse()
compile()
```

Mục đích:

- Kiểm tra cú pháp.
- Phát hiện lời gọi hàm thiếu tham số.
- Phát hiện quá nhiều đối số.
- Phát hiện một số keyword argument không hợp lệ.
- Xác định số trường tuple.
- Nhận diện một số phép giải nén sai.
- Phân tích một số cấu trúc SELECT SQLite đơn giản.
- Theo dõi biến đã khai báo trong phạm vi phù hợp.

Worker chạy riêng bằng Python:

```text
-I
-S
```

Có giới hạn:

```text
CPU: 2 giây
Address space: 192 MiB
Timeout: 4 giây
```

Không import hoặc thực thi chương trình do model sinh.

#### `python_review.py`

Nhận diện các yêu cầu có tín hiệu viết hoặc sửa Python.

Các khối markdown hỗ trợ:

````text
```python
```

```python3
```

```py
```
````

Cơ chế hiện tại:

1. Stream phần văn bản thông thường.
2. Khi gặp khối Python, tạm giữ nội dung.
3. Khi đóng khối mã, chuyển sang worker kiểm tra tĩnh.
4. Nếu có thể sửa chắc chắn thì sửa.
5. Kiểm tra lại bản sửa.
6. Nếu không xác định được cách sửa thì giữ nguyên mã và bổ sung cảnh báo dòng lỗi.
7. Trả nội dung sang Open WebUI.

Giới hạn hiện tại:

```text
4 khối mã trong mỗi lần sinh
64.000 ký tự bộ đệm
```

Có thể tắt bằng biến:

```text
QWEN_PYTHON_REVIEW=0
```

Log:

```text
qwen_python_check result=clean
qwen_python_check result=repaired
qwen_python_check result=unresolved
qwen_python_check result=skipped
```

#### Phạm vi tự sửa hiện tại

Tự sửa có giới hạn đối với tình huống:

```python
def seed(conn):
    ...

conn = sqlite3.connect(...)
seed()
```

thành:

```python
seed(conn)
```

Khi xác minh được biến cùng tên đã tồn tại trong phạm vi.

Đã mở rộng nhận diện với:

```python
with sqlite3.connect(path) as conn:
    seed()
```

và các khối điều kiện, tham số hàm bên ngoài.

Không tự điền biến khi phát hiện:

- Biến thuộc nhánh khác.
- Biến đã bị xóa.
- Biến không xác định được.
- Không đủ cơ sở để sửa.

Với tuple:

```python
rows = cur.execute(
    "SELECT id, date, qty FROM schedules"
).fetchall()

for date, qty in rows:
    ...
```

có thể sửa thành:

```python
for _, date, qty in rows:
    ...
```

khi tên và thứ tự cột được xác định rõ.

Nếu chỉ có dữ liệu:

```python
rows = [(1, "2026-12-22", 100)]
```

và chưa rõ ý nghĩa từng trường, hệ thống giữ nguyên mã và cảnh báo.

### 7.3. Một hướng đã thử nhưng loại bỏ

Đã từng triển khai thử cơ chế gọi lại Qwen để sửa các dòng lỗi thông qua JSON patch.

Có giới hạn:

- Một lần sửa.
- Chỉ các dòng bị báo lỗi.
- Không cho sửa toàn bộ chương trình.
- Kiểm tra lại bằng AST.

Nhưng khi test bằng model thật, Qwen có thể sửa code:

```python
[q for d, q in rows]
```

thành:

```python
[q for _, q, _ in rows]
```

Với dữ liệu:

```python
(id, date, qty)
```

cách sửa trên hết lỗi số trường nhưng `q` lại nhận giá trị ngày.

Sai logic nghiệp vụ dù AST không báo lỗi.

Do đó đã loại bỏ cơ chế nhờ model tự sửa tự do trong bản đang triển khai.

Hiện sử dụng sửa có giới hạn và kiểm tra tĩnh.

Tôi muốn agent mới đánh giá độc lập xem hướng này có hợp lý lâu dài hay nên thiết kế cơ chế khác tổng quát hơn.

---

### 7.4. Các vấn đề streaming đã xử lý

Đã phát hiện vLLM có thể trả:

```text
content = ```
finish_reason = stop
```

trong cùng một SSE event.

Nếu xử lý `finish_reason` trước nội dung thì bộ kiểm tra có thể bỏ qua khối Python cuối cùng.

Đã sửa và bổ sung regression test.

Một vấn đề khác khi kiểm thử giao diện là Open WebUI sử dụng CodeMirror có khả năng chỉ render một phần code trong DOM.

Ví dụ thực tế:

```text
Toàn bộ mã trong CodeMirror: 6.810 ký tự
DOM innerText: 1.127 ký tự
```

Do đó không được dùng riêng `innerText` để kết luận code bị cắt hoặc lỗi cú pháp.

Phải đọc toàn bộ trạng thái CodeMirror.

Đã xác nhận có thể lấy nội dung qua thuộc tính:

```text
cmTile
```

và trạng thái document tương ứng.

---

## 8. Kết quả kiểm thử live sau các thay đổi

### 8.1. Ảnh SQLite

Đã truy cập giao diện thực tế thông qua Edge CDP.

Sử dụng:

- Chat tạm mới.
- Model `qwen4-35b-a3b`.
- Đúng ảnh PNG gốc.
- Đúng prompt người dùng.
- Không sử dụng lại lịch sử chat bị lỗi.

Một lượt kiểm tra phát hiện:

```text
qwen_python_check result=unresolved lines=1
```

Thiếu đối số `conn` ở dòng 192.

Giao diện đã hiển thị cảnh báo đúng.

Sau đó mở rộng kiểm tra phạm vi biến trong `with` và các nhánh điều kiện.

#### Kết quả lượt cuối cùng

```text
qwen_context tokens=6150 tools=2
qwen_python_check result=clean
qwen_usage prompt=6150 generated=3020 reasoning=561
qwen_turn first_text_ms=15678
final_text_ms=15678
tools_ms=0
web_rounds=0
prefetched=0
elapsed_s=72.89
```

Kết quả trên UI:

```text
Khoảng 76,6 giây hoàn thành
Toàn bộ mã Python: 6.966 ký tự
DOM hiển thị: 1.146 ký tự
Không có cảnh báo kiểm tra tĩnh
```

Quan trọng:

**Chương trình lượt cuối chưa được thực thi và chưa kiểm chứng thuật toán nghiệp vụ.**

Không được hiểu `result=clean` là chương trình chắc chắn chạy đúng.

Lượt cuối cũng không kích hoạt tự sửa vì bộ kiểm tra không phát hiện lỗi.

### 8.2. PDF + STEP

Đã thử bằng đúng PDF và STEP gốc trong chat tạm.

```text
Input tokens: 5967
Backend elapsed: 17,73 giây
```

Không lỗi context.

Đã kiểm tra riêng nội dung lưu ở backend:

```text
PDF: 2507 → 2507 ký tự
STEP: 683670 → 145 ký tự thông báo
```

Tokenizer đo riêng hai phần sau xử lý và câu hỏi:

```text
1234 tokens
```

Tuy nhiên:

- Chat tạm xử lý file khác chat thường.
- Chưa phát lại toàn bộ lịch sử ban đầu.
- Không được kết luận mọi trường hợp RAG lớn đều đã được nghiệm thu.
- Chưa hỗ trợ phân tích hình học CAD.

### 8.3. Web Search

Đã thử yêu cầu tra cứu phiên bản Python mới nhất qua nguồn `python.org`.

Kết quả:

```text
web_rounds=1
prefetched=2
elapsed_s=11.74
```

Qwen tự gọi web, không cần người dùng bấm nút, có hiển thị nguồn.

Mới kiểm tra đường gọi và cách hiển thị. Chưa xác minh độc lập độ chính xác nội dung phiên bản trong bài test này.

### 8.4. Excel

Tạo file Excel tổng hợp:

| Mã | Số lượng |
|---|---:|
| A | 12 |
| B | 15 |

Yêu cầu Qwen tính tổng và xuất Excel có dữ liệu gốc và dòng tổng.

Chat thường:

- Đọc được Excel.
- Trả lời tổng bằng 27.
- Xuất được file.
- Đã tải file thực tế.
- Đã kiểm tra bằng `openpyxl`.
- Đủ hai dòng gốc và tổng 27.

Chat tạm:

- Thử hai lần đều gặp lỗi.
- Trình duyệt gửi nội dung `.xlsx` dưới dạng `type=text`.
- File nhị phân bị giải mã sai thành văn bản.
- Sandbox không nhận được file Excel thực tế theo đường thông thường.

Đây vẫn là vấn đề chưa xử lý.

### 8.5. Kiểm tra giới hạn token

Đã tạo request tổng hợp dài thông qua chat tạm trên Open WebUI.

Log:

```text
qwen_context tokens=26499 tools=0
qwen_tool_stop reason=prompt tokens_after=26499
qwen_usage prompt=26499 generated=36 reasoning=33
qwen_turn elapsed_s=7.97
```

Model trả lời thành công.

Tokenizer và usage khớp nhau ở bài kiểm tra này.

---

## 9. Kết quả unit test gần nhất

Đã chạy:

```bash
python3 -B -m unittest discover -s tests -p 'test_qwen_*.py'
```

Kết quả cuối:

```text
Ran 79 tests
OK (skipped=2)
```

Tức:

```text
77 đạt
2 bỏ qua
0 thất bại
```

Đã chạy:

```bash
python3 -m py_compile \
    backend-patches/middleware.py \
    backend-patches/openai.py \
    qwen_chat/tool_selection.py \
    qwen_chat/budget.py \
    qwen_chat/python_check.py \
    qwen_chat/python_review.py
```

Đã restart riêng Open WebUI sau các thay đổi middleware.

```bash
docker compose restart open-webui
```

Tại lần kiểm tra gần nhất:

```text
open-webui healthy
vllm healthy
```

Cần tự kiểm tra lại runtime khi bắt đầu phiên mới vì trạng thái có thể thay đổi.

Đã cập nhật tài liệu:

```text
README.md
RUNBOOK.md
docs/PLAN.md
docs/QWEN_BASELINE.md
```

Mọi thay đổi tiếp theo cũng cần ghi lại nhật ký có ngày cụ thể.

---

## 10. Cách kết nối giao diện để kiểm tra thực tế

Thông tin môi trường:

```text
Open WebUI: https://192.168.31.10
CDP phía server: http://127.0.0.1:19224
SSH user: admin
```

Đã từng kết nối thành công qua Edge CDP và Playwright Python.

Trên Windows, lệnh mở Edge:

```powershell
Start-Process "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe" -ArgumentList '--remote-debugging-port=9224', "--user-data-dir=`"$env:LOCALAPPDATA\HTMP-Edge-CDP`"", 'https://192.168.31.10'
```

Mở reverse tunnel:

```powershell
ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -R 127.0.0.1:19224:127.0.0.1:9224 admin@192.168.31.10
```

Agent cần kiểm tra tunnel hiện tại trước khi yêu cầu tôi mở lại.

```bash
curl -s http://127.0.0.1:19224/json/version
```

Playwright:

```python
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp(
        "http://127.0.0.1:19224"
    )
```

Chat tạm:

```text
https://192.168.31.10/?models=qwen4-35b-a3b&temporary-chat=true
```

Selectors tham khảo:

```text
#chat-input
#send-message-button
button[aria-label="Dừng"]
button[aria-label="Stop"]
.chat-assistant
.markdown-prose
.cm-content
```

Khi kiểm tra:

- Tự xác nhận model thực sự được gửi là `qwen4-35b-a3b`.
- Kiểm tra trạng thái streaming.
- Đợi hoàn thành toàn bộ câu trả lời.
- Không đóng tab khi model còn sinh.
- Không sửa chat gốc của người dùng.
- Không in token, cookie, API key, mật khẩu hoặc biến môi trường bí mật.
- Không đưa dữ liệu riêng tư vào tài liệu hoặc Git.

Lưu ý từng có một lần Playwright gặp lỗi chứng chỉ khi gọi `APIRequestContext.get()` và thông tin debug chứa cookie phiên đăng nhập.

Tránh in nguyên exception dạng này. Khi cần tải file, ưu tiên thao tác trên chính trang đang đăng nhập hoặc `fetch` cùng origin.

Chỉ sử dụng phiên đăng nhập được phép.

---

## 11. Những vấn đề tôi muốn agent mới đánh giá sâu

Tôi muốn có góc nhìn kiến trúc độc lập. Không mặc định những gì agent trước đã làm đều đúng.

### A. Kiến trúc hiện tại có đang đi theo hướng chắp vá không?

Hiện hệ thống có nhiều thành phần:

```text
Tool selection
Regex routing
Tool description
Tool pruning
Context compaction
Token budget
Tool loop guard
Python AST checker
Python auto-fix
Web prefetch
Citation validation
```

Hãy đánh giá:

- Những phần nào thực sự cần thiết?
- Những phần nào đang trùng trách nhiệm?
- Những phần nào nên giữ?
- Những phần nào nên đơn giản hóa?
- Có đang dùng quá nhiều regex để thay model hiểu ngôn ngữ hay không?
- Có đang biến middleware thành nơi xử lý quá nhiều nghiệp vụ?
- Kiến trúc hiện tại có dễ bảo trì và mở rộng không?
- Nếu người dùng hỏi những câu hoàn toàn mới thì hệ thống có hoạt động tốt không?

Tôi muốn một giải pháp tổng quát, tránh việc cứ phát hiện câu hỏi lỗi lại thêm một điều kiện đặc thù.

### B. Tool Selection và Routing

Có nên tiếp tục sử dụng cách hiện tại:

```text
Regex + Tool description + Runtime guard
```

Hay nên nghiên cứu:

- Intent classification nhẹ.
- Semantic routing.
- Tool retrieval.
- Dynamic tool selection.
- Capability-based routing.
- Model tự quyết định công cụ trong danh sách được backend cho phép.
- Hai giai đoạn lập kế hoạch và thực thi.
- Phân loại tác vụ trước khi model sinh.

Cần đánh giá tác động đến:

- Độ chính xác.
- Tốc độ.
- TTFT.
- Token.
- Bộ nhớ.
- Function calling.
- Khả năng hiểu câu hỏi tiếng Việt.
- Các yêu cầu kết hợp nhiều nhiệm vụ.

Ví dụ các yêu cầu cần xử lý đúng:

```text
Viết giúp tôi chương trình Python lưu SQLite.

Viết chương trình Python lấy dữ liệu thời tiết hôm nay.

Phân tích ảnh này và lập bảng Excel.

Tìm giá hiện tại của sản phẩm trong ảnh.

Viết ứng dụng sử dụng API mới nhất của thư viện X.

Phân tích file Excel rồi tìm thông tin thị trường trên web.

Đọc PDF này, đối chiếu với quy định mới nhất và xuất báo cáo Word.

Sửa đoạn code trên rồi tạo file .py để tôi tải xuống.
```

Không được vì tối ưu câu viết code mà làm mất khả năng tra web khi thực sự cần.

### C. Chất lượng lập trình

Đây là ưu tiên rất cao.

Hiện chương trình sinh ra có thể:

- Đúng cú pháp nhưng sai runtime.
- Sai số tham số.
- Sai tuple.
- Sai biến.
- Thiếu import.
- Sai logic nghiệp vụ.
- Gọi hàm chưa khai báo.
- Dùng API không tồn tại.
- Sinh code dài nhưng bỏ sót chức năng.
- Khẳng định chương trình đã hoạt động dù chưa được chạy.

Tôi muốn agent đánh giá:

1. Bộ kiểm tra AST tự viết hiện tại có đáng duy trì không?
2. Có nên sử dụng công cụ chuẩn như Ruff, Pyright, mypy hoặc công cụ khác?
3. Có nên xây dựng môi trường thực thi riêng cho chương trình do Qwen sinh?
4. Có nên thiết kế quy trình:

```text
Understand requirements
        ↓
Plan
        ↓
Generate code
        ↓
Static validation
        ↓
Isolated execution
        ↓
Run tests
        ↓
Inspect errors
        ↓
Bounded repair
        ↓
Return verified result
```

5. Làm thế nào để kiểm chứng cả logic nghiệp vụ?
6. Làm thế nào để tránh model tự sửa hết lỗi runtime nhưng thay đổi sai thuật toán?
7. Làm thế nào để sinh test độc lập với logic model vừa viết?
8. Có nên dùng cùng Qwen4 cho generate và review hay cần model khác?
9. Có nên cho phép tạo project nhiều file, `.py`, `requirements.txt`, ZIP tải xuống?
10. Làm sao giữ hệ thống tổng quát cho nhiều ngôn ngữ lập trình?

Nếu đề xuất execution sandbox, cần thiết kế cô lập thực sự:

- Không truy cập filesystem máy chủ.
- Không đọc `.env`.
- Không đọc database nội bộ.
- Không truy cập Docker socket.
- Không truy cập network ngoài nếu không được phép.
- Không host mount tùy ý.
- Giới hạn CPU, RAM, process, thời gian và dung lượng file.
- Môi trường dùng một lần.
- SQLite tạm riêng cho bài test.
- Không chạy trực tiếp mã model sinh trong process Open WebUI.

Không nới lỏng sandbox phân tích file hiện có một cách thiếu kiểm soát.

### D. Quản lý context và token

Đánh giá cơ chế `fit_payload()` hiện tại.

Đặc biệt:

- Có cần gọi `/tokenize` trước mọi request không?
- Có cách giảm độ trễ không?
- Có nên cache kết quả tokenizer?
- Có thể tính token cục bộ an toàn và chính xác không?
- Cách xử lý lịch sử dài hàng chục lượt.
- Cách giữ ngữ cảnh quan trọng khi thu gọn.
- Cách giữ cặp tool call và tool result hợp lệ.
- Trường hợp nhiều ảnh.
- Trường hợp nhiều tài liệu.
- Trường hợp code dài.
- Trường hợp cần model sinh hơn 8.192 token.
- Tránh cắt nội dung quan trọng chỉ vì vượt ngưỡng cứng.
- Xử lý khi tokenizer trục trặc.

Có nên giữ 32K hoặc tăng lên 64K?

Nếu đề xuất tăng context thì phải phân tích thực tế tài nguyên NVIDIA GB10, KV cache, throughput, concurrency, độ trễ và tác động đến luồng ERP dùng chung vLLM.

Không tự ý tăng context khi chưa có đánh giá.

### E. Hiệu năng và reasoning

Một vấn đề lớn là Qwen có thể mất:

```text
15–120 giây mới có chữ đầu
70–190 giây để viết chương trình hoàn chỉnh
```

Reasoning có thể tiêu tốn hàng nghìn token.

Cần đánh giá:

- Cấu hình reasoning hiện tại.
- Thinking token budget.
- Khi nào nên sử dụng reasoning.
- Khi nào nên trả lời trực tiếp.
- Phân biệt code đơn giản và code phức tạp.
- Phân biệt tác vụ ảnh, toán, web, tài liệu.
- Có nên giới hạn reasoning theo độ phức tạp của nhiệm vụ?
- Chất lượng có giảm khi tắt thinking không?
- Khả năng streaming khi đang kiểm tra code.
- Cách cải thiện trải nghiệm chờ của người dùng.
- Có nên kiểm tra mã sau khi sinh trong nền hoặc hiển thị trạng thái tiến trình?

Tôi muốn cải thiện tốc độ nhưng không đánh đổi độ chính xác một cách tùy tiện.

### F. File, RAG và CAD

Đánh giá các điểm sau:

- Cơ chế giới hạn 100 đoạn và 24.000 ký tự có quá đơn giản không?
- Có nguy cơ bỏ sót phần quan trọng ở cuối tài liệu không?
- Có nên sử dụng chunking, keyword retrieval, embeddings, hybrid search và reranking?
- Đối với nhiệm vụ đọc toàn bộ tài liệu, có nên xử lý nhiều bước?
- Cách xử lý Excel có nhiều sheet, công thức và dữ liệu lớn.
- Sửa lỗi file Excel trong chat tạm.
- Phân biệt upload file text và binary.
- Tích hợp parser STEP để phân tích CAD thực tế.
- Khả năng đọc ảnh scan và OCR.
- Xử lý bảng biểu trong PDF.
- Đảm bảo người dùng chỉ đọc được file họ được phép truy cập.

### G. Web Search

Đánh giá:

- Qwen tự tra web đã đủ ổn định chưa?
- Có cần bỏ bớt routing regex?
- Có trường hợp web bị ẩn sai không?
- Có trường hợp gửi thông tin nội bộ ra web không?
- Chất lượng nguồn.
- Độ chính xác của citation.
- Khả năng tổng hợp nhiều nguồn.
- Khả năng đọc các bài gốc.
- Prompt injection từ trang web.
- Khi nào cần tìm kiếm lại.
- Khi nào nên dừng.

Giữ UX tự động hiện có.

### H. Kiểm thử tổng thể

Tôi không muốn chỉ test đúng câu SQLite rồi kết luận hệ thống đã tốt.

Hãy đề xuất bộ benchmark tổng quát, bao gồm:

| Nhóm | Số ca tham khảo |
|---|---:|
| Chat kiến thức ổn định | 20 |
| Viết code | 30 |
| Sửa code | 15 |
| Phân tích ảnh | 20 |
| Excel | 15 |
| PDF/Word | 15 |
| Tìm kiếm web | 20 |
| Tạo file | 15 |
| Hội thoại nhiều lượt | 15 |
| Nhiều công cụ kết hợp | 15 |
| Context dài và chống lặp | 15 |

Mỗi ca phải xác định:

- Prompt.
- Input file nếu cần.
- Model thực tế.
- Tool được phép.
- Tool kỳ vọng.
- Tool thực tế đã gọi.
- Kết quả kỳ vọng.
- Cách kiểm chứng độc lập.
- Token đầu vào.
- Token đầu ra.
- Reasoning tokens.
- Số vòng tool.
- TTFT.
- Tổng thời gian.
- Độ chính xác.
- Lỗi.
- Trạng thái pass/fail.
- Bằng chứng kiểm tra.

Riêng code cần đánh giá:

```text
Syntax pass rate
Static validation pass rate
Runtime pass rate
Functional test pass rate
Business correctness
Repair success rate
```

Không đánh đồng các chỉ số này.

---

## 12. Nguyên tắc làm việc với tôi

1. Đọc source code và trạng thái runtime thực tế trước khi kết luận.
2. Không mặc định tài liệu hiện tại chính xác hoàn toàn.
3. Không sửa code ngay khi chưa xác định được nguyên nhân gốc nếu tôi đang yêu cầu đánh giá.
4. Nếu đã được yêu cầu triển khai, thực hiện trọn quy trình gồm sửa, test, triển khai và kiểm chứng live trong phạm vi được phép.
5. Không chỉ báo unit test đạt rồi kết luận hệ thống hoạt động tốt.
6. Phải kiểm tra câu trả lời thực tế trên Open WebUI.
7. Nếu phát sinh lỗi trong lúc test thì tự điều tra.
8. Tránh hỏi lại những việc có thể tự kiểm tra.
9. Không sửa ERP/MES hoặc GPT khi xử lý Qwen.
10. Không ghi bí mật vào Git, log, tài liệu hoặc fixture.
11. Không tự ý commit/push nếu chưa được yêu cầu.
12. Giữ các thay đổi chưa commit hiện tại.
13. Mọi thay đổi phải cập nhật `docs/PLAN.md` với ngày tháng cụ thể.
14. Cập nhật README, RUNBOOK và tài liệu liên quan.
15. Không thêm rule đặc thù theo từng câu hỏi để chạy qua benchmark.
16. Không báo đã kiểm chứng khi chưa thực sự kiểm chứng.
17. Nêu rõ phần đã làm, phần chưa làm và các giới hạn.
18. Nếu có thể cải tiến kiến trúc hiện tại theo hướng đơn giản, tổng quát và hiệu quả hơn thì hãy đề xuất thẳng thắn.
19. Khi thay đổi backend đã bind mount, kiểm tra tiến trình có cần restart để nạp code mới không.
20. Chủ động cập nhật tiến độ trong quá trình làm việc dài.

---

## 13. Yêu cầu đầu tiên dành cho agent mới

**Trước mắt hãy đọc toàn bộ bối cảnh trên, kiểm tra source code hiện tại và đánh giá độc lập kiến trúc Qwen – Hỏi đáp. Chưa sửa code.**

Tôi muốn bạn trả lời những câu hỏi sau một cách thẳng thắn:

1. Hệ thống hiện tại đang đi đúng hướng hay đang bị sa vào việc viết quá nhiều rule và workaround?
2. Những thay đổi trong phiên trước có hợp lý không?
3. Những thay đổi nào có thể gây regression?
4. Những thành phần nào nên giữ, bỏ hoặc thiết kế lại?
5. Với model Qwen4-35B-A3B-FP8 và phần cứng GB10, kiến trúc nào phù hợp nhất để xây dựng chatbot tổng quát có khả năng sử dụng công cụ tự động?
6. Có cách nào đạt trải nghiệm gần ChatGPT/Gemini hơn mà không cần tự xây dựng quá nhiều bộ kiểm tra nghiệp vụ thủ công?
7. Làm thế nào để nâng chất lượng lập trình một cách tổng quát thay vì cứ phát hiện một lỗi Python lại viết thêm một rule AST?
8. Làm thế nào giải quyết đồng thời độ chính xác, tốc độ, context, tool calling và khả năng mở rộng?
9. Hãy đề xuất kiến trúc mục tiêu, luồng xử lý, trách nhiệm từng thành phần, trade-off, kế hoạch benchmark và lộ trình triển khai cụ thể theo P0/P1/P2.

Có thể nghiên cứu tài liệu chính thức của Qwen, vLLM, Open WebUI và các hệ thống coding agent, agent framework hiện hành nếu cần. Phải kiểm tra khả năng tương thích với phiên bản thực tế đang chạy trước khi đề xuất sử dụng.

**Tôi muốn đánh giá ở cấp độ kiến trúc hệ thống AI Agent hoàn chỉnh. Không chỉ tập trung sửa lỗi ảnh SQLite, không chỉ tập trung Python và cũng không mặc định phải giữ toàn bộ những gì agent trước đã xây dựng.**

Mục tiêu cuối cùng là một chatbot AI nội bộ thông minh, tự nhiên, đáng tin cậy, biết sử dụng công cụ đúng lúc, có khả năng tự kiểm chứng kết quả và có thể giải quyết các yêu cầu mới mà không cần lập trình riêng cho từng câu hỏi.
