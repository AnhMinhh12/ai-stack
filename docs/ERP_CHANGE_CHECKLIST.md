# Checklist thay đổi nghiệp vụ ERP

> Cập nhật 08/12/2026.

## Chỉ dẫn thực hiện

Khi xử lý thay đổi ERP, không chỉ sửa để câu hỏi hiện tại trả lời đúng. Phải rà soát và đồng bộ toàn bộ chuỗi: **đối chiếu màn hình 3SERP thật → hợp đồng dữ liệu → truy vấn & quyền → hiển thị Rich UI → kiểm thử & Golden Eval → tài liệu → triển khai (`bootstrap` + `restart open-webui`) → đối chiếu UI**.

Không kết luận hoàn tất nếu mới sửa file trên đĩa hoặc mới qua test mock mà chưa nạp lại vào runtime `open-webui`.

### Ghi mốc thay đổi

Trước khi báo hoàn tất, ghi ngày thực hiện và trạng thái vào [nhật ký dự án](PLAN.md) theo [AGENTS.md](../AGENTS.md). Dẫn từ tài liệu hiện hành tới bằng chứng chi tiết. Với thay đổi đã nạp staging, ghi runtime đã kiểm và phạm vi nghiệm thu. Ghi kết quả fixture, backend live, Open WebUI và 3SERP theo đúng lớp đã kiểm.

### Chống chắp vá

1. Tìm điểm sai đầu tiên từ hiểu yêu cầu, chọn nguồn, lập plan, truy vấn đến hiển thị hoặc xuất file. Ghi quy tắc nghiệp vụ bị vi phạm và những yêu cầu khác đi qua cùng cơ chế.
2. Rà hợp đồng và các luồng đang dùng cơ chế đó. Đặt công thức, bộ lọc, cấp dữ liệu và quyền trong hợp đồng hoặc SQL báo cáo đã đối chiếu 3SERP. Đặt lỗi lập plan, JOIN, giữ phạm vi và tính đầy đủ ở cơ chế dùng chung tương ứng. Tránh nhánh theo câu chữ, mã mẫu, kỳ mẫu hoặc tên dataset trong tầng dùng chung.
3. Chọn hồi quy theo nguyên nhân gồm ca gốc, một biến thể thay điều kiện nghiệp vụ và một luồng khác dùng cùng cơ chế nếu có. Ví dụ, lỗi Top N khi ghép chỉ tiêu cần kiểm tập khóa và thứ tự trước và sau JOIN, với số lượng Top N hoặc kỳ khác. Đối chiếu từng chỉ tiêu đã xác nhận công thức.
4. Khi báo kết quả, nêu nguyên nhân, tầng đã sửa, các luồng bị ảnh hưởng và bằng chứng cho từng phạm vi. Nếu chỉ đủ căn cứ cho một nghiệp vụ cụ thể, ghi rõ phạm vi đó và phần còn thiếu bằng chứng.

## 1. Xác nhận yêu cầu nghiệp vụ & đối chiếu màn 3SERP thật

- Ghi lại câu hỏi thực tế của người dùng và các cách diễn đạt tương đương.
- **Mở màn hình 3SERP thật** (hoặc chụp bảng + đối chiếu SQL DB chỉ đọc) trước khi viết/sửa hợp đồng; không suy đoán cột chỉ từ tên gọi:
  - Kiểm tra đầy đủ các cột ngày trên cả **header** và **lưới chi tiết** (ví dụ `ph91.ngay_ct` là *Ngày lập* còn `ct91.ngay_yc` là *Ngày nhận hàng \**).
  - Kiểm tra cách ghi mã biến thể so với mã gốc (ví dụ `dmhosokhuonsp` dùng `425-00107-2`, còn `mfkhsx_po_fc` dùng mã gốc `425-00107`).
  - Kiểm tra định dạng giá trị thật trong DB (`'0'`/`'1'` vs boolean, trạng thái chứng từ hủy/nháp `14`/`15`, tiểu khoản/đơn vị tính).

## 2. Xác định nguồn, hạt dữ liệu và quyền

