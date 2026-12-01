import pytesseract
from pdf2image import convert_from_path

from src.core import ls_tracing

def extract_text_from_scanned_pdf(pdf_path: str) -> str:
    
    print(f"--- OCR Agent: Starting OCR process for {pdf_path} ---")
    with ls_tracing.span(
        "OCR",
        "tool",
        metadata={"operation": "indexing", "ocr_method": "tesseract"},
        tags=["indexing", "ocr"],
    ) as ocr_run:
        try:
            images = convert_from_path(pdf_path)
            
            full_text = ""
            
            for i, image in enumerate(images):
                print(f"--- OCR Agent: Processing page {i + 1}/{len(images)} ---")
                text = pytesseract.image_to_string(image)
                full_text += text + "\n\n"
            print(f"--- OCR Agent: OCR process completed successfully for {pdf_path} ---")
            ls_tracing.set_outputs(
                ocr_run,
                {
                    "ocr_method": "tesseract",
                    "page_count": len(images),
                    "extracted_char_count": len(full_text),
                    "error": None,
                },
            )
            return full_text
            
        except Exception as e:
            print(f"!!!!!! ERROR in OCR Agent for {pdf_path}: {e} !!!!!!")
            ls_tracing.mark_error(ocr_run, e)
            ls_tracing.set_outputs(
                ocr_run,
                {
                    "ocr_method": "tesseract",
                    "error": type(e).__name__,
                },
            )
            return ""

