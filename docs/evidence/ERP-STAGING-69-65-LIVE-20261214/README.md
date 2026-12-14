# Đánh giá live toàn bộ 219 ca trên bản 69 hợp đồng + 65 báo cáo (14/12/2026)

- **Commit / Runtime:** `0969cd1` trên `open-webui` (`htmp-erp-agent-staging`, `qwen2.5-14b` qua `http://vllm:8000/v1/`, truy hồi vector `BAAI/bge-m3` + Qdrant `69` điểm, DB ERP chỉ đọc).
- **Lệnh chạy:** `eval_erp_golden.py --suite all --live --model-url http://vllm:8000/v1/` (dữ liệu từng ca tại [live219.jsonl](live219.jsonl)).

## 1. Tổng hợp kết quả

| Chỉ số | Kết quả |
| --- | --- |
| Tổng đạt | **190/219 (`86,8%`)** |
| Độ trễ | **p50 = `13,39 s`**, **p95 = `64,67 s`** |
| `golden` | **16/17 (`94,1%`)** |
| `random` | **62/65 (`95,4%`)** |
| `holdout` | **98/123 (`79,7%`)** |
| `roles` (RBAC 7 phòng ban) | **14/14 (`100,0%`)** |
| `scoped_sql_reference` | **115** đạt / `22` lệch / `1` lỗi timeout (`QueryCanceled`) |
| `legacy_sql_reference` | **8** đạt / `2` bỏ qua |

## 2. Phân tích 44 ca MES/QC mới và 29 ca chưa đạt

- **Định tuyến & thực thi 44/44 báo cáo MES/QC mới đạt `44/44 (100%)`:** toàn bộ 44 ca gọi đúng tool chuyên biệt và trả `status = answered` với độ trễ p50 ~7,8 s.
- **13/29 ca trượt thuộc nhóm MES/QC ngày đang chạy `2026-12-14` (lệch do dữ liệu phát sinh thêm trong ngày so với mốc `VALUES` tĩnh chụp buổi sáng):**
  - `holdout_mes_operator_time_period` (`19.634,16` vs `19.421,11` phút-người)
  - `holdout_mes_machine_setup_period` (`28` vs `27` lượt setup)
  - `holdout_mes_material_usage_by_lot_period` (`3` vs `2` dòng)
  - `holdout_mes_production_output_recap_period` (`3` vs `2` dòng)
  - `holdout_mes_packing_by_operator_period` (`7` vs `5` dòng)
  - `holdout_mes_production_incidents_period` (`9` vs `8` dòng)
  - `holdout_mes_session_operating_results_period` (`5` vs `3` dòng)
  - `holdout_mes_material_usage_by_session_period` (`4` vs `3` dòng)
  - `holdout_mes_stop_reason_summary_period` (`9` vs `8` sự kiện)
  - `holdout_mes_cavity_changes_period` (`4` vs `1` dòng)
  - `holdout_mes_component_ng_period` (`9` vs `7` dòng)
  - `holdout_mes_packing_cartons_period` (`2` vs `1` dòng)
  - `holdout_mes_prepared_material_issues_period` (`0` vs `3` dòng — trạng thái cấp NVL trong ngày thay đổi)
  - *Khuyến nghị:* các ca hồi quy `reconcile_sql` cho báo cáo MES nên chọn kỳ ngày đã chốt (ví dụ `01–13/12/2026` thay vì ngày hiện tại `14/12`) hoặc truy vấn trực tiếp từ bảng nguồn thay vì hằng số `VALUES` tĩnh.
- **16/29 ca trượt còn lại trên bộ 175 ca gốc:**
  - `2` ca cắt trần 50 dòng xem trước chat (`holdout_sales_delivery_qm4_6017` `50/133`, `holdout_scoped_inventory_movements` `50/53`);
  - `1` ca SQL tham chiếu timeout (`holdout_scoped_warehouse_empty_locations`: `QueryCanceled`);
  - `2` ca JOIN xếp hạng MES Top 5 (`holdout_join_downtime_and_oee_oct2026`, `holdout_3way_join_machine_stop_output_oee_oct2026`);
  - `1` ca lệch dataset (`holdout_scoped_purchase_receipt_requests` chọn `warehouse_requests`) và `1` ca thiếu dòng (`holdout_scoped_planning_btp_forecast`);
  - `9` ca dao động/vượt ngưỡng model (`mold_fcst_k425`, `rand_planning_stock_snapshot`, `rand_pd1_production_orders_oct2026`, `rand_planning_bom_alternatives`, `holdout_q4_downtime_top_machine_and_reason`, `holdout_cross_module_delay_risk_po`, `holdout_mes_defect_and_reason_catalog`, `holdout_scoped_purchase_return_requests`, `holdout_scoped_sales_quotation_costings`).
