# LOCAL AI STACK TRÊN NVIDIA GB10

> Cập nhật: **2026-12-14**
>
> Phạm vi: `/home/admin/ai-stack`
>
> Trạng thái: **lab/pilot đang hoạt động. Luồng ERP/MES dùng Pipe `htmp-erp-agent-staging` với 69 hợp đồng semantic và 65 báo cáo. Rollout toàn công ty còn chờ nghiệm thu.**

Một tích hợp CAD đang hoạt động ngoài repository: FreeCAD chạy trên máy local của
người dùng, được Open WebUI kết nối qua MCP bridge trên mạng Tailscale. Tích hợp này
có thể cho phép model gọi tool tạo/chỉnh mô hình thay vì chỉ hướng dẫn bằng văn bản.
Bridge, endpoint, cơ chế xác thực, tool schema và file CAD không nằm trong workspace
này; repo chưa thể tái tạo, kiểm tra health hoặc sao lưu nó. Xem
[`docs/freecad-mcp-local.md`](./docs/freecad-mcp-local.md) trước khi vận hành hay mở
rộng tích hợp này.

## Kết quả ERP/MES gần nhất

Mốc đánh giá live toàn bộ **219 ca** trên bản **69 hợp đồng + 65 báo cáo** (`14/12/2026`, commit `0969cd1`): đạt **190/219 (`86,8%`)**, `p50 = 13,39 s` (`roles` **14/14**, `random` **62/65**, `golden` **16/17**, `holdout` **98/123**). Toàn bộ **44/44 báo cáo MES/QC mới** định tuyến đúng tool và trả `answered` (`13` ca lệch do dữ liệu ngày đang chạy `14/12` tăng thêm trong ngày so với mốc `VALUES` tĩnh). [Báo cáo live 219 ca](docs/evidence/ERP-STAGING-69-65-LIVE-20261214/README.md)

Đợt 4 màn đóng thùng/tem còn lại bổ sung `MESBKDTDG` (đóng thùng theo serial sản phẩm), `MESBKGopTachThung` (gộp/tách thùng), `MESBKDongThung` (đóng thùng theo mã nhân viên đứng máy) và `QCBKTemTheoPhieuTCHH` (tem theo tình trạng phiếu tuyển chọn), nâng catalog lên **69 hợp đồng semantic và 65 báo cáo** (**44/45** màn IT.ERP; riêng `MESBCSoShotBatThuong` bị chặn do nguồn sống nằm trên DB riêng `HTMP_3SIOTHUB_DATA` qua `dblink`). SQL và Qwen backend khớp **4/4 mẫu (9/9 dòng)**; đối chiếu trực tiếp lưới 3SERP qua CDP đạt **21/44 màn** (nhóm hàm an toàn không ghi bảng thường); toàn bộ **153/153 unit test** và **219/219 Golden dry-run** đạt 100%, đã restart `open-webui` (`healthy`). Quyền mặc định giữ nguyên. [Kết quả từng ca](docs/evidence/ERP-MES-GL-COVERAGE-20261214/mes-qc-batch-4-final-live.json) · [Đối chiếu lưới 3SERP](docs/evidence/ERP-MES-GL-COVERAGE-20261214/3serp-ui-grid-reconciliation-20261214.json)

Đợt 10 màn khuôn, sản lượng và chất lượng bổ sung hồ sơ khuôn, tổng kết sản lượng, tuyển chọn hàng và hồ sơ kiểm tra IQC/IPQC. SQL và Qwen backend khớp **10/10 mẫu**, Golden dry-run **215/215**. Quyền mặc định giữ nguyên. [Kết quả từng ca](docs/evidence/ERP-MES-GL-COVERAGE-20261214/mes-qc-batch-10-third-live.json)