- Ghi rõ bảng header, bảng detail, khóa nối và hạt dữ liệu (dòng chứng từ, chứng từ, ngày, máy, vật tư).
- Kiểm tra điều kiện phân quyền `userinfo.is_super`, `userinfo.ds_branchs` và `userinfo.ds_stocks` ngay trong SQL tham số hóa hoặc `curated_scoped_subquery`.
- Phân biệt rõ **trạng thái rỗng (`empty`)**, **số `0`**, **thiếu giá trị (`missing` / `NULL`)**, **cắt dòng (`partial` + `total_rows`)** và **lỗi (`error`)**.
- Với DSL semantic, các phần tử trong `filters` ghép bằng AND. Dùng `in` cho nhiều giá trị cùng trường hoặc `{"any": [...]}` cho 2–8 điều kiện HOẶC đơn trên trường văn bản. Kiểm thử cả nhóm không hợp lệ và xác nhận nhóm đó bị từ chối trước khi truy vấn.
- Có thể khai báo `named_filters` trên Fact để ánh xạ cụm nghiệp vụ sang điều kiện đã duyệt. Backend chỉ dựng nhóm HOẶC khi khớp toàn bộ câu liệt kê đơn giản. Kiểm thử cách diễn đạt khác và câu có phạm vi bổ sung để phát hiện ánh xạ nhầm.
- Khi bổ sung tên nghiệp vụ cho trường dùng chung, khai báo `request_aliases` trong `field_catalog`. Agent đối chiếu chiều nhóm, chỉ tiêu nhận diện rõ, kỳ tháng và mã ghi kèm nhãn trước khi gọi DB. Kiểm thử plan sai bị từ chối và plan đã sửa vẫn chạy được ở nhiều phân hệ.
- Nếu câu hỏi đòi hỏi phép tính tổng hợp/ước lượng liên phân hệ mà chưa có công thức backend, **không để LLM tự chia nhẩm từ các dòng mẫu**; hoặc bổ sung công thức xác định ở backend, hoặc chỉ trả các bảng số liệu đã xác minh.

## 3. Cập nhật artifact đúng chỗ (không vá đặc thù theo dataset)

- Hợp đồng semantic và từ điển trường khai báo trong [erp-semantic-model.json](../config/erp-semantic-model.json). Dùng cấu hình Fact, Entity và các thuộc tính dùng chung cho cấp nhóm, chỉ tiêu, kỳ và bộ lọc. Sau đó đồng bộ sang `semantic_contracts` trong `erp-agent.json` bằng `sync_model_to_agent_config()`.
- Báo cáo tra cứu khai báo trong `reports` của [erp-agent.json](../config/erp-agent.json). Dùng `param_schema`, `max_date_span_days`, `presentation` và metadata hiện có để `ReportBackend` tạo tool và kiểm tra tham số. Dùng `require_cue_match` khi cần cụm nhận diện nghiệp vụ rõ ràng để đề xuất báo cáo.
- `sql/erp-reports/<report>.sql` & `config/erp-reports/<report>.json` (nếu thêm/sửa báo cáo tra cứu).
- `erp_ai/presentation.py` / `erp_ai/rich_ui.py` (chỉ chỉnh khi đổi layout Rich UI hoặc từ điển chung `SEMANTIC_FIELD_META` / `LOOKUP_FIELD_META`).
- `functions/htmp_erp_agent_pipe.py` & `config/htmp-erp-agent-profile.json` (khi thay đổi đường gọi Pipe hoặc cấu hình profile).
- `tests/` & `scripts/eval_erp_golden.py`: thêm unit test cho quy tắc chuẩn hóa/quyền/hiển thị và thêm ca đối soát SQL thật vào bộ Golden Eval.
- Tài liệu: cập nhật [AGENTS.md](../AGENTS.md), [ERP_MES_COVERAGE.md](ERP_MES_COVERAGE.md), [PROJECT_MAP.md](PROJECT_MAP.md) và [PLAN.md](PLAN.md) khi thay đổi phạm vi/quy tắc.

Không nhồi thêm luật đặc thù câu chat đơn lẻ vào `SYSTEM` prompt để bù cho giới hạn suy luận đa bước của `qwen2.5-14b`.

## 4. Kiểm thử trước triển khai

Chạy từ `/home/admin/ai-stack`:

```bash
python3 -B -m unittest tests.test_erp_agent tests.test_erp_semantic_query tests.test_erp_semantic_retrieval tests.test_erp_export tests.test_erp_incident_changes tests.test_erp_golden_pipeline tests.test_openwebui_speed_selector_patch tests.test_erp_canonical_architecture
python3 scripts/generate_erp_grants.py --check
python3 -B scripts/eval_erp_golden.py --suite all --dry-run --min-pass-rate 1.0
bash scripts/test_erp_agent_postgres.sh
```

