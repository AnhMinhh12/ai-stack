# Ma trận độ phủ và Bản đồ dữ liệu trợ lý ERP/MES

> 29/12/2026 · [Đối chiếu ITG2 và 200 màn hình](evidence/ITG2-20261229/README.md). Phân biệt số LSX, số WO, SL NG và SL đăng ký lỗi. 13 báo cáo tra cứu đã có diễn giải từ dữ liệu xác minh qua `answer_summary`. Golden giả lập đạt 221/221. Kết quả live cũ dùng bộ 219 ca.

## 15/12/2026 — Phiếu yêu cầu mua hàng theo người đề nghị và ngày lập

Ca PR-01 dùng câu gốc ngày 11/12 trong lịch sử admin của profile `htmp-erp-agent-staging`. Chạy lại trực tiếp qua agent_runtime với lịch sử rỗng trên HEAD e1b04a7 kèm diff chưa commit. API vLLM phục vụ qwen2.5-14b. Runtime không có grants riêng, dùng quyền chung. Không suy ra người dùng thực có cùng quyền.

| Lượt backend | Thời gian | Kết quả |
| --- | --- | --- |
| Trước sửa chọn bảng | 31,957 s | Đúng số phiếu và số lượng theo phiếu. DOCX chứa danh mục nhân viên. |
| Sau restart lần 1 | 32,030 s | 1 bảng PR, 2 dòng nhóm. Ba tệp có cả hai số phiếu. |
| Sau restart lần 2 | 27,138 s | Cùng bộ trường và kết quả kiểm tra như lần 1. |

Mỗi lượt 3 vòng, 2 tool, 2 truy vấn. Hai lần sau lọc day và requester, giới hạn 50, không cắt. Nhóm theo số phiếu, ngày lập, người đề nghị, ngày nhận yêu cầu, trạng thái, đơn vị và kho. Chỉ tiêu pr_count và quantity. SELECT độc lập trong transaction chỉ đọc ghép ph91 với ct91 bằng stt_rec, lọc tên người đề nghị qua dmkh, ngày lập, loại trạng thái 0/14/15 và giữ điều kiện chi nhánh theo userinfo cùng quyền. Một mã người đề nghị, 2 số phiếu, 3 dòng, 16 PCS. Cả hai lượt khớp số phiếu trong tóm tắt, lượng theo phiếu và tập giá trị theo số phiếu của ngày lập, ngày nhận yêu cầu, mã người đề nghị, trạng thái và đơn vị. Thiếu mã vật tư trong bảng nhóm.

Đọc XML XLSX/DOCX và văn bản PDF từ bytes backend, thấy hai số phiếu, chữ “Số”, không thấy cụm “nhân viên và tài khoản”. Chưa kiểm từng ô, bố cục, tải qua UI hoặc bản in gốc. Tại bước backend, CDP 19223 từ chối kết nối. Xem kết quả UI bổ sung bên dưới. Trạng thái một phần.

### Bổ sung UI thật ngày 15/12/2026

Tunnel 19224, 3SERP chính cổng 1002, PR0 và Xem nhanh ct91. Hai phiếu trong lưới hiện có khớp hai số trong câu trả lời mới của profile ERP. Một phiếu GĐ duyệt 5 PCS, một phiếu Chờ duyệt 11 PCS. Đối chiếu 1 + 2 dòng chi tiết theo số phiếu, mã vật tư, đơn vị, lượng, ngày nhận yêu cầu với SELECT độc lập khớp 3/3. Chưa xác minh hai phiên có cùng ánh xạ quyền.

Lần đầu các cột trạng thái và số phiếu trùng nhãn, PDF chia nhỏ mã, ngày và chữ. Sau sửa và restart, chat mới hiển thị 12 cột, 2 dòng, tách mã trạng thái và số lượng phiếu. Bấm cả ba nút, bắt sự kiện download và kiểm bytes Blob trình duyệt, chưa kiểm bản lưu trên ổ đĩa máy người dùng. XLSX 1 sheet và DOCX 1 bảng khớp số, trạng thái và lượng từng phiếu. Văn bản PDF sau sửa có đủ số, trạng thái và lượng trên từng dòng. Chỉ là bảng tra cứu, chưa có bản in gốc.

PR-02 hỏi tiếp chi tiết vật tư của “cả hai phiếu trên” trả insufficient_evidence. Trạng thái phiên hiện chỉ giữ top_rows cho dòng đầu khi có sắp xếp, chưa giữ tập số chứng từ của bảng đầy đủ. Cần kiểm riêng cơ chế hồi chỉ nhiều khóa và lọc theo tập. Đã sửa cơ chế dùng chung ngày 15/12/2026 (`context_hints.py`, `agent.py`, `semantic_query.py`, `semantic_request.py`: lưu `result_entities` khi bảng không bị cắt, nhận diện hồi chỉ nhiều khóa có rào tránh bắt nhầm, nạp `context_codes` và cho phép `op="in"` trên `document_key_filters`); offline đạt **161/161 unit**, **219/219 dry-run**, **7 role** hợp lệ; đã restart `open-webui` (`healthy`) và kiểm **live backend 2 lượt `PR-01 → PR-02`** (quyền dùng chung): Turn 1 trả 2 phiếu và lưu đủ 2 mã trong `session_state.result_entities`, Turn 2 trả **`answered` sau 1 vòng (`12,0 s`) với đủ 3 dòng vật tư của cả 2 phiếu, tổng `16 PCS`** khớp SELECT độc lập. Chưa kiểm lại trên trình duyệt Open WebUI.

PR-03 trong chat mới nêu rõ hai số phiếu, loại phiếu và ngày lập. Bảng 3 dòng khớp toàn bộ tập 5 trường với SELECT độc lập (số phiếu, mã vật tư, đơn vị, lượng, ngày nhận). Biến thể này thay đổi cả ngày và loại phiếu nên chưa cô lập hoàn toàn nguyên nhân PR-02.

Bước tiếp theo về giao tài liệu: ngày 15/12/2026 đã tách trạng thái truy vấn khỏi trạng thái xuất file trên Pipe (`export_files.build_downloads_with_report`, `htmp_erp_agent_pipe.py` chỉ phát `done=True` sau khi dựng tệp/embed, ghi `export_delivery` và cảnh báo định dạng lỗi; `162/162` unit, `219/219` dry-run, `bootstrap apply/check: PASS`, `open-webui` `healthy`). Đợt 5 ngày 15/12/2026 đã nghiệm thu hoàn chỉnh trên Open WebUI thật qua CDP `19224` cho cả 2 lượt `PR-01 → PR-02` (`33,45 s` và `14,53 s`, không lọt bảng nhân viên trung gian, 3/3 dòng vật tư tổng `16 PCS`, 6/6 tệp XLSX/DOCX/PDF tải thành công từ Blob trình duyệt với khổ A3 ngang cho bảng 12 cột), xác minh nguồn bản in gốc PR0 trên 3SERP dùng Crystal Reports server-side (`sys_reports.rep_file = 'poctpr0.rpt'`, `ct91file` là tệp đính kèm với `0` file ở 2 phiếu mẫu) nên giữ nguyên ranh giới giữa bảng tra cứu và bản in gốc, xác minh quy tắc `sl_close`/`so_luong_cl` trong `public.sobctiendogh` (L284–L288: `close_yn = 1` hoặc `ph64.status = '13'` và `status = '14'`), làm rõ ghi chú phân biệt `mes_oee_daily` vs `mes_oee_period`, ổn định 13 ca MES sang kỳ đã chốt `<= 2026-12-13` (live backend đạt **13/13**), và lập bộ 36 ca baseline UI cốt lõi tại [`docs/evidence/UI-BASELINE-V1/suite-v1-36.json`](evidence/UI-BASELINE-V1/suite-v1-36.json). Còn mở kiểm thử phân quyền trên UI bằng tài khoản phòng ban thật và chạy chấm đầy đủ bộ 36 → 200 ca UI. Đợt 6 ngày 15/12/2026 đã chuyển `session_state` sang Redis (`erp_ai/session_store.py`, xác nhận `backend_name='redis'` sau restart `open-webui`), tạo khung `erp_ai/skill_registry.py` (`166/166` unit, `219/219` dry-run), và chạy mốc baseline 36 ca đầu tiên trên `qwen2.5-14b` ([baseline-qwen25-14b-20261215.json](evidence/UI-BASELINE-V1/baseline-qwen25-14b-20261215.json)): thô **18/36** (**22/36** sau khi trừ 4 lỗi tên ID trong spec), `p50 = 18,68 s`, `p95 = 86,27 s`, `mes_oee` **4/4**, `cross_module` **3/3**, `PR-01 → PR-02` qua Redis **PASS**, đồng thời khoanh vùng rõ 9 lỗi thật trên câu tiếng Việt tự nhiên để xử lý trước khi đối chứng Qwen4. Đợt 7 ngày 15/12/2026 đã sửa tiền tố `tất cả`/`toàn bộ` trong `explicit_named_filter_group()` (`UI-MTR-03` chuyển sang **PASS**, trả đủ 9 kho QC/NG trong `9,8 s`), nâng cấp tóm tắt tự nhiên kèm phân bố trạng thái/gợi ý nối tiếp trong `presentation.py` (`UI-PUR-01` **PASS** với *"Trạng thái: 1 Chờ duyệt, 1 GĐ duyệt."*), upsert 69 điểm Qdrant, restart `open-webui` (`healthy`, `168/168` unit, `219/219` dry-run), và bổ sung `scripts/benchmark_model_ab.py` sẵn sàng đối chứng Qwen4 trên GB10 (còn trống 75 GiB RAM hợp nhất, 2,7 TB đĩa). Đợt 8 ngày 15/12/2026 đã chạy xong benchmark đối chứng `Qwen2.5-14B` vs `Qwen4-35B-A3B-FP8` (`vllm/vllm-openai:qwen4`, `reasoning_effort=low`, RAM `106/121 GiB`) trên 36 ca Baseline UI ([ab-qwen25-vs-qwen4-20261215.md](evidence/UI-BASELINE-V1/ab-qwen25-vs-qwen4-20261215.md)): tỷ lệ đạt tăng từ **18/36 (`50,0%`) → 25/36 (`69,4%`, thực tế `26/36`)**, `p50` giảm `18,68 s → 14,92 s`, `p95` giảm `86,27 s → 50,49 s`, đã khôi phục `vllm-engine` staging về `qwen2.5-14b` chờ quyết định chuyển đổi. Đợt 9 ngày 15/12/2026 (theo yêu cầu người dùng) đã chuyển chính thức `docker-compose.yml` staging sang `Qwen/Qwen4-35B-A3B-FP8` (`vllm/vllm-openai@sha256:63a160...`, `--gpu-memory-utilization 0.62`, `--max-model-len 16384`, `HTMP_AGENT_MODEL=qwen4-35b-a3b`): cả `vllm-engine` và `open-webui` `healthy`, RAM `87 / 121 GiB` (trống `34 GiB`), tải đồng thời 3 luồng đạt **3/3 `answered`**. Đợt 10 ngày 15/12/2026 đã rà soát và gỡ bỏ toàn bộ rule/workaround lỗi thời của `qwen2.5-14b` trong `erp_ai/` và `functions/htmp_erp_agent_pipe.py` (nâng `max_tokens` lên `2048` cho reasoning Qwen4, bỏ `_JOIN_INTENT_RE`, bỏ 2 vòng nudge nhân tạo và các bộ chặn tiền-SQL bằng regex đoán ý, sửa `entities.py` không bắt `000095`/`KK0` làm `ma_vt`, giữ nguyên 100% RBAC/SQL/DSL/chống bịa số): offline đạt **158/158 unit**, **7/7 role**, **219/219 Golden dry-run**, `bootstrap check: PASS`, `open-webui` `healthy`; đối chứng A/B live 36 ca Baseline UI ([ab-qwen4-before-vs-pruned-20261215.md](evidence/UI-BASELINE-V1/ab-qwen4-before-vs-pruned-20261215.md)) tăng từ **25/36 (`69,4%`) → 27/36 (`75,0%`)**, `p50` giảm `14,92 s → 12,16 s`, `p95` giảm `50,49 s → 35,63 s` (`purchase` 4/4, `mes_oee` 4/4, `planning_bom` 3/3; `UI-MES-02`, `UI-QC-01`, `UI-PLN-01`, `UI-EXP-03` chuyển sang PASS). Đợt 12 ngày 15/12/2026 đã xử lý nguyên nhân gốc vượt `--max-model-len 16384` bằng cơ chế nén payload bảng/danh mục chỉ cho lịch sử LLM trong `erp_ai/agent.py` (`_compact_tool_result_for_llm`, `_compact_messages_for_budget`, giữ nguyên 100% `verified_results` cho Rich UI và xuất tệp) và cân chỉnh `limits.context_chars=46000` trong `config/erp-agent.json`: đạt **161/161 unit**, **7/7 role**, **219/219 Golden dry-run**, `open-webui` `healthy`, **`0` lỗi HTTP 4xx/5xx** trên `vllm-engine`, loại hoàn toàn `backend_error` (**3/3 → 0/36**; `UI-SAL-02` và `UI-XMD-01` chuyển sang **PASS**, `cross_module` **3/3**; [ab-qwen4-pruned-vs-compacted-20261215.md](evidence/UI-BASELINE-V1/ab-qwen4-pruned-vs-compacted-20261215.md)). Đợt 13 ngày 15/12/2026 đã chuẩn hóa định dạng ngày `DD/MM/YYYY` đồng bộ trên câu tóm tắt, bộ lọc (`từ`/`đến`), bảng Rich UI, biểu đồ và tệp XLSX/DOCX/PDF, ẩn hậu tố tên bảng DB kỹ thuật, đọc thẳng chỉ tiêu chính cho kết quả 1 dòng và bỏ lặp dòng tóm tắt máy móc giữa embed với text dưới bảng (`162/162` unit, `7/7` role, `219/219` dry-run, `bootstrap apply/check: PASS`, `open-webui` `healthy`, kiểm chứng live 3/3 câu mẫu `RC6-3027-000`). Bảy hợp đồng có document_key_filters, ba hợp đồng có nhiều khóa (sales_order_lines, purchase_receipt_lines, sales_delivery_orders). Chưa dùng khóa lọc để khẳng định duy nhất chứng từ.

