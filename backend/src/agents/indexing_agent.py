from src.core import loader, ls_tracing, splitter
from src.core.vector_store_client import (
    EMBEDDING_MODEL_NAME,
    LANGCHAIN_ADD_TEXTS_BATCH_SIZE,
    QDRANT_COLLECTION_NAME,
    embeddings_already_loaded,
    get_vector_store_client,
    instrument_qdrant_add,
)
import os
import time

def process_and_store_pdf(pdf_path: str, original_filename: str = None, user_id: str = None):
    filename = original_filename if original_filename else os.path.basename(pdf_path)
    with ls_tracing.index_scope(filename) as index_run:
        try:
            print(f"Indexing Agent: Managing workflow for '{pdf_path}'")
            
            extracted_text = loader.load_pdf_text(pdf_path)
            metadata = {"source": filename}
            if user_id:
                metadata["user_id"] = str(user_id)
            docs = splitter.split_text_into_chunks(extracted_text, metadata=metadata)
            
            # Get the Qdrant client and add documents
            print("Indexing Agent: Getting Qdrant client and adding documents...")
            with ls_tracing.span(
                "Qdrant_indexing",
                "tool",
                metadata={"operation": "indexing", "collection": QDRANT_COLLECTION_NAME},
                tags=["indexing"],
            ) as qdrant_run:
                index_started = time.perf_counter()
                model_was_ready = embeddings_already_loaded()
                with ls_tracing.span(
                    "client_preparation",
                    metadata={"operation": "indexing", "collection": QDRANT_COLLECTION_NAME},
                    tags=["indexing"],
                ) as prep_run:
                    prep_started = time.perf_counter()
                    vector_store = get_vector_store_client()
                    ls_tracing.set_outputs(
                        prep_run,
                        {
                            "embedding_model": EMBEDDING_MODEL_NAME,
                            "model_already_loaded": model_was_ready,
                            "collection": QDRANT_COLLECTION_NAME,
                            "chunk_count": len(docs),
                            "latency_seconds": round(time.perf_counter() - prep_started, 4),
                        },
                    )

                with instrument_qdrant_add(vector_store):
                    # LangChain's Qdrant client handles the embedding process automatically
                    vector_store.add_documents(docs)

                ls_tracing.set_outputs(
                    qdrant_run,
                    {
                        "collection": QDRANT_COLLECTION_NAME,
                        "chunk_count": len(docs),
                        "embedding_batch_size": LANGCHAIN_ADD_TEXTS_BATCH_SIZE,
                        "embedding_model": EMBEDDING_MODEL_NAME,
                        "model_already_loaded": model_was_ready,
                        "latency_seconds": round(time.perf_counter() - index_started, 4),
                    },
                )
            
            print("Indexing Agent: Workflow completed successfully! Documents added to Qdrant.")
            ls_tracing.set_outputs(
                index_run,
                {
                    "filename": filename,
                    "chunk_count": len(docs),
                    "extracted_char_count": len(extracted_text or ""),
                },
            )
            return True

        except Exception as e:
            print(f"!!!!!! ERROR in Indexing Agent workflow: {e} !!!!!!")
            raise e