Khi cập nhật danh mục dataset/contract, đồng bộ `config/erp-semantic-model.json` sang `config/erp-agent.json` và upsert vào chỉ mục Qdrant `htmp_erp_semantic_catalog` (cũng copy script vào `/tmp/` vì `scripts/` không bind-mount):

```bash
docker cp scripts/sync_semantic_qdrant.py open-webui:/tmp/sync_semantic_qdrant.py
docker exec -e HTMP_AGENT_ROOT=/app/backend open-webui python3 -B /tmp/sync_semantic_qdrant.py
docker exec open-webui rm -f /tmp/sync_semantic_qdrant.py
```

Thêm `--recreate` khi cần tạo lại collection hoặc loại điểm của hợp đồng đã bỏ.

Khi được phép kiểm tra live trên vLLM + ERP DB chỉ đọc:

```bash
docker cp scripts/eval_erp_golden.py open-webui:/tmp/eval_erp_golden.py
docker cp scripts/generate_erp_grants.py open-webui:/tmp/generate_erp_grants.py
docker exec open-webui env HTMP_AGENT_ROOT=/app/backend python3 -B /tmp/eval_erp_golden.py --suite all --live --model-url http://vllm:8000/v1/
docker exec open-webui rm -f /tmp/eval_erp_golden.py /tmp/generate_erp_grants.py
```

## 5. Triển khai lên Open WebUI & bắt buộc restart khi đổi code Python/config

- Nếu sửa `functions/htmp_erp_agent_pipe.py` hoặc `config/htmp-erp-agent-profile.json`: chạy `scripts/openwebui_bootstrap_runtime.py` để upsert vào `/app/backend/data/webui.db` và chạy lại với `--check` (`bootstrap check: PASS`).
- **Nếu sửa bất kỳ file nào trong `erp_ai/`, `config/` hoặc `backend-patches/`:** các thư mục này được bind-mount chỉ đọc vào `open-webui`, tiến trình `uvicorn` đang chạy **không tự nạp lại** module đã import. **Bắt buộc chạy `docker compose restart open-webui`** và đợi `/health` trả OK trước khi báo hoàn tất hoặc kiểm tra trên trình duyệt.

## 6. Đối chiếu với ERP UI

So sánh cùng điều kiện trên màn 3SERP:
- cùng khoảng ngày và **cùng loại ngày** (ngày chứng từ vs ngày nhận hàng/giao hàng);
- cùng mã hàng, đối tượng, kho, ĐVCS, trạng thái chứng từ và đơn vị tính;
- cùng quyền người dùng.

Với Golden Eval đối soát danh sách, kiểm tra đủ khóa dòng theo cấp dữ liệu yêu cầu và các số lượng cần đối chiếu. Ca danh sách đầy đủ phải phát hiện dòng sai, thiếu, thừa và kết quả bị cắt.

Với yêu cầu Excel toàn bộ, kiểm tập mã và số dòng thực tế trong workbook. Bảng xem trước tối đa 50 dòng. Trần Excel mở rộng thông thường là 200 dòng. Hợp đồng vị trí trống cho phép tới 5.000 dòng với yêu cầu xuất đầy đủ và grant đích danh. Ghi rõ kỳ, danh tính, bộ lọc và kết quả khôi phục grant dùng thử.

Với báo cáo nạp chậm, ghi thời điểm phản hồi dữ liệu và tổng số sau khi lưới nạp xong. Đối chiếu bằng cùng kho, ngày, mẫu báo cáo và cấp dữ liệu. Nếu chỉ khớp tổng số, ghi rõ các dòng chi tiết còn chờ kiểm.

## 7. Mẫu báo cáo hoàn tất

```text
Nghiệp vụ: <tên nghiệp vụ>
Nguồn: <header/detail, khóa nối và trường ngày>
Phạm vi: <thời gian, trạng thái, quyền>
Files đã cập nhật: <danh sách>
Tests & Eval: <unittest + eval_erp_golden --dry-run/--live>
Open WebUI sync/restart: <bootstrap check + restart open-webui health>
UI comparison: PASS/FAIL — <case cụ thể>
Việc còn thiếu: <không có hoặc danh sách>
```
