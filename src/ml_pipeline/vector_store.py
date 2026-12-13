"""Векторная база знаний «СтартСтада» на Qdrant (локальный режим) + fastembed.

Коллекции:
  - vet_protocols: чанки ветеринарных регламентов из ml-pipeline/knowledge_base/
    (детерминированные uuid5-ID, SHA-256 защита от переиндексации неизменённых файлов)
  - cow_memory: долгосрочная память инцидентов по каждой корове (payload-фильтр cow_id)

Клиент открывается лениво и закрывается после операции (локальный режим держит file-lock).
"""
from __future__ import annotations

import hashlib
import logging
import re
import uuid
from contextlib import contextmanager
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, FieldCondition, Filter, MatchValue, PointStruct, VectorParams

log = logging.getLogger("vector_store")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
QDRANT_PATH = PROJECT_ROOT / "qdrant_storage"
KB_DIR = Path(__file__).resolve().parent / "knowledge_base"

VET_COLLECTION = "vet_protocols"
MEMORY_COLLECTION = "cow_memory"
EMBED_DIM = 384  # multilingual-e5-small
NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")

_embedding_model = None


def get_embedder():
    """Ленивая инициализация fastembed (ONNX, без PyTorch)."""
    global _embedding_model
    if _embedding_model is None:
        from fastembed import TextEmbedding

        for candidate in ("intfloat/multilingual-e5-small", "BAAI/bge-small-en-v1.5"):
            try:
                _embedding_model = TextEmbedding(model_name=candidate)
                log.info("Эмбеддер загружен: %s", candidate)
                break
            except Exception as exc:  # noqa: BLE001
                log.warning("Модель %s недоступна (%s), пробую следующую", candidate, exc)
        if _embedding_model is None:
            raise RuntimeError("Не удалось загрузить ни одну модель эмбеддингов")
    return _embedding_model


def embed_passage(text: str) -> list[float]:
    return list(get_embedder().embed([f"passage: {text}"]))[0]


def embed_query(text: str) -> list[float]:
    return list(get_embedder().embed([f"query: {text}"]))[0]


@contextmanager
def open_qdrant():
    """Открывает локальный Qdrant и закрывает после операции (file-lock friendly)."""
    QDRANT_PATH.mkdir(exist_ok=True)
    client = QdrantClient(path=str(QDRANT_PATH))
    try:
        yield client
    finally:
        client.close()


def _ensure_collection(client: QdrantClient, name: str) -> None:
    if not client.collection_exists(name):
        client.create_collection(
            collection_name=name,
            vectors_config=VectorParams(size=EMBED_DIM, distance=Distance.COSINE),
        )
        log.info("Создана коллекция %s", name)


# ---------- чанкинг ----------

def chunk_markdown(text: str, max_len: int = 700) -> list[str]:
    """Чанкует по заголовкам ## и абзацам, склеивая мелкие куски."""
    sections = re.split(r"\n(?=##\s)", text)
    chunks: list[str] = []
    buf = ""
    for section in sections:
        section = section.strip()
        if not section:
            continue
        if len(buf) + len(section) <= max_len:
            buf = f"{buf}\n\n{section}".strip()
        else:
            if buf:
                chunks.append(buf)
            if len(section) <= max_len:
                buf = section
            else:
                # длинную секцию режем по абзацам
                para = ""
                for part in section.split("\n\n"):
                    if len(para) + len(part) <= max_len:
                        para = f"{para}\n\n{part}".strip()
                    else:
                        chunks.append(para)
                        para = part
                buf = para
    if buf:
        chunks.append(buf)
    return [c for c in (ch.strip() for ch in chunks) if len(c) > 40]


# ---------- индексация vet_protocols ----------

