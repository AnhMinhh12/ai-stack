# LOCAL AI STACK TRÊN NVIDIA GB10

> 01/01/2027 — Qwen giữ suy luận mặc định khi hỏi tiếp. Với Office, chế độ trả lời ngắn tự động chỉ dùng khi công cụ xác nhận chỉ cần tệp và các điều kiện kiểm tra cho phép. Dữ liệu vượt giới hạn chuyển tiếp sẽ báo lỗi thay vì xuất một phần âm thầm. [Kết quả](docs/PLAN.md).

> 30/12/2026 — [Bàn giao Qwen và Docs](docs/QWEN-DOCS-HANDOFF-20261230.md). Docs chỉ lấy metadata sau kiểm tra quyền. Qwen từ chối lô tệp không đầy đủ. Lớp HTTP yêu cầu identity trên đĩa chưa nạp khi bàn giao.

> 30/12/2026 — Chrome 159 trên WebUI 0.14.3 đã kiểm tra chọn và bỏ chọn lịch sử, Docs, Qwen Web, sandbox, Excel v1/v2 và cuộn ERP. [Chi tiết và giới hạn](docs/PLAN.md).

> 30/12/2026 — Open WebUI 0.14.3 dùng [image theo digest](release-image.env) và mã bind mount. Image đã bổ sung thư viện tạo Office/PDF và xem trước slide. [Kiểm tra image](scripts/check_webui_image.sh) chạy 156 ca cô lập trước khi ghi manifest. [Phạm vi kiểm chứng](docs/PLAN.md).

> 29/12/2026 — Qwen Office có 4 mẫu executive, industrial, minimal, htmp, kiểm tra bố cục bằng Qwen nội bộ và chỉnh theo phiên bản. [Mẫu trước/sau, cách dùng và phạm vi](docs/evidence/QWEN-OFFICE-V2-20261229/README.md).

> 29/12/2026 — Qwen tự chọn [skill Office](qwen_chat/office/NOTICE.md) cho PowerPoint, Word, Excel. [Mẫu và giới hạn](docs/evidence/QWEN-OFFICE-20261229/README.md).

> 29/12/2026 — Qwen có thẻ tải Excel, Word và PowerPoint. Với PPTX do công cụ báo cáo tạo, nút xem trước mở [trình chiếu có ảnh thu nhỏ](docs/evidence/QWEN-SLIDES-20261229/preview.png), chuyển trang bằng phím mũi tên và thoát bằng Esc. [Mẫu 15 trang](docs/evidence/QWEN-SLIDES-20261229/Ke-hoach-Q1.pdf).

> 29/12/2026 · [Đối chiếu ITG2 và 200 màn hình](docs/evidence/ITG2-20261229/README.md). Phân biệt số LSX, số WO, SL NG và SL đăng ký lỗi. 13 báo cáo tra cứu đã có diễn giải từ dữ liệu xác minh qua `answer_summary`. Golden giả lập đạt 221/221. Kết quả live cũ dùng bộ 219 ca.

> Cập nhật: **2026-12-28**
>
> Phạm vi: `/home/admin/ai-stack`
>
> Trạng thái: **lab/pilot đang hoạt động. Luồng ERP/MES dùng Pipe `htmp-erp-agent-staging` chạy `Qwen/Qwen4-35B-A3B-FP8` (`vllm`), Redis `SessionStateStore`, 69 hợp đồng semantic, 65 báo cáo và 7 role phòng ban. Rollout toàn công ty còn chờ đóng P0 trong `RUNBOOK.md`.**

