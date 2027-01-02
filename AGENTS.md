# Hướng dẫn làm việc với repo chatbot HTMP

> 02/01/2027 — Bổ sung `_series_step_facts()` tính xác định biến động từng bước biểu đồ + hạ `temperature=0.15` trong [deck_parallel.py](qwen_chat/office/deck_parallel.py) và quy tắc không bịa năm/đơn vị tiền tệ trong [turn.py](qwen_chat/turn.py). Host `test_qwen_*.py` **166/166** (7 skip), `test_chat_latency` **20/20**, container `open-webui` **94/94** (0 skip); 5/5 biến thể tính toán/dịch thuật đạt; Chrome 159 v4: Word `#58` `5/5` trang (`0` CJK, không bịa năm `2026`), PPTX `#59` `15/15` slide (`0` CJK, hết sai số trừ nhẩm), Qwen UI **100/100**. [Bằng chứng](docs/evidence/QWEN-QUALITY-20270101/README.md) · [Nhật ký](docs/PLAN.md).

> 01/01/2027 — Luồng Qwen dùng [turn.py](qwen_chat/turn.py), [file_tools.py](qwen_chat/file_tools.py) và [followup.py](qwen_chat/followup.py). Đã vá `vllm_xargs={"block_cjk": 1}` + schema DOCX `max_paragraphs=3` + cắt ranh giới câu trong [deck_parallel.py](qwen_chat/office/deck_parallel.py) và nhắc đối chiếu `stdout` `run_code`. Host `test_qwen_*.py` **166/166** (7 skip), `test_chat_latency` **20/20**, container `open-webui` **94/94** (0 skip); Chrome 159: **17/17 Enterprise** ưu tiên đạt (Excel 59 công thức + LibreOffice recalc, Word 5/5 trang, PPTX 15/15 slide `0` CJK), **Qwen UI 100/100** (`missing=0`, `unexpected_cjk=0`, `total_s` p50 `7,86 s`/p95 `20,89 s`). [Bằng chứng](docs/evidence/QWEN-QUALITY-20270101/README.md) · [Nhật ký](docs/PLAN.md).

> 30/12/2026 — Đã nạp bản sửa HTTP `identity`, chặn retry URL lỗi, nối `strip_missing_citations`, cập nhật `WEB_POLICY` sang `run_code` và tối ưu Docs (`htmp_docs_pipe` hash `7a6d93a4…`, chống drop nhầm tóm tắt + `block_cjk`). Host 353/353 (7 skip), image cách ly 166/166; live Chrome 159: **100/100 Qwen** lượt đầu (`within_target` 45/45, `total_s` p50 `4,73 s` / p95 `19,20 s`, 16/16 web có citation), **14/14 Docs** (`has_summary` `4/11 → 8/11`). [Chi tiết](docs/PLAN.md).

> 30/12/2026 — Chrome 159 trên WebUI 0.14.3 đã kiểm tra chọn và bỏ chọn lịch sử, Docs, Qwen Web, sandbox, Excel v1/v2 và cuộn ERP. [Chi tiết và giới hạn](docs/PLAN.md).

> 30/12/2026 — Với Open WebUI 0.14.3 chạy thêm `bash scripts/check_webui_image.sh "<image>@sha256:<digest>"` trước khi đổi image. Không tính skip là đạt. Kiểm tra ảnh từng slide và đường Config.get_many. [Kết quả](docs/PLAN.md).

> 29/12/2026 — Với Office chạy thêm tests.test_qwen_office_versions trên host và container. Giữ kiểm tra chủ tệp, link trong hội thoại, tính bất biến bản cũ và số liệu liên kết. [Bằng chứng](docs/evidence/QWEN-OFFICE-V2-20261229/README.md).

> 29/12/2026 — Skill Office của Qwen nằm trong qwen_chat/office, tách khỏi skill Codex. Khi thay đổi chạy tests.test_qwen_office cả trong container và kiểm tra [mẫu Office](docs/evidence/QWEN-OFFICE-20261229/README.md).

