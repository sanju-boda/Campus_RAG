import os
from typing import Dict, List, Optional, Tuple
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI

from config import CHAT_MODEL, DEFAULT_RETRIEVAL_K
from vectordb import get_vector_store

_llm: Optional[ChatOpenAI] = None


def get_llm() -> ChatOpenAI:
    """Lazily initialize the chat LLM so module imports do not require an API key."""
    global _llm
    if _llm is None:
        _llm = ChatOpenAI(model=CHAT_MODEL, temperature=0.2)
    return _llm


def query_with_context(
    query: str,
    course_id: str,
    k: Optional[int] = None,
    user_id: Optional[int] = None,
) -> Tuple[str, List[str], List[Dict], List[str]]:
    """Runs scoped retrieval and generation, returning answer, images, citations, and contexts."""
    top_k = k or DEFAULT_RETRIEVAL_K
    vectorstore = get_vector_store()

    metadata_filter = (
        {"$and": [{"course_id": course_id}, {"user_id": int(user_id)}]}
        if user_id is not None
        else {"course_id": course_id}
    )

    retriever = vectorstore.as_retriever(
        search_kwargs={
            "k": top_k,
            "filter": metadata_filter,
        }
    )

    retrieved_docs = retriever.invoke(query)

    if not retrieved_docs:
        return f"No relevant materials found for course '{course_id}'.", [], [], []

    context_blocks = []
    associated_images = []
    citations = []
    seen_citations = set()

    for doc in retrieved_docs:
        context_blocks.append(doc.page_content)

        img_path = doc.metadata.get("image_path")
        if img_path:
            parent_dir = os.path.basename(os.path.dirname(img_path))
            if parent_dir.startswith("user_"):
                img_url = f"/assets/{parent_dir}/{os.path.basename(img_path)}"
            else:
                img_url = f"/assets/{os.path.basename(img_path)}"
            if img_url not in associated_images:
                associated_images.append(img_url)

        citation_key = (
            doc.metadata.get("source", "Unknown"),
            int(doc.metadata.get("page_number", 1)),
            doc.metadata.get("element_type", "text"),
        )
        if citation_key not in seen_citations:
            seen_citations.add(citation_key)
            citations.append({
                "source": citation_key[0],
                "page_number": citation_key[1],
                "element_type": citation_key[2],
            })

    formatted_context = "\n\n---\n\n".join(context_blocks)

    prompt = (
        "You are an expert AI tutor helping a student with their coursework. "
        "Answer the student's question accurately using *only* the provided context below. "
        "If the context includes tables or figure descriptions, incorporate those details clearly.\n\n"
        "Format the response cleanly with bold section titles, subtitles on their own lines (do NOT use #, ##, or ###), "
        "bullet points, and Markdown tables where helpful so it is easy to scan.\n\n"
        "Context Materials:\n{context}\n\n"
        "Student Question: {query}\n\n"
        "Detailed Answer:"
    )
    chat_template = ChatPromptTemplate.from_messages([("human", prompt)])
    chain = chat_template | get_llm() | StrOutputParser()

    answer = chain.invoke({"context": formatted_context, "query": query})

    return answer, associated_images, citations, context_blocks


def query_student_materials(
    query: str,
    course_id: str,
    k: Optional[int] = None,
    user_id: Optional[int] = None,
) -> Tuple[str, List[str], List[Dict]]:
    """Performs scoped search and returns (answer, referenced_images, citations)."""
    answer, associated_images, citations, _ = query_with_context(
        query=query,
        course_id=course_id,
        k=k,
        user_id=user_id,
    )
    return answer, associated_images, citations
