from typing import List
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from config import DEFAULT_CHUNK_OVERLAP, DEFAULT_CHUNK_SIZE


def chunk_documents(
    docs: List[Document],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> List[Document]:
    """
    splits the narrative text into chunks,
    and leaves non-text elements i.e tables and images untouched
    """
    text_types = {
        "narrativetext",
        "title",
        "listitem",
        "compositeelement",
    }

    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )

    processed_docs: List[Document] = []
    text_buffer: List[str] = []
    buffer_metadata = {}
    buffer_key = None

    def flush_text() -> None:
        nonlocal buffer_key

        if not text_buffer:
            return

        combined_doc = Document(
            page_content="\n\n".join(text_buffer),
            metadata={**buffer_metadata, "element_type": "text"},
        )
        processed_docs.extend(text_splitter.split_documents([combined_doc]))
        text_buffer.clear()
        buffer_key = None

    for doc in docs:
        metadata = doc.metadata
        is_text = metadata.get("element_type") in text_types

        if not is_text:
            flush_text()
            processed_docs.append(doc)
            continue

        key = (
            metadata.get("source"),
            metadata.get("page_number"),
            metadata.get("course_id"),
        )

        if text_buffer and key != buffer_key:
            flush_text()

        if not text_buffer:
            buffer_metadata = metadata.copy()
            buffer_key = key

        text_buffer.append(doc.page_content)

    flush_text()
    return processed_docs