> 29/12/2026 · [Đối chiếu ITG2 và 200 màn hình](docs/evidence/ITG2-20261229/README.md). Phân biệt số LSX, số WO, SL NG và SL đăng ký lỗi. 13 báo cáo tra cứu đã có diễn giải từ dữ liệu xác minh qua `answer_summary`. Golden giả lập đạt 221/221. Kết quả live cũ dùng bộ 219 ca.

> Rà soát ngày 28/12/2026.

Đọc [README.md](README.md) để nắm kiến trúc và [RUNBOOK.md](RUNBOOK.md) khi công việc liên quan vận hành. Với thay đổi ERP/MES, xem [quy trình kiểm tra](docs/ERP_CHANGE_CHECKLIST.md). Khi sửa, giới hạn phạm vi theo model, profile và đường xử lý đã xác định.

## Kiến trúc và điểm vào

- [docker-compose.yml](docker-compose.yml) mô tả **11 service**: `vllm` (`Qwen/Qwen4-35B-A3B-FP8`, `--max-model-len 32768`, `--max-num-seqs 12`, `--kv-cache-dtype fp8`, MTP 3), `vllm-embed` (GPU hợp nhất `BAAI/bge-m3` + `BAAI/bge-reranker-v2-m3` cổng `8001`), `open-webui`, `tika`, `qdrant`, `redis`, `langfuse-db`, `langfuse-web`, `searxng`, `qwen-sandbox` (cô lập không egress, chạy `run_code`/OCR/CAD STEP) và `nginx`. Kết nối PostgreSQL ERP/MES nằm trong adapter của luồng ERP. [Dockerfile.openwebui-speed-runtime](Dockerfile.openwebui-speed-runtime) build Open WebUI tùy biến từ source (đã gỡ bind-mount `/app/build/`). Bản vá backend nằm ở `backend-patches/`, static UI ở `ui-patches/`.
- Bốn nhóm model trong [model-picker-policy.json](config/model-picker-policy.json):
  - **ERP/MES (`htmp-erp-agent-staging`):** Pipe trực tiếp [htmp_erp_agent_pipe.py](functions/htmp_erp_agent_pipe.py), cấu hình tại [htmp-erp-agent-profile.json](config/htmp-erp-agent-profile.json). [agent_runtime.py](erp_ai/agent_runtime.py) nối `vLLM` (`qwen4-35b-a3b`), `SessionStateStore` trên Redis ([session_store.py](erp_ai/session_store.py)), [skill_registry.py](erp_ai/skill_registry.py) và adapter PostgreSQL chỉ đọc với [agent.py](erp_ai/agent.py) và [agent_backend.py](erp_ai/agent_backend.py). Thực thi **69/69** hợp đồng semantic ([erp-semantic-model.json](config/erp-semantic-model.json)) + **65 báo cáo** ([erp-agent.json](config/erp-agent.json), 44 màn MES/QC phạm vi `IT.ERP`), hybrid RRF (`BM25` + metadata 3SERP + `BAAI/bge-m3` qua Qdrant `htmp_erp_semantic_catalog`) và **7 role phòng ban** ([erp-grant-profiles.json](config/erp-grant-profiles.json)).
  - **Qwen – Hỏi đáp (`qwen4-35b-a3b`):** chat trực tiếp qua [middleware.py](backend-patches/middleware.py) và gói `qwen_chat/` (`web.py`, `budget.py`, `tool_selection.py`, `code_sandbox.py`, `reports.py`, `privacy.py`, `language.py`, `citations.py`). Tìm web ở chế độ Auto ưu tiên **RSS (tin theo ngày) → Serper.dev (Google Search JSON API qua `SERPER_API_KEY`) → SearXNG nội bộ → DDGS**; đọc trước tối đa 3 trang HTTPS (bỏ login-wall mạng xã hội & Google redirect `/goto`, `/url`). Thực thi/kiểm chứng code, OCR PDF scan và phân tích CAD `.step`/`.stp` chạy trong container cô lập `qwen-sandbox`.
  - **Tài liệu nội bộ (`htmp-docs`):** Pipe [htmp_docs_pipe.py](functions/htmp_docs_pipe.py) tìm kiếm kết hợp BM25 + Qdrant trên kho Knowledge có phân quyền.
  - **GPT (`gpt-5.6-luna`):** đi qua [openai.py](backend-patches/openai.py) và [images.py](backend-patches/images.py) (Responses API, tách biệt khỏi ERP và Qwen).
