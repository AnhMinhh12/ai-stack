"""Unified GPU inference service for Open WebUI RAG: BAAI/bge-m3 embeddings + BAAI/bge-reranker-v2-m3.

Runs inside the pinned vllm/vllm-openai CUDA image using a single CUDA context (~3 GiB total
unified memory for both FP16 models) instead of spawning two separate vLLM engines.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import time
from typing import Any

import torch
import torch.nn.functional as F
import uvicorn
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from transformers import AutoModel, AutoModelForSequenceClassification, AutoTokenizer

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("rag_gpu")

EMBED_MODEL_ID = os.environ.get("EMBED_MODEL_ID", "BAAI/bge-m3")
EMBED_MODEL_PATH = os.environ.get(
    "EMBED_MODEL_PATH",
    "/root/.cache/huggingface/hub/models--BAAI--bge-m3/snapshots/5617a9f61b028005a4858fdac845db406aefb181",
)
RERANK_MODEL_ID = os.environ.get("RERANK_MODEL_ID", "BAAI/bge-reranker-v2-m3")
RERANK_MODEL_PATH = os.environ.get(
    "RERANK_MODEL_PATH",
    "/root/.cache/huggingface/hub/models--BAAI--bge-reranker-v2-m3/snapshots/953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
)
API_KEY = os.environ.get("VLLM_API_KEY", "").strip()
EMBED_BATCH_SIZE = max(1, int(os.environ.get("RAG_GPU_EMBED_BATCH_SIZE", "32")))
RERANK_BATCH_SIZE = max(1, int(os.environ.get("RAG_GPU_RERANK_BATCH_SIZE", "32")))
EMBED_MAX_LENGTH = max(128, int(os.environ.get("RAG_GPU_EMBED_MAX_LENGTH", "2048")))
RERANK_MAX_LENGTH = max(128, int(os.environ.get("RAG_GPU_RERANK_MAX_LENGTH", "1024")))

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
DTYPE = torch.float16 if DEVICE == "cuda" else torch.float32

app = FastAPI(title="HTMP RAG GPU Service", docs_url=None, redoc_url=None, openapi_url=None)

_gpu_lock = asyncio.Lock()
_embed_tokenizer: Any = None
_embed_model: Any = None
_rerank_tokenizer: Any = None
_rerank_model: Any = None


def _verify_auth(authorization: str | None) -> None:
    if not API_KEY:
        return
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = authorization[7:].strip()
    if not hmac.compare_digest(token, API_KEY):
        raise HTTPException(status_code=401, detail="Invalid API key")


def _load_models() -> None:
    global _embed_tokenizer, _embed_model, _rerank_tokenizer, _rerank_model
    import gc

    t0 = time.monotonic()
    if DEVICE == "cuda":
        # Retain primary CUDA context before loading large CPU checkpoints on UMA (GB10).
        _ = torch.zeros(1, device="cuda")
    log.info("Loading embedding model from %s on %s (%s)...", EMBED_MODEL_PATH, DEVICE, DTYPE)
    _embed_tokenizer = AutoTokenizer.from_pretrained(EMBED_MODEL_PATH, local_files_only=True)
    _embed_model = AutoModel.from_pretrained(
        EMBED_MODEL_PATH,
        local_files_only=True,
        dtype=DTYPE,
        low_cpu_mem_usage=True,
    ).to(DEVICE).eval()
    gc.collect()

    log.info("Loading reranker model from %s on %s (%s)...", RERANK_MODEL_PATH, DEVICE, DTYPE)
    _rerank_tokenizer = AutoTokenizer.from_pretrained(RERANK_MODEL_PATH, local_files_only=True)
    _rerank_model = AutoModelForSequenceClassification.from_pretrained(
        RERANK_MODEL_PATH,
        local_files_only=True,
        dtype=DTYPE,
        low_cpu_mem_usage=True,
    ).to(DEVICE).eval()
    gc.collect()
    if DEVICE == "cuda":
        torch.cuda.empty_cache()
    log.info("Both RAG GPU models ready in %.2fs", time.monotonic() - t0)


@app.on_event("startup")
def on_startup() -> None:
    _load_models()


@app.get("/health")
def health() -> dict[str, Any]:
    ready = _embed_model is not None and _rerank_model is not None
    if not ready:
        raise HTTPException(status_code=503, detail="Models not loaded")
    return {
        "status": "ok",
        "device": DEVICE,
        "embed_model": EMBED_MODEL_ID,
        "rerank_model": RERANK_MODEL_ID,
    }


@app.get("/v1/models")
def list_models(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _verify_auth(authorization)
    return {
        "object": "list",
        "data": [
            {"id": EMBED_MODEL_ID, "object": "model", "owned_by": "local"},
            {"id": RERANK_MODEL_ID, "object": "model", "owned_by": "local"},
        ],
    }


class EmbeddingRequest(BaseModel):
    model: str = EMBED_MODEL_ID
    input: str | list[str]
    encoding_format: str | None = None


def _encode_embeddings_sync(texts: list[str]) -> tuple[list[list[float]], int]:
    all_vecs: list[list[float]] = []
    total_tokens = 0
    with torch.inference_mode():
        for i in range(0, len(texts), EMBED_BATCH_SIZE):
            batch = texts[i : i + EMBED_BATCH_SIZE]
            enc = _embed_tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=EMBED_MAX_LENGTH,
                return_tensors="pt",
            )
            total_tokens += int(enc["attention_mask"].sum().item())
            enc = {k: v.to(DEVICE, non_blocking=True) for k, v in enc.items()}
            out = _embed_model(**enc)
            # BAAI/bge-m3 uses CLS pooling + L2 normalization
            cls_emb = out.last_hidden_state[:, 0]
            cls_emb = F.normalize(cls_emb.float(), p=2, dim=-1)
            all_vecs.extend(cls_emb.cpu().tolist())
    return all_vecs, total_tokens


@app.post("/v1/embeddings")
async def create_embeddings(
    req: EmbeddingRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    _verify_auth(authorization)
    texts = [req.input] if isinstance(req.input, str) else list(req.input)
    if not texts:
        return {"object": "list", "data": [], "model": req.model, "usage": {"prompt_tokens": 0, "total_tokens": 0}}
    async with _gpu_lock:
        vecs, total_tokens = await asyncio.to_thread(_encode_embeddings_sync, texts)
    return {
        "object": "list",
        "data": [
            {"object": "embedding", "index": idx, "embedding": vec}
            for idx, vec in enumerate(vecs)
        ],
        "model": req.model,
        "usage": {"prompt_tokens": total_tokens, "total_tokens": total_tokens},
    }


class RerankRequest(BaseModel):
    model: str = RERANK_MODEL_ID
    query: str
    documents: list[Any] = Field(default_factory=list)
    top_n: int | None = None


def _rerank_sync(query: str, docs: list[str]) -> list[float]:
    scores: list[float] = []
    with torch.inference_mode():
        for i in range(0, len(docs), RERANK_BATCH_SIZE):
            batch_docs = docs[i : i + RERANK_BATCH_SIZE]
            enc = _rerank_tokenizer(
                [query] * len(batch_docs),
                batch_docs,
                padding=True,
                truncation=True,
                max_length=RERANK_MAX_LENGTH,
                return_tensors="pt",
            )
            enc = {k: v.to(DEVICE, non_blocking=True) for k, v in enc.items()}
            logits = _rerank_model(**enc, return_dict=True).logits.view(-1).float()
            probs = torch.sigmoid(logits)
            scores.extend(probs.cpu().tolist())
    return scores


@app.post("/v1/rerank")
async def rerank_documents(
    req: RerankRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    _verify_auth(authorization)
    docs = [d["text"] if isinstance(d, dict) and "text" in d else str(d) for d in req.documents]
    if not docs:
        return {"model": req.model, "results": []}
    async with _gpu_lock:
        scores = await asyncio.to_thread(_rerank_sync, req.query, docs)
    ranked = sorted(
        [{"index": idx, "relevance_score": float(score)} for idx, score in enumerate(scores)],
        key=lambda x: x["relevance_score"],
        reverse=True,
    )
    if req.top_n is not None and req.top_n > 0:
        ranked = ranked[: req.top_n]
    return {"model": req.model, "results": ranked}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8001"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")