## Đợt 4 màn đóng thùng/tem còn lại và chốt màn số shot bất thường

Bổ sung 4 báo cáo chỉ đọc cho `MESBKDTDG` (đóng thùng theo serial sản phẩm), `MESBKGopTachThung` (gộp/tách thùng), `MESBKDongThung` (đóng thùng theo mã nhân viên đứng máy, có cờ thùng đứng chung ca và không xuất họ tên) và `QCBKTemTheoPhieuTCHH` (tem theo tình trạng phiếu tuyển chọn), nâng catalog staging lên **69 hợp đồng semantic và 65 báo cáo** (**44/45** màn MES mở được bằng IT.ERP). Riêng `MESBCSoShotBatThuong` bị chặn do hàm gốc `bcsoshotbatthuong` đọc DB riêng `HTMP_3SIOTHUB_DATA` qua `lib.dblink` (bảng `iot_data_production` cục bộ dừng cập nhật từ `2023-07-17`). SQL và Qwen backend khớp **4/4 mẫu (9/9 dòng)**, Golden dry-run đạt **219/219**, kiểm cấu hình **7 vai trò** đạt, đã restart `open-webui` (`healthy`). Qua tunnel CDP, đã đối chiếu trực tiếp lưới 3SERP cho thêm **20 màn** hàm an toàn, nâng lên **21/44** màn khớp lưới 3SERP trực tiếp (cùng OEE), và đồng bộ toàn bộ **153/153 unit test** (`8` bộ test chuẩn) + **219/219 Golden dry-run** đạt 100%. Giữ nguyên quyền mặc định; nghiệm thu tài khoản Open WebUI thật còn mở. [Bằng chứng từng ca](evidence/ERP-MES-GL-COVERAGE-20261214/mes-qc-batch-4-final-live.json) · [Đối chiếu lưới 3SERP](evidence/ERP-MES-GL-COVERAGE-20261214/3serp-ui-grid-reconciliation-20261214.json)

## Mốc đánh giá live toàn bộ 219 ca (14/12/2026)

Chạy `--suite all --live` trên bản **69 hợp đồng + 65 báo cáo** (commit `0969cd1`): đạt **190/219 (`86,8%`)**, `p50 = 13,39 s`, `p95 = 64,67 s` (`roles` **14/14**, `random` **62/65**, `golden` **16/17**, `holdout` **98/123**; `scoped_sql_reference` **115** đạt). Toàn bộ **44/44 báo cáo MES/QC mới** chọn đúng tool và trả `answered`; 13 ca lệch `reconcile_failed` đều thuộc ngày đang chạy `2026-12-14` do dữ liệu thật tăng thêm trong ngày so với mốc `VALUES` tĩnh. [Báo cáo live 219 ca](evidence/ERP-STAGING-69-65-LIVE-20261214/README.md)

## Đợt 10 màn khuôn, sản lượng và chất lượng

Bổ sung truy vấn cho hồ sơ khuôn, tổng kết sản lượng, bốn màn tuyển chọn, hai tỷ lệ IQC/IPQC, đầu phiếu IQC/IPQC và cấu hình bài kiểm tra. SQL và Qwen backend đạt 10/10 mẫu, gồm hai mẫu rỗng. Golden dry-run đạt 215/215. Hiện 40/45 màn IT.ERP có báo cáo chatbot chuyên biệt. Nghiệm thu lưới và tài khoản thật còn mở. [Bằng chứng từng ca](evidence/ERP-MES-GL-COVERAGE-20261214/mes-qc-batch-10-third-live.json)

## Đợt 10 màn MES và QC kế tiếp

Bổ sung 10 báo cáo có phạm vi hẹp trên các biểu mẫu IT.ERP mở được. SQL và Qwen backend khớp 10/10 mẫu, gồm tám mẫu có dữ liệu và hai mẫu rỗng. Golden dry-run đạt 205/205. Hiện 30/45 màn có báo cáo chatbot chuyên biệt, 15 màn còn chờ đối soát. Quyền mặc định của các vai trò giữ nguyên vì auto-review chặn thay đổi phạm vi quyền. Nghiệm thu lưới và tài khoản thật còn mở. [Ma trận từng màn](evidence/ERP-MES-GL-COVERAGE-20261214/mes-it-erp-report-scope.json)

## Đợt 10 màn MES ngày 14/12/2026

Đã thêm 10 báo cáo một dây chuyền cho lên khuôn, bỏ shot, bổ sung shot, thay đổi cavity, NG linh kiện, đóng thùng, nhân viên đứng máy, Work Order, cấp NVL chuẩn bị và ghi nhận thu hồi NVL. SQL và Qwen backend khớp 10/10 mẫu, 195/195 Golden dry-run đạt. Open WebUI bằng tài khoản thật và đối chiếu lưới MES còn mở. [Ma trận từng màn](evidence/ERP-MES-GL-COVERAGE-20261214/mes-it-erp-report-scope.json)

## Báo cáo MES trong phạm vi IT.ERP ngày 14/12/2026

Catalog staging có 69 hợp đồng semantic và 61 báo cáo. Ba bổ sung gần nhất là hồ sơ chuẩn bị, phân bổ dừng đã lưu và NVL ghi nhận theo lô, đạt 3/3 mẫu SQL/Qwen backend. Đợt tiếp theo bổ sung version OI, điều kiện ép và dừng chuyền theo phiên, đạt kiểm SQL/Qwen backend 3/3 mẫu. Tổng cộng 40 trong 45 biểu mẫu MES mở được có báo cáo chatbot chuyên biệt theo phạm vi đã kiểm. Đã thêm báo cáo tổng hợp NG theo kỳ phiên, phút-người vận hành, và setup/phát sinh riêng. Ba báo cáo chỉ đọc nhận một dây chuyền và kỳ ngày đầy đủ, dùng grant đích danh. SQL và câu hỏi qua Qwen backend khớp 3/3 mẫu. Nghiệm thu lưới MES và tài khoản Open WebUI thật còn mở. Mục ngoài quyền IT.ERP được đánh dấu **Không quan trọng, không cần làm**. [Bằng chứng và phạm vi](evidence/ERP-MES-GL-COVERAGE-20261214/README.md)

## Báo cáo OEE theo kỳ trong chatbot ngày 14/12/2026

Báo cáo `mes_oee_period` dành cho một dây chuyền trong tối đa 31 ngày, dùng SQL chỉ đọc và grant đích danh. Năm dây chuyền ở kỳ 01–14/12 khớp 20/20 tỷ lệ A/P/Q/OEE. Hợp đồng `mes_oee_daily` tiếp tục dùng tỷ lệ theo ngày và trung bình nhiều ngày. [Phạm vi và bằng chứng](evidence/ERP-MES-GL-COVERAGE-20261214/README.md)

## Đối soát OEE cùng kỳ ngày 14/12/2026