- Giữ phạm vi sửa tách bạch giữa ERP, Qwen, Docs và GPT. Với ERP, kiểm tra ngữ cảnh và thực thể trong [context_hints.py](erp_ai/context_hints.py), [entities.py](erp_ai/entities.py), kiểm tra kết quả trong [validator.py](erp_ai/validator.py) và hiển thị/xuất file trong [presentation.py](erp_ai/presentation.py), [rich_ui.py](erp_ai/rich_ui.py), [export_files.py](erp_ai/export_files.py).

## Lệnh chạy và kiểm thử

Thực hiện từ gốc repo.

| Lệnh | Trạng thái xác minh |
| --- | --- |
| `python3 -B -m unittest tests.test_erp_agent tests.test_erp_semantic_query tests.test_erp_semantic_retrieval tests.test_erp_export tests.test_erp_incident_changes tests.test_erp_golden_pipeline tests.test_openwebui_speed_selector_patch tests.test_erp_canonical_architecture tests.test_erp_session_and_skills` | Đã chạy, đạt **179/179** (chạy đầy đủ sau mỗi sửa đổi ERP). |
| `python3 -B -m unittest discover -s tests -p 'test_qwen_*.py'` | Đã chạy ngày 27/12, **89/89** (3 skip thiếu `bs4` trên host) + `tests.test_chat_latency` **20/20**. |
| `python3 scripts/generate_erp_grants.py --check` | Xác nhận **7 role** phòng ban hợp lệ với **69 dataset** và **65 báo cáo**. |
| `python3 -B scripts/eval_erp_golden.py --suite all --dry-run --min-pass-rate 1.0` | **221/221** ca đạt (`p50=41ms`). |
| `docker cp scripts/sync_semantic_qdrant.py open-webui:/tmp/sync_semantic_qdrant.py && docker exec -e HTMP_AGENT_ROOT=/app/backend open-webui python3 -B /tmp/sync_semantic_qdrant.py && docker exec open-webui rm -f /tmp/sync_semantic_qdrant.py` | Upsert 69 điểm (`dim=1024`, `BAAI/bge-m3`). Dùng `--recreate` khi cần tạo lại collection. |
| `docker cp scripts/run_ui_baseline.py open-webui:/tmp/run_ui_baseline.py && docker cp docs/evidence/UI-BASELINE-V1/suite-v1-36.json open-webui:/tmp/suite-v1-36.json && docker exec -e HTMP_AGENT_ROOT=/app/backend open-webui python3 -B /tmp/run_ui_baseline.py --suite /tmp/suite-v1-36.json --model-url http://vllm:8000/v1/ --model qwen4-35b-a3b` | Đã nâng từ `Qwen2.5-14B` **18/36** → `Qwen4` **27/36** (15/12) → **31/36 (`86,1%`)** (16/12). |
| `bash scripts/test_erp_agent_postgres.sh` | 13/13 kiểm thử SQL trên container PostgreSQL 15 cô lập đạt. |
| `docker compose version`, `docker compose ps` | 11 service trên Ubuntu GB10 (`vllm-engine`, `vllm-embed`, `open-webui`, `qwen-sandbox`, `searxng`, `qdrant`, `redis`, `tika`, `langfuse-*`, `nginx` `healthy`). |

Mốc gần nhất: ERP live 219 ca **190/219 (`86,8%`)**, Baseline UI 36 ca **31/36 (`86,1%`)**; Qwen UI 100 ca đạt **98/100** tự động (`p50=5,77 s`), tải hỗn hợp Qwen + ERP 4/8/12 đồng thời đạt **24/24** (đỉnh KV `97,70%` ở 12 phiên, giữ `32768`). [Nhật ký](docs/PLAN.md) · [Bằng chứng ERP/MES](docs/ERP_MES_COVERAGE.md) · [Baseline Qwen](docs/QWEN_BASELINE.md)

## Quy tắc làm việc

