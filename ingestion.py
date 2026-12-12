import base64
import mimetypes
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import List, Optional

import pytesseract
from langchain_core.documents import Document
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from langchain_unstructured import UnstructuredLoader
from markdownify import markdownify as md
from PIL import Image

from config import ASSETS_DIR, VISION_MODEL

_vision_model: Optional[ChatOpenAI] = None


def get_vision_model() -> ChatOpenAI:
    """Lazily initialize the vision LLM so module imports do not require an API key."""
    global _vision_model
    if _vision_model is None:
        _vision_model = ChatOpenAI(model=VISION_MODEL, max_tokens=1000)
    return _vision_model


def encode_image_to_base64(image_path: str) -> str:
    """Encodes the local image into a base64 string."""
    with open(image_path, "rb") as img_file:
        return base64.b64encode(img_file.read()).decode("utf-8")


def _detect_image_mime_type(image_path: str) -> str:
    """Detect the MIME type of an extracted image file, defaulting to image/jpeg."""
    guessed, _ = mimetypes.guess_type(image_path)
    if guessed and guessed.startswith("image/"):
        return guessed
    try:
        with Image.open(image_path) as img:
            fmt = (img.format or "").upper()
            if fmt == "PNG":
                return "image/png"
            if fmt == "WEBP":
                return "image/webp"
            if fmt == "GIF":
                return "image/gif"
    except Exception:
        pass
    return "image/jpeg"


def summarize_image(image_path: str) -> str:
    """Passes an extracted image to a vision LLM to generate a searchable summary."""
    b64_img = encode_image_to_base64(image_path)
    mime_type = _detect_image_mime_type(image_path)

    prompt = (
        "You are an expert AI tutor indexing educational materials. "
        "Analyze this visual asset (diagram, chart, molecular structure, architecture, or plot) in detail. "
        "Describe: 1) The core educational concepts shown, 2) All visible labels, formulas, or numbers, "
        "3) Key takeaways a student might query for. "
        "Provide a factual, comprehensive summary optimized for semantic vector search."
    )

    chat_template = ChatPromptTemplate.from_messages([
        (
            "human",
            [
                {"type": "text", "text": prompt},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime_type};base64,{b64_img}"},
                },
            ],
        )
    ])
    summary_chain = chat_template | get_vision_model() | StrOutputParser()
    return summary_chain.invoke({})


def extract_multimodal_elements(
    file_path: str,
    course_id: str,
    output_dir: str = str(ASSETS_DIR),
    source_name: Optional[str] = None,
) -> List[Document]:
    """
    Parses any type of document (PDF, DOCX, PPTX, TXT):
    - extracts text passages and formatted tables.
    - saves visual diagrams/figures to disk and generates searchable summaries.
    - returns a list of LangChain Document objects.
    """
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    all_docs: List[Document] = []
    clean_source = source_name or os.path.basename(file_path)

    with tempfile.TemporaryDirectory() as stage_dir:
        # Stage candidate crops in a temp folder so tiny logos and full-page scans never hit output_dir.
        loader = UnstructuredLoader(
            file_path=file_path,
            strategy="hi_res",
            mode="elements",
            extract_images_in_pdf=False,
            extract_image_block_types=["Image"],
            extract_image_block_output_dir=stage_dir,
            infer_table_structure=True,
        )

        raw_elements = loader.load()

        for el in raw_elements:
            category = str(el.metadata.get("category", "")).strip()
            page_num = el.metadata.get("page_number", 1)
            doc_id = str(uuid.uuid4())

            # 1. Handling images & diagrams
            if category.lower() == "image":
                image_path = el.metadata.get("image_path")
                if image_path and os.path.exists(image_path):
                    try:
                        with Image.open(image_path) as img:
                            width, height = img.size
                            # Skip tiny logos, icons, and thin header/footer banners
                            if min(width, height) < 180 or (width * height) < 100_000:
                                continue
                            ocr_text = pytesseract.image_to_string(img)

                        # Full-page text scans -> keep OCR text only
                        if len(ocr_text.strip()) > 200:
                            all_docs.append(
                                Document(
                                    page_content=ocr_text,
                                    metadata={
                                        "doc_id": doc_id,
                                        "course_id": course_id,
                                        "source": clean_source,
                                        "page_number": page_num,
                                        "element_type": "narrativetext",
                                    },
                                )
                            )
                            continue

                        final_path = Path(output_dir) / f"{doc_id[:8]}_{os.path.basename(image_path)}"
                        shutil.move(image_path, final_path)
                        summary = summarize_image(str(final_path))
                        all_docs.append(
                            Document(
                                page_content=summary,
                                metadata={
                                    "doc_id": doc_id,
                                    "course_id": course_id,
                                    "source": clean_source,
                                    "page_number": page_num,
                                    "element_type": "image_summary",
                                    "image_path": os.path.abspath(final_path),
                                    "image_filename": final_path.name,
                                },
                            )
                        )
                    except Exception as err:
                        print(f"Warning: Failed to process image on page {page_num}: {err}")

            # 2. Structured tables (Markdown)
            elif category.lower() == "table":
                table_html = el.metadata.get("text_as_html", el.page_content)
                table_markdown = md(table_html, heading_style="ATX").strip()
                all_docs.append(
                    Document(
                        page_content=f"[Table Data]\n{table_markdown}",
                        metadata={
                            "doc_id": doc_id,
                            "course_id": course_id,
                            "source": clean_source,
                            "page_number": page_num,
                            "element_type": "table_markdown",
                        },
                    )
                )

            # 3. Standard text passages (Narrative, Titles, Lists, Composite)
            elif category.lower() in ["narrativetext", "title", "listitem", "compositeelement"]:
                all_docs.append(
                    Document(
                        page_content=el.page_content,
                        metadata={
                            "doc_id": doc_id,
                            "course_id": course_id,
                            "source": clean_source,
                            "page_number": page_num,
                            "element_type": category.lower(),
                        },
                    )
                )

    print(f"Step 1 complete: Extracted {len(all_docs)} raw elements. Images saved in '{output_dir}'.")
    return all_docs


# Backwards compatibility alias
extract_multimodel_elements = extract_multimodal_elements
