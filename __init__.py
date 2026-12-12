try:
    from .ingestion import extract_multimodal_elements, extract_multimodel_elements
except ImportError:
    from ingestion import extract_multimodal_elements, extract_multimodel_elements

__all__ = ["extract_multimodal_elements", "extract_multimodel_elements"]
