# Bàn giao chatbot ERP/MES HTMP ngày 15/12/2026

## 1. Đọc trước khi tiếp tục

Người dùng muốn nhân viên hỏi bằng tiếng Việt tự nhiên, nhận đúng số liệu, đúng chứng từ và có thể hỏi tiếp như đang trao đổi với một người hiểu nghiệp vụ. Người dùng đã thử bằng tài khoản admin trên Open WebUI và thấy câu trả lời thực tế kém xa mô tả trong tài liệu. Ưu tiên cao nhất là độ đúng và khả năng hoàn thành yêu cầu trên giao diện thật. Giữ model Local để dữ liệu ở nội bộ và tránh phụ thuộc phí API.

**Việc đầu tiên cho agent mới** là tiếp tục ca lấy phiếu yêu cầu mua hàng ở mục 4. Đọc diff chưa commit trước khi sửa. Kiểm tra lượt chat mới trên Open WebUI, đối chiếu với 3SERP chính và DB chỉ đọc theo cùng quyền, kiểm tra file tải về. Sau đó tìm nguyên nhân chung khiến kết quả trung gian lọt vào câu trả lời hoặc Agent kết thúc khi chưa cung cấp đúng tài liệu. Ghi rõ phần bị chặn và tiếp tục các bước độc lập.

Tài liệu này tổng hợp hội thoại và trạng thái repo tại thời điểm bàn giao. Các số live dưới đây là kết quả của lượt trước. Cần kiểm tra lại khi dữ liệu, quyền hoặc phiên bản thay đổi.

## 2. Vì sao chọn hướng này

Ban đầu người dùng chia sẻ một báo cáo về AI Local, MoE, nén GSQ-RCO, Uncensored, giới hạn kiến thức, RAG, công cụ, MCP, bộ nhớ, quản lý ngữ cảnh, vòng lặp Agent, kiểm chứng và tăng tính toán lúc suy luận. Link chia sẻ không đọc được trực tiếp. Người dùng đã dán nội dung vào hội thoại. Câu hỏi lớn là hệ thống Local có thể vượt model mạnh hơn trong một số việc chuyên biệt hay không.

