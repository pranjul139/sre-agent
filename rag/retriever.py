"""
RAG Retriever — queries ChromaDB for runbook sections relevant to the incident logs.
"""
from __future__ import annotations

import os

import structlog
from langchain_chroma import Chroma
from langchain_anthropic import AnthropicEmbeddings

log = structlog.get_logger(__name__)

# We use Claude's embedding model for consistency with our LLM
EMBEDDING_MODEL = "voyage-3"  # Anthropic's recommended embedding via Voyage AI
CHROMA_COLLECTION = os.getenv("CHROMA_COLLECTION", "sre_runbooks")
CHROMA_DB_PATH = os.getenv("CHROMA_DB_PATH", "./chroma_db")


def get_vector_store() -> Chroma:
    """Return a persistent ChromaDB vector store backed by Anthropic embeddings."""
    # NOTE: AnthropicEmbeddings uses Voyage AI under the hood (Anthropic's embedding partner)
    # If you don't have a Voyage API key, swap this for a local HuggingFace embedder:
    #   from langchain_community.embeddings import HuggingFaceEmbeddings
    #   embeddings = HuggingFaceEmbeddings(model_name="BAAI/bge-small-en-v1.5")
    try:
        from langchain_anthropic import AnthropicEmbeddings
        embeddings = AnthropicEmbeddings(model=EMBEDDING_MODEL)
    except Exception:
        log.warning("rag.embeddings.falling_back_to_huggingface")
        from langchain_community.embeddings import HuggingFaceEmbeddings
        embeddings = HuggingFaceEmbeddings(model_name="BAAI/bge-small-en-v1.5")

    return Chroma(
        collection_name=CHROMA_COLLECTION,
        embedding_function=embeddings,
        persist_directory=CHROMA_DB_PATH,
    )


class RunbookRetriever:
    def __init__(self) -> None:
        self.vector_store = get_vector_store()
        self.retriever = self.vector_store.as_retriever(
            search_type="mmr",           # Maximal Marginal Relevance - avoids duplicate chunks
            search_kwargs={"k": 4, "fetch_k": 10},
        )

    def query(self, logs: str, alert_name: str) -> list[str]:
        """
        Given pod logs and alert name, return the top relevant runbook excerpts.
        Returns a list of text chunks.
        """
        # Craft a focused query from the logs
        # Take first 500 chars of logs (most relevant error context)
        query = f"Alert: {alert_name}\n\nError context:\n{logs[:500]}"
        log.info("rag.query", alert=alert_name, query_len=len(query))

        try:
            docs = self.retriever.invoke(query)
            excerpts = []
            for doc in docs:
                source = doc.metadata.get("source", "unknown")
                excerpts.append(f"[Runbook: {source}]\n{doc.page_content}")
            log.info("rag.query.results", count=len(excerpts))
            return excerpts
        except Exception as e:
            log.error("rag.query.failed", error=str(e))
            return [f"Runbook retrieval failed: {e}"]

