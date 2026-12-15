# So sánh A/B Baseline UI (ui-baseline-v1.0)

- **Baseline:** `qwen4-35b-a3b` (session store: `redis`)
- **Candidate:** `qwen4-35b-a3b` (session store: `redis`)

## 1. Tổng hợp chỉ số

| Chỉ số | Baseline | Candidate | Chênh lệch |
| --- | ---: | ---: | ---: |
| Tỷ lệ đạt | 27/36 (75.0%) | 25/36 (69.4%) | -5.6% |
| Độ trễ p50 (tất cả lượt) | 12.16 s | 12.30 s | +0.15 s |
| Độ trễ p95 (tất cả lượt) | 35.63 s | 46.00 s | +10.37 s |
| Độ trễ p50 (câu đơn) | 15.04 s | 13.69 s | -1.35 s |
| Độ trễ p95 (câu đơn) | 35.63 s | 46.00 s | +10.37 s |

## 2. Theo nhóm nghiệp vụ

| Nhóm | Baseline | Candidate |
| --- | ---: | ---: |
| `cross_module` | 2/3 | 3/3 |
| `export_docs` | 2/3 | 1/3 |
| `inventory` | 3/4 | 3/4 |
| `mes_oee` | 4/4 | 4/4 |
| `multi_turn` | 3/4 | 3/4 |
| `planning_bom` | 3/3 | 2/3 |
| `production` | 3/4 | 2/4 |
| `purchase` | 4/4 | 4/4 |
| `qc_mold` | 2/3 | 1/3 |
| `sales` | 1/4 | 2/4 |

## 3. Biến động từng ca
- **Cải thiện (2):** UI-SAL-02, UI-XMD-01
- **Thoái lui (4):** UI-PRD-01, UI-QC-01, UI-PLN-01, UI-EXP-03