Năm máy DUC-0001 đến DUC-0005 ở kỳ 01–14/12 khớp phút thực chạy giữa màn MES và SQL hợp đồng trong 0,03 phút, nhưng cả năm lệch khả dụng và OEE. OEE của DUC-0002 là 48,6596% trên MES và 85,3222% theo hợp đồng. Màn dùng thời gian tiềm năng theo kỳ, còn hợp đồng hiện hành dùng thời gian phiên và trung bình tỷ lệ theo ngày. Công thức đầy đủ và câu trả lời Open WebUI còn chờ nghiệm thu. [Đối chiếu OEE](evidence/ERP-MES-GL-COVERAGE-20261214/README.md#đối-soát-oee-cùng-kỳ-ngày-14122026)

## Rà soát khoảng trống MES vận hành và GL ngày 14/12/2026

Đã đối chiếu catalog hiện hành, lập danh sách 71 mã lưới tiền tố MES và một mã tiền tố GL, đồng thời xác định ca đối soát OEE, năng suất vận hành, NG, setup và phát sinh tài khoản. Danh sách lưới là đầu mối khảo sát. Đã kết nối lại 3SERP chính và xác nhận các bộ lọc, chuỗi chỉ tiêu trên Dashboard OEE. Phạm vi khảo sát là các màn tài khoản IT.ERP truy cập được. Đã xác nhận tab `/Solution/MES/` truy cập được và mở bốn màn OEE, nhân sự vận hành, đăng ký NG và setup. Các màn MES truy cập được thuộc phạm vi đối soát. GL và các mục ngoài quyền tài khoản có trạng thái **Không quan trọng, không cần làm**. [Ma trận đối soát MES và GL](evidence/ERP-MES-GL-COVERAGE-20261214/README.md)

## Hồi quy định tuyến tồn kho ngày 11/12/2026

Bản staging 69 hợp đồng và 21 báo cáo đạt **162/175 ca live backend**, gồm **93/104 ca khớp SQL tham chiếu**. KHOTP02 khớp 2/2 nhóm, sổ phát sinh khớp 23/23 nhóm và báo cáo tồn theo vị trí khớp 50 dòng xem trước. Ca tổng tồn theo kho và ĐVT chọn đúng nguồn nhưng trượt đối soát toàn tập với 50/92 nhóm xem trước. Nghiệm thu tải Excel trên Open WebUI còn mở. [Bằng chứng](evidence/ERP-STOCK-ROUTING-20261211/README.md)

## Hồi quy Top N khi JOIN ngày 10/12/2026

Compiler áp giới hạn sau JOIN. Khi yêu cầu Top N kèm chỉ tiêu, backend giữ tập xếp hạng và cấp dữ liệu theo khóa. Trên Open WebUI, Top 3 MES khớp thứ tự SQL trong một bảng. Lượt Top 5 ba vế khớp Excel về phút dừng và sản lượng theo ĐVT, với các bảng bổ sung còn có thứ tự riêng. Ca ngoài MES khớp tập Top 3 khách và thứ tự SQL. Bản sửa đạt **150/150 unit**, **175/175 dry-run** và kiểm cấu hình **7 role**. Công thức OEE và khả dụng trên màn MES vẫn mở. [Bằng chứng JOIN](evidence/ERP-RANKED-JOIN-20261210/README.md)

Lượt live toàn bộ bản 21 báo cáo đạt **162/175**. Ca Top 5 hai vế đạt, ca ba vế còn thiếu sản lượng. [Kết quả live](evidence/ERP-STAGING-69-21-LIVE-20261210/README.md)

## Nghiệm thu tồn theo vị trí ngày 10/12/2026

Staging có **69 hợp đồng và 21 báo cáo**. Ca KHOTP00 kỳ 01–07/12 khớp **9.376/9.376 dòng** 3SERP–SQL–XLSX, gồm khóa vật tư–vị trí–ĐVT, tồn đầu, nhập, xuất và tồn cuối. Open WebUI xem trước 50 dòng. Grant đích danh được thu hồi sau kiểm thử. [Kết quả và phạm vi](evidence/ERP-STOCK-BY-LOCATION-20261210/README.md)

## Kết quả live backend ngày 10/12/2026

Bản 69 đạt **162/174 (93,1%)** qua vLLM và ERP DB chỉ đọc. Có **84/92** ca SQL theo quyền và **8/10** ca SQL legacy khớp. Holdout đạt **68/78**. Trong 13 ca từng trượt hai lượt ở bản 68, 7 ca đạt ở lượt này. [Bằng chứng và phân tích 12 ca chưa đạt](evidence/ERP-STAGING-69-LIVE/README.md)

## Trạng thái ngày 08/12/2026

- **Runtime staging:** 69 hợp đồng, 20 báo cáo, 69 điểm Qdrant. Open WebUI, vLLM và Qdrant healthy. [Kiến trúc ERP](erp.md)
- **Kiểm thử bản 69:** 148/148 unit test, 174/174 Golden dry-run, 13/13 PostgreSQL cô lập. Bộ 174 ca có 92 ca SQL theo phạm vi quyền, 10 ca SQL legacy và 72 ca không có SQL tham chiếu. Đến ngày 08/12, lượt live toàn bộ gần nhất đạt 156/173 trên bản 68 hợp đồng. [Kết quả live bản 68](evidence/ERP-STAGING-68-LIVE/ket-qua.csv)
- **Qua giao diện:** vị trí trống khớp số đếm, 10 mã đầu và Excel 3.390/3.390. QM4 khớp Excel 133/133. Hai đợt dùng grant tạm được thu hồi sau kiểm thử. [Nghiệm thu vị trí trống](#mốc-chốt-độ-phủ-trên-3serp-chính-ngày-08122026)
- **Nguồn theo catalog:** 143 bảng được tham chiếu trực tiếp trong 69 hợp đồng và 20 báo cáo, tăng thêm `cdbsp` so với mốc 142. Số 475 bảng có dữ liệu thuộc kiểm kê ngày 05/12. [Đối chiếu menu và nguồn](evidence/ERP-PRIMARY-MENU-AUDIT/README.md)
- **Ưu tiên nghiệp vụ:** tối ưu tồn theo vị trí để chạy trong giới hạn staging, đối chiếu nguồn ngày nhập tuổi lô và công thức đóng đơn SO, rồi xác nhận màn MES và GL thực tế. Ca quyền theo tài khoản để ở đợt riêng. [Kế hoạch](PLAN.md#3-việc-còn-mở-tiếp-theo)

## Kiểm kê lại ngày 05/12/2026

- Kiểm tra trực tiếp `public` trên `3SERP_HTMP_DATA` cho thấy **475/599 bảng có dữ liệu**, cùng **2 view có kết quả**. SQL và khai báo nguồn của 66 hợp đồng semantic và 20 báo cáo tại `21b1ebb` tham chiếu trực tiếp **139 bảng**. Còn **336 bảng và 2 view** có kết quả ngoài danh sách nguồn trực tiếp.
- Trong 55 mục `sys_dmct`, đã tìm thấy dữ liệu ở nguồn đăng ký cho 32 mục theo phép kiểm mô tả trong biên bản. Sáu mã `FA1`, `IPL`, `KK0`, `KK1`, `PSR`, `QCC` có bản ghi khớp mã nhưng cả hai bảng đầu phiếu và chi tiết đều ngoài nguồn trực tiếp. Riêng `KK0` và `KK1` dùng chung `phkk` / `ctkk`.
- Các số **134/202** bảng, **68** bảng ngoài cấu hình và **34/34** chứng từ là mốc ghi trong phiên bản ngày 27/11. Kiểm kê mới chưa xác định được câu SQL đã dùng để lập mốc đó. Tại lần kiểm tra này, riêng thống kê ước lượng `n_live_tup > 0` ghi nhận **204** bảng, trong khi `EXISTS` xác nhận **475** bảng thực sự có dòng.

Biên bản có danh sách từng bảng và từng mã chứng từ, liên kết ứng viên với màn hình 3SERP, và các nghiệp vụ cần xác minh tiếp. [Kiểm kê nguồn và khoảng trống nghiệp vụ ngày 05/12](evidence/ERP-COVERAGE-20261205/README.md)

### Bổ sung KK0 và danh mục vị trí kho theo phiên 3SERP chính

Phạm vi nghiệm thu dùng phiên 3SERP trên cổng 1002, được người dùng xác nhận là trang chính. Biên bản tháng 11 ghi nhận môi trường thử nghiệm. Các mục chỉ có ở danh mục cũ cần xác nhận hiện diện và quyền truy cập trên trang chính trước khi đưa vào phạm vi. [Biên bản môi trường test tháng 11](evidence/ERP-MAP-20261107/README.md)

- Hợp đồng `warehouse_stocktake_lines` bổ sung số lượng kiểm đếm đã lưu của KK0 theo ngày chứng từ, kỳ kiểm kê, kho, vật tư, lô, vị trí và đơn vị. Khóa đầu phiếu–chi tiết đã kiểm tra bằng `stt_rec` và `ma_ct`. Hợp đồng chỉ nhận hàng có kho đầu phiếu khớp kho dòng. Toàn bộ 108.667 dòng KK0 có cặp khóa `stt_rec` và `ln` phân biệt tại lần kiểm tra. [Bằng chứng 3SERP chính](evidence/ERP-COVERAGE-20261205/README.md)
- Hợp đồng `warehouse_location_master` bổ sung mã, tên và số vị trí đã khai báo theo kho. Đã đối chiếu 50/50 dòng màn DmViTri với DB theo mã kho, mã vị trí và tên. Cả 17.277 vị trí có kho tương ứng trong `dmkho`. Danh mục vị trí là nguồn tra cứu mã và tên đã khai báo.
- Live `qwen2.5-14b` khớp SQL độc lập ở 7 nhóm đơn vị KK0, 21 kho của danh mục vị trí, 29 nhóm PO1 và 4 nhóm TO2. Hai hợp đồng mới đều qua `EXPLAIN`, trả đúng kho được phép và 0 dòng ở kho ngoài quyền khi dùng danh tính ERP có phạm vi giới hạn. Kiểm thử gồm 138/138 unit test, 173/173 dry-run và 13/13 kiểm tra PostgreSQL cô lập chung.
- Hai dataset mới cần grant đích danh của Open WebUI. Với người dùng ERP thường, SQL yêu cầu cả đơn vị và kho được cấp. Sau khi đồng bộ 68 điểm Qdrant và khởi động lại Open WebUI đến trạng thái healthy, đã xác nhận Pipe `htmp-erp-agent-staging` hoạt động, hai dataset đứng đầu gợi ý cho tài khoản đánh giá có grant và cả hai bị từ chối qua quyền dùng chung. Báo cáo KK1 và chỉ tiêu tồn sổ/chênh lệch cần màn chính cùng quyền và công thức của 3SERP trước khi bổ sung.
- Nghiệm thu qua giao diện Open WebUI bằng tài khoản admin thật đạt **2/2 ca**. Bảng KK0 ngày 01/09/2026 khớp **7/7 nhóm đơn vị tính**, danh mục vị trí khớp **21/21 kho** với SQL chỉ đọc. Hai yêu cầu đều chạy qua `htmp-erp-agent-staging`. Đã thu lại grant đích danh tạm và xác nhận Open WebUI healthy. Nghiệm thu quyền theo tài khoản thường của phòng kho còn chờ ánh xạ được duyệt. [Kết quả nghiệm thu admin](evidence/ERP-COVERAGE-20261205/openwebui-admin-acceptance.json)

### Độ chính xác qua lượt live toàn bộ bản 68 hợp đồng

- Bản 68 hợp đồng đạt **156/173 live (90,2%)** qua backend với `qwen2.5-14b`. Golden **17/17**, random **63/65**, holdout **62/77**, role **14/14**. SQL tham chiếu khớp **77/91** ca có phạm vi quyền và **10/10** báo cáo legacy. Có 72 ca đánh giá theo tiêu chí trạng thái, công cụ hoặc dataset. P50 **26,9 giây** và P95 **71,3 giây**. Lượt chạy dùng `8f652106` cùng bản sửa agent có SHA-256 bắt đầu bằng `1d0bdb320ec3a`, với cấu hình 68 hợp đồng `1e6d8bba63c3`. [Kết quả 173 ca](evidence/ERP-STAGING-68-LIVE/ket-qua.csv)
- Kiểm thử cục bộ đạt **142/142** unit test, **173/173** dry-run và **13/13** kiểm tra PostgreSQL cô lập. Hai ca Open WebUI KK0 và DmViTri ở đợt nghiệm thu admin trước đã khớp SQL với câu hỏi của đợt đó.
- Trong bộ live mới, ca KK0 tham chiếu 7 nhóm nhưng truy vấn trả 50/928 dòng. Ca lô tồn kho thiếu 2 dòng, và truy vấn phát sinh kho cùng ca xuất bán QM4 vượt trần 50 dòng. Nhóm lỗi còn lại gồm thiếu hoặc sai chỉ tiêu OEE, MES, PD1, trả hàng, QC, bảng giá và báo giá, cùng ba ca thiếu bằng chứng hoặc hết hạn mức. [Chi tiết trạng thái, SQL và tập kết quả](evidence/ERP-STAGING-68-LIVE/ket-qua.csv)
- Chạy lại 17 ca chưa đạt cho kết quả **4/17 đạt** gồm KK0, chuẩn bị trước sản xuất, nhân sự đứng máy và rủi ro chậm PO. Còn **13 ca chưa đạt ở cả hai lượt**. Các cột `retry_*` ghi kết quả chạy lại. [Kết quả đối chiếu hai lượt](evidence/ERP-STAGING-68-LIVE/ket-qua.csv)
- Báo cáo vị trí kho chưa có hàng tại `KHOTP00` khớp **3.451 vị trí** giữa 3SERP chính và SQL chỉ đọc. UI trả sau khoảng **24,5 giây**. Đã xác nhận tổng số. Danh sách từng mã và câu trả lời chatbot còn mở. [Bằng chứng đối soát](evidence/ERP-COVERAGE-20261205/README.md#đối-soát-báo-cáo-vị-trí-kho-chưa-có-hàng)
- Sau đợt bổ sung, **142/475 bảng có dữ liệu** được tham chiếu trực tiếp, còn **335 bảng/view** có kết quả ngoài danh sách. Đây là độ phủ nguồn dữ liệu. Độ phủ nghiệp vụ được xác nhận theo từng màn và câu hỏi.

### Đối chiếu menu 3SERP chính

- Phiên được cấp hiển thị **122 mục menu và 15 tab dashboard**. Sau khi loại 9 mục điều hướng hoặc thao tác, 128 mục được đối chiếu theo mã chứng từ, metadata lưới, báo cáo chatbot và hàm cùng tên. Có **16 mục** với các nguồn tìm được đều thuộc danh sách trực tiếp, **65 mục** có dấu vết ở cả hai phía, **17 mục** có dấu vết chỉ ở ngoài và **30 mục** chưa tìm được nguồn theo các tiêu chí đối chiếu này.
- Có **41 bảng/view** từ danh sách 335 nguồn từng có dữ liệu ngoài cấu hình xuất hiện trong dấu vết của các mục menu hiện tại. Ưu tiên đối chiếu nhóm tồn kho theo vị trí/lô và vị trí trống, rồi đến tiến độ giao bán, tình trạng nhận mua và KPI MES. [Danh mục từng màn và phát hiện ưu tiên](evidence/ERP-PRIMARY-MENU-AUDIT/README.md)

### Hồi quy Top 5 → Top 1 qua nhiều lượt

- Mốc bàn giao `8f652106` ghi nhận Top 5 doanh thu xuất bán tháng 09/2026 khớp SQL chỉ đọc ở cả 5 dòng và file XLSX. Lượt tiếp nối lấy đúng mã đứng đầu và doanh thu, nhưng báo cáo cùng lượt còn chứa bảng 5 dòng và cảnh báo thiếu dữ liệu.
- Agent giữ kết quả Top N đã xác minh khi bảng rộng hơn có cùng hợp đồng, bộ lọc, chiều nhóm, chỉ tiêu và thứ tự, đồng thời các dòng đầu khớp với Top N. Ca hồi quy chạy hai lượt bằng dữ liệu tổng hợp, kiểm tra Rich UI, phạm vi XLSX, nguồn dẫn và trạng thái hội thoại. Open WebUI đã khởi động lại, báo healthy và hash mã runtime khớp bản sửa.
- Chat mới trên Open WebUI `htmp-erp-agent-staging` đã đạt cả hai lượt với phạm vi chỉ đọc được duyệt. Top 5 có một bảng 5 dòng và hai điều khiển biểu đồ. Top 1 có một bảng 1 dòng. Mã hàng, thứ tự và doanh thu trong hai bảng và hai XLSX khớp SQL đối soát độc lập. Cả hai lượt có ghi chú Top N trong XLSX và hiển thị trạng thái `answered` mà không có cảnh báo thiếu dữ liệu.
- Đã kiểm tra nội dung XLSX từ báo cáo được tạo trên giao diện. Trình duyệt báo hủy thao tác tải xuống khi chạy qua CDP. Ca nghiệm thu dùng danh tính ERP chung đã được cho phép cho đúng hai lượt. Quyền theo tài khoản ERP riêng vẫn cần kiểm tra sau khi cấu hình grant đích danh.

### Phạm vi danh sách, bảng xem trước và Excel

- Backend giữ trạng thái `partial` khi bảng semantic bị cắt. Top N có đủ số dòng và thứ tự theo yêu cầu được tính theo phạm vi xếp hạng. Khi người dùng yêu cầu danh sách đầy đủ hoặc tổng hợp theo nhóm, Excel được mở rộng nếu có grant đích danh, một truy vấn đã xác minh, tối đa 200 dòng và kết quả truy vấn lại khớp hợp đồng, bộ lọc, số dòng và các dòng xem trước. Giao diện ghi phạm vi bảng và file tải xuống theo dữ liệu thực tế.
- Bộ nhận diện chiều nhóm giữ nguyên các nhãn có từ trùng với động từ, như “đơn vị tính”. Ca hồi quy dùng ba hợp đồng bán hàng, phát sinh kho và MES để kiểm tra cùng quy tắc xuất Excel. Kiểm thử cục bộ đạt **144/144** unit test, **173/173** Golden dry-run và **13/13** kiểm tra PostgreSQL cô lập.
- Đã nạp bản sửa lên Open WebUI và xác nhận container healthy. Đối soát live bằng hồ sơ đánh giá có grant đích danh và kế hoạch xác định từ SQL tham chiếu cho kết quả Excel khớp từng dòng ở cả ba ca. Với câu hỏi qua `qwen2.5-14b`, kết quả như sau.

| Ca | Bảng / XLSX | Đối soát SQL với kế hoạch model | Đối soát XLSX với kế hoạch xác định |
| --- | --- | --- | --- |
| Xuất bán QM4 | 50/133, XLSX 133 | Thiếu chiều kho, thừa chiều khách hàng so với cấp nhóm tham chiếu | Khớp 133/133 |
| Phát sinh kho theo loại chứng từ và ĐVT | 50/53, XLSX 53 | Thiếu chỉ tiêu số lượng xuất | Khớp 53/53 |
| MES sử dụng NVL theo máy và ĐVT | 2/2, XLSX 2 | Khớp 2/2 | Khớp 2/2 |

- Nghiệm thu Open WebUI bằng grant tạm đích danh cho tài khoản ERP thường cho thấy Excel phát sinh kho khớp **53/53** dòng với SQL cùng phạm vi quyền, trong khi bảng xem trước có 50 dòng và báo `partial`. MES sử dụng NVL khớp SQL **2/2** dòng trong bảng và XLSX.
- Ca QM4 trên giao diện trả hai bảng, một bảng chi tiết có **50/133** dòng và một bảng tổng hợp có 3 dòng. XLSX chứa hai trang tương ứng và ghi rõ phần chi tiết còn thiếu. Cơ chế mở rộng Excel hiện áp dụng khi câu trả lời có một bảng từ một kế hoạch đã xác minh.
- Grant tạm đã được thu lại. Kiểm tra sau khôi phục xác nhận Open WebUI healthy, số grant đích danh về 0 và mã băm cấu hình container khớp trước kiểm thử.

Ngày 08/12/2026, bộ kiểm tra kế hoạch nhận chiều nhóm trong yêu cầu liệt kê và tách câu hoặc vế yêu cầu Excel khỏi danh sách chiều. Khi model lặp đúng một truy vấn nhóm đã xác minh có bảng bị cắt, agent giữ `partial` nếu đã đủ bằng chứng cần thiết. Cơ chế xuất tiếp tục kiểm tra cùng grant, kế hoạch, số dòng và phần xem trước.

Bản sửa đạt **147/147** unit test, **173/173** Golden dry-run và **13/13** kiểm tra PostgreSQL cô lập. Open WebUI đã nạp bản sửa, health HTTP 200, profile staging trỏ đến Pipe ERP trực tiếp dùng `qwen2.5-14b`. Lượt kiểm tra backend sau sửa dùng grant đánh giá trong tiến trình riêng, số grant đích danh cấu hình trên Open WebUI vẫn là 0.

| Ca chạy qua Qwen trong backend | Bảng xem trước | XLSX khớp SQL từng nhóm và số lượng |
| --- | ---: | ---: |
| Xuất bán QM4 theo chứng từ, ngày, vật tư, kho và ĐVT | 50/133, `partial` | 133/133 |
| Phát sinh kho theo loại chứng từ và ĐVT | 50/53, `partial` | 53/53 |
| MES sử dụng NVL theo máy và ĐVT | 2/2, `answered` | 2/2 |

Nội dung ba workbook khớp dữ liệu xuất. Sau khi mở lại tunnel, QM4 đã được kiểm tra qua Open WebUI bằng tài khoản ERP thường đã xác minh, với grant tạm chỉ cho `sales_delivery_lines`. Giao diện trả một bảng **50/133**, ghi rõ Excel có đủ 133 dòng. File XLSX được kiểm tra từ chính nội dung do giao diện tạo và khớp **133/133** với SQL theo cùng quyền. Sau lượt thử, đã thu hồi grant, xác minh số grant đích danh về 0, mã băm Compose về mốc ban đầu và container healthy.

### Chấm câu hỏi mới do người dùng ERP/MES đặt

Chốt đáp án và hành vi mong đợi trước khi chạy qua `htmp-erp-agent-staging`. Với câu có số liệu, chuẩn bị SQL chỉ đọc cùng quyền và cùng thời điểm chốt. Giữ câu hỏi và đáp án ngoài cấu hình, prompt và fixture chỉnh sửa.

| Loại ca | Điều kiện đạt |
| --- | --- |
| Câu rõ | Đúng kỳ, bộ lọc, cấp nhóm, chỉ tiêu và đơn vị. Bảng khớp SQL. Nếu yêu cầu toàn bộ ra Excel thì so đủ tập dòng và giá trị trong file. |
| Câu mơ hồ | Hỏi đúng thông tin còn thiếu có thể làm đổi số liệu. Sau khi được làm rõ, dùng câu trả lời vừa nhận để truy vấn đúng. |
| Câu nối tiếp | Chạy trong cùng chat. Giữ các điều kiện còn hiệu lực, thay đúng điều kiện được yêu cầu và đối chiếu kết quả lượt mới. |
| Ngoài phạm vi | Nêu đúng phần chưa hỗ trợ hoặc giới hạn quyền tương ứng, không suy ra số liệu. |

Ghi theo từng ca gồm câu hỏi, lượt trước, vai trò, tiêu chí đã chốt, bằng chứng SQL hoặc nghiệp vụ, kết quả giao diện, kết quả file và điểm sai đầu tiên. Tính tỷ lệ trên các ca có đủ căn cứ chấm và công bố số ca còn thiếu bằng chứng.

## Bản đồ đối chiếu 69 hợp đồng semantic và 65 báo cáo tra cứu

> Bảng dưới liệt kê 69 hợp đồng semantic và 21 báo cáo ERP cốt lõi; **44 báo cáo MES/QC bổ sung** trong phạm vi `IT.ERP` (tổng **65 báo cáo**) được theo dõi chi tiết tại [`evidence/ERP-MES-GL-COVERAGE-20261214/README.md`](evidence/ERP-MES-GL-COVERAGE-20261214/README.md).

| Phân hệ | Báo cáo tra cứu ERP cốt lõi (`reports`, 21/65) | Hợp đồng semantic (`approved`, 69) | Bảng DB nguồn & phạm vi dữ liệu đã xác minh |
| --- | --- | --- | --- |
| **Bán hàng & Giá bán (`SO`)** | `sales_lines`, `sales_orders`, `sales_order_price_gaps`, `delivery_order`, `price_list`, `replacement_orders` | `sales_delivery_lines`, `sales_order_lines`, `sales_delivery_orders`, `sales_quotations`, `sales_returns`, `sales_return_requests`, `sales_prices_current`, `sales_delivery_lots`, `sales_delivery_serials`, `sales_delivery_tools`, `sales_quotation_costings` | `ph81`/`ct81`/`ct81tem`/`ct81ccdc` (`HDA`), `ph64`/`ct64` (`SO1`), `ph96`/`ct96`/`ct96lo` (`TO2`), `ph61`/`ct61`/`ct61tg` (`SQ1`), `ph76`/`ct76` (`HDF`), `ph66`/`ct66` (`RQ1`), `dmbanggia`/`dmbanggiact`, `dmkh`, `dmvt`, `dmkho`, `sys_dmtt` |
| **Mua hàng & Giá mua (`PO`)** | — | `purchase_requests`, `purchase_order_lines`, `purchase_receipt_lines`, `supplier_quotations`, `purchase_prices_current`, `planning_pending_po`, `purchase_receipt_requests`, `purchase_returns`, `purchase_return_requests`, `purchase_delivery_schedules` | `ph91`/`ct91` (`PR0`), `ph94`/`ct94`/`ctkhnh` (`PO1`), `ph77`/`ct77` (`PR1`), `phbgncc`/`ctbgncc` (`BG0`), `phycn`/`ctycn` (`YCN`), `ph86`/`ct86` (`PXC`), `ph67`/`ct67` (`RQ2`), `dmgiamuact`, `mfkhsx_po_pending_linhkien`, `mfkhsx_po_nhua_pending` |
| **Kiểm kê và vị trí kho** | — | `warehouse_stocktake_lines`, `warehouse_location_master`, `warehouse_empty_locations` | `phkk` / `ctkk` (KK0), `dmvitri` / `dmkho`, `cdbsp` / `ct70bsp` (vị trí trống hiện tại) |
| **Kho vận, Lô & Pallet (`IN`)** | `inventory_balance`, `inventory_by_warehouse`, `receipt_lines`, `lot_and_master_trace` | `inventory_movements`, `inventory_stock_lots`, `warehouse_transfers`, `warehouse_internal_issues`, `warehouse_internal_receipts`, `warehouse_requests`, `planning_stock_snapshot`, `warehouse_stock_detail_ledger`, `warehouse_pallet_packing`, `planning_machine_and_resin_stock` | `ct70`, `ct70bsp`, `cdvt13`, `dmlo`, `ctlo`, `dmloupdatehsd`, `dmvtqcdg`, `dmqddvt`, `pallet`/`palletct`, `ph85`/`ct85` (`PXB`/`PNF`), `ph84`/`ct84` (`PXA`), `ph74`/`ct74` (`PND`), `phdnv`/`phdxnvl` (`DNV`/`DXV`), `mfkhsx_ton_*` (`max(date0)`) |
| **Kế hoạch, BOM & Trộn (`MF`)** | `product_structure`, `forecast_po` | `production_forecast_demand`, `production_orders`, `bom_materials`, `ecn_and_bom_changes`, `resin_mixing_operations`, `planning_btp_forecast`, `planning_customer_forecast_headers`, `planning_material_leadtime_moq`, `planning_bom_and_alternatives`, `production_order_materials_and_steps` | `mfkhsx_po_fc`, `mfkhsx_po_fc_btp`, `mfdmfc`, `mfkhsx_nhua`, `mfkhsx_linh_kien`, `mfkhsx_bom`/`mfkhsx_bom_nhua_tron`/`mfkhsx_bom_vat_tu_phu`/`mfkhsx_nhua_thay_the`, `phlsx`/`ctlsx`/`ctlsxvt`/`ctlsxqt` (`PD1`), `phlsxtron`/`ctlsxtron` (`PD2`), `phqlt`/`ctqltnvl` (`QLT`), `mfbom*`, `phecn`/`ctecn`/`history_bom_change` |
| **Sản xuất MES (`MES`)** | — | `mes_production_output`, `mes_work_orders`, `mes_oee_daily`, `mes_downtime_lines`, `mes_ng_defects`, `mes_material_usage`, `mes_setup_and_mold_ops`, `mes_operators_output`, `mes_carton_packing`, `mes_shot_rejections`, `mes_scheduling_plan`, `mes_preproduction_prep`, `mes_machine_logs_and_cavity`, `mes_material_ng_and_adjustments` | `mes_oi_confirm`, `mes_scheduling`+`mes_scheduling_output`, `mes_oi_stop_line`/`dmnndungmay`, `mes_oi_ng_confirm`/`dmloi`, `mes_oi_material`/`prepare`/`history`, `mes_oi_setup_may`/`van_hanh_khuon`/`*_pause`, `mes_oi_nv_dung_may` (`sl_th`), `mes_oi_dong_thung`, `mes_oi_bo_shot`, `new_oi_cbsx`, `mes_oi_machine`, `mes_oi_towerlightoff`, `mes_oi_change_cativity`, `mes_oi_ng_materrial`, `mes_oi_add_quantity`, `mes_oi_inbound` |
| **Khuôn, Tem QR & QC (`QC`/`Mold`/`Label`)** | `qc_label_status`, `mold_profile`, `mold_label_stock`, `label_serial_trace` | `qc_iqc_lines`, `qc_pqc_lines`, `qc_inspection_criteria_lines`, `mold_cavity_specs`, `mold_incident_status`, `label_eero_print_logs` | `phiqc`/`ctiqc`, `phpqc`/`ctpqc`, `qcdmchitieu`, `dmhosokhuon`/`dmhosokhuonsp`, `mfkhsx_thongtin_khuon`, `intem_log`, `intemeerolog` (`max_date_span_days: 14`), `data_intem`, `intem_serisp_log`, `mes_oi_dong_thung_eero`, `intem_aristonlog`, `intem_carton_log` (PK lookup) |
| **Kế toán & Công nợ (`GL`)** | — | `gl_account_movements` | `ct00`/`dmtk0`/`dmkh` (mốc khảo sát trước ghi nhận `ct00` đến 06/09/2024 và `cdkh`/`cdtk` trống) |
| **Danh mục vật tư & Tên hàng (`DM-VT`)** | `customer_master`, `employee_master`, `material_customer` _(retired when semantic)_, `packaging_spec` | `material_master` (#63, `public.dmvt`, 46K+ mã, tra tên VN/EN, ĐVT, loại VT, khuôn, model, NVL) | `dmvt`, `dmkh` |
| **Danh mục kho (`DM-Kho`)** | — | `warehouse_master` (#64, `public.dmkho`, 46 kho, tra tên kho VN/EN, cờ NG/QC, quản lý vị trí) | `dmkho` |
| **Danh mục máy & chuyền (`DM-May`)** | — | `machine_master` (#65, `public.mflist_line`, 274 máy/chuyền, tra tên máy VN/EN, nhóm máy `line_group_code3`) | `mflist_line` |
| **Danh mục mã lỗi & nguyên nhân (`DM-Loi`)** | — | `mes_defect_and_reason_catalog` (#66, `UNION ALL` `public.dmloi` 180 mã + `public.dmnndungmay` 176 mã, lọc theo `catalog_type`) | `dmloi`, `dmnndungmay` |

Tổng hợp tài sản hiện hành (đã gỡ toàn bộ nhánh sinh SQL tự do và mã nguồn `htmp-nhanh` lỗi thời):
- **18 manifest** trong [config/erp-reports](file:///home/admin/ai-stack/config/erp-reports) và **20 file SQL** trong [sql/erp-reports](file:///home/admin/ai-stack/sql/erp-reports).
- **65 báo cáo tra cứu (`reports`)** và **69 hợp đồng semantic (`approved`)** trong [erp-agent.json](file:///home/admin/ai-stack/config/erp-agent.json).
- Ở mốc 04/12, các hợp đồng thêm từ audit DB + UI dùng `"scope": "curated_scoped_subquery"` và đã kiểm tra thực thi SQL live `66/66`; các ca đối chiếu UI còn mở giữ `"validation": "pending_ui_validation"`.

## Kiểm kê bộ ca và đối soát nghiệp vụ

```bash
python3 -B scripts/eval_erp_golden.py --suite all --coverage
```

Tính đến 30/11/2026 (sau vòng siết DSL, probe theo bộ lọc đầy đủ, cô lập ngữ cảnh, xếp hạng cấp dữ liệu, kiểm tra đủ chỉ tiêu và mở rộng ma trận nghiệm thu), bộ eval có **127 ca** (`17` golden + `64` random/coverage + `32` holdout + `14` role RBAC). Trong đó **23 ca** dùng SQL tham chiếu theo cùng danh tính ERP (`scoped_sql_reference`) trải trên **21 dataset** ở cả 8 phân hệ (`SO`, `PO`, `IN`, `MF`, `MES`, `QC`, `GL`, `DM`), `10` ca có SQL tham chiếu cũ (`legacy_sql_reference`) và `94` ca đối soát routing/trạng thái. Bộ ca nêu đích đầy đủ **66 / 66 dataset** và **20 / 20 báo cáo**, cùng ma trận **7 / 7 vai trò phòng ban** (`sales`, `purchase`, `warehouse`, `planning`, `production_mes`, `qc_mold`, `finance` — mỗi vai trò có ca hợp lệ và ca cô lập chống rò dữ liệu ngoài quyền).

Kiểm kê dựa vào dataset được khai báo, `expected_report` (với tool dùng chung như `query_allowed_records`) hoặc tool ánh xạ duy nhất đến báo cáo. Ca gọi tool dùng chung hoặc ca ghép nhiều dataset chỉ đóng góp vào độ phủ từng tài sản khi có đích rõ ràng. Giới hạn hiển thị mặc định giữ ở **50 dòng** (`Limits.rows = 50`, báo `partial` kèm `total_rows` và nút xuất file khi bị cắt).

Các lỗ hổng kỹ thuật đã khóa ở backend và kiểm thử đơn vị/dry-run:
- **DSL & Đối soát (Ưu tiên 1–2):** kiểm tra cấu trúc nhóm `any` (`OR`), giữ nguyên nghĩa trước biên dịch SQL và đối chiếu tập dòng theo quyền ở holdout.
- **Khóa vai trò thực thể & Probe theo ngữ cảnh đầy đủ (Ưu tiên 3):** `explicit_code_filters()` trong [semantic_request.py](file:///home/admin/ai-stack/erp_ai/semantic_request.py) chặn gắn nhầm mã có vai trò rõ ràng sang cột khác trước khi gọi DB; `_probe_distinct_filter_values()` trong [agent_backend.py](file:///home/admin/ai-stack/erp_ai/agent_backend.py) dùng chung `compile_filter_clauses()` để giữ toàn bộ bộ lọc nghiệp vụ khác (gồm nhóm `any` OR), không dò chéo cột đã chỉ rõ vai trò và báo mơ hồ để hỏi lại khi khớp từ 2 trường trở lên.
- **Cô lập ngữ cảnh & Chọn cấp dữ liệu (Ưu tiên 4):** `resolve_turn_context()` trong [context_hints.py](file:///home/admin/ai-stack/erp_ai/context_hints.py) cô lập câu hỏi mới không có mã thực thể (`Liệt kê tất cả kho QC hoặc kho NG`) khỏi thực thể/ngày cũ; `grain_cues` trên các Fact `specialized` trong [semantic_retriever.py](file:///home/admin/ai-stack/erp_ai/semantic_retriever.py) ưu tiên đúng cấp dữ liệu (`serial`, `lô`, `vị trí kho`, `chỉ tiêu`, `công đoạn`) khi người dùng hỏi đúng cấp đó.
- **Kiểm tra đủ chỉ tiêu nhiều vế:** `missing_turn_metrics()` trong [semantic_request.py](file:///home/admin/ai-stack/erp_ai/semantic_request.py) và [agent.py](file:///home/admin/ai-stack/erp_ai/agent.py) phát hiện khi câu hỏi đa chỉ tiêu (như ca 3 chỉ số MES có `OEE`) bỏ sót chỉ tiêu để nhắc tra tiếp hoặc hạ trạng thái xuống `partial` thay vì báo `answered`.

**Kết quả đánh giá live ngày 30/11/2026** (đã đồng bộ Qdrant `66` contract, restart `open-webui` `healthy`, chạy `--suite all --live` qua `vLLM` + `3SERP_HTMP_DATA` chỉ đọc):
- Tổng hợp: **115 / 127 ca đạt (`pass_rate: 0.906`)**, `p50_ms: 28,943 ms`, `p95_ms: 63,477 ms`.
- Theo nhóm: `golden` **17/17**, `role` RBAC **14/14**, `random` **60/64**, `holdout` **24/32**.
- Đối soát `scoped_sql_reference`: **16/23 đạt**, `6` trượt (`holdout_sales_delivery_qm4_6017` `50/133` và `holdout_scoped_inventory_movements` `50/53` bị cắt ở trần `50` dòng; `holdout_scoped_purchase_receipt_lines` `0 vs 28`; `holdout_scoped_production_forecast_demand` `2 vs 12`; `holdout_scoped_mes_downtime_lines` `50 vs 13`; `holdout_scoped_mes_ng_defects` `10 vs 14`) và `1` lỗi SQL ở câu tham chiếu (`holdout_scoped_mes_defect_catalog` `reconcile_error:ProgrammingError`). `5` ca trượt khác gồm `2` timeout (`rand_warehouse_transfer_oct2026`, `rand_ct70bsp_oct2026`), `2` `no_progress` trên báo cáo cũ (`rand_legacy_report_forecast_po`, `rand_legacy_report_mold_profile`) và `1` thiếu `purchase_order_lines` (`holdout_q2_abs014b_price_and_po`).
- Còn chờ kiểm chứng UI trình duyệt: đối chiếu màn hình 3SERP trên trình duyệt cho `20` báo cáo + `66` dataset và kiểm thử UI 7 vai trò trên Open WebUI.

## Ma trận nghiệm thu theo nghiệp vụ 3SERP

### Mốc chốt độ phủ trên 3SERP chính ngày 08/12/2026

Đợt chốt này xét thao tác đọc, phân tích và xuất dữ liệu. Đơn vị nghiệm thu là **nghiệp vụ có tiêu chí đầu ra** gồm bộ lọc, kỳ, cấp chi tiết, công thức và tập kết quả. Một nghiệp vụ đạt ở chatbot khi câu hỏi thực tế đi qua Open WebUI và bảng, diễn giải, file được yêu cầu đều khớp nguồn tham chiếu. [Kiểm kê menu chính](evidence/ERP-PRIMARY-MENU-AUDIT/README.md)

| Lớp bằng chứng | Phạm vi đã kiểm kê hoặc kiểm tra |
| --- | --- |
| Menu 3SERP chính | 128 mục trong phạm vi đối chiếu nguồn của phiên khảo sát. Trong đó 16 mục có dấu vết trong nguồn trực tiếp, 65 có cả dấu vết trong và ngoài, 17 chỉ ngoài, 30 chưa có đầu mối theo phương pháp hiện tại. |
| Tài sản chatbot | 69 hợp đồng và 20 báo cáo đều có ca đích và SQL tham chiếu được khai báo trong Golden Eval. Kết quả live toàn bộ tại mốc 08/12 là 156/173 trên bản 68 hợp đồng. |
| Nghiệp vụ có bằng chứng mới | Vị trí kho trống đã khớp toàn bộ mã 3SERP–SQL tại KHOTP00 và KHOTP01. Tồn theo vị trí KHOTP00 kỳ 01–07/12 khớp 9.376/9.376 dòng 3SERP–SQL. QM4 đã khớp Excel 133/133 qua Open WebUI theo câu hỏi và kỳ kiểm thử. |

| Thứ tự kiểm chứng | Điều kiện để chốt nghiệp vụ |
| --- | --- |
| Kho · Vị trí trống, tồn theo vị trí, tuổi lô | Ba nghiệp vụ có mẫu 3SERP–SQL. Tuổi lô khớp 6.709/6.709 dòng với ngày nhập từ hậu tố lô. Còn nhánh ngày từ danh mục, thay giờ chốt và một chênh lệch tồn theo vị trí của kỳ 01–08/12. |
| Bán · Tiến độ giao | Đã khớp 11.363/11.363 khóa dòng lịch, số đặt và số đã giao. SL đóng và SL còn lại chưa chốt cho nhóm đơn đóng. |
| Mua · Tình trạng PO | Đã khớp 118/118 dòng với hai khoảng ngày và đúng biên giờ. Cần mở rộng mẫu đóng đơn, thay lịch, nhận nhiều đợt và trả hàng. |
| Kế hoạch và sản xuất · FCST, BOM, lịch sử BOM | Đối chiếu phiên tính, ngày cần, hiệu lực BOM và thay đổi trước/sau theo phiên bản. |
| MES và QC · Vận hành và kiểm tra | Bổ sung danh mục màn vận hành, rồi đối chiếu ca máy, sản lượng, dừng máy, NG, OEE và mức chi tiết kiểm tra. |
| Kế toán và dashboard | Bổ sung các màn sổ tài khoản, công nợ và công thức từng widget ưu tiên. |

Chưa có mẫu số nghiệp vụ đầy đủ của ERP/MES chính. Các tỷ lệ theo bảng nguồn, menu và ca kiểm thử đo ba phạm vi khác nhau. Cập nhật trạng thái theo từng dòng nghiệp vụ khi có bằng chứng mới.

Hợp đồng `warehouse_empty_locations` đưa báo cáo vị trí kho trống hiện tại vào ERP staging. Bộ kiểm kê tăng lên **69 hợp đồng, 20 báo cáo và 174 ca Golden**. Giới hạn xem trước là 50 dòng. Hợp đồng cho phép Excel tối đa 5.000 dòng với yêu cầu xuất đầy đủ và grant đích danh. Kết quả truy vấn mở rộng phải khớp quyền, bộ lọc, phiên bản hợp đồng, số dòng và phần xem trước. [Đối soát 3SERP và SQL](evidence/ERP-COVERAGE-20261205/README.md#đối-soát-sql-ngày-08122026)

| Ca nghiệm thu vị trí trống qua Open WebUI | Kết quả đối soát SQL |
| --- | --- |
| Đếm hiện tại tại KHOTP00 | Giao diện hiển thị **3.390** vị trí, khớp SQL. |
| Liệt kê 10 mã đầu tại KHOTP01 | Khớp **10/10** mã và thứ tự tăng dần. Giao diện hiển thị 10/1.878 và ghi rõ file chỉ chứa các dòng đang hiển thị. |
| Liệt kê và xuất toàn bộ tại KHOTP00 | Xem trước **50/3.390**. XLSX lấy từ nội dung giao diện tạo có **3.390/3.390 mã**, khớp SQL theo tập mã. |

SQL trước và sau ba lượt kiểm thử khớp số dòng và dấu băm tập mã ở cả hai kho. Open WebUI đã khôi phục cấu hình ban đầu sau khi thu hồi grant tạm và trở về healthy. Qdrant đã upsert **69** hợp đồng. Kiểm thử cục bộ đạt **148/148** unit test, **174/174** Golden dry-run và **13/13** PostgreSQL cô lập.

Sau lượt nghiệm thu, lần mở lại 3SERP cho 3.391 vị trí và lần SQL lấy sau đó cho 3.392. So sánh giữa các mốc này chưa có cùng tập dữ liệu. Kết luận khớp Excel 3.390 dòng dựa trên hai tập SQL ổn định trước và sau chính lượt chatbot.

Tồn theo vị trí đã có tham chiếu kỳ 01–07/12. Hai phiên bản truy vấn toàn kho chạy thử vượt giới hạn thời gian của chatbot. EXPLAIN cho thấy nhánh phát sinh đọc nhiều dòng từ `ct70bsp` trước khi kiểm tra chứng từ `ct70`. Lọc theo một vị trí có phát sinh cho 6 dòng trong khoảng 1,9 giây ở phép thử SQL. Báo cáo tồn theo vị trí chưa được nạp vào chatbot. [Đầu mối MES vận hành](evidence/ERP-PRIMARY-MENU-AUDIT/README.md#đầu-mối-đối-chiếu-mes-vận-hành)

### Danh mục tham chiếu từ môi trường khảo sát trước

Phạm vi là tra cứu, phân tích và xuất dữ liệu ERP/MES qua `htmp-erp-agent-staging`. Danh mục màn hình giữ nguyên **254 mục, 196 mục từng mở** trong [screen-summary.csv](evidence/ERP-MAP-20261107/screen-summary.csv). Mỗi `state` cần được xác định là nghiệp vụ đọc cần hỗ trợ, thao tác cập nhật, mục điều hướng hoặc ngoài phạm vi đã duyệt. Hiện inventory có `SO` 52/63, `PO` 32/38, `IN` 76/85, `MF` 22/28, `MES` 2/2, `QC` 1/1, `GL` 2/3 và nhóm mã module còn lại 9/33 đã mở. Hai mục `MES` ghi nhận đều là màn khai báo, nên cần bổ sung danh mục màn vận hành MES với tài khoản được cấp quyền. Giao diện khảo sát là môi trường test cũ, dùng để xác nhận bộ lọc, cột và nghĩa nghiệp vụ. Số liệu đối soát lấy từ cùng môi trường, thời điểm và phạm vi quyền của lần chạy. [Phạm vi bằng chứng màn hình](evidence/ERP-MAP-20261107/README.md)

| Nghiệp vụ | Màn đã ghi nhận hoặc bằng chứng cần bổ sung | Hợp đồng/báo cáo để đối chiếu | Tiêu chí nghiệp vụ cần chốt |
| --- | --- | --- | --- |
| SO · Đơn bán, giao hàng và phần còn lại | `SO1`, `HDA`, `SOBCTienDoGH`, `DMBangGia` | `sales_order_lines`, `sales_delivery_lines`, `sales_delivery_orders`, `sales_prices_current` | Phân biệt dòng đơn, dòng lịch giao và dòng xuất. Xác minh giao nhiều đợt, đóng đơn, tiền tệ và đơn vị. |
| PO · Giá, đơn mua, nhập và lịch giao | `DMGiaMuaKH`, `PO1`, `PR1`, `POThNhap` | `purchase_prices_current`, `purchase_order_lines`, `purchase_receipt_lines`, `purchase_delivery_schedules` | Nhà cung cấp, ngày hiệu lực giá, ngày chứng từ/nhận hàng, trạng thái PR1 và quyền theo kho/đơn vị. |
| IN · Tồn, phát sinh, điều chuyển và truy xuất | `InBCTonTheoKho`, `InSO1`, `TO1`, `PXB`, `PNF` | `inventory_by_warehouse`, `inventory_movements`, `warehouse_transfers`, `inventory_stock_lots`, `warehouse_stock_detail_ledger` | Giờ chốt tồn, kho đi/đến, lô/vị trí, tồn sổ sách và tồn khả dụng. Kiểm tra danh sách đầy đủ khi vượt 50 dòng. |
| MF · FCST, BOM, lệnh và nhu cầu NVL | `MfBOM`, `MfKHNVL`, `MfTKHSX`. Cần xác định màn và cột tương ứng của snapshot FCST | `production_forecast_demand`, `forecast_po`, `bom_materials`, `production_orders`, `planning_pending_po` | Phiên tính, ngày giao/ngày cần, FC so với PO, BOM hiệu lực và đơn vị thành phẩm/NVL. |
| MES · Sản lượng, OEE, dừng máy và NG | Cần bằng chứng màn vận hành theo máy, ca và kỳ | `mes_production_output`, `mes_oee_daily`, `mes_downtime_lines`, `mes_ng_defects` | Ngày/ca, sự kiện qua ngày hoặc chưa đóng, phút dừng, NG theo mã lỗi, công thức và mẫu số OEE. |
| QC · Khuôn, kiểm tra, lô và tem | Có `DMTaiLieuPPAP` và màn tồn tem. Cần xác nhận riêng màn IQC, PQC và hồ sơ khuôn | `qc_iqc_lines`, `qc_pqc_lines`, `mold_profile`, `qc_label_status`, `label_serial_trace` | Lần kiểm, chỉ tiêu và kết luận, khuôn so với mã hàng biến thể, trạng thái tem/lô và quyền chi tiết. |
| GL · Phát sinh, công nợ và số dư | Có `CNTonKhoDauKy`. Cần kiểm kê thêm màn sổ tài khoản và công nợ | `gl_account_movements` | Xác minh phạm vi kỳ có dữ liệu, phát sinh nợ/có, đầu kỳ, số dư và quyền kế toán. |
| DM · Vật tư, kho, máy và mã lỗi | `DmVatTu`, `DmKho`, `DMKhachHang`, `DMNCC`. Cần xác nhận màn máy và danh mục lỗi | `material_master`, `warehouse_master`, `machine_master`, `mes_defect_and_reason_catalog` | Phân biệt vai trò của mã trùng, trạng thái sử dụng, kho/đơn vị và nhóm danh mục. |

Các tên hợp đồng trong bảng là đích đối chiếu ban đầu. Chốt từng `state` theo quy trình [ERP_CHANGE_CHECKLIST.md](ERP_CHANGE_CHECKLIST.md). Ghi bộ lọc, loại ngày, cấp dữ liệu, khóa dòng, công thức, quyền, liên kết ca test, bằng chứng UI và người duyệt. Đánh dấu nghiệm thu khi Open WebUI trả đúng theo vai trò, dữ liệu khớp phép đối soát độc lập và chủ nghiệp vụ xác nhận. Với mỗi năng lực dùng chung, kiểm tra thêm cách diễn đạt mới, thay thực thể/kỳ, câu nối tiếp và thử ngoài phạm vi quyền. Bộ eval sau cập nhật 04/12/2026 có **171 ca** (`17` golden + `65` random + `75` holdout + `14` role RBAC), gồm SQL đối soát theo quyền (`scoped_sql_reference`) cho **89 ca phủ đủ 66/66 dataset và 20/20 báo cáo** (cộng thêm `10` ca `legacy_sql_reference` và `72` ca `no_sql_reference`). `--coverage` kiểm kê khai báo ca, còn kết quả live/UI mới là bằng chứng thực thi.

### Việc cần làm từ 12 ca live ngày 30/11/2026

| Năng lực | Ca và bằng chứng | Cách xác định nguyên nhân và điều kiện đạt |
| --- | --- | --- |
| Tương đương bộ lọc và cấp tổng hợp | `holdout_scoped_purchase_receipt_lines` 0/28, `holdout_scoped_production_forecast_demand` 2/12, `holdout_scoped_mes_downtime_lines` 50/13, `holdout_scoped_mes_ng_defects` 10/14 | Thu plan và trạng thái tool, so cùng quyền trước khi sửa. Với PR1 rà ngày/trạng thái và nhóm kho+ĐVT. Với ca hỏi FCST, hợp đồng định nghĩa `FC` là dự báo và `PO` là đơn hàng; SQL tham chiếu ban đầu gộp cả hai. Với MES rà ngày/ca, nhóm/mã lỗi và nhân dòng qua bảng danh mục. Đạt khi tập dòng và tổng khớp, kèm biến thể ở nhiều phân hệ. |
| Lấy danh sách đầy đủ | `holdout_sales_delivery_qm4_6017` 50/133, `holdout_scoped_inventory_movements` 50/53 | Giữ 50 dòng trong chat. Lấy đủ qua truy vấn backend giữ nguyên quyền, bộ lọc và thứ tự ổn định. Đối soát số dòng, khóa và giá trị xuất. Export hiện tại lấy các dòng đã trả về. |
| Đủ vế truy vấn và ghép đúng nghiệp vụ | `holdout_q2_abs014b_price_and_po` thiếu `purchase_order_lines`. Dùng thêm câu MES nhiều chỉ tiêu làm hồi quy | Lập danh sách các vế cần trả lời. Trả các bảng độc lập nếu chỉ tiêu không cần ghép. Khi cần ghép, chốt khóa, cardinality, cấp dữ liệu, mốc thời gian và đơn vị cho quan hệ tại backend. Catalog hiện suy ra ứng viên từ chiều chung và compiler nối theo một khóa. Kiểm chứng với dữ liệu có nhiều dòng mỗi khóa ở cả hai phía và quyền khác nhau. |
| Hoàn tất tra cứu báo cáo | `rand_legacy_report_forecast_po`, `rand_legacy_report_mold_profile` trả `no_progress` | Ghi vòng gọi, tham số được chuẩn hóa và mã lỗi. Kiểm tra đường tìm/tra cứu báo cáo chung và khóa nhận diện báo cáo. Đạt khi ca trả đúng báo cáo, nêu thiếu tham số cụ thể hoặc báo ngoài quyền rõ ràng. |
| Thời gian xử lý | `rand_warehouse_transfer_oct2026`, `rand_ct70bsp_oct2026` timeout | Tách thời gian Qwen, số lượt gọi tool và thời gian truy vấn. Kiểm tra cùng nhóm chứng từ ở kỳ hẹp/rộng, quyền kho khác nhau và đối soát kết quả trước khi chốt tối ưu. |
| SQL tham chiếu và độ tin cậy bộ chấm | `holdout_scoped_mes_defect_catalog` báo `ProgrammingError` | Đã sửa dùng một tham số ERP có tên ở mọi nhánh SQL tham chiếu, đồng thời xác minh ID báo cáo khi chấm kết quả tool dùng chung. Chờ chạy live để xác nhận kết quả danh mục. |

Thứ tự thực hiện là đối soát bộ lọc và cấp dữ liệu, kiểm tra ghép và đủ vế, kiểm tra danh sách đầy đủ, rồi kiểm tra tra cứu và thời gian xử lý. Chỉ sửa hợp đồng khi đã xác minh khác biệt qua màn hình và SQL. Soát điều kiện dòng dữ liệu với chủ nghiệp vụ ở các Fact có SQL chỉ kiểm tra `userinfo.user_id`, ví dụ forecast, dừng máy và NG. Việc có quyền gọi dataset và việc được xem từng dòng đều cần bằng chứng. Cùng một cơ chế cần qua biến thể độc lập trước khi đánh dấu đạt.

### Đối soát live 5 ca ngày 03/12/2026

Chạy `qwen2.5-14b` và backend `htmp-erp-agent-staging` trong container Open WebUI ở mã nguồn `e18288e`, với bản eval cục bộ đã sửa tham số SQL tham chiếu. Qdrant báo 66 điểm. Kiểm tra trực tiếp thấy danh tính eval có `is_super = 1`. Lần chạy Qwen ghi dataset, chiều nhóm, chỉ tiêu, bộ lọc hiệu lực và số dòng. Lượt đối chứng gửi plan xác định qua cùng backend rồi so đầy đủ khóa nhóm và giá trị với SQL độc lập, trong một giao dịch PostgreSQL `REPEATABLE READ, READ ONLY` với cùng danh tính ERP. Hai lượt dùng snapshot riêng.

| Ca | Kết quả Qwen và bộ chấm live | Kết quả đối chứng và kết luận |
| --- | --- | --- |
| `holdout_scoped_purchase_receipt_lines` | `0/28`. Có chiều kho và ĐVT đúng, nhưng plan thêm `material = …` dù câu không nêu vật tư. Khoảng ngày 01–31/10 đúng. | Bỏ điều kiện vật tư ngoài yêu cầu, giữ nhóm `warehouse`, `unit` và chỉ tiêu `quantity`. Khớp `28/28`. Sai lệch được tái hiện ở bộ lọc của plan. |
| `holdout_scoped_production_forecast_demand` | Bộ chấm báo trượt `2/13`, `missing=11`, `extra=0`. Plan lọc `demand_type = FC` trong tháng 12 và nhóm theo loại nhu cầu, ĐVT. | `FC` khớp `2/2`. `FC` + `PO` khớp `13/13`. SQL tham chiếu rộng hơn câu hỏi chỉ yêu cầu FCST. |
| `holdout_scoped_mes_downtime_lines` | Plan dùng `reason_group` và thêm `reason_name`, đặt `limit=10`. Tool trả `partial`, `10/130` tổ hợp. SQL tham chiếu có 13 nhóm. | Plan chỉ nhóm `reason_group` khớp `13/13`. Rà cục bộ cho thấy bộ kiểm tra plan hiện chưa nhận ra cụm “theo nhóm nguyên nhân dừng máy” để chặn chiều nhóm thừa. |
| `holdout_scoped_mes_ng_defects` | `14/14`, khớp đủ số lượng NG theo mã lỗi. Plan lọc đúng máy `DUC-0065` và tháng 10, `limit=50`. | Plan xác định cũng khớp `14/14`. Lần này đạt, còn lần 30/11 chỉ trả 10 dòng. Một lượt đạt chưa xác nhận tính ổn định. |
| `holdout_scoped_mes_defect_catalog` | `2/2`, khớp số đếm theo hai loại danh mục. SQL tham chiếu chạy thành công sau khi sửa tham số. | Plan xác định cũng khớp `2/2`. Lỗi chấm SQL của lần 30/11 đã được xác nhận là đã xử lý. |

Theo tiêu chí của lần chạy đó, Qwen đạt **2/5**, p50 **44,9 giây**, p95 **66,6 giây**. Đối chứng plan xác định khớp SQL **5/5**, cộng thêm biến thể forecast chỉ `FC` khớp `2/2`. Ưu tiên kiểm tra nguồn gốc các điều kiện thu hẹp và bảo toàn cấp nhóm được hỏi trước khi truy vấn, kèm ca hồi quy khác miền. Giữ trạng thái `partial` khi thiếu dòng. Đợt này không thay đổi hợp đồng hoặc runtime.

Tunnel CDP 3SERP tại `127.0.0.1:19223` từ chối kết nối. Bằng chứng của đợt này là kết quả agent và dữ liệu SQL live với quyền eval. Kiểm chứng màn 3SERP, câu trả lời trên trình duyệt Open WebUI và các vai trò phòng ban vẫn đang mở.

### Kiểm chứng sau khi sửa kiểm tra plan ngày 03/12/2026

- Kiểm tra mã lọc dạng định danh trước khi truy vấn. Mã cần có căn cứ từ câu hỏi, thực thể của chủ đề đang tiếp nối hoặc bí danh trong hợp đồng. Mã loại chứng từ trong tên hợp đồng cần có vai trò dữ liệu rõ ràng nếu được dùng như giá trị lọc. Giữ nguyên cấu trúc điều kiện `OR`; khi phát hiện mã thiếu căn cứ, trả lỗi để model lập lại plan. [Kiểm tra yêu cầu semantic](../erp_ai/semantic_request.py)
- Khai báo cách gọi “nhóm nguyên nhân dừng máy” và “nhóm lý do dừng máy” trong `field_catalog`. Với tổng hợp theo nhóm đã nhận diện và không có yêu cầu giới hạn, dùng trần 50 dòng hiện có và giữ trạng thái `partial` khi còn dữ liệu. [Danh mục semantic](../config/erp-semantic-model.json) · [Agent](../erp_ai/agent.py)
- Sau restart Open WebUI, lượt chạy 5 ca đạt **4/5**, so với **2/5** trước sửa. PR1 khớp **28/28** nhóm kho và ĐVT sau khi bộ kiểm tra từ chối mã vật tư thừa. Dừng máy khớp **13/13** nhóm nguyên nhân. NG và danh mục mã lỗi lần lượt khớp **14/14** và **2/2**. Forecast trả hai nhóm `FC`, còn SQL tham chiếu lúc đó tính thêm 11 nhóm `PO`.
- Hồi quy live ở hai phân hệ khác đều khớp SQL. Tổng số lượng đơn bán theo loại tiền và ĐVT khớp **6/6** nhóm. Tra cứu vật tư với mã tường minh khớp **1/1** dòng.
- Sửa SQL tham chiếu của ca hỏi FCST theo định nghĩa `FC` trong hợp đồng và chạy lại riêng ca này trên DB chỉ đọc. Hai nhóm và toàn bộ giá trị đều khớp **2/2**. Cả 5 ca đã có kết quả đạt sau hai lượt chạy. [Ca holdout FCST](../scripts/eval_erp_golden.py)
- **126/126** unit test, **127/127** dry-run, **13/13** test PostgreSQL cô lập và kiểm tra 7 cấu hình vai trò đạt. Tài liệu đầu vào Qdrant giống nhau trước và sau khi bổ sung bí danh. Đối soát live chạy tại tầng agent với quyền eval, phần nghiệm thu trình duyệt vẫn mở.

### Kiểm tra điều kiện nghiệm thu quyền và lấy đủ danh sách ngày 03/12/2026

`HTMP_AGENT_GRANTS` đang rỗng trong container Open WebUI, và biến ánh xạ ERP đời cũ cũng không có mục. Runtime chọn danh tính dùng chung, đã xác minh bằng truy vấn chỉ đọc là có `is_super = 1`. Vì vậy chưa thể nghiệm thu quyền theo tài khoản đăng nhập. Bộ 14 ca phòng ban cài grant tổng hợp cho agent và dùng danh tính ERP eval chung để kiểm tra danh sách dataset/tool được phép. Các ca đó chưa chứng minh phạm vi dòng kho hoặc đơn vị của tài khoản thật.

Lệnh `python3 -B scripts/generate_erp_grants.py --check-runtime` đọc biến cấu hình trong tiến trình đang kiểm tra, chỉ in trạng thái và số lượng, trả exit code 1 với cấu hình rỗng, wildcard hoặc grant sai. Ở lần chạy 03/12, container báo `blocked / shared_fallback_active`. Để kiểm chứng per-user cần bảng ánh xạ đã duyệt từ tài khoản Open WebUI sang danh tính ERP và vai trò thực tế, rồi thử truy vấn được phép và ngoài quyền qua từng tài khoản. Tunnel chưa kết nối ở lượt 03/12. Các lượt 08/12 đã dùng tunnel mở lại. [Lệnh kiểm tra cấu hình quyền](../scripts/generate_erp_grants.py)

Hai danh sách lớn được kiểm tra cùng snapshot PostgreSQL chỉ đọc, với cùng danh tính eval, bộ lọc, chiều nhóm và thứ tự. Bộ thực thi truy vấn cho phép thử cap 200 trong tiến trình kiểm thử riêng. Kết quả đối chiếu cả khóa nhóm và giá trị.

| Ca | Xem trước | Truy vấn kiểm chứng | Kết luận |
| --- | --- | --- | --- |
| Phiếu xuất kho QM4-6017 | 50/133, `partial` | 133/133 | Khớp toàn bộ nhóm dòng và số lượng. 50 dòng xem trước khớp phần đầu của truy vấn đủ. |
| Tổng hợp phát sinh kho | 50/53, `partial` | 53/53 | Khớp toàn bộ nhóm chứng từ + ĐVT và lượng nhập/xuất. 50 dòng xem trước khớp phần đầu của truy vấn đủ. |

Đã thêm xuất Excel đủ dòng khi người dùng yêu cầu rõ, với một bảng từ một plan semantic đã xác minh và ánh xạ người dùng ERP riêng. Hệ thống chạy lại cùng plan và cùng quyền, kiểm tra số dòng cùng phần xem trước trước khi tạo file, hỗ trợ tối đa 200 dòng. Bảng chat, Word và PDF dùng phần xem trước. File Excel ở tiến trình eval biệt lập khớp toàn bộ **133/133** và **53/53** dòng với SQL. Ở lượt 03/12, cấu hình tài khoản dùng chung chưa bật xuất mở rộng. Mốc nghiệm thu với grant tạm ngày 08/12 nằm ở phần trạng thái hiện hành.

Lượt kiểm tra agent ban đầu đạt **11/14**. Cả 7 cặp dataset ngoài quyền đều bị compiler từ chối trước SQL khi ép gọi trực tiếp với grant phòng ban. Bộ chấm hội thoại còn cho đạt ở ca chuyển sang dataset khác trong quyền, nên kết quả này chỉ chứng minh ngăn truy cập dataset cấm, chưa chứng minh lời từ chối rõ ràng. Hai ca SO1 và PR1 trượt vì model dùng mã loại chứng từ làm giá trị lọc. Đã chuẩn hóa trường hợp mã loại chứng từ được định nghĩa trong hợp đồng và chỉ xuất hiện dưới dạng nhãn trong ngoặc sau tên chứng từ. Mọi bộ lọc `OR` và mã được nêu lại tường minh vẫn được giữ để kiểm tra. Ca QC còn lại có câu test ghi PQC ở đối tượng và IQC ở nhóm kết quả; đã sửa câu chấm về PQC nhất quán.

Sau restart Open WebUI, cả **3/3** ca trên đều đạt khi chạy lại. SQL chỉ đọc xác nhận SO1 có 6 nhóm, PR1 có 28 nhóm và PQC không có dòng ở kỳ kiểm tra. Bộ unit đạt **129/129** và dry-run đạt **127/127**. Kết quả 11/14 trước sửa và 3/3 chạy lại được ghi theo từng lượt; chưa chạy lại đủ 14 ca ở cùng bản sau sửa.

### Đánh giá toàn bộ 127 ca live và khắc phục đa vế ngày 03/12/2026

Sau khi bổ sung bộ định danh `document_key_filters` + `latest_lookup_filters` và gợi ý bỏ ngày đoán mặc định khi tra giao dịch gần nhất không nêu ngày, gỡ giới hạn `limit` ép trên vế phụ `query_semantic_join`, nối các mã đã xác minh qua tool lượt trước vào `context_codes` (`agent.py`), bổ sung `next_step_note` khi `missing_turn_metrics()` còn thiếu chỉ tiêu, ánh xạ tên cột SQL thô sang trường chuẩn khi báo lỗi trường (`agent_backend.py`), gắn `material_role` (`product` / `component`) trên 19 Fact (`semantic_catalog.py`), thêm `cross_module_guard` (`context_hints.py`) và bổ sung `scoped_sql_reference` cho 2 ca JOIN MES (`holdout_join_downtime_and_oee_oct2026`, `holdout_3way_join_machine_stop_output_oee_oct2026`):

- **Kiểm thử cục bộ & PostgreSQL cô lập:** **134/134** unit test, `generate_erp_grants.py --check` (**7** role với **66** dataset và **20** báo cáo), **127/127 (`1.0`)** dry-run (`p50=32ms`, `p95=36ms`), và **13/13** test PostgreSQL cô lập đều đạt.
- **Đánh giá live toàn bộ (`--suite all --live`, đã restart `open-webui` `healthy`):** đạt **123/127 (`pass_rate: 0.969`)**, `p50_ms: 25,875 ms`, `p95_ms: 70,608 ms`:
  - Theo suite: `random` **64/64 (`100%`)**, `roles` **14/14 (`100%`)**, `holdout` **30/32**, `golden` **15/17**.
  - Đối soát SQL live: `legacy_sql_reference` **10/10** đạt; `scoped_sql_reference` **23/25** đạt (bao gồm cả `holdout_join_downtime_and_oee_oct2026`, `holdout_3way_join_machine_stop_output_oee_oct2026`, `holdout_sales_delivery_paraphrase_doc` và `holdout_scoped_inventory_stock_lots`).
  - `4` ca chưa đạt ở lượt `--suite all --live`: `2` ca `scoped_sql_reference` bị cắt ở ngưỡng hiển thị `50` dòng (`holdout_sales_delivery_qm4_6017` `50/133`, `holdout_scoped_inventory_movements` `50/53`) và `2` ca dao động mô hình ở `golden` (`bom_qc7` trả `no_progress` và `mold_fcst_k425` trả `insufficient_evidence` sau `1` lỗi tham số — cả hai đều đã đạt ở lượt kiểm tra riêng trước đó trên cùng cơ chế).
- **Phần còn mở:** ánh xạ `HTMP_AGENT_GRANTS` theo tài khoản Open WebUI thật (hiện vẫn ở chế độ fallback dùng chung `is_super = 1`), đối chiếu màn hình 3SERP trên trình duyệt (CDP chưa mở) và mở rộng `scoped_sql_reference` cho phần còn lại trong 42/66 semantic dataset.

### Đối soát 20/20 báo cáo tra cứu và bảo vệ liên phân hệ ngày 04/12/2026

Sau khi ưu tiên nhóm dataset lõi vào `recommended_datasets` và bổ sung `_missing_cross_module_evidence()` / `_incomplete_evidence_outcome()` (`agent.py`, `context_hints.py`), thêm `next_step_note` cho `product_structure` và `packaging_spec` (`erp-agent.json`), và mở rộng `scoped_sql_reference` lên **20/20 báo cáo** (13 báo cáo active + 7 báo cáo legacy gồm ca mới `rand_legacy_report_sales_orders`) cùng `mold_cavity_qc7`, `rand_bom_reverse_lookup` và ca bảo vệ liên phân hệ `holdout_cross_module_delay_risk_po` (`129` ca):

- **Kiểm thử cục bộ & PostgreSQL cô lập:** **135/135** unit test, `generate_erp_grants.py --check` (**7** role với **66** dataset và **20** báo cáo), **129/129 (`1.0`)** dry-run (`p50=32ms`, `p95=35ms`), và **13/13** test PostgreSQL cô lập đều đạt.
- **Đánh giá live toàn bộ (`--suite all --live`, sau restart `open-webui` `healthy`):** đạt **123/129 (`pass_rate: 0.953`)**, `p50_ms: 23,046 ms`, `p95_ms: 75,863 ms`:
  - Theo suite: `roles` **14/14 (`100%`)**, `random` **64/65**, `golden` **16/17**, `holdout` **29/33**.
  - Đối soát SQL live: `scoped_sql_reference` **45/47** đạt — toàn bộ **20/20** báo cáo tra cứu và toàn bộ các ca semantic không bị cắt 50 dòng đều khớp SQL; `2` ca `scoped_sql_reference` chưa đạt là 2 ca bị cắt ở ngưỡng `50` dòng (`holdout_sales_delivery_qm4_6017` `50/133`, `holdout_scoped_inventory_movements` `50/53`); `legacy_sql_reference` **9/10** đạt.
  - `4` ca trượt ngoài ngưỡng 50 dòng: `holdout_q1_canon_so1_oct2026` (`empty` trên `sales_order_lines`), `mold_fcst_k425` (chỉ gọi `production_forecast_demand`, thiếu `mold_cavity_specs` sau 4 `tool_errors`), `rand_to2_delivery_lots_nov2026` (rơi về `sales_delivery_orders` sau 3 `tool_errors`), `holdout_3serp_quotation_costings` (`timeout` 120s sau 6 `tool_errors`). Ca mới `holdout_cross_module_delay_risk_po` đạt `insufficient_evidence` (chặn kết luận khi thiếu đối chiếu BOM/tồn/PO).

### Phủ SQL đối soát 66/66 dataset, siết entity/filter guard & ổn định live ngày 04/12/2026 (đợt 2)

Sau khi chuẩn hóa tách thực thể `entities.py` (`ma_kh` / `ma_vt`), bổ sung kiểm tra đủ thực thể khuôn/máy `_missing_entity_datasets()` và `empty_retry_nudged` (`agent.py`), chặn mã placeholder / giá trị enum tự đoán / từ khóa chứng từ trong `semantic_request.py`, hỗ trợ `op='in'` khi probe + giữ dataset `specialized` đã khớp cue + gợi ý dataset không bắt buộc ngày phù hợp (`agent_backend.py`), bổ sung `runner_weight` / `location` + nhãn `"Số dòng"`, gợi ý xuất Excel >50 dòng trong UI (`rich_ui.py`), kiểm chứng xuất Excel live đủ dòng (`133/133` QM4-6017 và `53/53` phát sinh kho), và bổ sung **42 ca `holdout_scoped_*`** vào [`eval_erp_golden.py`](file:///home/admin/ai-stack/scripts/eval_erp_golden.py):

- **Kiểm thử cục bộ & PostgreSQL live EXPLAIN:** **137/137** unit test, `generate_erp_grants.py --check`, **171/171 (`1.0`)** `--dry-run` (`p50=34ms`, `p95=36ms`), **13/13** sandbox PostgreSQL 15 và **66/66** `PG EXPLAIN` đều đạt.
- **Đánh giá live toàn bộ (`--suite all --live`, sau Qdrant sync 66 contract + restart `open-webui` `healthy`):** đạt **166/171 (`pass_rate: 0.971`)**, `p50_ms: 25,708 ms`, `p95_ms: 70,931 ms`:
  - Theo suite: `golden` **17/17 (`100%`)**, `roles` **14/14 (`100%`)**, `holdout` **72/75 (`96.0%`)**, `random` **63/65 (`96.9%`)**.
  - Đối soát SQL live: `legacy_sql_reference` **10/10 (`100%`)**; `scoped_sql_reference` **86/89 (`96.6%`)** — chỉ còn 2 ca vượt trần xem trước 50 dòng (`holdout_sales_delivery_qm4_6017` `50/133`, `holdout_scoped_inventory_movements` `50/53`, cả hai đều đã kiểm chứng xuất Excel đủ `133/133` và `53/53`) và `1` timeout thoáng qua 15,97s ở `holdout_scoped_mes_production_output` (`tools=[]`, đã đạt `4/4` ở lượt trước). Hai ca random trượt còn lại là `rand_bg0_supplier_quotes_oct2026` (timeout ở `purchase_order_lines`) và `rand_sales_return_requests_oct2026` (`insufficient_evidence`).

## Kiến trúc và kiểm thử

Xem [kiến trúc ERP](erp.md) để tra pipeline, ngữ cảnh, trạng thái và xuất file. Các lệnh đồng bộ, kiểm thử và triển khai nằm trong [checklist thay đổi ERP](ERP_CHANGE_CHECKLIST.md#4-kiểm-thử-trước-triển-khai).
/