Chọn **ERP/MES** để tra cứu nghiệp vụ qua Pipe hoặc **Qwen – Hỏi đáp** để chat trực tiếp với cùng model nội bộ `qwen4-35b-a3b`. GPT hiển thị theo quyền.
Từ 17/12, Qwen giữ suy luận low ở lượt đầu để tự quyết định tra cứu và [giới hạn suy luận sau khi đọc web](docs/QWEN_BASELINE.md#gb10-17122026) trong chế độ tự động. ERP/MES giữ suy luận low và giảm metadata gửi trùng. Xem [kết quả đo](docs/QWEN_BASELINE.md#latency-17122026).

Qwen chọn công cụ tạo file và biểu đồ theo tệp dữ liệu và yêu cầu gần đây. Ảnh đơn lẻ không tự bật sandbox. Backend đo số token theo 2 tầng trước mỗi lượt sinh, ưu tiên đoạn tài liệu liên quan, chặn dữ liệu nhị phân lỗi mã hóa từ Chat tạm và phân tích hình học CAD `.step`/`.stp` thực tế qua `inspect_step()` trong `qwen-sandbox` (OpenCASCADE `cascadio` + `trimesh`, dựng 4 góc chiếu PNG). Xem [giới hạn và cách kiểm tra](RUNBOOK.md#qwen-22122026). Với trang web dài, Qwen ưu tiên đoạn liên quan và phần giải thích liền kề. [Đo trên 100 câu và tải hỗn hợp](docs/QWEN_BASELINE.md#đo-trên-100-câu-và-tải-hỗn-hợp-ngày-17122026).

Với bài toán lập trình hoặc phân tích file, Qwen có thể gọi tool `run_code` chạy trong container cô lập `qwen-sandbox` (mạng `internal: true` không egress, `read_only`, non-root) tích hợp sẵn `ruff`, `mypy`, `pytest`, `sqlite3`, `pandas`, `matplotlib`, OCR offline tiếng Việt/Anh cho PDF scan (`tesseract-ocr-vie`) và OpenCASCADE (`cascadio` + `trimesh`) cho CAD STEP để tự kiểm chứng mã hoặc phân tích dữ liệu trước khi trả lời. [Vận hành và cờ tắt](RUNBOOK.md#qwen-22122026).

Với chat mới, Qwen tự quyết định khi nào cần tra web. Với câu hỏi tổng hợp, Qwen được hướng dẫn tìm nhiều góc nhìn, đọc bài gốc khi có thể, dẫn nguồn cạnh từng ý và phân tích tác động theo ngữ cảnh hội thoại. Qwen có thể chạy song song tối đa ba lệnh web độc lập trong mỗi nhóm, lọc đường dẫn thiếu tên miền, loại URL redirect nội bộ Google (`/goto`, `/url`) và có thể tìm tối đa 10 kết quả mỗi truy vấn theo thứ tự ưu tiên **RSS (tin theo ngày) → Serper.dev (Google Search JSON API qua `SERPER_API_KEY`) → SearXNG nội bộ (dự phòng) → DDGS (dự phòng cuối)**. Với quyền tự động và đủ công cụ, backend đọc song song tối đa ba trang HTTPS đã qua kiểm tra (bỏ qua domain login-wall mạng xã hội như Facebook/Instagram/TikTok/Threads/LinkedIn khi tự động đọc trước). Khi hai trang đầu khớp từ khóa, Qwen có thể bỏ qua trang đọc trước thứ ba nếu trang này phản hồi chậm. [Chi tiết vận hành](RUNBOOK.md#truy-hồi-web-17122026). Từ khóa tìm kiếm được gửi ra ngoài (đã có DLP guard chặn dữ liệu nội bộ trước khi gọi API). Hãy tắt tìm kiếm web khi xử lý nội dung nhạy cảm.
Với tin tổng quát thuộc [các chủ đề đã cấu hình](qwen_chat/feeds.json), Qwen ưu tiên bài có ngày đăng hôm nay theo giờ Việt Nam từ RSS công khai khi dùng DDGS Auto. Ngày đăng có thể khác ngày diễn ra sự kiện. Danh sách nguồn trên giao diện gồm cả ứng viên chưa đọc. Phạm vi hiện tại lấy từ các báo đã cấu hình trong `qwen_chat/feeds.json` (VnExpress, Thanh Niên, Dân Trí, GenK cho mục công nghệ; VnExpress cho các mục còn lại).
Khi Qwen đọc một URL đã có trong kết quả tìm kiếm, thông báo lỗi JSON và trang không còn chỗ trích đoạn sẽ không nhận mã nguồn của bài. Kết quả tìm kiếm vẫn giữ mã riêng. Xem [đo thử Qwen](docs/QWEN_BASELINE.md).


Một tích hợp CAD đang hoạt động ngoài repository: FreeCAD chạy trên máy local của
người dùng, được Open WebUI kết nối qua MCP bridge trên mạng Tailscale. Tích hợp này
có thể cho phép model gọi tool tạo/chỉnh mô hình thay vì chỉ hướng dẫn bằng văn bản.
Bridge, endpoint, cơ chế xác thực, tool schema và file CAD không nằm trong workspace
này; repo chưa thể tái tạo, kiểm tra health hoặc sao lưu nó. Xem
[`docs/freecad-mcp-local.md`](./docs/freecad-mcp-local.md) trước khi vận hành hay mở
rộng tích hợp này.

## Kết quả ERP/MES gần nhất

- **16/12/2026 (Nâng ERP Baseline UI lên `31/36`):** xử lý thêm 4 nhóm lỗi ERP trên `Qwen4-35B-A3B-FP8` (tăng từ `27/36` → **31/36 (`86,1%`)**); sau đó nâng `vllm` lên `--max-model-len 32768`, `--kv-cache-dtype fp8`, MTP 3 (`--max-num-seqs 12`) và xác nhận tải hỗn hợp Qwen + ERP 12 phiên đồng thời đạt **24/24** (23/12). [Nhật ký chi tiết](docs/PLAN.md)
- **15/12/2026 (Chuyển `Qwen4-35B-A3B-FP8` & cắt gọn workaround cũ):** chuyển staging sang `Qwen/Qwen4-35B-A3B-FP8` (`--gpu-memory-utilization 0.62`, RAM `87/121 GiB`, trống `34 GiB`), chuyển `session_state` sang Redis, tạo khung `SkillRegistry`, và gỡ bỏ các rule/nudge cũ viết cho `qwen2.5-14b`. Đối chứng A/B live 36 ca Baseline UI tăng từ `Qwen2.5-14B` **18/36 (`50,0%`, `p50=18,68 s`)** → `Qwen4-35B-A3B-FP8` **25/36** → sau cắt gọn **27/36 (`75,0%`, `p50=12,16 s`, `p95=35,63 s`)**. [So sánh A/B](docs/evidence/UI-BASELINE-V1/ab-qwen4-before-vs-pruned-20261215.md)
- **14/12/2026 (Phủ 65 báo cáo & 219 ca live):** hoàn tất 69 hợp đồng semantic + 65 báo cáo (**44/45** màn MES/QC phạm vi `IT.ERP`), đạt **190/219 (`86,8%`)** live backend và ổn định 13/13 ca MES sang kỳ đã chốt. [Ma trận độ phủ](docs/ERP_MES_COVERAGE.md)

## 1. Mục tiêu và cách đọc tài liệu

Dự án cung cấp nền tảng AI nội bộ chạy tại chỗ trên **NVIDIA GB10** (121 GiB unified RAM): nhân viên chat với LLM cục bộ (`Qwen/Qwen4-35B-A3B-FP8` trên vLLM), tải tài liệu và tra cứu ERP/MES qua Open WebUI.

Các tài liệu chuẩn của repository gồm:

- `README.md` (file này): bối cảnh, kiến trúc tổng quan và hiện trạng.
- [`AGENTS.md`](./AGENTS.md): quy tắc làm việc, ranh giới sửa ERP/GPT và lệnh kiểm thử chuẩn.
- [`RUNBOOK.md`](./RUNBOOK.md): thông số phần cứng GB10, triển khai, vận hành và production gate.
- [`docs/erp.md`](./docs/erp.md): kiến trúc truy vấn ERP/MES, phân lớp mở rộng A → D, trạng thái và giới hạn xuất file.
- [`docs/ERP_MES_COVERAGE.md`](./docs/ERP_MES_COVERAGE.md): ma trận độ phủ 69 hợp đồng semantic, 65 báo cáo và kiểm kê đối soát.
- [`docs/ERP_CHANGE_CHECKLIST.md`](./docs/ERP_CHANGE_CHECKLIST.md): quy trình kiểm tra khi thay đổi nghiệp vụ ERP/MES.
- [`docs/PLAN.md`](./docs/PLAN.md): trạng thái blocker hạ tầng và nhật ký các mốc triển khai.
- [`docs/freecad-mcp-local.md`](./docs/freecad-mcp-local.md): ghi chú tích hợp FreeCAD MCP bridge chạy ngoài repo qua Tailscale.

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
    N --> W["Open WebUI<br/>source build + LibreOffice/Matplotlib + Pipes"]
    W -->|"OpenAI-compatible API"| V["vLLM<br/>Qwen4-35B-A3B-FP8 (32K, MTP 3)"]
    W -->|"GPU Embed + Rerank :8001"| VE["vllm-embed<br/>BGE-M3 + BGE-Reranker-v2-M3"]
    W -->|"run_code / OCR / CAD STEP"| SB["qwen-sandbox<br/>(internal, no egress)"]
    W -->|"Auto: Serper.dev -> SearXNG -> DDGS"| WS["Serper.dev API / SearXNG"]
    W -->|"htmp-erp-agent-staging<br/>erp_ai semantic layer (read-only)"| E["PostgreSQL ERP/MES<br/>3SERP_HTMP_DATA"]
    W -->|"RAG / semantic catalog BGE-M3"| Q["Qdrant"]
    W -->|"document extraction"| T["Apache Tika"]
    W -->|"SessionStateStore / WebSocket"| R["Redis"]
    W -->|"gpt-5.6-luna Responses API"| O["OpenAI API"]
    W -->|"MCP qua tailnet"| M["FreeCAD MCP bridge\n(máy local, ngoài repo)"]
    M --> F["FreeCAD GUI\n(máy local)"]
    L["Langfuse v2"] --> P["PostgreSQL 15"]
    W -->|"ERP trace (observability.py)"| L
```

Luồng chat ERP/MES: model profile duy nhất `htmp-erp-agent-staging` đi qua Pipe
trực tiếp [`functions/htmp_erp_agent_pipe.py`](./functions/htmp_erp_agent_pipe.py), dùng `erp_ai/`
(69 hợp đồng semantic + 65 báo cáo, 7 role phòng ban) truy hồi ứng viên từ BM25 + metadata
3SERP + Qdrant (`htmp_erp_semantic_catalog`, embedding `BAAI/bge-m3`), gọi `vLLM` (`qwen4-35b-a3b`) lập plan JSON
có tham số và thực thi qua adapter PostgreSQL chỉ đọc trước khi dựng Rich UI / bảng xác định.
Xem chi tiết tại [`docs/erp.md`](./docs/erp.md) và [`docs/ERP_MES_COVERAGE.md`](./docs/ERP_MES_COVERAGE.md).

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

`docker-compose.yml` hiện hành là nguồn sự thật cho cấu hình được commit. Stack Compose gồm **11 service**; FreeCAD MCP nằm ngoài Compose.

| Service | Cấu hình/runtime hiện hành | Host exposure | Giới hạn hiện tại |
| --- | --- | --- | --- |
| vLLM (`vllm-engine`) | Image digest pin; `Qwen/Qwen4-35B-A3B-FP8` (`qwen4-35b-a3b`); revision `96ea0a8…`; FP8 KV cache; context `32768`; `max-num-seqs=12`; `gpu-memory-utilization=0.62`; prefix cache, MTP 3 (`speculative-config`) và native tool/reasoning parser | `Docker internal only` | Đã chạy soak hỗn hợp 12 phiên đồng thời (đỉnh KV `97,70%`); chưa có SLO toàn công ty |
| vllm-embed | Image digest pin (`rag_gpu/server.py`, cổng `8001`); phục vụ đồng thời GPU `BAAI/bge-m3` (`/v1/embeddings`) và `BAAI/bge-reranker-v2-m3` (`/v1/rerank`) trên 1 CUDA context (`~3,99 GiB`) | `Docker internal only` | Một replica trên cùng GPU GB10 |
| Open WebUI | Image digest pin (`HTMP_OPEN_WEBUI_IMAGE`, build sạch từ source gồm UI HTMP + LibreOffice + Matplotlib); một replica/volume | `Docker internal only` | Chưa có SSO, HA hoặc ACL RAG end-to-end |
| qwen-sandbox | Container cô lập (`sandbox-net` `internal: true`, `read_only`, `cap_drop: ALL`, non-root, `1536m` RAM); chạy `run_code`, `ruff`/`mypy`/`pytest`, OCR PDF tiếng Việt, CAD STEP (`cascadio`+`trimesh`) | `Docker internal only` | Dùng local image tag `htmp/qwen-sandbox:local` trong Compose (chưa pin digest) |
| SearXNG | `searxng/searxng:latest` trên mạng `search`; đóng vai trò fallback nội bộ sau `Serper.dev` cho Qwen web search | `Docker internal only` | Tag `latest` chưa pin digest SHA-256 |
| Tika | Image digest pin; task timeout 15 phút; read-only, tmpfs, cap-drop, memory/CPU/PID limits, healthcheck | `Docker internal only` | Chưa có queue, malware quarantine/CDR |
| Qdrant | Image digest pin; API key bắt buộc; một volume | `Docker internal only` | Một API key không tạo tenant isolation; chưa HA/snapshot restore nghiệm thu |
| Redis | Image digest pin; password bắt buộc; AOF; một instance | `Docker internal only` | Chưa ACL/noeviction/HA; không phải semantic response cache |
| Langfuse | Image digest pin; một web container | `127.0.0.1:3001` (loopback) | Đã nối trace ERP/MES (`erp_ai/observability.py`); chưa có OTel toàn stack & alerting |
| PostgreSQL (`langfuse-db`) | Image digest pin; một volume | `Docker internal only` | Chưa HA/PITR/clean restore |
| Nginx | Image digest pin; TLS, SSE không buffer, upload 100 MB, timeout 600 giây | `0.0.0.0/[::]:80,443` | Chưa HA hoặc lifecycle chứng chỉ; trace E2E chưa nối |
| FreeCAD MCP bridge | FreeCAD local; bridge qua Tailscale, do operator xác nhận | Tailnet, ngoài Compose/repo | Chưa có manifest, tool allowlist, healthcheck, audit, backup hoặc test evidence trong repo |

Healthcheck chỉ chứng minh process/endpoint sống tại một thời điểm; không chứng
minh security, high availability, RAG isolation, restore hay tải toàn công ty.

### Các điểm dễ hiểu sai

- `--max-num-seqs 12` là scheduler limit dùng chung cho Qwen + ERP, không phải cam kết SLO cho mọi độ dài prompt.
- Prefix caching tái sử dụng KV của prefix token trùng nhau, không trả lại semantic response.
- `REDIS_URL` phục vụ session state (`SessionStateStore` ERP), WebSocket coordination và token revocation; repo không có Celery worker hoặc semantic response cache.
- Speculative decoding **đã bật** cho `Qwen4-35B-A3B-FP8` bằng MTP 3 (`--speculative-config '{"method": "mtp", "num_speculative_tokens": 3}'`).
- Open WebUI dùng `VLLM_API_KEY` để gọi cả `vllm` và `vllm-embed`; key này không được ghi vào tài liệu/log.

## 5. State và dữ liệu
- Compose hiện hành đặt `Qwen/Qwen4-35B-A3B-FP8` revision `96ea0a8…`, context `32768`, `--max-num-seqs=12` và MTP 3; các snapshot cũ hơn (`Qwen2.5-14B`, `16384`, `max-num-seqs=20`) chỉ là historical evidence.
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

- Các secret chính trong Compose (`VLLM_API_KEY`, `WEBUI_SECRET_KEY`, `QDRANT_API_KEY`, `REDIS_PASSWORD`, `POSTGRES_*`, `NEXTAUTH_SECRET`, `SALT`, `ENCRYPTION_KEY`, `HTMP_DB_*`) đã dùng cú pháp fail-closed `:?must be set`, nhưng vẫn truyền qua environment của container và chưa tích hợp secret manager tập trung.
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

### Tài liệu nội bộ (16/12/2026)

Chọn **Tài liệu nội bộ** (`htmp-docs`) và nhập câu hỏi dạng văn bản. Có thể hỏi theo chủ đề, nêu tên đầy đủ kèm đuôi tệp hoặc yêu cầu so sánh tối đa ba tệp. Câu hỏi tiếp nối như “Còn phạm vi của tài liệu đó?” dùng lại ID nguồn trong phản hồi gần nhất, kiểm tra lại quyền và đọc từ kho. Hệ thống không dùng nội dung câu trả lời cũ làm bằng chứng. Nêu lại tên tệp nếu đổi chủ đề hoặc nguồn chưa rõ.

Tìm theo chủ đề kết hợp SQLite FTS5/BM25 trong RAM với vector Qdrant. Backend xếp hạng cụm từ, đối chiếu đoạn trích với văn bản lưu trong Knowledge và tạo liên kết mở tệp. Chỉ ghi số trang khi đoạn có metadata trang. Qwen nội bộ chọn nguồn và giải thích trong cùng một lần gọi. Đối chiếu phần diễn giải với bản gốc trước khi áp dụng. Không dùng web hay tệp đính kèm của lượt chat. Quyền thấy model độc lập với quyền kho.

[Kiểm kê và đánh giá](docs/evidence/DOCS-20261216/README.md)

### Menu, báo cáo, hiệu lực và đồng bộ ISO · 16/12/2026

Dấu cộng của Tài liệu nội bộ và ERP/MES mở mẫu câu riêng. Qwen và GPT giữ đính kèm, nút ✧ mở mẫu câu. Chọn mẫu để điền văn bản, bổ sung yêu cầu và tự gửi.

Trong Tài liệu nội bộ có thể yêu cầu “Xuất Excel tổng hợp …”, “Tạo PowerPoint từ …”, “Xuất Word tóm tắt …”. Tệp gồm phần tổng hợp khi có, dẫn chứng và đường dẫn nội bộ, không sao chép toàn bộ nội dung gốc. Để đối chiếu hai bản, ghi đủ hai tên tệp theo thứ tự mong muốn. Bản so sánh lấy mẫu khác biệt trong 50.000 ký tự đầu mỗi bản, không so sánh ảnh, định dạng và công thức.

“Kiểm tra hiệu lực của …” nêu thông tin in trên văn bản nếu đọc được, tách khỏi trạng thái duyệt. Danh sách phê duyệt hiện trống nên chưa xác nhận phiên bản nào có hiệu lực chính thức. Tìm kiếm thông thường có thể trả cả phiên bản cũ. Đồng bộ theo giờ đọc thư mục ISO cục bộ và giữ bản cũ. Xem [hướng dẫn vận hành](RUNBOOK.md) để kiểm tra nguồn, lịch và phê duyệt.
