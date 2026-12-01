import fitz  
from src.agents import ocr_agent
from src.core import ls_tracing

# If direct extraction yields fewer characters than this, we'll trigger OCR.
MIN_TEXT_LENGTH_FOR_DIGITAL = 250

def load_pdf_text(pdf_path: str) -> str:
   
    print("Loader: Attempting direct text extraction...")
    text = ""
    page_count = None
    with ls_tracing.span(
        "document_loading",
        metadata={"operation": "indexing"},
        tags=["indexing"],
    ) as load_run:
        try:
            with fitz.open(pdf_path) as doc:
                page_count = len(doc)
                for page in doc:
                    text += page.get_text()
            print("Loader: Direct extraction successful.")
            ls_tracing.set_outputs(
                load_run,
                {
                    "method": "pymupdf",
                    "page_count": page_count,
                    "extracted_char_count": len(text),
                },
            )
        except Exception as e:
            print(f"--- Loader: Direct text extraction failed: {e} ---")
            ls_tracing.mark_error(load_run, e)
            ls_tracing.set_outputs(load_run, {"method": "pymupdf", "error": type(e).__name__})
            text = ""

    if len(text.strip()) < MIN_TEXT_LENGTH_FOR_DIGITAL:
        print("Loader: Direct extraction yielded little text. Activating OCR Agent. ")
        text = ocr_agent.extract_text_from_scanned_pdf(pdf_path)

    if not text.strip():
        raise ValueError("Failed to extract any meaningful text from the PDF.")
    
    return text