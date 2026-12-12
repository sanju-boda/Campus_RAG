import os
from langchain_chroma import Chroma
from langchain_openai import OpenAIEmbeddings

from config import CHROMA_COLLECTION, CHROMA_PERSIST_DIR, EMBEDDING_MODEL

_embeddings = None


def get_embeddings() -> OpenAIEmbeddings:
    global _embeddings
    if _embeddings is None:
        _embeddings = OpenAIEmbeddings(model=EMBEDDING_MODEL)
    return _embeddings


def get_vector_store(
    persist_directory: str | None = None,
    collection_name: str = CHROMA_COLLECTION,
) -> Chroma:
    """
    Returns the persistent Chroma vector store instance
    pointing to the configured directory and collection name.
    """
    if persist_directory is None:
        persist_directory = str(CHROMA_PERSIST_DIR)
    os.makedirs(persist_directory, exist_ok=True)

    return Chroma(
        collection_name=collection_name,
        embedding_function=get_embeddings(),
        persist_directory=persist_directory,
    )