def _doc_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def index_knowledge_base(force: bool = False) -> dict:
    """Индексирует knowledge_base. Не переиндексирует неизменённые файлы.

    Возвращает {"indexed": [...], "skipped": [...], "chunks": int}
    """
    results = {"indexed": [], "skipped": [], "chunks": 0}
    files = sorted(KB_DIR.glob("*.md"))
    if not files:
        log.warning("В knowledge_base нет файлов")
        return results

    with open_qdrant() as client:
        _ensure_collection(client, VET_COLLECTION)

        # карта file -> hash из существующих точек
        existing: dict[str, str] = {}
        points, _ = client.scroll(VET_COLLECTION, limit=200, with_payload=True)
        for p in points:
            fp = (p.payload or {}).get("file")
            fh = (p.payload or {}).get("file_hash")
            if fp and fh:
                existing[fp] = fh

        new_points: list[PointStruct] = []
        for path in files:
            digest = _doc_hash(path)
            if not force and existing.get(path.name) == digest:
                results["skipped"].append(path.name)
                continue
            # старые точки этого файла удаляем (файл изменился)
            if path.name in existing:
                client.delete(VET_COLLECTION, points_selector=Filter(
                    must=[FieldCondition(key="file", match=MatchValue(value=path.name))]
                ))
            text = path.read_text(encoding="utf-8")
            chunks = chunk_markdown(text)
            for idx, chunk in enumerate(chunks):
                point_id = str(uuid.uuid5(NAMESPACE, f"{path.name}:{idx}"))
                new_points.append(PointStruct(
                    id=point_id,
                    vector=embed_passage(chunk),
                    payload={
                        "file": path.name,
                        "file_hash": digest,
                        "chunk_idx": idx,
                        "title": path.stem.replace("_", " ").split(". ", 1)[-1],
                        "text": chunk,
                    },
                ))
            results["indexed"].append(path.name)
            results["chunks"] += len(chunks)

        if new_points:
            client.upsert(VET_COLLECTION, points=new_points)
            log.info("Проиндексировано %d чанков из %d файлов", len(new_points), len(results["indexed"]))
    return results


def search_protocols(query: str, top_k: int = 3) -> list[dict]:
    with open_qdrant() as client:
        if not client.collection_exists(VET_COLLECTION):
            return []
        hits = client.query_points(
            VET_COLLECTION, query=embed_query(query), limit=top_k,
            with_payload=True,
        ).points
        return [
            {
                "score": round(h.score, 4),
                "text": h.payload.get("text", ""),
                "file": h.payload.get("file", ""),
                "title": h.payload.get("title", ""),
            }
            for h in hits
        ]


# ---------- cow_memory ----------

def remember_incident(cow_id: int, anomaly_type: str, severity: str, summary: str) -> str:
    """Сохраняет краткое саммари инцидента в долгосрочную память коровы."""
    point_id = str(uuid.uuid5(NAMESPACE, f"cow{cow_id}:{anomaly_type}:{summary[:60]}"))
    with open_qdrant() as client:
        _ensure_collection(client, MEMORY_COLLECTION)
        client.upsert(MEMORY_COLLECTION, points=[PointStruct(
            id=point_id,
            vector=embed_passage(summary),
            payload={
                "cow_id": cow_id,
                "anomaly_type": anomaly_type,
                "severity": severity,
                "summary": summary,
                "text": summary,
            },
        )])
    return point_id


def recall_incidents(cow_id: int, query: str | None = None, top_k: int = 3) -> list[dict]:
    """Последние/ближайшие инциденты этой коровы (payload-фильтр cow_id)."""
    with open_qdrant() as client:
        if not client.collection_exists(MEMORY_COLLECTION):
            return []
        flt = Filter(must=[FieldCondition(key="cow_id", match=MatchValue(value=cow_id))])
        if query:
            hits = client.query_points(MEMORY_COLLECTION, query=embed_query(query),
                                       query_filter=flt, limit=top_k, with_payload=True).points
        else:
            hits, _ = client.scroll(MEMORY_COLLECTION, scroll_filter=flt, limit=top_k, with_payload=True)
        return [
            {
                "anomaly_type": h.payload.get("anomaly_type"),
                "severity": h.payload.get("severity"),
                "summary": h.payload.get("summary", ""),
            }
            for h in hits
        ]


def bootstrap_knowledge_base() -> dict:
    """Гарантирует индексацию базы знаний (безопасно вызывать при каждом старте)."""
    return index_knowledge_base()
