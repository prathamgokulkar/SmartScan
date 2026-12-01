# Logic for chunking text
from langchain.text_splitter import RecursiveCharacterTextSplitter
from langchain_core.documents import Document

from src.core import ls_tracing

def split_text_into_chunks(text: str, metadata: dict = None) -> list[Document]:
    
    print("Splitter: Splitting document into chunks...")
    with ls_tracing.span(
        "chunking",
        metadata={"operation": "indexing"},
        tags=["indexing"],
    ) as chunk_run:
        text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=1000, 
            chunk_overlap=200
        )

        docs = text_splitter.split_documents([Document(page_content=text, metadata=metadata or {})])
        print(f"Splitter: Split into {len(docs)} chunks.")
        ls_tracing.set_outputs(
            chunk_run,
            {
                "chunk_count": len(docs),
                "chunk_size": 1000,
                "chunk_overlap": 200,
                "source_char_count": len(text or ""),
            },
        )
        return docs