- Giữ bí mật ngoài tài liệu, test fixture và log. Tránh đọc `.env` thật, in biến môi trường hoặc render Compose ra terminal khi có cấu hình bí mật. Dùng fixture tổng hợp và bằng chứng đã ẩn dữ liệu.
- Mặc định bắt đầu bằng đọc code và test cục bộ. Xác định quyền trước khi truy cập ERP/DB thật, gọi endpoint nội bộ, đổi cấu hình, restart hoặc triển khai. Giữ nguyên thay đổi đang có của người dùng. Commit và push theo yêu cầu.
- Backend quyết định quyền, phạm vi dữ liệu và hợp đồng truy vấn; mọi quy ước chuẩn hóa và mở rộng (`cues`, `secondary_cues`, `param_schema`, `presentation`, `answer_summary`, `direct_render`, `person_lookup`, `alternate_filter_fields`, `field_labels`, `value_aliases`, `default_dimensions`, `default_metrics`, `bounded_date_fields`, `alternate_date_field`, `alternate_date_label`, `parent_prefix_fallback`, `next_step_note`, `notes`) khai báo trong [erp-agent.json](config/erp-agent.json), không thêm `if/else` đặc thù theo tên dataset/report trong code Python. Giữ riêng trạng thái rỗng, số 0, lỗi, thiếu quyền và dữ liệu bị cắt; không để LLM tự tính ước lượng khi chưa có công thức backend.
- Trước khi thêm/sửa hợp đồng hoặc báo cáo mới, phải đối chiếu màn hình 3SERP thật (kể cả các cột ngày trên lưới chi tiết như `ct91.ngay_yc` *Ngày nhận hàng* khác `ph91.ngay_ct` *Ngày lập*), thêm ca vào [eval_erp_golden.py](scripts/eval_erp_golden.py), và **bắt buộc `docker compose restart open-webui`** sau khi sửa `erp_ai/`, `qwen_chat/`, `backend-patches/` hoặc `config/` (tiến trình `uvicorn` không tự nạp lại module Python đã import khi chạy qua bind mount). Không nhồi thêm luật đặc thù theo từng câu hỏi vào `SYSTEM` prompt hoặc code Python.
- **Ghi lại mọi thay đổi & hồ sơ lỗi thực tế/khi test (phục vụ vận hành và CV kỹ thuật).** Trước khi báo hoàn tất, thêm hoặc cập nhật mục có ngày `DD/MM/YYYY` trong [nhật ký dự án](docs/PLAN.md). Đặc biệt với **mọi lỗi thực tế (production/pilot) và lỗi phát hiện trong quá trình test/benchmark**, bắt buộc ghi đầy đủ 4 phần:
  1. **Ca lỗi / Triệu chứng thực tế** (mã ca/ngữ cảnh, hành vi sai quan sát được).
  2. **Nguyên nhân gốc (Root cause)** (tầng nào sai, vì sao xảy ra).
  3. **Cách khắc phục & quyết định kỹ thuật** (file/cơ chế đã sửa hoặc thiết kế lại, không chắp vá).
  4. **Kết quả đo trước → sau** (latency, tỷ lệ đạt, token/RAM/KV cache, số unit/live test đạt và phần còn mở).
  Nếu thay đổi chưa được triển khai hoặc chưa kiểm live, ghi đúng trạng thái. Đồng bộ ngay các tài liệu bị ảnh hưởng (`README.md`, `RUNBOOK.md`, `AGENTS.md`, `docs/erp.md`, ma trận ERP/MES hoặc skill tương ứng) để không để tài liệu lỗi thời. Thay đổi nhỏ ghi một dòng ở mốc ngày hiện có.
- **Chống chắp vá ERP/MES.** Dùng ca lỗi để tái hiện, tìm điểm sai đầu tiên và mô tả nhóm yêu cầu cùng nguyên nhân. Rà cơ chế hiện có và nơi dùng chung trước khi sửa. Đặt quy tắc tại tầng sở hữu nghiệp vụ theo [checklist](docs/ERP_CHANGE_CHECKLIST.md#chống-chắp-vá). Hồi quy một biến thể và một luồng dùng chung ngoài ca gốc khi có, rồi nêu phạm vi đã xác minh.
- Dùng `$chatbot-debug` để truy vết lỗi, `$chatbot-eval` để đánh giá trước/sau, và `$sql-review` để rà truy vấn và quyền dữ liệu. Skill nằm trong `.agents/skills/`.
