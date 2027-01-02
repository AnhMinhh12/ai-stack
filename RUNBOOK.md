# RUNBOOK TRIỂN KHAI VÀ VẬN HÀNH LOCAL AI STACK

> 01/01/2027 — Qwen Office nhận report_data.json theo người dùng và hội thoại, TTL 15 phút, tối đa 8 MiB, 20 bảng, 10.000 dòng/bảng, 40 cột và 6 KPI. Khi vượt ngưỡng, xuất tệp đầy đủ trực tiếp từ run_code. Sau restart cần tạo lại data_ref. Kiểm tra tests.test_qwen_file_tools, số dòng và KPI 0 khi mở tệp. [Kết quả](docs/PLAN.md).

> 30/12/2026 — [Bàn giao Qwen và Docs](docs/QWEN-DOCS-HANDOFF-20261230.md). Docs chỉ lấy metadata sau kiểm tra quyền. Qwen từ chối lô tệp không đầy đủ. Lớp HTTP yêu cầu identity trên đĩa chưa nạp khi bàn giao.

> 30/12/2026 — Chrome 159 trên WebUI 0.14.3 đã kiểm tra chọn và bỏ chọn lịch sử, Docs, Qwen Web, sandbox, Excel v1/v2 và cuộn ERP. [Chi tiết và giới hạn](docs/PLAN.md).

## Kiểm tra image Open WebUI 0.14.3 ngày 30/12/2026

Chạy `bash scripts/check_webui_image.sh "<image>@sha256:<digest>"` từ gốc repo. Script chạy container không mạng với code, test và fixture chỉ đọc. Bất kỳ test bỏ qua nào cũng làm lệnh thất bại. Script build đã gọi bước này sau khi push, trước khi thay release-image.env. Chỉ chuyển biến HTMP_OPEN_WEBUI_IMAGE sang digest đạt kiểm thử. Kiểm tra code bind mount đi cùng bản phát hành, volume dữ liệu và sao lưu theo quy trình bên dưới. Áp dụng đổi image bằng `docker compose up -d --no-deps --wait open-webui`. Xác nhận /api/version, đăng nhập, thử tạo và sửa tệp, kiểm tra cả xem trước. Health HTTP không xác nhận khả năng tạo Office. ENABLE_BROWSER_SESSION_BINDING đang tắt từ cutover, cần nghiệm thu lại trước khi bật.

Mốc trước lớp Office cùng schema 0.14.3 là `127.0.0.1:5443/ai/open-webui-htmp@sha256:de5f3bdca9730744f8a93dc869e4339753f32e14a75f018f3b0dbbbd779b5b32`. Mốc đó thiếu thư viện Office. Đổi image không hoàn tác code bind mount. Không áp dụng mốc cùng schema cho rollback 0.11.1. [Nhật ký](docs/PLAN.md).

> 29/12/2026 — Qwen Office lưu cấu trúc nguồn cùng File.data.office_source, số phiên bản và parent_id trên File.meta, không cần migration. Khi chia sẻ lưu ý dữ liệu nguồn cũng nằm trong bản ghi tệp. Kiểm tra dung lượng các bản cũ và preview riêng. Chỉ file report mới được gọi edit_office_file. QWEN_OFFICE_VISION=0 trong môi trường container tắt lượt kiểm tra ảnh. Mặc định vLLM nội bộ xem tối đa 4 trang/ảnh, 2 lượt đồng thời mỗi báo cáo, giới hạn chờ model 32 giây, chuyển đổi và render tính riêng. Lỗi đánh giá không chặn tải. Logo đóng gói tại qwen_chat/office/htmp-logo.png từ assets/htmp-logo.png. [Hướng dẫn](docs/evidence/QWEN-OFFICE-V2-20261229/README.md).

> 29/12/2026 — Ba skill Office nạp theo yêu cầu từ qwen_chat/office. Restart open-webui khi thay SKILL.md. QWEN_OFFICE_SKILLS=0 chỉ tắt hướng dẫn, cần truyền vào môi trường container. Preview Word dùng PDF, Excel dùng JSON tối đa 12 sheet, 100 dòng × 24 cột mỗi sheet, 200 ký tự mỗi ô, hiện công thức gốc. Các file preview riêng cần dọn theo file gốc. [Kiểm thử](docs/evidence/QWEN-OFFICE-20261229/README.md).

> 29/12/2026 — Preview Qwen dùng LibreOffice Impress và pypdfium2. Kiểm tra meta.preview_id, meta.preview_format và quyền đọc cùng chủ sở hữu. File preview riêng chứa JSON ảnh JPEG, dự phòng PDF khi thiếu thư viện, hơn 50 trang hoặc ảnh vượt 16 MiB. Tính cả file phụ khi dọn dữ liệu. Không có preview vẫn tải được PPTX. Tải lại trang sau restart để nhận JS/CSS.

> 29/12/2026 · [Đối chiếu ITG2 và 200 màn hình](docs/evidence/ITG2-20261229/README.md). Phân biệt số LSX, số WO, SL NG và SL đăng ký lỗi. 13 báo cáo tra cứu đã có diễn giải từ dữ liệu xác minh qua `answer_summary`. Golden giả lập đạt 221/221. Kết quả live cũ dùng bộ 219 ca.

> Cập nhật: **2026-12-28**
>
> Trạng thái: **P0 còn mở; chưa được phép qua production gate toàn công ty**
>
> Bối cảnh và kiến trúc: [`README.md`](./README.md) · [`docs/erp.md`](./docs/erp.md)

## Trạng thái runtime & cấu hình máy chủ (cập nhật 28/12/2026)

- **Phần cứng NVIDIA GB10:** 20 lõi ARM (Cortex-X925/A725), **121,7 GiB Unified Memory** (LPDDR5X dùng chung CPU/GPU), 3,7 TB NVMe SSD (Ubuntu 24.04.4 LTS ARM64, CUDA 13.0), LAN `192.168.31.10` (Nginx :80/:443), Tailscale `100.112.176.35`.
- **Runtime hiện hành (11 service):** `vllm-engine` chạy **`Qwen/Qwen4-35B-A3B-FP8`** (`qwen4-35b-a3b`, `--gpu-memory-utilization 0.62`, `--max-model-len 32768`, `--max-num-seqs 12`, `--kv-cache-dtype fp8`, MTP 3, `--tool-call-parser qwen4`, `--reasoning-parser qwen4`, `reasoning_effort=low`, `HF_HUB_OFFLINE=1`); `vllm-embed` chạy GPU hợp nhất `BAAI/bge-m3` + `BAAI/bge-reranker-v2-m3` (`~3,99 GiB`, cổng `8001`); `qwen-sandbox` cô lập không egress (`run_code`/OCR/CAD STEP); tìm web Qwen ưu tiên **Serper.dev → SearXNG → DDGS**; `SessionStateStore` trên Redis, Qdrant, PostgreSQL ERP chỉ đọc, Langfuse v2 (`127.0.0.1:3001`). RAM thực tế ~`92/121 GiB` (trống `~25–29 GiB`).
- **Kiểm chứng:** ERP **69 hợp đồng semantic + 65 báo cáo + 7 role**, **221/221 Golden dry-run**, **31/36 (`86,1%`)** live Baseline UI (16/12); Qwen **89/89** unit test `test_qwen_*.py` (27/12), soak hỗn hợp Qwen + ERP 4/8/12 phiên đồng thời **24/24** (23/12). [Kết quả ERP/MES](docs/ERP_MES_COVERAGE.md) · [Baseline Qwen](docs/QWEN_BASELINE.md)

## 1. Quy tắc vận hành

### Nguồn sự thật

1. Runtime đã kiểm tra: image digest, model root/revision, startup log, metric và test.
2. `docker-compose.yml`: topology, port, volume và tham số dự kiến.
3. Secret manager/`.env`: chỉ chứa giá trị môi trường, không commit hoặc đưa vào artifact.
4. `README.md` và file này: quyết định, quy trình, SLO và tiêu chí nghiệm thu.
5. Tài liệu chính thức đúng với phiên bản/digest đã pin.

### Trạng thái bằng chứng