- Với ERP, dữ liệu cập nhật, quyền và công thức nghiệp vụ nằm ở backend. Model cần hiểu yêu cầu, chọn công cụ và trình bày dựa trên bằng chứng. Công cụ có thể bù thiếu kiến thức, nhưng model vẫn có thể chọn sai nghiệp vụ, kỳ hoặc cấp tổng hợp.
- [GSQ-RCO](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF) được thảo luận để tối ưu tài nguyên. Theo tác giả, IQ3_XXS có 14,03 GB trọng số trên GPU và đạt 100,2% điểm trung bình tương đối của 5 benchmark. Phép đo dùng thêm bảng n-gram BF16 40,96 GB. Không suy ra mức RAM thực trên GB10 hay độ đúng ERP từ các số này.
- [Uncensored](https://huggingface.co/OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF) thay đổi hành vi từ chối. Chưa có bằng chứng giúp xử lý ERP chính xác hơn. Mốc kiến thức Qwen4 chưa xác nhận. Báo cáo nhắc Qwen 3.7 nhưng cấu hình repo dùng Qwen2.5-14B.
- Bốn hướng đã trao đổi gồm A chuyên ERP/MES, B trợ lý đa năng kiểu ChatGPT, C Agent thực thi kiểu Codex và D hệ sinh thái thống nhất. Người dùng đồng ý ưu tiên **A**, thiết kế để có thể mở rộng theo **D**, học cách giao tiếp từ B và cách thực thi, kiểm chứng từ C.
- Chưa đổi model, cài Qwen4, mở Web Search, thêm MCP, huấn luyện lại hay xây Multi-Agent. Chưa có thử nghiệm chứng minh Local vượt Frontier. Chưa có quyết định viết lại hệ thống.

## 3. Hệ thống và trạng thái bàn giao

Repo ở `/home/admin/ai-stack`, máy NVIDIA GB10. Đọc [README](../README.md), [AGENTS](../AGENTS.md), [RUNBOOK](../RUNBOOK.md), [checklist ERP](ERP_CHANGE_CHECKLIST.md), [nhật ký](PLAN.md) và [ma trận nghiệm thu](ERP_MES_COVERAGE.md). Dùng các skill trong `.agents/skills/` gồm `chatbot-debug`, `chatbot-eval`, `sql-review` theo công việc.

| Thành phần | Điểm kiểm tra |
| --- | --- |
| Profile ERP | `htmp-erp-agent-staging`, Pipe trực tiếp trong `functions/htmp_erp_agent_pipe.py`. Kiểm tra profile trên chat thật. Tách biệt GPT. |
| Runtime | `erp_ai/agent_runtime.py` nối vLLM, quyền, PostgreSQL chỉ đọc, trạng thái phiên và trace. Compose cấu hình `qwen2.5-14b`. Kiểm tra model đang phục vụ trước khi so sánh. |
| Điều phối | `erp_ai/agent.py`, `agent_backend.py` quản lý vòng gọi tool, kiểm tra yêu cầu và kết thúc. |
| Hiểu câu hỏi | `context_hints.py`, `entities.py`, `semantic_retriever.py` và `semantic_catalog.py`. Truy hồi dùng BM25, metadata 3SERP, BGE-M3 và Qdrant. |
| Hợp đồng và truy vấn | `config/erp-agent.json`, `config/erp-semantic-model.json`, `erp_ai/semantic_normalizer.py`, `semantic_request.py`, `semantic_query.py`, `semantic_executor.py`. |
| Kết quả | `erp_ai/validator.py`, `presentation.py`, `rich_ui.py`, `export_files.py`. Kiểm tra cả chữ, bảng nhúng, tệp và lịch sử lưu. |

README ngày 14/12 và lần kiểm tra grants gần nhất ghi 69 dataset và 65 báo cáo, 7 role. Một số hướng dẫn cũ ghi 20 hoặc 21 báo cáo. Xác nhận theo cấu hình đang chạy. Trạng thái vẫn là pilot.

**Git tại thời điểm viết** — HEAD `e1b04a7`. Các thay đổi ở `erp_ai/presentation.py`, `tests/test_erp_semantic_query.py`, `docs/PLAN.md` và tài liệu này chưa commit. Cần giữ nguyên `data/local_webui.db`, `data/local_webui.db-shm`, `data/local_webui.db-wal`. Không stage, reset hay xóa DB. Chỉ commit hoặc push khi được yêu cầu. DB Open WebUI đang dùng nằm trong volume container, tránh lấy bản local cũ làm bằng chứng.

## 4. Ca gốc và bằng chứng

Lượt admin lúc 08h38 ngày 15/12/2026 giờ Việt Nam, đúng profile ERP. Câu gốc đã có trong [PLAN](PLAN.md) ở mục chuẩn hóa `limit` ngày 15/12. Mẫu đã ẩn tên để tái sử dụng trong tài liệu:

> gửi cho t phiếu yêu cầu mua hàng của [tên người đề nghị] ngày 11/12/2026

**Ban đầu** chatbot trả cùng một cảnh báo hai lần, chỉ hiển thị 1 trên 2 dòng, lộ tên bảng kỹ thuật và không đưa số phiếu trong lời đáp. Chỉ từ nội dung chat lưu trong DB không thể kết luận người dùng đã thấy gì trong embed. Phải kiểm tra trình duyệt.

**Bản sửa có trước phiên này** — commit `e1b04a7` lúc 08h54. Theo nhật ký, Qwen tự đặt `limit=1` dù người dùng không yêu cầu xếp hạng, kích hoạt cảnh báo tổ hợp và kết quả lặp. `has_explicit_row_limit()` cùng `agent.py` mở rộng giới hạn truy vấn có bộ lọc đến mức cho phép, mặc định 50. Giữ giới hạn khi có yêu cầu rõ như Top N hoặc mới nhất. Đã có test trong `tests/test_erp_canonical_architecture.py`. Không áp dụng bản sửa này lần nữa.

**Đối soát trong phiên** — dùng đúng định danh của phiên admin qua backend và SELECT tham số hóa trong transaction chỉ đọc. Với `purchase_requests`, dùng ngày lập `ph91.ngay_ct`, người đề nghị `ph91.ma_nv`, liên kết chi tiết qua `stt_rec`, cùng điều kiện trạng thái và chi nhánh theo quyền. Ngày nhận hàng yêu cầu là `ct91.ngay_yc`. Tài khoản tạo phiếu có thể khác người đề nghị.

| Kết quả tại thời điểm kiểm tra | Giá trị |
| --- | --- |
| Chứng từ phân biệt theo khóa nội bộ | 2 |
| Dòng chi tiết và mã vật tư phân biệt | 3 dòng, 3 mã |
| Tổng theo đơn vị | 16 PCS |
| Backend trước thay đổi trình bày | Hai dòng nhóm theo chứng từ, tổng 16 PCS, tóm tắt chỉ nói số dòng và lộ tên bảng |
| Backend sau thay đổi | Nêu đủ hai số chứng từ, tổng 16 PCS, báo rõ bảng tra cứu và chưa có bản in gốc |

Một lần chạy trước ghi 3 dòng chi tiết, lần sau có 2 dòng nhóm. Hai kết quả có thể cùng đúng về tổng. Cần xem trường nhóm, khóa chứng từ và nội dung từng dòng. SELECT độc lập đã đối chiếu số lượng chứng từ, dòng, mã vật tư và tổng, chưa đối chiếu riêng từng số phiếu, trạng thái, vật tư, số lượng trên từng phiếu hay bản in. Không dùng các số liệu ví dụ giả định trong hội thoại trước làm đáp án.

**Thay đổi chưa commit** — trong `_semantic_blocks()` của [presentation.py](../erp_ai/presentation.py), truy vấn đơn có `document_key_filters` được bỏ hậu tố kỹ thuật dạng đã nhận diện. Khi kết quả đầy đủ và mọi dòng có khóa đầu tiên, tóm tắt liệt kê tối đa 5 số phân biệt và số còn lại. Với một số từ khóa gửi, tải, in, xuất, bản gốc hoặc file, có thông báo về bảng tra cứu. [Test](../tests/test_erp_semantic_query.py) mới là `test_document_numbers_are_not_line_counts`, gồm PR, PO, số lặp, thiếu số và dữ liệu bị cắt.

**Hạn chế** — khóa lọc đầu tiên chưa chắc là định danh duy nhất ở mọi hợp đồng. Cùng số có thể xuất hiện ở nhiều phạm vi. Không suy số chứng từ từ số dòng. Cần kiểm tra khi model bỏ cột số phiếu, khi có nhiều khóa, khi truy vấn ghép và khi từ “xuất” chỉ nghiệp vụ xuất kho. Phần cảnh báo hiện mới dựa vào từ khóa. Chưa có cơ chế chung xác minh đã giao đúng loại tài liệu.

## 5. Trình tự làm tiếp và tiêu chí hoàn thành

### P0 — Nghiệm thu ca gốc trên giao diện thật

1. Kiểm tra `git status --short`, `git diff`, trạng thái Open WebUI, model và quyền gắn với người dùng. Xác nhận quyền admin WebUI có ánh xạ ERP riêng hay dùng quyền chung. Không in danh tính, secret hay cấu hình nhạy cảm vào log.
2. Kiểm tra trình duyệt đăng nhập, tunnel CDP và các tab hiện có. Lần trước `127.0.0.1:19223` từ chối kết nối, không thấy cổng CDP quen dùng. Nếu cần kết nối mới, nêu chính xác phần thiếu. Xác nhận đúng 3SERP chính, tránh nhầm site test. Chỉ đọc, không lưu, duyệt hay thay đổi chứng từ.
3. Hỏi lại câu gốc trong chat mới. Ghi profile, thời gian, trace nếu có, lịch sử liên quan, bộ lọc, dimensions, metrics, limit, số vòng tool, trạng thái, bảng hiển thị và file. Lặp lại để kiểm tra sự khác nhau giữa các lần sinh kế hoạch.
4. Đối chiếu từng phiếu với lưới và chi tiết 3SERP đã tải xong, sau đó kiểm độc lập bằng DB cùng phạm vi quyền. Kiểm người đề nghị, ngày lập, ngày nhận, trạng thái, vật tư, đơn vị, số lượng và tổng. Không thay NULL bằng 0, không cộng khác đơn vị.
5. Bấm tải XLSX, DOCX, PDF trong UI. Mở từng file kiểm tra cột, số dòng, nhóm, tổng, dấu tiếng Việt, phạm vi quyền, nội dung bị cắt và dữ liệu nhân viên không cần thiết. Lần trước backend tạo được ba tệp có dữ liệu và HTML, chưa kiểm nội dung tệp hoặc thao tác tải.
6. Xác minh 3SERP có cách lấy bản in gốc đúng quyền hay không. Nếu có, khảo sát cơ chế chỉ đọc, khóa và mẫu in trước khi tích hợp. Nếu chưa có, ghi rõ chỉ cung cấp bảng tra cứu. Không gọi PDF dựng từ bảng là phiếu gốc. Không tự gửi tài liệu cho bên thứ ba.
7. Ghi kết luận riêng cho số liệu, giao diện, file xuất và bản in gốc. Nếu người dùng cần bản gốc mà chưa lấy được, đánh dấu hoàn thành một phần.

### P1 — Sửa cơ chế dùng chung

- Truy vết bảng nhân viên trung gian còn xuất hiện bên cạnh bảng PR. Kiểm tra cách chọn bằng chứng trong `agent.py`, `receipt_blocks()`, nguồn được trích dẫn và tập bảng truyền sang xuất file. Chỉ hiển thị kết quả giải quyết yêu cầu cuối, vẫn giữ khả năng truy vết nội bộ. Bảo toàn trường hợp người dùng thực sự hỏi cả nhân viên và chứng từ.
- Phân biệt tra danh sách, xem chi tiết, lấy bản in, xuất bảng, đếm phiếu và tìm phiếu mới nhất. Kiểm tra đầu ra có đúng loại, khóa, trường và mức chi tiết trước khi kết thúc. Khi thiếu thông tin làm đổi đáp án, hỏi lại một câu cụ thể. Chỉ thử lại khi có phản hồi mới và giới hạn số vòng.
- Rà cách chọn khóa chứng từ trên từng hợp đồng. Dùng metadata đã kiểm chứng, tránh thêm nhánh Python theo tên dataset. Đừng loại bảng lặp chỉ bằng so sánh câu chữ vì hai kết quả có thể khác phạm vi.
- Kiểm thử biến thể cùng người/ngày, người trùng tên, ngày nhận thay ngày lập, người tạo khác người đề nghị, đơn mua và phiếu nhập, yêu cầu Top 1, hơn 50 dòng, thiếu quyền, không có dữ liệu. Thử hội thoại tiếp “phiếu chưa duyệt đang chờ ai?” rồi “vật tư trong phiếu còn đủ không?”. Không suy người duyệt hoặc tồn khả dụng nếu không có dữ liệu và công thức được duyệt.
- Ưu tiên diễn đạt có căn cứ. Số liệu, mã, trạng thái và tệp do backend kiểm soát. Không đưa thêm LLM bọc ngoài chỉ để diễn đạt, không nhồi luật theo từng câu vào prompt.

### P2 — Đo chất lượng toàn hệ thống

Mốc [PLAN](PLAN.md) cho bản 69 hợp đồng và 65 báo cáo tại `0969cd1` là **190/219 backend live**, holdout 98/123, p50 13,39 giây, p95 64,67 giây. Đây là dữ liệu lịch sử. Ngày 14/12 cũng ghi OEE và độ khả dụng lệch 5/5 máy do mẫu số và cách gộp kỳ. Đưa OEE vào danh sách ưu tiên đối soát riêng. Không chạy thủ tục có tác dụng ghi khi chỉ được phép đọc.

Đề xuất 200 ca giao diện, chưa thực hiện trong phiên này. Mỗi nhóm mua hàng, bán hàng, kho, sản xuất, MES/OEE có 20 ca. Chất lượng và kế hoạch/nguyên vật liệu mỗi nhóm 15. Liên nghiệp vụ 20, hội thoại nhiều lượt 25, file/chứng từ 25. Bắt đầu bằng một nhóm nhỏ có đáp án độc lập rồi mở rộng. Dùng câu tự nhiên, viết tắt, không dấu, câu mơ hồ và biến thể chưa dùng để sửa.

Mỗi ca lưu mã ca, phiên bản, profile, phạm vi quyền đã ẩn, câu hỏi và lượt trước cần thiết, đáp án có nguồn, tool và bộ lọc, kết quả UI, nội dung file, độ trễ, điểm sai đầu tiên, trạng thái đạt/sai/một phần/bị chặn và bằng chứng đã ẩn. Báo riêng kết quả mô phỏng, backend live, UI, DB và 3SERP. Không tính bị chặn như đạt. Mục tiêu thảo luận là ≥95% hoàn thành và p95 câu đơn ≤10 giây, không chấp nhận bịa số hay âm thầm cắt dữ liệu. Chưa phải SLA đã duyệt.

Sau khi có baseline, có thể so Qwen2.5-14B và Qwen4 trên cả kiến trúc hiện tại và cải tiến. Giữ bộ câu hỏi, quyền, dữ liệu, ngân sách và tiêu chí tương đương. Đo độ đúng, độ trễ, RAM, tải đồng thời, chọn tool và lỗi JSON. Đây là đề xuất sau P0/P1, chưa triển khai.

## 6. Tái kiểm tra và bàn giao kết quả

Lượt trước bộ test trong sandbox bị treo. Chạy offline ngoài sandbox theo quyền được cấp đã đạt 156/156 unit, 219/219 dry-run và kiểm tra 7 role. Nhật ký bản sửa cũ ghi 158 test, chưa xác định vì sao khác số lượng. Không gộp hai mốc. Sau sửa đã restart riêng Open WebUI và thấy healthy.

```bash
git status --short
git diff -- erp_ai/presentation.py tests/test_erp_semantic_query.py docs/PLAN.md
HF_HUB_OFFLINE=1 python3 -B -m unittest tests.test_erp_agent tests.test_erp_semantic_query tests.test_erp_semantic_retrieval tests.test_erp_export tests.test_erp_incident_changes tests.test_erp_golden_pipeline tests.test_openwebui_speed_selector_patch tests.test_erp_canonical_architecture
python3 -B scripts/generate_erp_grants.py --check
HF_HUB_OFFLINE=1 python3 -B scripts/eval_erp_golden.py --suite all --dry-run --min-pass-rate 1.0
git diff --check
```

Theo quy tắc repo, trước khi sửa hợp đồng/báo cáo cần đối chiếu màn hình 3SERP thật và bổ sung ca golden. Sau sửa `erp_ai/` hoặc `config/` chạy `docker compose restart open-webui` trong phạm vi được phép và kiểm tra bằng lượt chat mới. Ghi mọi thay đổi có ngày DD/MM/YYYY vào [PLAN](PLAN.md), kèm bằng chứng và việc còn mở. Không đọc hoặc in secret, không thay đổi luồng GPT. Trả lời người dùng bằng tiếng Việt, nêu kết quả nghiệp vụ trước, giới hạn đã kiểm chứng sau.
