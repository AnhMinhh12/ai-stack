# So sánh A/B Baseline UI (ui-baseline-v1.0)

- **Baseline:** `qwen2.5-14b` (session store: `redis`)
- **Candidate:** `qwen4-35b-a3b` (session store: `redis`)

## 1. Tổng hợp chỉ số

| Chỉ số | Baseline | Candidate | Chênh lệch |
| --- | ---: | ---: | ---: |
| Tỷ lệ đạt | 18/36 (50.0%) | 25/36 (69.4%) | +19.4% |
| Độ trễ p50 (tất cả lượt) | 18.68 s | 14.92 s | -3.76 s |
| Độ trễ p95 (tất cả lượt) | 86.27 s | 50.49 s | -35.78 s |
| Độ trễ p50 (câu đơn) | 19.39 s | 16.33 s | -3.06 s |
| Độ trễ p95 (câu đơn) | 86.27 s | 50.49 s | -35.78 s |

## 2. Theo nhóm nghiệp vụ

| Nhóm | Baseline | Candidate |
| --- | ---: | ---: |
| `cross_module` | 3/3 | 2/3 |
| `export_docs` | 1/3 | 1/3 |
| `inventory` | 2/4 | 4/4 |
| `mes_oee` | 4/4 | 3/4 |
| `multi_turn` | 1/4 | 3/4 |
| `planning_bom` | 1/3 | 2/3 |
| `production` | 1/4 | 3/4 |
| `purchase` | 3/4 | 4/4 |
| `qc_mold` | 1/3 | 1/3 |
| `sales` | 1/4 | 2/4 |

## 3. Biến động từng ca
- **Cải thiện (9):** UI-PUR-03, UI-SAL-02, UI-INV-02, UI-INV-03, UI-PRD-01, UI-PRD-03, UI-PLN-02, UI-MTR-03, UI-MTR-04
- **Thoái lui (2):** UI-MES-02, UI-XMD-01