Đợt 10 màn MES/QC bổ sung phát sinh sản xuất, khuôn, NG, kết quả phiên, NVL, lỗi dừng và lỗi IQC/IPQC. SQL và Qwen backend khớp **10/10 mẫu**, gồm hai mẫu rỗng, Golden dry-run **205/205**. Quyền mặc định của các vai trò giữ nguyên. [Kết quả MES/QC](docs/evidence/ERP-MES-GL-COVERAGE-20261214/README.md#đợt-10-màn-mes-và-qc)

Đợt 10 màn MES bổ sung các báo cáo lên khuôn, shot, cavity, NG linh kiện, đóng thùng, đứng máy, Work Order và cấp/thu hồi NVL. SQL và Qwen backend khớp **10/10 mẫu**, Golden dry-run **195/195**. [Phạm vi và kết quả](docs/evidence/ERP-MES-GL-COVERAGE-20261214/README.md#đợt-10-màn-mes)

Staging bổ sung truy vấn hồ sơ chuẩn bị sản xuất, phân bổ dừng đã lưu và NVL ghi nhận theo lô. SQL và Qwen backend khớp 3/3 mẫu, Golden dry-run đạt **185/185**. [Phạm vi từng báo cáo MES](docs/evidence/ERP-MES-GL-COVERAGE-20261214/README.md)

Cùng ngày, bổ sung version OI theo trạm, điều kiện ép khi setup và dừng chuyền theo kỳ phiên. Kiểm SQL và Qwen backend đạt 3/3 mẫu, Golden dry-run **182/182**. Các báo cáo dùng grant đích danh và chỉ đọc ERP/MES.

Ngày **14/12/2026**, staging bổ sung ba báo cáo cho một dây chuyền theo kỳ ngày đầy đủ: NG theo phiên, phút-người vận hành và setup có phút phát sinh riêng. Qwen backend đã truy vấn và trả đúng mẫu SQL của cả ba báo cáo với grant kiểm thử. Golden dry-run đạt **179/179**. Đối chiếu hoàn chỉnh với lưới MES và tài khoản Open WebUI thật còn mở. [Bằng chứng MES](docs/evidence/ERP-MES-GL-COVERAGE-20261214/README.md)

Ngày **14/12/2026**, repo bổ sung báo cáo **OEE MES theo kỳ** cho một dây chuyền với quyền đích danh. SQL của báo cáo khớp A/P/Q/OEE cho năm dây chuyền ở kỳ 01–14/12. Hợp đồng `mes_oee_daily` tiếp tục phục vụ câu hỏi trung bình tỷ lệ theo ngày. [Phạm vi và bằng chứng MES](docs/evidence/ERP-MES-GL-COVERAGE-20261214/README.md)

Ngày **11/12/2026** (tối ưu độ trễ tra cứu đơn): xử lý `title_generation` cục bộ không gọi GPU trên Pipe, chạy `retrieve()` (`BAAI/bge-m3`) qua `asyncio.to_thread()`, loại `ngay_*` khỏi đếm đa thực thể và mở trả thẳng 1 lượt cho nhóm tra cứu đơn hoàn tất (`direct_render` / semantic `complete`, vẫn giữ đủ 2+ bước cho câu đa vế). Đạt **152/152 unit test**, **7/7 role grant check** và **175/175 Golden dry-run**; đo live backend ca MOQ (`QC7-5146-000`) giảm từ **16,52 s → 5,06 s** (1 luồng warm) và **16,56–23,44 s → 4,96–5,94 s** (3 luồng đồng thời), giảm từ **3 → 1** lượt gọi Qwen mỗi luồng. [Chi tiết trong nhật ký](docs/PLAN.md)

Ngày **11/12/2026**, sau khi sửa định tuyến tồn kho, staging đạt **162/175 ca live backend** và **93/104 ca đối soát SQL**. KHOTP02 khớp đủ 2/2 nhóm. Ca tổng tồn theo kho và ĐVT chọn đúng nguồn, với 50/92 nhóm được xác minh ở phần xem trước. Kiểm tra tải Excel trên Open WebUI còn chờ tunnel trình duyệt. [Kết quả và bằng chứng](docs/evidence/ERP-STOCK-ROUTING-20261211/README.md)

Staging có **69 hợp đồng semantic và 65 báo cáo** với `qwen2.5-14b` qua Pipe trực tiếp. Bản ngày 08/12 đã đạt **148/148 unit test**, **174/174 Golden dry-run** và **13/13 PostgreSQL cô lập**. Ba ca vị trí kho trống đã đối soát trên Open WebUI, gồm Excel **3.390/3.390 mã**. Lượt live backend ngày 10/12 trước khi thêm báo cáo tồn theo vị trí đạt **162/174**, trong đó **92/102** ca có SQL tham chiếu khớp. Báo cáo mới đã khớp Excel **9.376/9.376 dòng** qua Open WebUI với grant kiểm thử đích danh. [Ma trận độ phủ và bằng chứng](docs/ERP_MES_COVERAGE.md)

Bản 21 báo cáo đạt **162/175 live backend** ngày 10/12. [Kết quả từng nhóm](docs/evidence/ERP-STAGING-69-21-LIVE-20261210/README.md)

Ngày **10/12/2026**, sửa cơ chế xếp hạng khi JOIN dùng chung. Đã kiểm Top 3 MES và ca bán hàng qua Open WebUI, cùng Excel Top 5 về phút dừng và sản lượng. Công thức OEE và khả dụng trên màn MES vẫn chờ đối chiếu. [Bằng chứng hồi quy](docs/evidence/ERP-RANKED-JOIN-20261210/README.md)

## 1. Mục tiêu và cách đọc tài liệu

Dự án cung cấp nền tảng AI nội bộ chạy tại chỗ: nhân viên chat với LLM, tải tài
liệu và truy vấn tri thức doanh nghiệp qua RAG. Runtime hiện dùng một model
Qwen2.5-14B trên NVIDIA GB10, phục vụ bởi vLLM và truy cập qua Open WebUI.

Các tài liệu chuẩn của repository gồm:

- `README.md` (file này): bối cảnh, kiến trúc, hiện trạng và quyết định mở rộng.
- [`AGENTS.md`](./AGENTS.md): quy tắc làm việc, ranh giới sửa ERP/GPT và các lệnh kiểm thử chuẩn.
- [`RUNBOOK.md`](./RUNBOOK.md): triển khai, kiểm thử, vận hành và production gate.
- [`docs/PROJECT_MAP.md`](./docs/PROJECT_MAP.md): **Bản đồ cấu trúc dự án** — tóm tắt chức năng từng file/thư mục hiện hành.
- [`docs/ERP_MES_COVERAGE.md`](./docs/ERP_MES_COVERAGE.md): ma trận độ phủ 69 hợp đồng semantic, 65 báo cáo và kiểm kê đối soát.
- [`docs/ERP_CHANGE_CHECKLIST.md`](./docs/ERP_CHANGE_CHECKLIST.md): quy trình kiểm tra khi thay đổi nghiệp vụ ERP/MES.
- [`docs/erp.md`](./docs/erp.md) mô tả kiến trúc truy vấn, trạng thái trả lời và giới hạn xuất dữ liệu ERP.
- [`docs/THONG_SO_CAU_HINH_SERVER.md`](./docs/THONG_SO_CAU_HINH_SERVER.md) ghi cấu hình máy chủ và ảnh chụp tài nguyên.
- [`docs/PLAN.md`](./docs/PLAN.md): trạng thái blocker hạ tầng, lộ trình rollout và nhật ký các mốc kiến trúc.

Tài liệu tham khảo/khảo sát lịch sử (không dùng làm nguồn đặc tả runtime hiện hành):

- [`docs/TONG_QUAN_KHAO_SAT_ERP_MES_VA_HUONG_CHATBOT.md`](./docs/TONG_QUAN_KHAO_SAT_ERP_MES_VA_HUONG_CHATBOT.md): khảo sát màn hình, menu và phân quyền ERP/MES.
- [`docs/DANH_SACH_CAU_HOI_TEST_ERP_VA_BAO_CAO.md`](./docs/DANH_SACH_CAU_HOI_TEST_ERP_VA_BAO_CAO.md): bộ câu hỏi kiểm thử nghiệp vụ tham chiếu trên 8 phân hệ.

Khi thông tin mâu thuẫn, ưu tiên: runtime đã kiểm tra, Compose hiện tại, secret
manager/`.env`, `README.md`/`RUNBOOK.md`/`AGENTS.md`, sau cùng là tài liệu nhà cung cấp đúng với
version đã pin.

## Kiểm tra nhanh tài nguyên server

Không cần triển khai thêm dashboard để kiểm tra nhanh host đang quá tải. Chạy tool
read-only sau ngay trên server:

```bash
./scripts/resource_status.sh
./scripts/resource_status.sh --watch 5
```

Tool hiển thị CPU/load/iowait, RAM/swap, disk, GPU (nếu có), Docker containers và
số kết nối web. `WARNING`/`CRITICAL` dùng ngưỡng mặc định và exit code lần lượt là
1/2; cần xem xu hướng tối thiểu 5 phút trước khi kết luận sự cố.

## 2. Tư duy hiệu năng

LLM chạy chậm không tự động đồng nghĩa với việc phải đổi sang model nhỏ hơn.
Chuỗi cần đo và tối ưu là:

```text
Model -> Inference Engine -> GPU -> Scheduler/Batching -> KV Cache -> Network
      -> Application -> Retrieval -> Authorization -> Observability
```

Các đòn bẩy gồm quantization, KV cache, continuous batching, Flash Attention,
prefix caching, speculative decoding, inference engine, hardware, admission
control và network. Repo hiện chọn **vLLM** làm baseline; chưa có triển khai hoặc
benchmark đối chứng SGLang/TensorRT-LLM. Chỉ so engine khi giữ nguyên model
revision, hardware, workload và SLO.

## 3. Kiến trúc hiện tại

```mermaid
flowchart LR
    U["Người dùng"] -->|"HTTPS :443"| N["Nginx"]
    N --> W["Open WebUI<br/>custom LibreOffice + Pipe/Patches"]
    W -->|"OpenAI-compatible API"| V["vLLM<br/>Qwen2.5-14B"]
    W -->|"htmp-erp-agent-staging<br/>erp_ai semantic layer (read-only)"| E["PostgreSQL ERP/MES<br/>3SERP_HTMP_DATA"]
    W -->|"RAG / semantic catalog BGE-M3"| Q["Qdrant"]
    W -->|"document extraction"| T["Apache Tika"]
    W -->|"state/WebSocket"| R["Redis"]
    W -->|"gpt-5.6-luna Responses API"| O["OpenAI API"]
    W -->|"MCP qua tailnet"| M["FreeCAD MCP bridge\n(máy local, ngoài repo)"]
    M --> F["FreeCAD GUI\n(máy local)"]
    L["Langfuse v2"] --> P["PostgreSQL 15"]
    W -. "chưa có instrumentation trong repo" .-> L
```

Luồng chat ERP/MES: model profile duy nhất `htmp-erp-agent-staging` đi qua Pipe
trực tiếp [`functions/htmp_erp_agent_pipe.py`](./functions/htmp_erp_agent_pipe.py), dùng `erp_ai/`
(69 hợp đồng semantic + 65 báo cáo, 7 role phòng ban) truy hồi ứng viên từ BM25 + metadata
3SERP + Qdrant (`htmp_erp_semantic_catalog`, embedding `BAAI/bge-m3`), gọi `vLLM` lập plan JSON
có tham số và thực thi qua adapter PostgreSQL chỉ đọc trước khi dựng Rich UI / bảng xác định.
Xem chi tiết tại [`docs/PROJECT_MAP.md`](./docs/PROJECT_MAP.md) và [`docs/ERP_MES_COVERAGE.md`](./docs/ERP_MES_COVERAGE.md).

Luồng RAG dự kiến: Open WebUI nhận file, dùng LibreOffice khi cần chuyển đổi,
gọi Tika bóc tách text, tạo embedding bằng `BAAI/bge-m3`, lưu/tìm vector ở
Qdrant rồi ghép chunk vào prompt.

### GPT: file Office và ảnh

PDF, Word (`.doc`, `.docx`), PowerPoint (`.ppt`, `.pptx`) và Excel (`.xls`,
`.xlsx`) đi qua pipeline upload/RAG chung: LibreOffice/Tika trích xuất, sau đó
ngữ cảnh được đưa vào GPT qua **Responses API**. Danh sách đuôi upload hiện để
trống, nghĩa là không chặn các định dạng Office này. Để giữ bố cục biểu đồ/ảnh
nhúng, nên chuyển Office sang PDF trước khi tải lên.

Trong chat GPT, yêu cầu tạo/chỉnh ảnh bằng tiếng Việt hoặc tiếng Anh sẽ tự gắn
tool `gpt-image-1.5`; ảnh kết quả được lưu thành file riêng của cuộc chat. Tạo
và chỉnh ảnh GPT chỉ áp dụng sau khi chạy:

```bash
docker cp scripts/configure_openai_gpt_capabilities.py open-webui:/tmp/
docker exec open-webui python /tmp/configure_openai_gpt_capabilities.py --apply
```

Script lấy key từ kết nối OpenAI đã tồn tại trong WebUI, không ghi key vào Git
hay in ra terminal. Cần bảo đảm project OpenAI có quyền dùng GPT Image và quota
phù hợp trước khi bật.

Luồng ERP/MES (`erp_ai/observability.py`) đã nối trace bất đồng bộ sang Langfuse v2
(`/api/public/ingestion`, ẩn secret, không xuất dữ liệu dòng ERP thô). Nginx đã có request ID và log redaction baseline; container Langfuse
healthy vẫn không có nghĩa là đã có tracing end-to-end.

Luồng CAD là một tool integration tách biệt: Open WebUI/model phải được gán đúng MCP
tool trong chat hoặc model profile; bridge nhận lệnh qua Tailscale và điều khiển
FreeCAD trên máy local. Mất lịch sử chat không tự chứng minh bridge mất kết nối, nhưng
chat mới phải được gán tool lại theo cấu hình Open WebUI. Không coi FreeCAD MCP là một
Docker service trong stack này và không expose endpoint bridge ra Internet công cộng.


## 4. Snapshot hiện trạng

Snapshot Docker có evidence ngày 2026-09-09; Compose hiện hành là nguồn sự thật cho
cấu hình được commit. Stack Compose có tám service; FreeCAD MCP nằm ngoài Compose.

| Service | Cấu hình/runtime quan sát | Host exposure | Giới hạn hiện tại |
| --- | --- | --- | --- |
| vLLM | Image digest pin; `Qwen/Qwen2.5-14B-Instruct`; alias `qwen2.5-14b`; revision/tokenizer `cf98f3b…`; FP8 weight/KV; context 32K; `max-num-seqs=20`; prefix cache và native tool calling | `Docker internal only` | Chưa chứng minh capacity/SLO thực tế |
| Open WebUI | Image local `open-webui-htmp:libreoffice`; không công bố package version; một replica/volume | `Docker internal only` | Chưa có bằng chứng SSO, HA hoặc ACL RAG end-to-end |
| Tika | Image digest pin; task timeout 15 phút; read-only, tmpfs, cap-drop, memory/CPU/PID limits, healthcheck | Docker network | Chưa có queue, malware quarantine/CDR hoặc egress policy độc lập |
| Qdrant | Image digest pin; API key; một volume | `Docker internal only` | Một API key không tạo tenant isolation; chưa HA/snapshot restore nghiệm thu |
| Redis | Runtime image digest pin; password; AOF; một instance | `Docker internal only` | Chưa ACL/noeviction/HA; không phải semantic response cache |
| Langfuse | Runtime `2.95.11`, image digest pin; một web container | `127.0.0.1:3001` (loopback) | Đã nối trace ERP/MES (`erp_ai/observability.py`); chưa có OTel toàn stack & alerting |
| PostgreSQL | Runtime image digest pin; một volume | Docker network | Chưa HA/PITR/clean restore |
| Nginx | Runtime `1.31.5`, image digest pin; TLS, SSE không buffer, upload 100 MB, timeout 600 giây | `0.0.0.0/[::]:80,443` | Chưa HA hoặc lifecycle chứng chỉ; trace E2E chưa nối |
| FreeCAD MCP bridge | FreeCAD local; bridge qua Tailscale, do operator xác nhận | Tailnet, ngoài Compose/repo | Chưa có manifest, tool allowlist, healthcheck, audit, backup hoặc test evidence trong repo |

Healthcheck chỉ chứng minh process/endpoint sống tại một thời điểm; không chứng
minh security, high availability, RAG isolation, restore hay tải toàn công ty.

### Các điểm dễ hiểu sai

- `--max-num-seqs 20` là scheduler limit, không phải 20 user đồng thời được bảo đảm.
- Prefix caching tái sử dụng KV của prefix token trùng nhau, không trả lại semantic response.
- `REDIS_URL` hiện phục vụ state/token revocation/WebSocket coordination; repo
  không có Celery worker hoặc semantic cache.
- `VLLM_ATTENTION_BACKEND=FLASH_ATTN` thể hiện ý định; startup log/metric mới
  chứng minh backend thực sự được dùng.
- Speculative decoding chưa được cấu hình.
- Open WebUI dùng `VLLM_API_KEY` để gọi vLLM; key này không được ghi vào tài liệu/log.
- Tika là service thứ tám mới hơn snapshot tài liệu ngày 2026-09-04.

## 5. State và dữ liệu
- Compose hiện hành đặt Qwen revision/tokenizer revision `cf98f3b…`, context 32K và
  `--max-num-seqs=20`; các snapshot trước đó ghi khác là historical evidence.
- Một model trả lời rằng không thể điều khiển FreeCAD thường là dấu hiệu chat/model chưa
  được gán MCP tool, không phải bằng chứng bridge hoặc Tailscale đã hỏng.

| Dữ liệu | Nơi lưu hiện tại | Quan tâm khi scale |
| --- | --- | --- |
| User/chat/config/file Open WebUI | Compose named volume `open-webui-data` | Gắn một host; phải externalize nếu chạy nhiều replica |
| Vector/payload RAG | `qdrant-data` | Phải đồng bộ file gốc, embedding revision và ACL metadata |
| Redis state | `redis-data`, AOF | Không dùng làm nguồn dữ liệu nghiệp vụ duy nhất |
| Langfuse data | `langfuse-db-data` | Đã ghi trace ERP/MES (`emit_erp_trace`); chưa có OTel toàn stack |
| Model cache | `/var/lib/vllm/models` trên host | Revision có trong evidence/metadata nhưng Compose chưa enforce; cần manifest/registry |
| TLS key/cert | `nginx/certs/`, Git ignore | Nguồn cấp, SAN, hạn dùng và renewal chưa được mô tả |
| Backup | `backups/` cùng host, Git ignore | Mã hóa/checksum/preflight đã có; chưa có off-host immutable copy/clean-room restore nghiệm thu |
| CAD documents/tool state | Máy FreeCAD local và cấu hình MCP bridge, ngoài repo | Chưa có đường backup, ownership, retention hoặc export policy được ghi nhận |

`.env` có quyền `0600` và được Git ignore; fallback credential đã được xóa và backup mới không còn sao chép giá trị `.env`. Tuy nhiên, Compose vẫn đưa secret vào environment/command của container và `docker compose config` có thể render giá trị đó; đây là rủi ro lộ qua process, diagnostic output hoặc quyền Docker. Secret manager chưa được tích hợp và recovery key vẫn ở local `.secrets`/.
### Các lỗ hổng/rủi ro còn mở

 - Compose chỉ bắt buộc `VLLM_API_KEY`; các secret Qdrant/Redis/DB/WebUI chưa dùng cú pháp parameter-required nên cấu hình thiếu có nguy cơ khởi động với secret rỗng. Cần preflight fail-closed cho toàn bộ secret bắt buộc.
- `frontend` chưa đặt `internal: true`; Open WebUI tham gia mạng này nên cần kiểm soát egress và kiểm thử SSRF/egress. Chỉ host port 80/443 được công bố không đồng nghĩa đã giới hạn theo LAN/VPN/firewall.
- Nginx chưa có allowlist subnet/VPN, WAF hoặc SSO; TLS lifecycle/SAN và certificate expiry alert chưa được nghiệm thu.
- `ipc: host` của vLLM cần threat-model review; volume local và single-host là single points of failure.
- Open WebUI chưa chứng minh filter/identity server-side; Qdrant API key không ngăn cross-tenant access qua application.
- Langfuse đã ghi trace cho luồng ERP/MES (`erp_ai/observability.py`), nhưng chưa có OTel/metric/alerting toàn stack (gateway/RAG/GPT).
- Backup có encryption/checksum/fail-closed preflight, nhưng chưa có artifact mới được duyệt, off-host immutable copy hoặc clean-room restore đạt RPO/RTO.

- MCP bridge là đường điều khiển có thể tạo/sửa/xuất file CAD. Nó phải chỉ nghe trên
  Tailnet, xác thực riêng, giới hạn tool/file path và có audit; không dùng credential
  Open WebUI/vLLM làm thay cho xác thực bridge.
## 6. Những phát hiện quan trọng

### Benchmark chưa chứng minh capacity

Artifact ngày 2026-09-04 đặt offered load 1/4/8/16 RPS nhưng achieved throughput
chỉ khoảng 0,35/0,61/0,85/1,06 request/s. Harness dùng 10-32 mẫu, ghi target p95
nhưng chấm mean/minimum, dùng threshold trong code khác threshold công bố, không
fail khi command/parser lỗi và thiếu E2E/queue/memory/quality. Không dùng report
này để cam kết số user hoặc SLO.

### Test RAG chưa chứng minh authorization

`scripts/rag_leakage_test.py` tự tạo vector, tự gắn `tenant_id` filter và gọi
thẳng Qdrant. Nó chỉ chứng minh Qdrant áp dụng filter được gửi vào, không chứng
minh Open WebUI luôn tạo filter đúng hoặc user trái quyền không thể
list/retrieve/generate/delete dữ liệu.

### Lịch sử: backup/restore chưa đạt chuẩn DR

Các nhận định dưới đây là phát hiện lịch sử trước đợt hardening 2026-09-09: script từng hard-code path/volume, có archive Open WebUI 87 byte, backup từng chứa `.env` plaintext, restore từng fail-open và xử lý sai collection có dấu gạch dưới. Hardening hiện đã thêm resolve volume, encryption, checksum, size/tar validation và clean-room preflight; artifact backup mới và clean-room restore đạt RPO/RTO vẫn chưa được nghiệm thu.

## Phát triển Web UI với hot reload

Frontend dev dùng đúng commit Open WebUI được pin trong `Dockerfile.openwebui-speed-runtime`.
Chạy lần đầu từ thư mục dự án:

```bash
bash scripts/setup_openwebui_dev.sh
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d open-webui-dev
```

Mở `http://127.0.0.1:5173`. Sửa các component trong `open-webui-dev/src/`;
Vite sẽ cập nhật trình duyệt mà không build Docker. Frontend dev proxy API và
WebSocket tới container `open-webui` đang chạy. Lần đầu cần tải source và cài
Node dependencies; những lần sau dùng lại volume `open-webui-dev-node-modules`.
Xem log bằng `docker compose -f docker-compose.yml -f docker-compose.dev.yml logs -f open-webui-dev`.
Nếu mở trình duyệt từ máy khác, chuyển tiếp cổng bằng
`ssh -L 5173:127.0.0.1:5173 admin@<ten-may-chu>` rồi mở cùng địa chỉ trên máy đó.

Để dừng riêng frontend dev:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml stop open-webui-dev
```

Source dev nằm trong `open-webui-dev/` và được gitignore. Các sửa đổi ở đây
không tự đi vào release image; chuyển thay đổi cần giữ lại thành patch hoặc
cập nhật quy trình build release. Cổng dev chỉ mở trên loopback của host.

## 7. Vấn đề phải giải quyết trước khi mở rộng toàn công ty

| Ưu tiên | Nhóm | Điều phải hoàn tất |
| --- | --- | --- |
| P0 | Kiến trúc | Chọn pilot có downtime hay shared platform HA; loại single point of failure không được chấp nhận |
| P0 | Capacity | Benchmark fail-closed, workload thật, goodput đạt SLO, soak và headroom |
| P0 | IAM | SSO/IdP, MFA, group mapping, offboarding, admin/break-glass |
| P0 | RAG governance | ACL deny-by-default và cross-tenant test qua application path |
| P0 | Secret/supply chain | Xóa fallback, rotate secret, secret manager, pin image/model/embedding, SBOM/scan |
| P0 | Observability | Trace end-to-end, redaction, metrics/log/audit, alert và owner |
| P0 | DR | Backup mã hóa/off-host và restore sạch đạt RPO/RTO |
| P0 | Network | Chỉ gateway được expose; segmentation, firewall, IPv4/IPv6 scan, negative-auth |
| P1 | Data plane | External/shared state, Qdrant/Redis/Postgres topology và failover phù hợp |
| P1 | Gateway/ingestion | Gateway HA/rate limit; Tika sandbox/quota/queue/malware controls |
| P1 | Operations/cost | On-call, incident drill, usage attribution, quota và demand forecast |
| P2 | AI quality | Eval tiếng Việt/RAG/tool theo use case và human feedback |

| P0 khi mở rộng CAD | FreeCAD MCP | Inventory bridge/tool scope, Tailnet ACL, auth, tool/file allowlist, audit, backup/export và test create/save/recover |
Chi tiết kiểm thử và điều kiện đóng nằm trong [`RUNBOOK.md`](./RUNBOOK.md).

## 8. Kiến trúc mục tiêu khi thành shared service

```mermaid
flowchart TD
    U["Users / API clients"] --> I["Corporate IdP + WAF/LB"]
    I --> G["HA API Gateway"]
    G --> A["Stateless Web/API replicas"]
    A --> MR["Model router / admission control"]
    MR --> VA["vLLM pool A"]
    MR --> VB["vLLM pool B"]
    A --> IQ["Document ingestion queue"]
    IQ --> TP["Isolated Tika workers"]
    A --> QD["Qdrant cluster"]
    A --> RH["Redis HA, workload-separated"]
    A --> DS["HA database + object storage"]
    A --> OT["Metrics, logs, traces, audit"]
```

Các quyết định bắt buộc: N+1 GPU hoặc failover được phê duyệt; router hiểu queue,
token budget và tenant quota; web/API stateless; stateful service có replication
và backup; ingestion tách khỏi interactive traffic; canary/rollback giữ tương
thích API/model alias/schema. Hai container trên cùng host không được gọi là HA.

## 9. Lộ trình ngắn

1. **Đóng P0:** pin artifact, xử lý secret/network, sửa benchmark/RAG/DR và nối tracing.
2. **Pilot:** 1-2 phòng ban, dữ liệu đã phân loại, quota rõ; quality/load/failure/soak test.
3. **Shared platform:** IdP/gateway HA, app stateless, model router/GPU pool,
   clustered state, isolated ingestion và central observability.
4. **Rollout theo wave:** mỗi đợt có owner, ACL review, capacity gate; kiểm tra sau
   24 giờ và 7 ngày trước khi mở đợt tiếp theo.

Không ghi “latest version” bằng một tag moving trong tài liệu. Release mới nhất
được phép chạy phải là digest/revision đã qua staging và được ghi trong release
manifest; đó mới là “latest approved” của doanh nghiệp.