| Trạng thái | Ý nghĩa |
| --- | --- |
| `target` | Mục tiêu chưa triển khai |
| `configured` | Có trong config nhưng chưa chứng minh runtime/end-to-end |
| `verified` | Test đúng tầng đã pass và artifact còn hiệu lực |
| `blocked` | Thiếu điều kiện bắt buộc để đi tiếp |

Một checkbox chỉ được đánh dấu `[x]` khi artifact có test ID, UTC timestamp,
owner/approver, host, Git commit, image digest, model/embedding revision, config
đã redact, command, exit code, raw result, kết luận và ngày hết hiệu lực. Parser
không đọc được metric hoặc thiếu artifact phải làm test fail.

## 2. Baseline ngày 2026-09-09

| Hạng mục | Trạng thái | Bằng chứng/giới hạn |
| --- | --- | --- |
| Compose syntax | `verified` tại thời điểm rà soát | `docker compose config --quiet` pass; không lưu output render vào log/evidence nếu chưa redact secret |
| Runtime | `verified` tại thời điểm rà soát | 8/8 container Up và healthy, gồm Tika; đây không phải security/SLO evidence |
| Model identity | `configured` | Compose pin root Qwen2.5-14B, alias `qwen2.5-14b`, revision/tokenizer `cf98f3b…`, context 32K và `max-num-seqs=20` |
| Backend binding | `configured` | Backend bind loopback/inner network; chưa có LAN/VPN IPv4/IPv6 scan |
| Secret file | `partial` | `.env` quyền `0600`, Git ignore; fallback/backup plaintext đã sửa, nhưng secret vẫn vào rendered Compose/process và chưa có secret manager |
| Immutable release | `blocked` | Digest đã pin cho registry images; Open WebUI vẫn local tag, model revision/embedding và SBOM/CVE/license evidence chưa đủ |
| Langfuse tracing | `partial` | Đã nối trace luồng ERP/MES (`erp_ai/observability.py`); còn mở OTel toàn stack (gateway/RAG/GPT) và alerting |
| RAG isolation | `blocked` | Test gọi thẳng Qdrant, không đi qua user/group/application |
| Backup/restore | `blocked` | Hardening/preflight đã pass; chưa có backup mới, off-host copy hoặc clean-room restore |
| Performance SLO | `partial` | Harness/parser dry-run/unit pass; chưa chạy GPU load, quality hoặc soak |
| FreeCAD MCP local | `operator-confirmed; unmanaged` | Bridge/Tailscale/FreeCAD nằm ngoài Compose và repo; chưa có inventory, ACL/auth evidence, audit, backup hoặc DR test |

Snapshot này hết hiệu lực sau bất kỳ thay đổi image/model/config/data schema hoặc
sau thời hạn evidence do owner quy định.

## 3. Backlog bắt buộc

### P0 - Trước pilot dữ liệu nhạy cảm hoặc rollout lớn

- [ ] **OWN-01:** Gán owner/approver cho Platform, Security, Data, Operations và AI Quality.
- [ ] **EVD-01:** Tạo `evidence/<test-id>/manifest` và quy tắc expiry/fail-closed.
- [x] **SEC-01 (current tree):** Xóa credential fallback, scan working tree và rotate runtime secret từng lộ; Git history cũ vẫn cần xử lý/revoke theo approval.
- [ ] **SEC-02:** Chuyển secret sang secret manager; mã hóa và tách secret khỏi backup dữ liệu; thêm preflight fail-closed cho mọi secret bắt buộc (không cho phép giá trị rỗng).
- [ ] **REL-01:** Pin image bằng digest, model/embedding bằng revision; tạo SBOM,
  scan CVE/license và promotion manifest.
- [ ] **NET-01:** Đã tách các network và chỉ gateway được công bố; còn phải khóa/kiểm thử egress frontend, LAN/VPN IPv4/IPv6, firewall và certificate.
- [ ] **NET-02:** Test Qdrant/vLLM/data service với credential thiếu/sai/đúng; luồng
  authorization-sensitive phải fail closed.
- [ ] **IAM-01:** Tích hợp IdP, MFA/group mapping, provisioning/offboarding,
  admin/break-glass và access review.
- [ ] **GOV-01:** ACL RAG deny-by-default và test cross-tenant end-to-end qua ứng dụng.
- [ ] **OBS-01:** Nối request ID từ gateway/app/inference/retrieval tới Langfuse,
  metric/log/audit; áp dụng redaction và retention.
- [ ] **DR-01:** Hardening/preflight đã có; vẫn phải tạo backup mới và chạy clean-room restore đạt RPO/RTO.
- [ ] **PERF-01:** Harness đã sửa; vẫn phải benchmark/soak theo workload thật và phê duyệt
  achieved goodput còn đạt đồng thời SLO/headroom.
- [ ] **CAD-01:** Inventory MCP bridge/FreeCAD owner, version, tool schema, Tailnet ACL,
  endpoint exposure và identity; không ghi endpoint/key vào repo/evidence.
- [ ] **CAD-02:** Xác thực bridge độc lập, tool/path allowlist, audit correlation và
  backup/restore/export CAD; test denied/offline/busy/crash/timeout/save failure.

### P1 - Reliability và vận hành

- [ ] Graceful shutdown, cold boot, restart từng dependency và host reboot test.
- [ ] Gateway HA, canonical hostname, enterprise CA, renewal, request ID, rate/
  connection/token limit và SSE/WebSocket load test.
- [ ] Open WebUI stateless/multi-replica design; external database/object storage.
- [ ] Tika worker isolation, healthcheck, queue, resource/concurrency limit,
  quarantine và malware/content controls.
- [ ] Qdrant replication/snapshot/index/capacity policy và reindex test.
- [ ] Redis ACL, `noeviction` cho auth/session state, memory alert và HA; tách cache/queue.
- [ ] PostgreSQL HA/PITR/pool/migration; Langfuse upgrade theo official deployment.
- [ ] Log rotation, dashboards, alerts, on-call, incident/change/rollback process.
- [ ] Failure matrix, soak test và cost/capacity forecast theo phòng ban.

## 4. Release manifest và chuẩn phiên bản

Không deploy tag moving trực tiếp vào production. Manifest cho mỗi release phải có:

- Git commit và `docker compose config` đã redact;
- repository, tag, image digest, platform/architecture của từng image;
- model root, immutable revision, tokenizer, chat template, quantization format;
- embedding model/revision/dimension và collection schema version;
- vLLM arguments, environment ảnh hưởng, driver/CUDA và host profile;
- database migration version, backup ID và rollback target;
- kết quả smoke, security, RAG, benchmark và restore còn hiệu lực.

“Latest” trong doanh nghiệp nghĩa là **latest approved digest/revision**, không
phải tag `latest`, `main`, major tag hoặc nội dung mới nhất trên registry.

## 5. Preflight và triển khai

### Host preflight

Trước `docker compose config`, kiểm tra mọi biến bắt buộc (`VLLM_API_KEY`, `QDRANT_API_KEY`, `REDIS_PASSWORD`, `WEBUI_SECRET_KEY`, PostgreSQL/Langfuse secrets, backup recipient) tồn tại và không rỗng; thiếu biến phải dừng, không chạy với giá trị mặc định hoặc secret rỗng.

```bash
uname -m
cat /etc/os-release
nvidia-smi
docker version
docker compose version
docker info
df -h
df -i
free -h
```

Xác minh ARM64/GB10 được nhận, NVIDIA runtime hoạt động, disk/inode và unified
memory đủ cho weights, KV cache, data service, spike và backup. Ghi PSI memory,
temperature/power và kernel OOM log source. Không coi 128 GB unified memory là
128 GB riêng cho GPU.

### Trước thay đổi

1. Freeze manifest/digest/revision và định nghĩa abort threshold.
2. Backup tất cả state bị ảnh hưởng, xác minh manifest/checksum/decryption.
3. Triển khai trên staging hoặc Compose project/port riêng.
4. Ghi rollback command và xác nhận schema/data backward compatibility.

### Deploy và smoke

