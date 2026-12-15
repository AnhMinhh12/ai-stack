# So sánh A/B Baseline UI (ui-baseline-v1.0)

- **Baseline:** `qwen4-35b-a3b` (session store: `redis`)
- **Candidate:** `qwen4-35b-a3b` (session store: `redis`)

## 1. Tổng hợp chỉ số

| Chỉ số | Baseline | Candidate | Chênh lệch |
| --- | ---: | ---: | ---: |
| Tỷ lệ đạt | 25/36 (69.4%) | 27/36 (75.0%) | +5.6% |
| Độ trễ p50 (tất cả lượt) | 14.92 s | 12.16 s | -2.76 s |
| Độ trễ p95 (tất cả lượt) | 50.49 s | 35.63 s | -14.86 s |
| Độ trễ p50 (câu đơn) | 16.33 s | 15.04 s | -1.29 s |
| Độ trễ p95 (câu đơn) | 50.49 s | 35.63 s | -14.86 s |

## 2. Theo nhóm nghiệp vụ

| Nhóm | Baseline | Candidate |
| --- | ---: | ---: |
| `cross_module` | 2/3 | 2/3 |
| `export_docs` | 1/3 | 2/3 |
| `inventory` | 4/4 | 3/4 |
| `mes_oee` | 3/4 | 4/4 |
| `multi_turn` | 3/4 | 3/4 |
| `planning_bom` | 2/3 | 3/3 |
| `production` | 3/4 | 3/4 |
| `purchase` | 4/4 | 4/4 |
| `qc_mold` | 1/3 | 2/3 |
| `sales` | 2/4 | 1/4 |

## 3. Biến động từng ca
- **Cải thiện (4):** UI-MES-02, UI-QC-01, UI-PLN-01, UI-EXP-03
- **Thoái lui (2):** UI-SAL-02, UI-INV-03
