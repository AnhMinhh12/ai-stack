# Kế hoạch & Trạng thái Triển khai Local AI Stack / Chatbot ERP-MES

> **Cập nhật:** 11/12/2026
> **Căn cứ:** [`README.md`](file:///home/admin/ai-stack/README.md), [`RUNBOOK.md`](file:///home/admin/ai-stack/RUNBOOK.md), [`AGENTS.md`](file:///home/admin/ai-stack/AGENTS.md), [`docs/ERP_MES_COVERAGE.md`](file:///home/admin/ai-stack/docs/ERP_MES_COVERAGE.md)
> **Trạng thái hiện tại:** Lab/pilot đang hoạt động (`htmp-erp-agent-staging` + `gpt-5.6-luna`); chưa mở rollout toàn công ty khi các P0 hạ tầng còn `blocked`.

---

## 1. Trạng thái hạ tầng và Production Gate (`Bước 0–9`)

Chi tiết vận hành, backlog P0/P1 và tiêu chí nghiệm thu nằm tại [`RUNBOOK.md`](file:///home/admin/ai-stack/RUNBOOK.md). Tổng hợp hiện trạng:

- **Đã triển khai kỹ thuật nền:**
  - Tách network Compose (`frontend`, `inference`, `ingestion`, `data`, `observability`); chỉ Nginx mở cổng `80/443`.
  - Bật xác thực API nội bộ cho `vLLM` và `Qdrant`, tắt egress Hugging Face mặc định (`HF_HUB_OFFLINE=1` trên vLLM), chuẩn hóa backup mã hóa GPG (`scripts/backup.sh` / `scripts/restore.sh` / `scripts/clean_room_verify.sh`).
  - Với ERP/MES: kết nối DB dùng tài khoản chỉ đọc (`TRANSACTION READ ONLY`, `statement_timeout`), định danh **7 role phòng ban** trong [`config/erp-grant-profiles.json`](file:///home/admin/ai-stack/config/erp-grant-profiles.json) và Pipe trực tiếp [`functions/htmp_erp_agent_pipe.py`](file:///home/admin/ai-stack/functions/htmp_erp_agent_pipe.py) không dùng LLM bọc ngoài.
- **Các gate còn `blocked` trước khi rollout rộng:**
  - **Bước 0–1 (Owner & Supply chain):** chưa ký owner/SLO/RPO/RTO chính thức, chưa hoàn tất SBOM/CVE scan và release manifest cho image Open WebUI tùy biến.
  - **Bước 2 (Secret & Network):** chưa đưa secret ra khỏi `.env` sang secret manager; cần hoàn tất kiểm thử LAN/VPN firewall và lịch xoay khóa định kỳ.
  - **Bước 3 (IAM & RAG ACL):** chưa nối IdP OIDC/SAML + MFA và bài test phân quyền RAG end-to-end qua Open WebUI.
  - **Bước 4–6 (Observability, DR & Capacity):** Langfuse đã chạy nhưng chưa nối trace OTel/SDK end-to-end; chưa có bản backup off-host bất biến + biên bản diễn tập clean-room restore đạt RPO/RTO; chưa chạy benchmark/soak GPU đủ tải sau nâng cấp.
  - **Bước 7–9 (Pilot & Rollout):** chỉ mở rộng từng đợt khi toàn bộ P0 trên được ký duyệt.

Thứ tự đóng gate:

```text
Owner + baseline -> release pinning + secret/network hardening -> IAM + RAG ACL
  -> observability -> backup/restore DR -> benchmark + soak -> pilot -> rollout theo wave
```

---

## 2. Mốc kiến trúc Chatbot ERP/MES hiện hành

> Các nhánh cũ (`htmp-nhanh`, `htmp-ky`, `HTMP Speed`, `htmp_postgres_query.py`, `procedure_catalog.py`, `generic_procedure_executor.py`, `query_htmp_erp` và bộ sinh SQL tự do) đã được gỡ bỏ hoàn toàn và không còn nằm trong runtime.

1. **2026-11-25 — Chuyển `htmp-erp-agent-staging` sang Pipe trực tiếp & dọn nhánh cũ**
   - Thay bộ bọc LLM ngoài và nhánh `htmp-nhanh` / SQL planner tự do bằng Pipe trực tiếp [`functions/htmp_erp_agent_pipe.py`](file:///home/admin/ai-stack/functions/htmp_erp_agent_pipe.py) gọi [`erp_ai/agent_runtime.py`](file:///home/admin/ai-stack/erp_ai/agent_runtime.py), phát Rich UI `embeds` và trả tóm tắt xác định.
   - Đồng bộ runtime qua [`scripts/openwebui_bootstrap_runtime.py`](file:///home/admin/ai-stack/scripts/openwebui_bootstrap_runtime.py) (`htmp_erp_agent_pipe` + `htmp-erp-agent-staging`), xóa fallback mật khẩu cứng trong script cấu hình/runtime.

2. **2026-11-26 — Phủ kín 34/34 chứng từ có dữ liệu (`62` Semantic Contracts + `20` Báo cáo)**
   - Rà soát 202 bảng có dữ liệu trên `3SERP_HTMP_DATA` (`397` bảng rỗng), map nốt `5` chứng từ `sys_dmct` có dữ liệu (`YCN`, `PXC`, `RQ2`, `PD2`, `QLT`), nâng lên **62** semantic contract và **20** báo cáo.
   - Bổ sung `max_date_span_days` cho bảng log kích thước lớn (`intemeerolog` >94M dòng) và chuyển các bảng thiếu index ngày (`data_intem`, `ctlo`...) sang báo cáo tra cứu theo khóa chính/index (`agent-lot-trace.sql`, `agent-label-serial-trace.sql`).

3. **2026-11-27 — Chuẩn hóa Entity-Fact Model (`66` Fact), Qdrant `BAAI/bge-m3` & `7` Role RBAC**
   - Chuyển nguồn sự thật sang [`config/erp-semantic-model.json`](file:///home/admin/ai-stack/config/erp-semantic-model.json) gồm **66 Fact + 15 Entity dùng chung + 224 `field_catalog`** (bổ sung 4 danh mục vận hành `#63 material_master`, `#64 warehouse_master`, `#65 machine_master`, `#66 mes_defect_and_reason_catalog`), biên dịch qua [`erp_ai/semantic_model.py`](file:///home/admin/ai-stack/erp_ai/semantic_model.py) sang [`config/erp-agent.json`](file:///home/admin/ai-stack/config/erp-agent.json).
   - Triển khai hybrid RRF retrieval (`BM25` + metadata 3SERP + tách vế + vector `BAAI/bge-m3` qua Qdrant `htmp_erp_semantic_catalog` via [`scripts/sync_semantic_qdrant.py`](file:///home/admin/ai-stack/scripts/sync_semantic_qdrant.py)), JOIN an toàn 2–3 chiều (`query_semantic_join` + `extra_legs`), nhận diện mã máy `ma_may` trong [`erp_ai/entities.py`](file:///home/admin/ai-stack/erp_ai/entities.py), phân giải ngữ cảnh `resolve_turn_context()` và bộ **7 role phòng ban** tại [`config/erp-grant-profiles.json`](file:///home/admin/ai-stack/config/erp-grant-profiles.json).

4. **2026-11-30 — Siết DSL, khóa vai trò thực thể, cô lập ngữ cảnh & mở rộng Eval 127 ca**
   - **DSL & Đối soát (`semantic_normalizer.py`, `semantic_query.py`):** tách kiểm tra cấu trúc/giới hạn trước chuẩn hóa để không làm mất `any: []` hay đổi nghĩa `OR` lồng nhau; chia sẻ helper `compile_filter_clauses()` giữa truy vấn chính và subplan; nâng cấp chấm holdout đối soát tập dòng theo quyền `scoped_sql_reference`.
   - **Khóa vai trò thực thể & Probe theo ngữ cảnh đầy đủ (`semantic_request.py`, `agent_backend.py`, `agent.py`):** thêm `request_aliases` vào `field_catalog`, khóa vai trò mã thực thể tường minh (`explicit_code_filters`), giữ toàn bộ bộ lọc còn lại (bao gồm nhóm `OR`) khi dò chéo giá trị rỗng và báo mơ hồ để hỏi lại khi khớp nhiều loại mã.
   - **Cô lập ngữ cảnh, xếp hạng cấp dữ liệu & đủ chỉ tiêu (`context_hints.py`, `semantic_retriever.py`, `semantic_request.py`):** cô lập câu hỏi độc lập không có mã thực thể mới khỏi ngày/thực thể lượt trước, nới lỏng bộ lọc hẹp với `"tất cả ..."`, bổ sung `grain_cues` trên Fact `specialized` và kiểm tra đủ cặp chỉ tiêu nhiều vế (`missing_turn_metrics`).
   - **Kiểm thử & Tài liệu:** mở rộng [`scripts/eval_erp_golden.py`](file:///home/admin/ai-stack/scripts/eval_erp_golden.py) từ 70 lên **127 ca** (`17` golden + `64` random + `32` holdout + `14` role RBAC; phủ `66/66` dataset, `20/20` báo cáo, `7/7` role, `23` ca `scoped_sql_reference`), sync lại Qdrant `66` contract, restart `open-webui` và chạy `--suite all --live` qua `vLLM` + ERP DB chỉ đọc đạt **115/127 (`90.6%`)** (`17/17` golden, `14/14` role RBAC, `60/64` random, `24/32` holdout; `16/23` `scoped_sql_reference` đạt); rà soát dọn các mục lỗi thời trong toàn bộ `docs/` + `.agents/skills/`.

5. **2026-12-03 — Xử lý lỗi lập plan đa vế, JOIN nhiều chiều, chặn nối sai cấp vật tư & chạy đủ 127 ca live**
   - **Định tuyến báo cáo & tra cứu gần nhất (`erp-agent.json`, `erp-semantic-model.json`, `agent_backend.py`):** bổ sung `cues` + `require_detected_entities` cho `forecast_po`/`mold_profile`, khai báo `document_key_filters` + `latest_lookup_filters`, và thêm gợi ý bỏ khoảng ngày đoán mặc định khi câu hỏi tra giao dịch gần nhất không nêu ngày (`holdout_q2_abs014b_price_and_po` đạt đối soát SQL).
   - **JOIN nhiều chiều, giữ mã giữa các lượt & chuyển bước đa chỉ tiêu (`semantic_normalizer.py`, `semantic_query.py`, `agent.py`, `agent_backend.py`, `semantic_request.py`):** bỏ ép `limit` trên vế phụ `query_semantic_join`, nối các mã thực thể đã xác minh qua tool lượt trước vào `context_codes` để lượt sau lọc `in`/`eq` hợp lệ, bổ sung `next_step_note` khi `missing_turn_metrics()` còn thiếu chỉ tiêu, và ánh xạ tên cột SQL thô (`source_sql`) sang tên trường chuẩn khi báo `filter_forbidden`/`dimension_forbidden`/`metric_forbidden`.
   - **Khóa cấp thành phẩm/NVL & kiểm thử đầy đủ (`semantic_catalog.py`, `semantic_model.py`, `context_hints.py`, `eval_erp_golden.py`):** gắn `material_role` (`product` / `component`) trên 19 Fact để chặn nối trực tiếp sai cấp trên khóa `material`, thêm `cross_module_guard` cho câu hỏi rủi ro trễ đơn thiếu NVL qua BOM (`bom_materials: product -> material`), bổ sung `scoped_sql_reference` cho 2 ca JOIN MES (`holdout_join_downtime_and_oee_oct2026` và `holdout_3way_join_machine_stop_output_oee_oct2026`). Sau restart `open-webui` (`healthy`), đạt **134/134** unit test, **7/7** grant check, **127/127** dry-run, **13/13** PostgreSQL cô lập và **123/127 (`96.9%`)** trên `--suite all --live` (`random` **64/64**, `roles` **14/14**, `holdout` **30/32**, `golden` **15/17**; `legacy_sql_reference` **10/10**, `scoped_sql_reference` **23/25**, chỉ còn 2 ca cắt 50 dòng trong `scoped_sql_reference` và 2 ca dao động `bom_qc7`, `mold_fcst_k425`).

6. **2026-12-04 — Đối soát SQL 20/20 báo cáo tra cứu, bảo vệ kết luận liên phân hệ & chặn lặp báo cáo chuyên biệt**
   - **Bảo vệ kết luận liên phân hệ (`context_hints.py`, `agent.py`):** ưu tiên đưa nhóm dataset lõi (`sales_order_lines`, `production_orders`, `bom_materials`, `planning_stock_snapshot`, `planning_pending_po`, `purchase_order_lines`) vào `recommended_datasets` khi gặp câu hỏi rủi ro trễ/thiếu NVL, đồng thời bổ sung `_missing_cross_module_evidence()` và `_incomplete_evidence_outcome()` trong `agent.py` để chặn trả `answered` (hoặc kết luận không có đơn trễ khi chỉ mới tra 1 bảng/0 dòng), ép trả `partial` hoặc `insufficient_evidence` kèm danh sách phân hệ còn thiếu (đạt cả unit test lẫn ca holdout live `holdout_cross_module_delay_risk_po`).
   - **Khắc phục lặp tool báo cáo & phủ `scoped_sql_reference` 20/20 báo cáo (`config/erp-agent.json`, `scripts/eval_erp_golden.py`):** thêm `next_step_note` khai báo cho `product_structure` và `packaging_spec` (giúp `bom_qc7` và `rand_report_packaging_spec` thoát lỗi lặp `no_progress`); bổ sung `_check_report_rows`, `_check_mold_cavity_qc7`, `_check_bom_top5`, ca `rand_legacy_report_sales_orders` và SQL tham chiếu theo quyền cho **20/20** báo cáo tra cứu + **24/66** semantic dataset (`47` ca `scoped_sql_reference` trên tổng **129** ca). Sau restart `open-webui` (`healthy`), đạt **135/135** unit test, **7/7** grant check, **129/129** dry-run, **13/13** PostgreSQL cô lập và **123/129 (`95.3%`)** trên `--suite all --live` (`roles` **14/14**, `random` **64/65**, `holdout` **29/33**, `golden` **16/17**; `scoped_sql_reference` **45/47** với **20/20** báo cáo tra cứu khớp SQL).

7. **2026-12-04 (đợt 2) — Phủ `scoped_sql_reference` 66/66 dataset (171 ca), siết entity/filter guard & sửa rò zombie `htmp-oci-registry`**
   - **Tách thực thể & bộ lọc hợp lệ (`entities.py`, `semantic_request.py`, `agent_backend.py`, `agent.py`):**
     - `extract_entities()` tách rõ `ma_kh` / `ma_vt` (không bắt `"khách hàng Canon"` hoặc chữ `"o"` trong `"theo mã kho"` làm `ma_kh`, chặn `SO1`, `TO2`, `PD2/QLT` khỏi `ma_vt`);
     - `require_semantic_request()` chặn mã placeholder (`"KH"`, ...), giá trị enum tự đoán trên `_STRICT_ENUM_FIELDS` (`event_type`, `wo_status`, `status_name`, ...) và từ khóa/loại chứng từ trên `_CODE_ID_FIELDS` (`HDA`, `nhua`, `linhkien`, `may`, `CỤC CÔNG CỤ`, ...), giữ đúng `dimensions` câu hỏi, và bỏ nhiễu `"bảng giá mua"` khỏi `unit_price_vnd`;
     - `ReportBackend` hỗ trợ `op='in'` trong `_probe_distinct_filter_values()`, không đẩy model rời khỏi dataset `specialized` đã khớp cue (`sales_delivery_lots`), và gợi ý dataset không bắt buộc ngày phù hợp (`purchase_return_requests`) khi vấp `bounded_date_range_required`;
     - `run_agent()` bổ sung `_missing_entity_datasets()` (nhắc tra đủ `mold_cavity_specs`/`mes_oee_daily` khi có mã khuôn/máy) và `empty_retry_nudged` (bắt thử lại theo `hint` trước khi trả rỗng).
   - **Bổ sung trường hợp đồng, UX >50 dòng & mở rộng eval lên `171` ca (`erp-semantic-model.json`, `rich_ui.py`, `presentation.py`, `eval_erp_golden.py`):** thêm `runner_weight` (`ct61tg.runner_weight_shot`) cho `sales_quotation_costings`, `location` cho `sales_delivery_lots`, đổi nhãn `line_count` thành `"Số dòng"`, thêm gợi ý xuất đủ file Excel khi `50 < total <= 200` dòng trong `render_erp_embed()`, kiểm chứng xuất Excel live `133/133` và `53/53` với grant tường minh, và bổ sung `42` ca `holdout_scoped_*` nâng tổng bộ eval lên **171 ca** (`89` `scoped_sql_reference` phủ **66/66** semantic dataset + **20/20** báo cáo tra cứu + **7/7** role RBAC).
   - **Ổn định hạ tầng registry (`docker-compose.registry.yml`):** bổ sung `init: true` vào `htmp-oci-registry` để dọn tiến trình con `ssl_client` của healthcheck (container `healthy`, zombie về `0`).
   - **Kiểm chứng sau cùng:** **137/137** unit test, `7/7` grant check, **171/171** dry-run (`p50=34ms`), **13/13** PostgreSQL 15 sandbox + **66/66 PG EXPLAIN**, và **166/171 (`97.1%`)** trên `--suite all --live` sau sync Qdrant + restart `open-webui` (`golden` **17/17**, `roles` **14/14**, `random` **63/65**, `holdout` **72/75**, `legacy_sql_reference` **10/10**, `scoped_sql_reference` **86/89** — 2 ca cắt ở trần 50 dòng chat preview + 1 timeout thoáng qua 15.97s ở `holdout_scoped_mes_production_output`).

---

### Kết quả ngày 05/12/2026

Đã bổ sung KK0 và DmViTri, đưa cấu hình lên 68 hợp đồng và xác nhận hai câu Open WebUI khớp SQL. Dry-run đạt 173/173. Đã xác nhận tổng số vị trí trống của một kho bằng 3SERP chính và SQL. [Ma trận và bằng chứng](ERP_MES_COVERAGE.md)

### Kết quả ngày 07–08/12/2026

- Bản 68 hợp đồng đạt **156/173 live**. Lượt chạy lại 17 ca có thêm 4 ca đạt, còn 13 ca chưa đạt ở cả hai lượt. Top 5 → Top 1 đã khớp bảng và Excel. QM4 được nghiệm thu lại qua Open WebUI, Excel khớp **133/133 dòng**. [Kết quả live](evidence/ERP-STAGING-68-LIVE/ket-qua.csv)
- Bản 69 thêm vị trí kho trống. Ba ca Open WebUI đối soát được số đếm, 10 mã đầu và Excel **3.390/3.390 mã**. Đã upsert 69 điểm Qdrant, restart Open WebUI healthy, xác nhận grant tạm được thu hồi. Kiểm thử đạt **148/148 unit**, **174/174 dry-run** và **13/13 PostgreSQL cô lập**. Tại mốc 08/12, bản 69 chưa có lượt live toàn bộ. [Nghiệm thu và ma trận](ERP_MES_COVERAGE.md)
- 3SERP chính đã rà 128 mục tra cứu. Tồn theo vị trí khớp **9.376/9.376** dòng trong kỳ 01–07/12. Tuổi lô khớp **6.709/6.709**, PO khớp **118/118** trong mẫu chỉ tiêu, tiến độ SO khớp **11.363/11.363** về khóa, số đặt và số đã giao. Phần đóng/còn lại SO lệch 235 dòng. [Biên bản kiểm kê](evidence/ERP-PRIMARY-MENU-AUDIT/README.md)

### Kết quả ngày 10/12/2026

Bản 69 đạt **162/174 live backend**. Trong 12 ca chưa đạt có hai ca xếp hạng MES sai tập máy, hai ca kết quả bị cắt và một ca SQL tham chiếu vị trí kho trống bị hủy. [Kết quả và phân tích](evidence/ERP-STAGING-69-LIVE/README.md)

Đã chạy đủ **175 ca live** trên staging 69 hợp đồng và 21 báo cáo, đạt **162/175**. Trên 174 ca chung có 3 ca chuyển sang đạt và 4 ca chuyển sang trượt. Ca mới Tồn theo vị trí kho đạt đối soát 50 dòng xem trước. Ưu tiên truy vết thiếu sản lượng trong Top 5 ba vế và chọn sai nguồn ở hai ca tồn lô. Công thức OEE trên MES và quyền tài khoản phòng ban vẫn mở. [Kết quả live](evidence/ERP-STAGING-69-21-LIVE-20261210/README.md)

Đã sửa cơ chế JOIN xếp hạng dùng chung và đối chiếu có kiểm soát trên MES và bán hàng. Open WebUI đã giữ đúng thứ tự ở Top 3 MES trên bản cuối. Ca Top 5 ba vế ở lượt chạy lại khớp Excel về phút dừng và sản lượng theo ĐVT. Nghiệm thu công thức OEE và khả dụng trên màn MES vẫn mở. [Kết quả đối soát JOIN](evidence/ERP-RANKED-JOIN-20261210/README.md)

- **Quy trình lưu dấu thay đổi:** bổ sung quy tắc ghi mốc ngày, phạm vi, kết quả và phần còn mở ở [AGENTS.md](../AGENTS.md) và [checklist ERP](ERP_CHANGE_CHECKLIST.md). README và ma trận ERP/MES đã dẫn tới bằng chứng JOIN. Kiểm tra liên kết và diff tài liệu trong lượt này.

### Kết quả ngày 11/12/2026

Đã tái hiện hai ca chọn sai nguồn tồn hiện hành trên live baseline (**0/2**). Cơ chế khớp metadata đã đưa báo cáo Tồn theo vị trí vào danh sách tool khi câu hỏi chỉ nêu mã kho và số dư hiện hành. Ca tổng hợp theo kho/ĐVT chọn sổ phát sinh dù truy hồi từ khóa xếp nguồn tồn hiện hành đầu tiên. Báo cáo Tồn theo vị trí nay yêu cầu cụm nhận diện đã khai báo. Hợp đồng tồn hiện hành khai báo thêm tín hiệu cấp dữ liệu và tên gọi cho `stock_qty`. Bộ nhận diện chiều nhóm giữ được danh sách chiều trước cụm mô tả nguồn, đồng thời kiểm chỉ tiêu được gọi bằng tên khai báo. Đã đồng bộ 69 điểm Qdrant, restart Open WebUI và xác nhận profile staging trỏ tới Pipe ERP đang hoạt động. Kiểm thử đạt **151/151 unit**, **175/175 dry-run** và kiểm cấu hình **7 role**. Ca tổng tồn theo kho và ĐVT khớp SQL **89/89 nhóm** qua dữ liệu chuẩn bị cho Excel, với 50 nhóm xem trước. [Quy ước tồn kho](knowledge/erp-inventory.md)

Hồi quy bản sửa định tuyến ban đầu đạt 3/4 ở lượt đầu, gồm KHOTP02 **2/2 nhóm**, sổ phát sinh **23/23 nhóm** và 50 dòng xem trước Tồn theo vị trí. Ca tổng tồn đạt khi chạy lại, sau một lượt chỉ có dữ liệu xem trước. Lượt live toàn bộ dừng sau **74 ca, 70 đạt** để nạp bản sửa tiếp theo. Trace tái hiện model lấy sổ phát sinh và tự thêm kỳ cho số dư hiện hành. Đã thêm kiểm tra trước SQL khi câu hỏi nêu rõ chiều nhóm, chỉ tiêu và cụm nhận diện cấp dữ liệu của nguồn được cấp quyền. Hồi quy trình duyệt chờ phiên Open WebUI đã đăng nhập qua tunnel CDP. [Bằng chứng](evidence/ERP-STOCK-ROUTING-20261211/README.md)

Bản cuối đã chạy đủ **175 ca live, đạt 162/175**, bằng tổng điểm ngày 10/12. Bốn ca đạt thêm và bốn ca chuyển sang trượt. SQL tham chiếu đạt **93/104**. KHOTP02 khớp đủ **2/2 nhóm** và trả `answered`. Ca tổng tồn theo kho/ĐVT chọn đúng nguồn nhưng chỉ có 50/92 nhóm xem trước, nên trượt tiêu chí toàn tập. Hồi quy Open WebUI và tải Excel thật vẫn chờ tunnel CDP. [Kết quả từng ca](evidence/ERP-STOCK-ROUTING-20261211/live175.jsonl)

- **Tối ưu độ trễ luồng tra cứu đơn ERP (cắt 3 → 1 lượt Qwen cho câu tra cứu đơn hoàn tất):**
  - *Nguyên nhân:* truy vết ca MOQ 19,4 s (1 tab) và 25,3–28,0 s (3 tab) cho thấy 3 lượt gọi Qwen gồm: (1) `TASKS.TITLE_GENERATION` gọi `qwen2.5-14b` ngay đầu phiên, (2) `erp_agent` Round 1 chọn tool (~4,0 s), (3) `erp_agent` Round 2 sinh JSON tóm tắt (~10,7 s) rồi bị `receipt_blocks()` ghi đè; cộng thêm `backend.retrieve()` (`BAAI/bge-m3`) chạy đồng bộ chặn event loop và `_is_multi_part_question()` đếm nhầm cả `ngay_ct` trong `detected_entities` + `len(recommended_datasets) >= 2`.
  - *Thay đổi dùng chung:* xử lý `title_generation` cục bộ không gọi GPU trong [`functions/htmp_erp_agent_pipe.py`](file:///home/admin/ai-stack/functions/htmp_erp_agent_pipe.py); chạy `backend.retrieve()` qua `asyncio.to_thread()` và tái sử dụng `seed` trong `model_specs()` ([`erp_ai/agent.py`](file:///home/admin/ai-stack/erp_ai/agent.py), [`erp_ai/agent_backend.py`](file:///home/admin/ai-stack/erp_ai/agent_backend.py)); loại `ngay_*` khỏi đếm đa thực thể và kiểm tra phủ mệnh đề theo nguồn thực sự trong `_is_multi_part_question()`; mở trả thẳng sau Round 1 cho `query_semantic_plan`/`query_semantic_join` khi `status == "complete"` đủ bằng chứng và bật `direct_render: true` cho 8 báo cáo tra cứu đơn còn lại trong [`config/erp-agent.json`](file:///home/admin/ai-stack/config/erp-agent.json) (giữ `direct_render: false` cho `employee_master` và `customer_master`, đồng thời không cắt ngang khi báo cáo chưa có `presentation` trả 0 dòng).
  - *Kiểm tra & triển khai:* **152/152** unit test, **7/7** role grant check (`69` dataset + `21` báo cáo), **175/175** `eval_erp_golden.py --dry-run`; đã `bootstrap apply/check: PASS` và `docker compose restart open-webui` (`healthy`). Đo live backend (`erp_ai.agent_runtime.answer` qua `vLLM` + ERP DB chỉ đọc): ca MOQ có dữ liệu (`QC7-5146-000`, ngày 20/10/2026) giảm từ **16,52 s (`rounds=2`) → 5,06 s (`rounds=1`)** ở 1 luồng warm, và **16,56–23,44 s → 4,96 / 5,79 / 5,94 s (`rounds=1`)** ở 3 luồng đồng thời; ca 2 vế tồn kho + đóng thùng vẫn giữ đủ 2 tool (`rounds=3`, `rows=[2, 1]`). *Phần còn mở:* đo lại trên trình duyệt Open WebUI qua tunnel và kiểm tra đồng thời khi chuyển nhóm camera sang GPU.

## 3. Việc còn mở tiếp theo

1. **Tồn theo vị trí qua chatbot.** Đã tích hợp báo cáo dùng grant đích danh. Ca KHOTP00 kỳ 01–07/12 khớp 3SERP và SQL ở 9.376 dòng, xem trước 50 dòng và xuất đủ 9.376 dòng qua Open WebUI. Cần xác nhận thêm kho, kỳ, tải đồng thời và quyền tài khoản phòng ban trước khi mở rộng. [Kết quả tối ưu](evidence/ERP-STOCK-BY-LOCATION-20261210/README.md)
2. **Độ phủ MES/GL.** Đối chiếu OEE, năng suất, NG và setup từ đầu mối metadata với màn vận hành thật. Bổ sung màn sổ và công nợ GL, rồi chốt định nghĩa chỉ tiêu và ca SQL. [Đầu mối MES](evidence/ERP-PRIMARY-MENU-AUDIT/README.md#đầu-mối-đối-chiếu-mes-vận-hành)
3. **Nghiệp vụ còn lệch và ca mới.** Xác minh SL đóng/còn lại trong SO, tuổi lô dùng ngày nhập từ danh mục, và các biến thể PO có đóng hoặc trả hàng. Xử lý các nhóm lỗi từ lượt live bản 69, chạy hồi quy theo nhóm và đánh giá thêm câu hỏi giữ kín do người dùng nghiệp vụ đặt.
4. **Điều kiện triển khai rộng.** Nghiệm thu quyền theo tài khoản ở đợt riêng. Các gate hạ tầng còn mở nằm trong [RUNBOOK.md](../RUNBOOK.md).