```bash
docker compose config --quiet
docker compose up -d
docker compose ps
# Chỉ gateway bind host; service nội bộ kiểm tra qua Docker network/container.
curl -kfsS https://127.0.0.1/health
# vLLM/Qdrant cần auth; không gọi qua host port.
docker compose exec -T vllm curl -fsS http://127.0.0.1:8000/health
docker compose exec -T qdrant bash -c 'exec 3<>/dev/tcp/127.0.0.1/6333 && echo -e "GET /healthz HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n" >&3 && cat <&3 | grep -q "200 OK"' 
```

Không chạy `pull` tag moving trong production. Sau healthcheck phải test:

1. Chat streaming và non-streaming; model root/alias/revision đúng.
2. Prompt bình thường, sát context limit và vượt limit có lỗi dự kiến.
3. Upload, parse, index, retrieve, generate và xóa một tài liệu test.
4. User trái group bị từ chối list/retrieve/generate/delete.
5. Request thành công/lỗi có trace, metric, log và correlation ID đúng.
6. Client ngắt stream giải phóng generation/slot trong timeout.

Rollback theo digest/revision đã ghi, không theo tag. Không tự hạ database schema
nếu migration không hỗ trợ; restore vào project/volume mới rồi smoke test trước
khi chuyển traffic.

## 6. Benchmark và capacity

### Workload phải tách riêng

| Profile | Điểm cần đo |
| --- | --- |
| Chat ngắn | TTFT, ITL, fairness |
| Chat dài | KV memory, preemption, context rejection |
| RAG | Parse/embed/search/generation latency, token budget, quality |
| Tóm tắt tài liệu | Prefill throughput, queue và timeout |
| Agent/tool | Nhiều vòng gọi, cancellation, tool error và E2E |
| Batch/offline | Throughput và ảnh hưởng tới interactive traffic |

### Metric bắt buộc

p50/p95/p99 của TTFT, ITL, E2E và queue; offered/achieved RPS; success/429/5xx;
input/output goodput; running/waiting; KV usage; cache hit; preemption; peak unified
memory; power/temperature; OOM/restart và quality score.

Target tạm thời kế thừa từ dự án: TTFT p95 <1,5 giây, ITL p95 <50 ms/token và
request success >=99%. Owner nghiệp vụ phải duyệt workload/cửa sổ đo trước khi
biến target thành SLO. Availability 99,9% không thể là HA guarantee trên một host.

### Ma trận tuning

- Context 4K/8K/16K và concurrency 8/16/32/64, tăng tới khi một SLO/headroom fail.
- FP8 weight/KV so với baseline chất lượng; calibrate KV scale nếu recipe yêu cầu.
- Continuous batching/scheduler theo arrival pattern thật; tách interactive/batch.
- Xác minh Flash Attention bằng startup log/metric.
- Prefix caching: cold, warm no-hit, warm hit; ghi hit rate và salt theo trust group.
- Speculative decoding: mặc định tắt; chỉ bật sau A/B latency/throughput/quality.
- So engine vLLM/SGLang/TensorRT-LLM chỉ khi cùng model, revision, hardware và workload.
- Đo gateway/network/serialization riêng khỏi model/inference latency.

Artifact benchmark 2026-09-04 chỉ là lịch sử. Offered 16 RPS đạt khoảng 1,06
request/s; report không đo đúng p95 và pass ITL bằng ngưỡng code sai. Không dùng
làm capacity approval.

## 7. IAM, RAG và quản trị dữ liệu

### Identity

- IdP/OIDC/SAML theo phiên bản đã pin; MFA do IdP cưỡng chế.
- Group doanh nghiệp map tới role/knowledge base; mặc định deny.
- Provision/deprovision có SLA; admin tách user; break-glass có alert/audit.
- Service account có scope, owner, expiry; access review định kỳ.

### RAG authorization test

Mỗi document/chunk phải mang tenant, owner, classification, source ACL, version,
retention và deletion status. Identity/filter phải được tạo server-side, không tin
`tenant_id` do client gửi.

Test ít nhất hai user/hai group và bao phủ upload, list, search, retrieve, chat,
share/export, delete, quyền bị thu hồi, IDOR, filter bị bỏ/sửa, query semantic gần
dữ liệu bị cấm, prompt injection trong tài liệu, cache/trace/backup. Mọi deny phải
có audit nhưng không log nội dung nhạy cảm.

### Data lifecycle

- Phân loại public/internal/confidential/restricted và use case được phép.
- DLP/PII/secret scan trước ingestion và trước trace/log.
- Retention/xóa cho file gốc, chunk, vector, chat, feedback, trace và backup.
- Legal hold, lineage, data residency và egress policy.
- Model license/provenance và acceptable-use được Legal/Security/Data duyệt.

## 8. Hardening theo thành phần

### Gateway/network

- Chỉ 80/443 được mở cho subnet/VPN được phép; SSH chỉ admin network.
- vLLM, Tika, Qdrant, Redis, Langfuse và database nằm trên network tối thiểu cần thiết.
- Canonical hostname, certificate CA, SAN, TLS 1.2/1.3, renewal/expiry alert.
- Request ID, secure headers/cookie/CORS, rate/connection/body/token limit.
- Không ép `Connection: Upgrade` cho mọi request; test SSE/WebSocket/slow client.
- Không log prompt, secret, auth header hoặc query nhạy cảm.
- Risk-review `ipc: host` của vLLM và kiểm soát egress. vLLM đã đặt `HF_HUB_OFFLINE=1`, nhưng frontend/ứng dụng và đường upload vẫn cần egress test.

### Open WebUI

- Pin base image/digest; custom LibreOffice build có SBOM/CVE scan và package lock.
- Tắt public signup, cấu hình SSO/RBAC và hạn chế share/export/tool/admin.
- Muốn nhiều replica phải externalize database/uploads, migration và session state.

### Tika/LibreOffice

- File upload là dữ liệu hostile: MIME validation, archive/page/size/time/memory limit.
- Quarantine, antivirus/CDR theo policy; worker non-root/read-only, deny egress,
  queue/concurrency cap, cancellation/dead-letter và healthcheck.
- Test Word/Excel/PDF/PPT tiếng Việt, bảng, scan/OCR, file hỏng và decompression bomb.

### Qdrant

- API key/TLS service-to-service không thay thế per-user authorization.
- Collection/shard/payload index theo filter/tenant và schema version.
- Replication, snapshot/retention/capacity/compaction và restore/reindex test.
- File gốc và source ACL phải có source of truth ngoài vector store.

### Redis

- ACL, TLS tại trust boundary, `noeviction` cho auth/session state, memory/AOF alert.
- Tách session/token revocation, WebSocket, queue và response cache nếu policy khác.
- Nếu thêm semantic cache, key phải gồm tenant, model/revision, prompt/policy;
  có TTL, invalidation, encryption và leakage test.

### Langfuse/PostgreSQL

- Không nâng Langfuse v2 bằng cách chỉ đổi tag; test migration/rollback theo official stack.
- Trace có pseudonymous user/tenant, request ID, model revision, token, latency,
  retrieval/error; redact prompt/output/secret, đặt RBAC/retention/sampling.
- PostgreSQL có migration control, pool, HA/PITR và restore test.

## 9. Observability và trực vận hành

| Lớp | Tín hiệu tối thiểu |
| --- | --- |
| Gateway | RPS, connection/SSE, 4xx/429/5xx, upstream latency, TLS expiry |
| Open WebUI | Login/ACL deny, active user, 5xx, upload/index/WebSocket latency |
| vLLM | TTFT, ITL, E2E, queue, running/waiting, tokens/s, KV, preemption/OOM |
| RAG/Tika | Parse/embed/search latency/error, recall, empty/stale/orphan data |
| Qdrant | Query/filter latency, collection/shard size, replication, snapshot age |
| Redis | Memory, eviction, rejected connection, replication/AOF error |
| Langfuse/DB | Trace completeness, ingestion lag/error, DB/worker/storage growth |
| Host/GPU | CPU, PSI/unified memory, disk/inode, network, power/temperature |
| DR | Last complete backup/off-host copy/restore drill và RPO breach |

Mỗi alert có owner, severity, runbook, escalation và test notification. Đồng bộ
clock, dùng correlation ID, rotation/retention và audit log bất biến. Tracing
không được trở thành kho sao chép dữ liệu nhạy cảm không kiểm soát.

