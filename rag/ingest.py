"""
Runbook Ingestion Pipeline.
Reads all Markdown runbooks, chunks them, embeds them, and loads into ChromaDB.

Usage:
    python -m rag.ingest
    # or
    make ingest-runbooks
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import structlog
from langchain_community.document_loaders import DirectoryLoader, UnstructuredMarkdownLoader
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

log = structlog.get_logger(__name__)

RUNBOOKS_DIR = Path(__file__).parent.parent / "runbooks"
CHROMA_DB_PATH = os.getenv("CHROMA_DB_PATH", "./chroma_db")
CHROMA_COLLECTION = os.getenv("CHROMA_COLLECTION", "sre_runbooks")


def ingest_runbooks() -> int:
    """
    Full ingestion pipeline:
    1. Load Markdown files from runbooks/
    2. Split by headers, then by character limit
    3. Embed and upsert into ChromaDB

    Returns the number of chunks ingested.
    """
    log.info("ingest.start", dir=str(RUNBOOKS_DIR))

    # ── 1. Load ──────────────────────────────────────────────────
    loader = DirectoryLoader(
        str(RUNBOOKS_DIR),
        glob="**/*.md",
        loader_cls=UnstructuredMarkdownLoader,
        show_progress=True,
    )
    raw_docs = loader.load()
    log.info("ingest.loaded", count=len(raw_docs))

    if not raw_docs:
        log.error("ingest.no_docs_found", dir=str(RUNBOOKS_DIR))
        sys.exit(1)

    # ── 2. Split ─────────────────────────────────────────────────
    # First split by Markdown headers to keep section context
    headers_to_split = [
        ("#", "h1"),
        ("##", "h2"),
        ("###", "h3"),
    ]
    md_splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=headers_to_split,
        strip_whitespace=True,
    )

    # Then split oversized chunks by character count
    char_splitter = RecursiveCharacterTextSplitter(
        chunk_size=800,
        chunk_overlap=100,
        separators=["\n\n", "\n", " "],
    )

    all_chunks = []
    for doc in raw_docs:
        source_name = Path(doc.metadata.get("source", "unknown")).stem
        header_splits = md_splitter.split_text(doc.page_content)
        char_splits = char_splitter.split_documents(header_splits)
        for chunk in char_splits:
            chunk.metadata["source"] = source_name
        all_chunks.extend(char_splits)

    log.info("ingest.chunks_created", count=len(all_chunks))

    # ── 3. Embed & Store ─────────────────────────────────────────
    try:
        from langchain_anthropic import AnthropicEmbeddings
        embeddings = AnthropicEmbeddings(model="voyage-3")
        log.info("ingest.embeddings", model="voyage-3 (Anthropic/Voyage)")
    except Exception as e:
        log.warning("ingest.embeddings.fallback", reason=str(e))
        from langchain_community.embeddings import HuggingFaceEmbeddings
        embeddings = HuggingFaceEmbeddings(model_name="BAAI/bge-small-en-v1.5")
        log.info("ingest.embeddings", model="BAAI/bge-small-en-v1.5 (HuggingFace local)")

    from langchain_chroma import Chroma

    # Clear existing collection and rebuild from scratch
    vector_store = Chroma(
        collection_name=CHROMA_COLLECTION,
        embedding_function=embeddings,
        persist_directory=CHROMA_DB_PATH,
    )

    # Upsert all chunks
    texts = [c.page_content for c in all_chunks]
    metadatas = [c.metadata for c in all_chunks]
    ids = [f"chunk_{i}" for i in range(len(all_chunks))]

    vector_store.add_texts(texts=texts, metadatas=metadatas, ids=ids)
    log.info("ingest.complete", chunks=len(all_chunks), db_path=CHROMA_DB_PATH)
    return len(all_chunks)


if __name__ == "__main__":
    import dotenv
    dotenv.load_dotenv()

    import logging
    logging.basicConfig(level=logging.INFO)

    count = ingest_runbooks()
    print(f"\n✅ Ingested {count} chunks into ChromaDB at '{CHROMA_DB_PATH}'")

