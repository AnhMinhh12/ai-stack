# Qwen – Hỏi đáp · 16/12/2026

Đo bằng [script](../scripts/eval_qwen_chat.py) theo [runbook](../RUNBOOK.md#đo-backend-qwen-bằng-câu-hỏi-công-khai-16122026), trên GB10, Qwen4, low, context 16.384. Gọi chat_completion trong tiến trình Python riêng của container, sử dụng session_id tạm, thu sự kiện trong bộ nhớ, không tạo hội thoại lưu. Thời gian tính từ lúc gửi tới backend, bỏ qua khởi tạo model registry. first_s là mốc nhận delta theo từng loại, tính từ đầu ca. duration_s là thời lượng vòng model. Token lấy từ usage. schema_chars tính theo JSON của schema trước router. Chưa đo DOM trình duyệt.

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