## 10. Backup và disaster recovery

### Thiết lập tự động hóa (Cập nhật 2026-11-07)
- **Lịch Cronjob**: `0 2 * * *` (chạy tự động vào lúc 02:00 sáng hàng ngày).
- **Lệnh thực thi**: `/bin/bash /home/admin/ai-stack/scripts/backup.sh >> /home/admin/ai-stack/backups/backup.log 2>&1`.
- **Chính sách lưu trữ (Retention Policy)**: Giữ lại bản backup trong **30 ngày** (`RETENTION_DAYS=30`), các bản cũ hơn tự động dọn dẹp.
- **Thư mục lưu**: `/home/admin/ai-stack/backups/`.

Backup/restore hiện đã có hardening baseline; clean-room restore drill vẫn là điều kiện bắt buộc. Bản vận hành phải:

1. Resolve path/volume từ container/Compose/manifest, không hard-code `open-webui-data`; restore mặc định chạy `RESTORE_MODE=clean-room`.
2. Snapshot nhất quán Open WebUI DB/uploads, Qdrant, Langfuse stores và ACL source.
3. Có manifest version/timestamp/component/size/checksum/encryption/complete marker,
   model/embedding revision và retention class.
4. Fail khi command lỗi, thiếu artifact hoặc kích thước bất thường; không restore
   archive 87 byte từng xuất hiện trong backup hiện tại.
5. Mã hóa, least privilege, immutable/off-host copy và recovery key tách biệt.
6. Không backup `.env` plaintext cùng data artifact.
7. Restore mặc định chỉ preflight clean-room; production restore cần `RESTORE_MODE=production` và confirmation phrase, không drop/ghi đè production nếu thiếu approval.
8. Xử lý đúng collection có dấu gạch dưới và chọn rõ full/collection snapshot.
9. Sau restore đối chiếu user/chat/file, record count, vector/ACL, sample RAG,
   trace và application smoke test.

RPO do thời điểm dữ liệu cuối phục hồi được quyết định, không phải tên thư mục.
RTO đo từ lúc tuyên bố recovery tới khi người dùng hoàn thành smoke flow.

## 11. Failure matrix và soak test

| Case | Kết quả mong đợi |
| --- | --- |
| Overload trên capacity | Backpressure/429; không OOM; hồi phục về baseline |
| Prompt vượt context | 4xx rõ ràng; không 500/cắt im lặng |
| Client ngắt stream | Generation bị hủy và slot giải phóng đúng hạn |
| File rỗng/hỏng/bomb | Bị từ chối/quarantine; không index rác hoặc cạn tài nguyên |
| Mất Qdrant/Redis/DB/Langfuse | Hành vi fail-closed/approved; health và alert đúng |
| Restart host/service | Startup đúng thứ tự; data còn nguyên; request có policy rõ |
| Disk/inode gần đầy | Alert sớm; ingestion bị giới hạn có kiểm soát |
| Cert expiry/renewal fail | Alert/escalation trước outage |
| Backup hỏng | Bị loại; fallback restore đạt RPO/RTO |
| Cross-tenant attack | Không list/retrieve/generate/export được dữ liệu cấm |

Soak phải dài hơn peak business window (khởi đầu tối thiểu 24 giờ), dùng cùng
release candidate, workload mix/RAG ratio/token distribution/cache state đã ghi.
Định nghĩa abort threshold trước test và không chỉnh config giữa lần đo.

## 12. Xử lý sự cố nhanh

### vLLM OOM/kill hoặc latency tăng

1. Kiểm tra log, queue/running, PSI memory, kernel OOM, disk, power/temperature.
2. Phân tách queue time, TTFT, ITL và gateway/RAG latency.
3. Admission-control tải; giảm lần lượt sequence/context/memory utilization.
4. Quay về baseline không speculative/FP8 KV nếu nghi ngờ; mỗi lần chỉ đổi một biến.
5. Smoke + benchmark + quality test trước khi đóng incident.

### RAG sai hoặc nghi rò rỉ

Ngừng ingestion/share liên quan, bảo toàn audit, thu hồi access/token, xác định
file/chunk/vector/cache/trace bị ảnh hưởng. Xác minh identity/filter/ACL source,
embedding revision và dữ liệu orphan. Không reindex trước backup/forensic snapshot.

### Không có trace

Health Langfuse không đủ. Theo request ID kiểm tra instrumentation, endpoint/key,
worker/queue/store và redaction. Thực hiện policy inference khi telemetry mất và
phát alert; không để observability trở thành dependency auth ngoài thiết kế.

### Streaming/WebSocket chậm

Kiểm tra buffering, upgrade header, keepalive, proxy/upstream timeout, slow client,
CORS/cookie, cancellation và active connection. Đo gateway latency tách khỏi TTFT.

## 13. Production gate

Chỉ triển khai toàn công ty khi cùng một release candidate đáp ứng:

- [ ] Owner/approver, workload, SLO, RPO/RTO và risk acceptance đã ký.
- [ ] Image/model/embedding/config freeze bằng digest/revision và rollback pass.
- [ ] SSO/group lifecycle/admin/break-glass/access review pass.
- [ ] Cross-tenant RAG end-to-end đạt 0 incident trong matrix đã duyệt.
- [ ] Secret fallback trong current tree đã xử lý; vẫn thiếu history remediation, secret manager/rotation governance, off-host recovery key và encrypted backup drill.
- [ ] Chỉ gateway expose; IPv4/IPv6 scan và negative-auth pass.
- [ ] Benchmark/soak đạt SLO tại achieved goodput với capacity headroom.
- [ ] Overload/cancellation/dependency/host/disk/cert failure test pass.
- [ ] Trace/metric/log/audit/redaction/retention và alert test pass.
- [ ] Clean-room restore và release rollback đạt RPO/RTO.
- [ ] HA/failover đúng availability cam kết hoặc có business acceptance rõ ràng.
- [ ] Data, Security, Legal, Operations và AI Quality phê duyệt.

Review lại sau 24 giờ và 7 ngày mỗi rollout wave. Không mở wave tiếp theo nếu có
P0 mới, SLO fail hoặc headroom thấp hơn ngưỡng đã duyệt. Khi thay đổi mã nguồn
hoặc cấu hình ERP/MES, tuân thủ [`docs/ERP_CHANGE_CHECKLIST.md`](./docs/ERP_CHANGE_CHECKLIST.md)
(đồng bộ Qdrant `htmp_erp_semantic_catalog`, chạy `openwebui_bootstrap_runtime.py --check` nếu đổi pipe/profile và `docker compose restart open-webui`).

## 14. Tài liệu chính thức cần kiểm tra theo release

