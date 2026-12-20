
from functools import lru_cache

from ai_engine.services.rag.pipeline import RAGPipeline
from ai_engine.services.llm.generator import LLMGenerator


@lru_cache
def get_pipeline() -> RAGPipeline:
    """One shared RAG pipeline."""
    return RAGPipeline()


@lru_cache
def get_generator() -> LLMGenerator:
    """One shared LLM generator."""
    return LLMGenerator()