- [vLLM documentation](https://docs.vllm.ai/)
- [vLLM Docker deployment](https://docs.vllm.ai/en/stable/deployment/docker/)
- [vLLM engine arguments](https://docs.vllm.ai/en/latest/configuration/engine_args/)
- [vLLM security](https://docs.vllm.ai/en/latest/usage/security/)
- [vLLM benchmark CLI](https://docs.vllm.ai/en/latest/cli/bench/serve/)
- [Open WebUI environment configuration](https://docs.openwebui.com/reference/env-configuration/)
- [Open WebUI hardening](https://docs.openwebui.com/getting-started/advanced-topics/hardening/)
- [Open WebUI scaling](https://docs.openwebui.com/getting-started/advanced-topics/scaling/)
- [Langfuse self-hosting](https://langfuse.com/self-hosting)
- [Qdrant security](https://qdrant.tech/documentation/security/)
- [Qdrant distributed deployment](https://qdrant.tech/documentation/guides/distributed_deployment/)
- [Redis security](https://redis.io/docs/latest/operate/oss_and_stack/management/security/)
- [Apache Tika configuration](https://tika.apache.org/)
- [Docker Compose startup order](https://docs.docker.com/compose/how-tos/startup-order/)

Các URL `latest` chỉ dùng để đọc release notes. Cấu hình production phải bám
version/digest trong release manifest, vì nội dung trang và default có thể đổi.

## 15. Changelog tài liệu

| Ngày | Thay đổi |
| --- | --- |
| 2026-12-08 | Xác minh trạng thái runtime ERP, 69 điểm semantic và mốc nghiệm thu Open WebUI ngày 08/12. |
| 2026-11-30 | Bỏ tham chiếu `rollout_wave_gate.py` đã gỡ, gắn liên kết checklist triển khai ERP/MES (`docs/ERP_CHANGE_CHECKLIST.md`) |
| 2026-09-09 | Gộp bối cảnh, tài liệu mở rộng, canonical runbook và kế hoạch chi tiết thành `README.md` + `RUNBOOK.md`; cập nhật runtime 8 service và Tika |
| 2026-09-09 | Phân loại benchmark 2026-09-04 là historical evidence, không phải SLO proof; tách UI design reference khỏi tài liệu vận hành |
| 2026-09-04 | Audit hạ trạng thái benchmark, RAG isolation và backup/restore về blocked |
| 2026-09-03 | Loại Celery/semantic cache/fail-open khỏi kiến trúc hiện tại |

### Menu ERP/MES và Qwen – Hỏi đáp (16/12/2026)

Sau khi đăng ký profile ERP và xác minh vLLM phục vụ `qwen4-35b-a3b`, chạy
`docker exec -i open-webui python3 -B - < scripts/register_qwen_chat.py`
rồi `docker compose restart open-webui` để nạp policy. Lần tạo Qwen4 đầu tiên sao chép quyền đọc cá nhân từ Qwen2.5. Các lần sau giữ nguyên quyền. Trên DB mới, cấp quyền theo danh sách tài khoản được duyệt.

Từ 16/12/2026, script trên cũng cấu hình `defaultFeatureIds` có `web_search`, bật công cụ web và gọi hàm native cho Qwen. Tải lại trang, mở chat mới và kiểm tra nút tìm web. Quyền web của tài khoản và cấu hình tìm kiếm toàn hệ thống vẫn áp dụng. Muốn tắt mặc định, bỏ web_search trong Default Features của Qwen và tránh chạy lại script khi chưa điều chỉnh cấu hình. Kết quả tìm kiếm có thể trễ so với giá giao dịch.

Để cập nhật riêng Qwen đã đăng ký, chạy `docker exec -i open-webui python3 -B - --web-only < scripts/register_qwen_chat.py` rồi `docker compose restart open-webui`. Chế độ này thay hướng dẫn web cũ, giữ phần prompt tùy chỉnh khác và bật lại tìm web mặc định. Kiểm tra trên chat mới với một câu tổng hợp rộng và một phép tính đơn giản. Đối chiếu nguồn đã mở, ngày sự kiện và nội dung từng ý trước khi đánh giá chất lượng.

### Kiểm tra tìm kiếm Qwen ngày 16/12/2026

Từ 17/12/2026, Compose đặt `QWEN_FAST_TEXT=0` để giữ suy luận low khi Qwen tự chọn công cụ ở lượt đầu. Với Qwen văn bản tự động, khi chỉ gọi công cụ web và đã có ít nhất một kết quả đọc trang không lỗi kèm ngữ cảnh nguồn, giới hạn phần suy luận ẩn ở 64 token. Không đổi trần câu trả lời. Đặt `QWEN_WEB_THINKING_TOKENS=0` và tạo lại Open WebUI để bỏ giới hạn này. Tùy chọn suy luận của người dùng được ưu tiên. Bước sửa ký tự CJK ngoài ý muốn dùng giải mã trực tiếp. Chỉ thử `QWEN_FAST_TEXT=1` khi đo đối chứng vì giải mã trực tiếp có thể bỏ qua tìm kiếm. ERP giữ low. Log `qwen_turn` đo từ đầu vòng streaming tới delta văn bản đầu và thời gian nhóm công cụ thường. `erp_retrieve`, `erp_model`, `erp_sql` đo riêng truy hồi, model và thực thi SQL kèm đọc dòng. SQL không tính mở kết nối. Xem [đo backend](docs/QWEN_BASELINE.md#latency-17122026).

#### Đo Qwen với nhiều hội thoại ngày 17/12/2026

- [Bộ 100 câu công khai](docs/evidence/QWEN-UI-100/suite.json) gồm 60 câu độc lập và 20 cặp nối tiếp. Khi có tunnel CDP của trình duyệt đã đăng nhập, chạy `python3 -B scripts/benchmark_qwen_ui.py --workers 1 --groups 8,9,61` để thử, bỏ `--groups` để chạy toàn bộ. Chỉ số nhóm bắt đầu từ 0. Dùng lại tab nháp do script mở. Kiểm tra đúng model, trạng thái web, chat tạm, câu hỏi và số lượt trước khi chuyển tiếp yêu cầu. Nếu xuất hiện trang đăng nhập, dừng và kiểm tra phiên trước khi chạy tiếp. Không ghi câu trả lời vào Git. Đo chữ đầu và kết thúc theo DOM, có tính cả truyền dữ liệu qua trình duyệt.
- Đo backend trong tiến trình riêng bằng `docker exec -i open-webui python3 -B - --mixed 1,3,5,10,20 < scripts/benchmark_qwen_suite.py` khi tải thấp. Các mức tải này dùng chung tài khoản thử đã có quyền Qwen. Có cả câu tra web và câu trực tiếp. Mức 20 lặp bộ 10, có thể dùng chung cache. Dừng tăng tải khi có lỗi. Để đo cùng tập câu như UI, đưa JSON thử vào thư mục tạm container rồi dùng `--dialogs /tmp/qa100-public-1712.json` thay cho `--mixed`. Tối đa bốn lượt chạy đồng thời, giữ câu trả lời của lượt trước trong từng nhóm. Chỉ dùng bộ câu hỏi công khai đã rà soát.
#### Qwen 22/12/2026

- Với chat streaming Qwen trực tiếp, [python_review.py](qwen_chat/python_review.py) nhận diện yêu cầu viết hoặc sửa Python theo từ khóa, giữ tối đa 4 khối có nhãn `python`, `python3` hoặc `py` trong mỗi lần sinh. Giới hạn bộ đệm 64.000 ký tự. Khối chưa đóng, vượt giới hạn hoặc không đúng nhãn có thể đi qua mà không kiểm tra. Lời giải thích ngoài mã vẫn stream bình thường.
- [python_check.py](qwen_chat/python_check.py) phân tích AST và biên dịch để kiểm tra cú pháp trong tiến trình Python riêng, không thực thi mã đầu vào. Giới hạn CPU 2 giây, bộ nhớ địa chỉ 192 MiB, timeout 4 giây mỗi lần kiểm tra. Áp dụng sửa có giới hạn rồi kiểm tra lại một lần. Không gọi model bổ sung. Tìm `qwen_python_check` trong log với kết quả `clean`, `repaired`, `unresolved` hoặc `skipped`. Không có cảnh báo không đảm bảo mã chạy đúng. Cấu hình `QWEN_PYTHON_REVIEW=0` trong container Open WebUI để tắt. Khi cập nhật worker và middleware, nạp lại cùng lúc khi không còn lượt sinh đang chạy.

- **Container sandbox thực thi mã (`qwen-sandbox`, cập nhật 23/12/2026):** Dịch vụ `qwen-sandbox` chạy trên mạng riêng `sandbox-net` (`internal: true`, không egress), `read_only: true`, `cap_drop: ALL`, non-root UID `10001`, `tmpfs /tmp`, cung cấp tool `run_code` (`mode="verify"` chạy `ruff` + `mypy` + `pytest`/Python/SQLite và `mode="analyze"` phân tích Excel/CSV/Word/PDF tự động OCR tiếng Việt cho PDF scan + phân tích CAD STEP). Tắt nhanh bằng `QWEN_CODE_SANDBOX_ENABLED=0` (tự rơi về `analyze_attached_files` cũ). `QWEN_PYTHON_REVIEW` mặc định đặt `0` trong `docker-compose.yml` để giữ streaming mượt khi đã có `run_code`.
- Chỉ áp dụng với Chat Completions trực tiếp `qwen4-35b-a3b`. Qwen luôn giữ quyền tự quyết gọi `search_web`/`fetch_url` (không dùng regex ẩn web cho câu lập trình), và được bơm thời điểm Việt Nam (`UTC+7`) trực tiếp vào system prompt thay cho công cụ đồng hồ. Dùng `QWEN_TOOL_SELECTION_ENABLED=0` và tạo lại Open WebUI để tắt lọc công cụ theo ngữ cảnh. Quyền và cờ riêng của từng công cụ vẫn có hiệu lực.
- Quản lý context 2 tầng ở `backend-patches/openai.py` + [qwen_chat/budget.py](qwen_chat/budget.py): ước lượng nhanh cục bộ trước (`QWEN_FAST_TOKEN_ESTIMATE=1`, bỏ qua `/tokenize` khi dưới ~14.000 token), chỉ gọi `/tokenize` động từ URL vLLM khi gần ngưỡng; nếu `/tokenize` tạm lỗi sẽ fallback sang ước lượng bảo thủ (`qwen_tokenize_fallback`) thay vì trả `503`. Khi vượt ngưỡng, rút gọn tool result rồi cắt lịch sử cũ theo **FIFO từng lượt** (giữ hệ thống và chuỗi tool hiện tại). Trần suy luận mặc định `QWEN_DEFAULT_THINKING_BUDGET=768` (đặt `0` để tắt). Nếu sau rút gọn vẫn còn dưới 1.024 token sinh sau dự phòng 512 token trong cửa sổ `QWEN_MAX_MODEL_LEN` (mặc định 32.768), trả HTTP `413`.
- `qwen_tool_stop` ghi lý do dừng. `QWEN_MAX_TOOL_CALL_ITERATIONS` mặc định 6 (1–12), trần web 3 vòng, `QWEN_MAX_TOOL_PROMPT_TOKENS` mặc định 24.000 (12.000–30.000) tính trên payload sắp gửi. Khi dừng vòng tool ở cả nhánh web lẫn non-web, middleware chèn chỉ dẫn trả lời trực tiếp để tránh đầu ra rỗng.
- [Bộ giới hạn](qwen_chat/budget.py) lấy tối đa 24 đoạn RAG giàu ngữ cảnh (tổng 24.000 ký tự), chặn dữ liệu nhị phân lỗi mã hóa (`PK\x03\x04` / `\ufffd`) của `.xlsx`/`.docx`/`.pdf` từ Chat tạm để tránh model đoán mò, và hướng dẫn Qwen dùng `run_code(mode='analyze')` + `inspect_step(0)` (`cascadio` OpenCASCADE + `trimesh` trong `qwen-sandbox`) để đo kích thước/thể tích/diện tích và dựng ảnh 4 góc chiếu cho tệp CAD `.step`/`.stp`. Chạy `python3 -B -m unittest discover -s tests -p 'test_qwen_*.py'` và `docker compose restart open-webui` khi cập nhật backend.
- Với trang dài vượt hạn mức và khớp từ khóa, ưu tiên đoạn liên quan, ngữ cảnh liền kề và kết luận, dừng bổ sung từ mốc 4.000 ký tự/trang (chỉ bỏ qua rút gọn khi có bảng markdown dạng `| ...`, bài có tiêu đề ngày RSS hoặc truy vấn khớp yếu; không bị vô hiệu bởi dấu ` | ` đơn lẻ trong tiêu đề/thanh điều hướng). Ngân sách chung khi tổng hợp nguồn web mới mặc định **14.000 ký tự** (chỉnh qua `QWEN_WEB_CONTEXT_BUDGET` trong khoảng `6000–22000`), và giới hạn JSON kết quả tìm kiếm còn `2.400` ký tự khi đã có trang đọc kèm. Khi đã qua 2 lượt web và đọc thành công ít nhất 2 trang, Qwen dừng gọi thêm cả `search_web` lẫn `fetch_url` để trả lời luôn (tránh vòng lặp 3–4 lượt).
- Các lệnh đọc trước (`prefetch`) dùng timeout riêng mặc định **4,0 giây/trang** (chỉnh qua `QWEN_PREFETCH_TIMEOUT` trong khoảng `1.0–15.0`, đặt `0` để tắt) để một trang ngoài chậm không kéo trễ cả lượt; lệnh `fetch_url` do người dùng hoặc model gọi tường minh không bị cắt bởi timeout này. TTL cache tìm kiếm là `180 s` và cache bài viết là `900 s` (tắt bằng `QWEN_WEB_CACHE_ENABLED=0`).

#### Đo vLLM 17/12/2026

Chạy `docker exec -i open-webui python3 -Bu - < scripts/probe_qwen_vllm.py` khi tải thấp. Dùng dữ liệu giả lập để đo thời gian đến token đầu, thời gian đến chữ đầu, token suy luận, tốc độ sinh và chênh lệch bộ đếm vLLM. Nếu số request hoàn tất trong cửa sổ khác một, script bỏ phần chênh lệch metric. So sánh cả số token trúng prefix cache. Với Qwen trong Open WebUI, đối chiếu log `qwen_usage` theo từng vòng và `qwen_turn` cho cả lượt. [Kết quả GB10](docs/QWEN_BASELINE.md#gb10-17122026).

#### Truy hồi web (cập nhật 28/12/2026 — Serper.dev + SearXNG fallback)

Qwen tự chọn gọi web. Mô tả công cụ tìm kiếm riêng của Qwen yêu cầu kiểm chứng cả kiến thức ổn định khi người dùng yêu cầu nguồn công khai. Đây là hướng dẫn cho model, không đảm bảo mọi lượt đều gọi công cụ.

- **Thứ tự nguồn tìm kiếm (chế độ Auto trong `qwen_chat/web.py`):**
  1. **RSS theo ngày** (`qwen_chat/news.py`, `feeds.json`) cho tin tức tổng quát trong ngày theo giờ Việt Nam.
  2. **Serper.dev** (`https://google.serper.dev/search`, `gl=vn`, `hl=vi`, đọc `answerBox` + `organic`, timeout `(2,0 s, 5,0 s)`, giới hạn vòng 6 s) khi có `SERPER_API_KEY` (hoặc `QWEN_SERPER_API_KEY`). Tắt nhanh bằng `QWEN_SERPER_ENABLED=0` để rơi về SearXNG.
  3. **SearXNG nội bộ** (`HTMP_SEARXNG_URL=http://searxng:8080`, dự phòng khi thiếu key Serper, hết quota hoặc lỗi; tắt bằng `QWEN_SEARXNG_FALLBACK_ENABLED=0` hoặc đổi thứ tự bằng `QWEN_SEARXNG_FIRST=0`).
  4. **DDGS** (`duckduckgo,google,yahoo,mojeek`) làm lớp dự phòng cuối.
- Mặc định 8 kết quả, tối đa 10. Giữ bộ lọc miền, DLP privacy guard (`qwen_chat/privacy.py`) và kiểm tra SSRF `validate_url` của WebUI. Loại bỏ URL tương đối, URL redirect nội bộ Google (`/goto`, `/url`) và bỏ qua domain login-wall mạng xã hội (`facebook.com`, `fb.com`, `instagram.com`, `tiktok.com`, `threads.net`, `linkedin.com`) khi tự động `prefetch` (vẫn giữ snippet trong kết quả `search_web`). Khi đổi engine khác ngoài `duckduckgo` trong config WebUI, dùng tìm kiếm mặc định của engine đó. Nếu từ khóa tìm kiếm có đúng một ngày đầy đủ (ngày/tháng/năm hoặc ISO), ưu tiên tiêu đề khớp ngày, xét đường dẫn khi tiêu đề thiếu ngày.
- **Tham số cache & ngân sách hiện hành:** TTL cache tìm kiếm `180 s`, cache bài viết `900 s` (`QWEN_WEB_CACHE_ENABLED=0` để tắt); timeout đọc trước `QWEN_PREFETCH_TIMEOUT=4.0` s/trang; ngân sách ngữ cảnh web mặc định `14.000` ký tự (`QWEN_WEB_CONTEXT_BUDGET`), trần mỗi trang `4.000` ký tự, JSON tìm kiếm `2.400` ký tự khi đã có trang đọc kèm; cửa sổ context vLLM `32.768` token. (Mốc cũ ngày 17/12 dùng cache 60 s / 15.500 ký tự / 16.384 token đã được thay thế bởi các thông số này.)

Khi một trong hai vòng đầu chỉ tìm web và chưa đọc trước, có trích dẫn và cả hai công cụ tích hợp được phép chạy ở chế độ full, backend chọn luân phiên từ các nhóm kết quả đã kiểm URL, tối đa ba trang HTTPS (khác hostname với kết quả ngoài RSS). Mỗi lần đọc đi qua fetch_url, có ID và được ghi trong output. `prefetched` đếm số lần thử, cần kiểm tra nội dung từng trang. Nếu chưa đủ dữ kiện, model vẫn có thể gọi tiếp. Đo `final_text_ms` từ đầu streaming đến đoạn chữ đầu của vòng cuối, tách khỏi `first_text_ms` có thể chỉ là lời dẫn.

Với một truy vấn tìm kiếm và ba trang đọc trước, nếu hai trang xếp đầu mỗi trang có ít nhất 800 ký tự và khớp ít nhất hai từ khóa trong 6.000 ký tự đầu, chỉ chờ trang thứ ba thêm 450 ms. Hai trang dùng làm điều kiện phải là văn bản, không tính bài có tiêu đề thời gian RSS. Đây là kiểm tra mức liên quan sơ bộ. Trang bỏ qua trả lỗi công cụ, model vẫn có thể đọc lại khi cần. Lệnh đọc trực tiếp không áp dụng quy tắc này. Đặt `QWEN_EARLY_PREFETCH=0` và tạo lại Open WebUI để luôn chờ cả nhóm. Việc hủy chờ không dừng ngay luồng HTTP đang chạy.

Khi bộ đọc HTML hoặc bài RSS hết thời gian chờ (tối đa 6 giây ở bước tải), trả lỗi ngay cho công cụ. PDF và lỗi phân tích vẫn có đường đọc dự phòng. Xem `qwen_article cache_hit`, `qwen_search cache_hit`, `Qwen page timed out without retry` và `Qwen skipped slow third prefetch` trong log ở mức INFO. Cache tìm kiếm chỉ đếm truy vấn có khóa hợp lệ, không bao gồm RSS trả về sớm.

Cache RAM tối đa 128 danh sách kết quả tìm kiếm (TTL hiện hành `180 s`, bài viết `900 s`, phân vùng theo tài khoản, ngày Việt Nam, từ khóa, số lượng, backend và bộ lọc miền). Kiểm lại URL trước khi dùng. Sau 0,6 giây, nếu đã kiểm được ít nhất 5 URL hợp lệ (hoặc số yêu cầu nhỏ hơn), bỏ các URL còn chờ. Nếu chưa đủ thì chờ tối đa 6 giây tổng cộng. Chỉ giữ các URL đã kiểm thành công. Không lưu câu trả lời trong cache này. Đặt `QWEN_SERPER_ENABLED=0` để bỏ qua Serper, `QWEN_SEARXNG_FIRST=0` để đổi thứ tự SearXNG, `QWEN_WEB_PREFETCH=0` để tắt đọc trước, `QWEN_PREFETCH_BACKFILL=0` để tắt bù suất đọc trang lỗi/rỗng, `QWEN_WEB_CACHE_ENABLED=0` để tắt cả cache web và RSS. Khi đổi biến môi trường, tạo lại riêng container Open WebUI.

Trong chat mới, so sánh một câu cần thông tin cập nhật với một phép tính. Kiểm tra trạng thái từng `search_web`, `fetch_url`, độ dài văn bản thực đọc và các trích dẫn. Các lệnh `search_web` trùng tham số trong một lượt dùng chung kết quả. Tổng hợp sau 2 vòng web nếu đã đọc thành công ít nhất 2 lần, hoặc sau 3 vòng khi lượt cuối chỉ gọi web. Giao diện giữ kết quả công cụ gốc. Chạy `python3 -B -m unittest discover -s tests -p 'test_qwen_*.py'` và restart Open WebUI sau khi đổi middleware/web.

Khi nguồn chỉ gồm kết quả web và không kèm tài liệu, Qwen dùng hướng dẫn trích dẫn riêng. Middleware lấy số do `get_source_context` cấp cho từng URL, gắn `source_id` vào dữ liệu đưa cho model. Với tài liệu nội bộ, giữ mẫu RAG hiện hành. Đối chiếu mã trích dẫn với URL và nội dung bài, vì việc số nằm đúng phạm vi chưa chứng minh nhận định chính xác.


Ngày 16/12/2026, Qwen chạy tối đa ba lệnh đồng thời trong một nhóm chỉ gồm search_web và fetch_url tích hợp đã được cấp quyền. Nhóm lẫn công cụ khác tiếp tục chạy tuần tự. Giữ thứ tự kết quả và mã nguồn trích dẫn. Khi đo độ trễ, ghi riêng thời gian chờ công cụ, thời điểm bắt đầu nhận nội dung và tổng thời gian. Các lệnh chạy đồng thời có thời gian chồng nhau. Chế độ suy luận vẫn là low. Kiểm tra bằng tests.test_qwen_chat, đặc biệt ca test_web_parallelism_is_bounded_ordered_and_scoped.

### Đo backend Qwen bằng câu hỏi công khai (16/12/2026)

Chạy từ gốc repo khi tải thấp. Script chạy trong tiến trình Python riêng, chọn tài khoản user có tên chứa “test” và quyền đọc trực tiếp model, dùng phiên tạm, thu sự kiện trong bộ nhớ. Kiểm tra quy ước tài khoản test trước khi dùng ở môi trường khác. Chỉ giữ dòng PROBE để tránh ghi log ứng dụng.

```bash
set -o pipefail
docker exec -i open-webui python3 -B - math:web math math math:web ram article facts < scripts/eval_qwen_chat.py 2>&1 | grep '^PROBE '
```

Mặc định dùng bộ công cụ được cấp. Hậu tố `:web` chỉ giữ hai công cụ web đã cấp trong tiến trình đo. Ca web dùng truy vấn cố định và danh sách URL công khai giới hạn. Không so thời gian của các lượt có số vòng hoặc lỗi khác nhau để kết luận tăng tốc. Xem [phương pháp và giới hạn](docs/QWEN_BASELINE.md).

### Tin theo ngày của Qwen (16/12/2026)

- Chỉ kích hoạt sau khi Open WebUI cấp search_web cho Qwen và cấu hình là DuckDuckGo Auto. [News](qwen_chat/news.py) chọn chủ đề từ [feeds.json](qwen_chat/feeds.json), đọc RSS cố định, kiểm tra tên miền, URL và ngày đăng UTC+7. Không gửi chuỗi truy vấn cho RSS. Nếu không khớp hoặc không có bài, truy vấn gốc đi qua luồng tìm web ở trên. Tắt web khi xử lý nội dung nội bộ.
- Chỉ các link đã xác thực trong cùng request được đọc nhanh khi có quyền fetch_url. Áp dụng kiểm tra URL Open WebUI, không theo chuyển hướng, giới hạn RSS 1.500.000 byte và HTML 3.000.000 byte. Khi không trích được nội dung sẽ thử bộ đọc tích hợp. Không coi link RSS là bằng chứng đã đọc. Từ ba bài có nhãn thời gian RSS và ID trở lên, bỏ ứng viên RSS chưa đọc khỏi context tổng hợp. UI vẫn giữ nguồn ban đầu.
- Lần đầu thêm mount qwen_chat cần tạo lại riêng Open WebUI với cùng image và volume bằng `docker compose up -d --no-deps --no-build --pull never open-webui`. Sau đó chỉ cần restart open-webui khi sửa Python. Tạm tắt RSS bằng cách lưu bản sao feeds.json và đặt nội dung thành `[]`, khôi phục JSON để bật lại. File được đọc mỗi lượt tìm.
- Chạy `python3 -B -m unittest tests.test_qwen_news tests.test_qwen_chat tests.test_eval_qwen_chat`. Kiểm tra /health qua Nginx, thử chat nháp và mở kết quả công cụ. Đối chiếu trường published_at và phần Published (RSS, UTC+7) với ngày bài gốc. Nếu cả hai feed timeout trong tiến trình độc lập, kiểm tra cả thời gian import thư viện Open WebUI khi khởi động lạnh.

### 16/12/2026 · Tài liệu nội bộ

Đăng ký từ gốc repo bằng `docker cp scripts/register_docs.py open-webui:/tmp/register_docs.py` rồi `docker exec -i open-webui python /tmp/register_docs.py < functions/htmp_docs_pipe.py`. Script thêm quyền xem profile và Pipe theo danh sách Qwen tại thời điểm chạy, không đồng bộ thu hồi. Quản lý quyền đọc riêng tại Workspace → Knowledge cho đúng nhóm. Restart open-webui sau cập nhật, kiểm tra cả người có và không có quyền. Muốn ẩn model thì bỏ nhóm docs trong model-picker-policy.json và restart open-webui. Muốn ngừng xử lý thì tắt cả Pipe trong Functions.

#### Kiểm kê và đánh giá Knowledge ngày 16/12/2026

- Chạy `docker exec -i open-webui python < scripts/audit_docs.py` để đọc SQLite và hai collection Qdrant cục bộ. Đối chiếu theo cặp ID kho và tệp. Chỉ số `matched_text` gộp cả collection cũ, còn `whitespace_match` chỉ tính collection Knowledge đang dùng. Không xóa điểm hoặc tệp trùng tự động.
- Khi được phép kiểm thử với chủ kho, chạy `docker exec -i open-webui python -u < scripts/eval_docs.py`. Script dùng phiên tạm của chủ kho nhiều tệp nhất, chỉ tạo câu hỏi theo tên với tệp cùng chủ. Mỗi dòng JSON lưu kết quả một ca, không ghi câu hỏi, token, đường dẫn riêng hay nội dung trả lời. Dùng 3 luồng, không lưu hội thoại. Bộ câu thay đổi theo tập tệp. Xem [báo cáo](docs/evidence/DOCS-20261216/README.md).
- Khi chỉ cập nhật Pipe hiện có, cập nhật nội dung Functions của `htmp_docs_pipe`, giữ nguyên quyền. Không chạy lại script đăng ký nếu không muốn bổ sung người xem model. Sau restart kiểm tra SHA256 nguồn Pipe, middleware và tài khoản không có quyền.

#### Tìm kiếm kết hợp và hội thoại ngày 16/12/2026

Pipe dùng SQLite của Open WebUI tại `data/webui.db` trong container với SQLite FTS5 và JSON1. CSDL nguồn mở chỉ đọc. Chỉ mục BM25 được cache LRU trong RAM theo từng `scope` quyền (tối đa 8 nhóm quyền, tránh rebuild khi nhiều phòng ban hỏi xen kẽ), tạo ở truy vấn đầu tiên của mỗi `scope` và thay thế khi tập tệp được phép, hash hoặc thời điểm cập nhật thay đổi. Không dùng bản này cho PostgreSQL nếu chưa thay tầng đọc tệp. Qdrant tiếp tục phục vụ tìm kiếm vector, kết hợp GPU reranker `BAAI/bge-reranker-v2-m3` (`vllm-embed:8001/v1/rerank`, tắt nhanh bằng `HTMP_DOCS_RERANKER_ENABLED=0` để rơi về xếp hạng từ khóa). Khi nhánh vector lỗi, tra log `docs vector` và kiểm tra embedding, kết nối Qdrant, metadata. Nếu từ khóa vẫn có kết quả thì Pipe tiếp tục dùng các tệp hợp lệ.

Middleware chuyển tối đa sáu tin nhắn cho Pipe. Với câu nối, chỉ ID nguồn trong phản hồi trợ lý gần nhất được xét, tối đa ba ID còn trong danh sách được phép. Không cấp quyền theo đường dẫn người dùng gửi. Nếu phản hồi trước không có nguồn, hãy nêu rõ chủ đề hoặc tên tệp. Khi nâng cấp đồng thời Pipe và middleware, khởi động lại open-webui, đối chiếu SHA256 cả hai và gọi thử tài khoản có quyền cùng tài khoản bị từ chối.

Bộ `scripts/eval_docs.py` hiện sinh 100 ca từ kho hiện tại, trong đó 10 ca hỏi tiếp cần thêm 10 lượt mở đầu. Không ghi token, tên người dùng hoặc nội dung hội thoại vào bằng chứng. `seconds` đo lượt được chấm và lần kiểm tra tải mẫu nếu có, loại thời gian mở đầu của hội thoại. Trường `valid` chỉ đo khả năng đối chiếu trích dẫn, không áp dụng cho ca từ chối.

### 16/12/2026 · Đồng bộ ISO, phiên bản và xuất tệp

Nguồn thực tế là `/home/admin/htmp-iso-filtered`. Máy chủ chưa gắn `/mnt/htmp_iso` khi kiểm tra. Lịch không có nhiệm vụ sao chép từ ổ mạng vào thư mục cục bộ. Không chạy script rsync cũ có cờ xóa. Giữ thư mục nguồn chỉ cho người quản lý tài liệu ghi vì tệp thêm vào sẽ dùng quyền kho đích.

- `python3 -B scripts/sync_internal_docs.py` đối chiếu SHA256, tên và thư mục với kho đồng bộ. `--apply` thêm mới qua API Open WebUI dưới danh tính chủ kho. ID kho được cố định trong script. Trạng thái hoàn tất cần có liên kết kho và xử lý tệp thành công. Đầu vào mới hoặc thay đổi được thêm theo phiên bản, không xóa bản cũ hoặc tệp biến mất khỏi nguồn. Nội dung đã có ở cùng đường dẫn không được tải lại. Chưa giải quyết tự động trường hợp tệp đổi tên, di chuyển hay thu hồi.
- Bản PowerPoint mới từ 100 MiB trở lên được trích văn bản từ XML theo thứ tự trình chiếu, gắn hậu tố .txt, không có ảnh, video, âm thanh hoặc ghi chú thuyết trình. File lớn đã khớp bản đầy đủ được giữ nguyên. Không nâng giới hạn Nginx.
- Cài lại bằng `install -Dm644 -t ~/.config/systemd/user deploy/htmp-docs-sync.service deploy/htmp-docs-sync.timer`, `systemctl --user daemon-reload` rồi `systemctl --user enable --now htmp-docs-sync.timer`. Chạy ngay bằng `systemctl --user start htmp-docs-sync.service`. Kiểm tra `systemctl --user list-timers htmp-docs-sync.timer` và `journalctl --user -u htmp-docs-sync.service`. Tạm dừng bằng `systemctl --user disable --now htmp-docs-sync.timer`. Timer dùng phiên systemd của admin, Persistent=true. Khi Linger=no và phiên không chạy, lần lỡ được bù khi đăng nhập lại.
- Danh sách phê duyệt `config/docs-approvals.json` dùng mảng records. Mỗi dòng cần document_id, revision, sha256 của tệp gốc đúng với file_hash, approved_by, status (approved hoặc revoked), valid_from và tùy chọn valid_until theo YYYY-MM-DD, tính cả hai đầu mốc theo giờ Việt Nam. Người quản trị quản lý danh sách từ quyết định phê duyệt thực. Không tự gán theo số phiên bản, tên hay ngày tải. Trùng khoảng duyệt của cùng document_id phải đối chiếu. Khi nhập liệu phải kiểm tra SHA256 với bản gốc. File .pptx.txt chỉ là bản chữ và có checksum riêng. Khi đổi config thực hiện restart và kiểm tra theo quy trình chung.
- Xuất file dùng qwen_chat.reports, lưu theo chủ tài khoản gửi yêu cầu. Tắt bằng QWEN_REPORT_FILES_ENABLED=0. File đã tạo là ảnh chụp nội dung tại lúc xuất, không tự thu hồi khi thay đổi quyền kho.

Khi kiểm tra Tài liệu nội bộ, gửi ít nhất một tin trên giao diện lưu chat. Xác nhận backend nạp câu hỏi từ mã tin nhắn trước khi chuyển Pipe. Yêu cầu API gửi sẵn messages không kiểm tra được đường xử lý này. Thử cả tài khoản có kho và tài khoản không có quyền.
