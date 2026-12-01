from typing import Any, List
import re
from contextlib import ExitStack
from langchain.chains import create_retrieval_chain, create_history_aware_retriever
from langchain.chains.combine_documents import create_stuff_documents_chain
from langchain_core.messages import HumanMessage, AIMessage
from langchain_core.retrievers import BaseRetriever
from langchain_core.pydantic_v1 import Field
from langchain_groq import ChatGroq
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from dotenv import load_dotenv

from src.core.vector_store_client import (
    QDRANT_COLLECTION_NAME,
    IndexUnavailable,
    get_vector_store_client,
    indexed_document_count,
    user_point_count,
)
from src.core import cache, ls_tracing, tracer
from src.core.config import groq_model_kwargs, groq_model_name, groq_timeout_seconds
from src.agents.validation_agent import validate_answer
from qdrant_client import models
import time
import json

load_dotenv()
NO_DOCUMENTS_MESSAGE = (
    "I do not have any indexed documents yet. Upload a PDF and click Analyse first, then ask about that file."
)
NO_MATCH_MESSAGE = (
    "I could not find that in the uploaded documents. "
    "Ask about the PDFs you analyzed, or upload a file that contains this information."
)
INDEX_UNAVAILABLE_MESSAGE = (
    "The document index is unavailable right now. Your files were not changed. Try again in a moment."
)
SERVICE_UNAVAILABLE_MESSAGE = (
    "The answer service is unavailable right now. "
    "No answer was returned, so nothing unverified is shown. Try again in a moment."
)
SYSTEM_TEMPLATE = """You are a helpful and meticulous financial assistant.

Answer ONLY using the CONTEXT from uploaded documents and the chat history about those documents.
Never call tools or functions. Reply in plain text or a markdown table only.
Read numbers, dates, names, IDs, and symbols in the CONTEXT, including currency marks such as ₹, Rs, INR, or $.
Short questions (for example "currency symbol" or "payment date") still count if the answer is printed in the CONTEXT.
If the CONTEXT does not contain the answer, say you could not find it in the uploaded documents.
Do not use general world knowledge (for example current events, presidents, or facts that are not in the files).

For every piece of information or total amount you find, you MUST explicitly state which file (metadata source) it came from.
If you find information for multiple files, present them in a clear Markdown table with a Source/Filename column.
If a value is missing for a specific ID/Document, double-check the 'Grand Total' line specifically in that document's context and note if it's missing.

CONTEXT:
{context}
"""

def extract_file_filters(question: str) -> list[str]:
    """Parse filenames only when the user clearly names a file. Skip the extra LLM call otherwise."""
    if not re.search(r"\.\w{2,4}\b", question or "", re.I):
        return []
    llm = ChatGroq(
        model_name=groq_model_name(),
        temperature=0.0,
        timeout=groq_timeout_seconds(),
        max_retries=0,
        model_kwargs=groq_model_kwargs(),
    )
    prompt = f"""You are a query router. The user may be asking a question about a specific file or files.
    Analyze the question: '{question}'
    If the user explicitly specifies any file names (e.g. 'in invoice123.pdf', 'from receipt.txt'), return them in a strict JSON array of strings. 
    If no files are mentioned, return an empty array [].
    Respond ONLY with the JSON array, nothing else.
    """
    try:
        response = llm.invoke(prompt)
        match = re.search(r'(\[.*\])', response.content, re.DOTALL)
        if match:
             return json.loads(match.group(1))
        return []
    except Exception as e:
        print(f"Warning: Failed to extract file filters: {e}")
        return []


def _looks_like_refusal(text: str) -> bool:
    t = (text or "").strip().lower()
    if not t:
        return False
    needles = (
        "could not find",
        "not in the uploaded",
        "not find that in",
        "do not have any indexed",
        "does not contain",
        "doesn't contain",
        "not present in the",
    )
    return any(n in t for n in needles)


def _log_failure(label: str, exc: Exception) -> None:
    text = re.sub(r"gsk_[A-Za-z0-9]+", "gsk_redacted", str(exc))
    text = re.sub(r"((?:api[_-]?key|authorization|bearer)[\"']?\s*[:=]\s*)\S+", r"\1redacted", text, flags=re.I)
    print(f"!!!!!! {label}: {text[:400]} !!!!!!")


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _validation_public_fields(result: dict) -> dict:
    return {
        "status": result.get("status"),
        "grounded": result.get("grounded"),
        "supported_claims": result.get("supported_claims", 0),
        "unsupported_claims": result.get("unsupported_claims", 0),
        "issues": result.get("issues") or [],
    }


def apply_validation(question: str, answer: str, documents: list, sources: list) -> tuple[str, dict, dict]:
    result = validate_answer(question, answer, documents)
    user_facing = answer
    stream_status = "no_match" if _looks_like_refusal(answer) else "ok"
    done = {
        "done": True,
        "sources": [] if stream_status == "no_match" else list(sources or []),
        "status": stream_status,
        "validation": _validation_public_fields(result),
    }
    if result.get("status") == "FAIL" and not _looks_like_refusal(answer):
        user_facing = NO_MATCH_MESSAGE
        done["replace_answer"] = NO_MATCH_MESSAGE
        done["status"] = "validation_fail"
        done["sources"] = []
    return user_facing, result, done


def _iter_answer_then_validation(chunks: list, question: str, sources: list, documents: list):
    for chunk in chunks:
        yield _sse({"chunk": chunk})
    full_answer = "".join(chunks)
    _user_facing, _result, done = apply_validation(question, full_answer, documents, sources)
    yield _sse(done)


def _log_validated_trace(question, documents, user_facing, start_time, result):
    tracer.log_trace(
        query=question,
        retrieved_docs=documents or [],
        answer=user_facing,
        latency=time.time() - start_time,
        validation_latency=result.get("validation_latency"),
        deterministic_status=result.get("deterministic_status"),
        llm_status=result.get("llm_status"),
        final_status=result.get("status"),
        retrieved_chunk_count=len(documents or []),
        answer_length=len(user_facing or ""),
        validation_error=result.get("error"),
    )


def _bounded_history(chat_history_list: list | None) -> list:
    bounded = []
    for msg in (chat_history_list or [])[-8:]:
        if not isinstance(msg, dict) or msg.get("role") not in ("user", "ai"):
            continue
        bounded.append({"role": msg.get("role"), "content": str(msg.get("content") or "")[:4000]})
    return bounded


def _scope_filter(user_id: str | None, target_files: list[str] | None):
    must = []
    if user_id:
        must.append(
            models.FieldCondition(
                key="metadata.user_id",
                match=models.MatchValue(value=str(user_id)),
            )
        )
    if target_files:
        must.append(
            models.FieldCondition(
                key="metadata.source",
                match=models.MatchAny(any=target_files),
            )
        )
    if not must:
        return None
    return models.Filter(must=must)


def _document_count(user_id: str | None) -> int:
    if user_id:
        return user_point_count(user_id)
    return indexed_document_count()


def _expand_retrieval_queries(question: str) -> list[str]:
    q = (question or "").strip()
    if not q:
        return []
    queries = [q]
    lower = q.lower()
    extras = []
    if any(term in lower for term in ("symbol", "currency", "rupee", "rs", "inr", "₹", "dollar", "amount", "total")):
        extras.append("currency amount total rupee INR Rs ₹ payment")
    if any(term in lower for term in ("date", "when", "day", "paid")):
        extras.append("payment date transaction date")
    at_place = re.search(r"\bat\s+(.+)$", q.strip(), re.I)
    if at_place:
        place = at_place.group(1).strip().strip("?.!,;:")
        if place:
            extras.append(place)
            queries.append(place)
    if extras:
        queries.append(f"{q} {' '.join(extras)}")
    if len(q.split()) <= 6:
        queries.append(f"{q} uploaded receipt invoice document")
    unique = []
    seen = set()
    for item in queries:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


class ExpandedRetriever(BaseRetriever):
    vector_store: Any
    search_kwargs: dict = Field(default_factory=dict)

    class Config:
        arbitrary_types_allowed = True

    def _get_relevant_documents(self, query: str, *, run_manager=None) -> List[Any]:
        k = int(self.search_kwargs.get("k", 8))
        kwargs = {"k": k}
        if self.search_kwargs.get("filter") is not None:
            kwargs["filter"] = self.search_kwargs["filter"]

        with ls_tracing.span(
            "retrieval",
            "retriever",
            inputs={"query": ls_tracing.safe_text(query, 500)},
            metadata={"operation": "query", "collection": QDRANT_COLLECTION_NAME},
            tags=["query", "retrieval"],
        ) as retrieval_run:
            with ls_tracing.span(
                "query_preparation",
                inputs={"query": ls_tracing.safe_text(query, 500)},
                metadata={"operation": "query"},
                tags=["query", "retrieval"],
            ) as prep_run:
                queries = _expand_retrieval_queries(query) or [query]
                ls_tracing.set_outputs(
                    prep_run,
                    {
                        "expanded_query_count": len(queries),
                        "filtered": self.search_kwargs.get("filter") is not None,
                    },
                )

            best: dict = {}
            search_errors: list[str] = []
            with ls_tracing.span(
                "qdrant_search",
                "retriever",
                inputs={"collection": QDRANT_COLLECTION_NAME, "k": k},
                metadata={"operation": "query", "collection": QDRANT_COLLECTION_NAME},
                tags=["query", "retrieval"],
            ) as search_run:
                for expanded in queries:
                    try:
                        hits = self.vector_store.similarity_search_with_score(expanded, **kwargs)
                    except Exception as e:
                        print(f"Q&A Agent: expanded search failed for {expanded!r}: {e}")
                        search_errors.append(repr(e))
                        continue
                    for doc, score in hits:
                        key = (doc.metadata.get("source"), doc.page_content)
                        if key not in best or score > best[key][1]:
                            best[key] = (doc, score)

                ranked = sorted(best.values(), key=lambda item: item[1], reverse=True)[:k]
                docs = [doc for doc, _score in ranked]
                scores = [_score for _doc, _score in ranked]
                outputs = {
                    "hit_count": len(ranked),
                    "collection": QDRANT_COLLECTION_NAME,
                    "documents": ls_tracing.safe_doc_summaries(docs, scores),
                }
                if search_errors:
                    outputs["search_error_count"] = len(search_errors)
                    outputs["last_error"] = search_errors[-1]
                    if not ranked:
                        ls_tracing.mark_error(search_run, search_errors[-1])
                ls_tracing.set_outputs(search_run, outputs)

            if ranked:
                print(f"Q&A Agent: merged top relevance score={ranked[0][1]:.3f} from {len(ranked)} chunks")
            ls_tracing.set_outputs(
                retrieval_run,
                {
                    "chunk_count": len(ranked),
                    "collection": QDRANT_COLLECTION_NAME,
                    "documents": ls_tracing.safe_doc_summaries(docs, scores),
                },
            )
            ls_tracing.mark_retrieval_done()
            return docs


def _build_retriever(vector_store, search_kwargs: dict) -> ExpandedRetriever:
    return ExpandedRetriever(vector_store=vector_store, search_kwargs=search_kwargs)


def _early_exit_message(question: str, vector_store, target_files: list[str], user_id: str | None = None) -> tuple[str, str] | None:
    if not (question or "").strip():
        return ("Please enter a question.", "empty")
    try:
        count = _document_count(user_id)
    except IndexUnavailable:
        return (INDEX_UNAVAILABLE_MESSAGE, "index_unavailable")
    if count == 0:
        return (NO_DOCUMENTS_MESSAGE, "no_documents")

    # Cosine score is a poor gate for short questions ("symbol of currency")
    # against receipt text. Only fail closed when a named file has no hits.
    if not target_files:
        return None

    search_kwargs = {"k": 8}
    file_filter = _scope_filter(user_id, target_files)
    if file_filter is not None:
        search_kwargs["filter"] = file_filter

    try:
        hits = vector_store.similarity_search_with_score(question.strip(), **search_kwargs)
    except Exception as e:
        print(f"Q&A Agent: relevance check failed: {e}")
        if user_id:
            return (INDEX_UNAVAILABLE_MESSAGE, "index_unavailable")
        return None

    if not hits:
        return (
            f"I could not find {', '.join(target_files)} in the uploaded documents.",
            "missing_file",
        )
    return None

def _qa_llm() -> ChatGroq:
    return _SafeGroq(
        model_name=groq_model_name(),
        temperature=0.3,
        timeout=groq_timeout_seconds(),
        max_retries=0,
        model_kwargs=groq_model_kwargs(),
    )


class _SafeGroq(ChatGroq):
    """gpt-oss can 400 with tool_choice none; retry once with tool validation off."""

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        try:
            return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        except Exception as e:
            if "model called a tool" not in str(e).lower():
                raise
            return super()._generate(
                messages,
                stop=stop,
                run_manager=run_manager,
                **{**kwargs, "disable_tool_validation": True},
            )

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):
        try:
            yield from super()._stream(messages, stop=stop, run_manager=run_manager, **kwargs)
        except Exception as e:
            if "model called a tool" not in str(e).lower():
                raise
            yield from super()._stream(
                messages,
                stop=stop,
                run_manager=run_manager,
                **{**kwargs, "disable_tool_validation": True},
            )


def answer_query(question: str, chat_history_list: list = None, user_id: str | None = None) -> tuple[str, list]:
    
    start_time = time.time()
    chat_history_list = _bounded_history(chat_history_list)
        
    # Convert dict list to LangChain message objects
    langchain_chat_history = []
    for msg in chat_history_list:
        if msg.get("role") == "user":
            langchain_chat_history.append(HumanMessage(content=msg.get("content", "")))
        elif msg.get("role") == "ai":
            langchain_chat_history.append(AIMessage(content=msg.get("content", "")))
            
    with ls_tracing.query_scope(question, streaming=False) as query_run:
      try:
        print(f"Q&A Agent: Answering question: '{question}' with {len(langchain_chat_history)} history messages.")
        
        # 1. OPTIMIZATION: Check Cache
        # Cache disabled or scoped per conversation could be added later. 
        # For reliable conversational memory, we bypass cache if history exists
        if not chat_history_list:
            cached_result = cache.get_cached_response(question, user_id or "")
            if cached_result:
                ls_tracing.set_outputs(query_run, {"cache_hit": True, "streaming": False})
                return cached_result + " (Cached)", []

        vector_store = get_vector_store_client()
        try:
            document_count = _document_count(user_id)
        except IndexUnavailable:
            ls_tracing.set_outputs(query_run, {"status": "index_unavailable", "streaming": False})
            return (INDEX_UNAVAILABLE_MESSAGE, [])
        if document_count == 0:
            ls_tracing.set_outputs(query_run, {"status": "no_documents", "streaming": False})
            return (NO_DOCUMENTS_MESSAGE, [])

        llm = _qa_llm()
        
        # --- Multi-Document Metadata Filtering ---
        search_kwargs = {"k": 8}
        target_files = extract_file_filters(question)
        early = _early_exit_message(question, vector_store, target_files, user_id)
        if early:
            ls_tracing.set_outputs(query_run, {"status": early[1], "streaming": False})
            return (early[0], [])
        scope = _scope_filter(user_id, target_files)
        if scope is not None:
            print(f"Q&A Agent: Searching only this account's documents. Files={target_files or 'all of theirs'}")
            search_kwargs["filter"] = scope
        else:
            print("Q&A Agent: No account on this call. Searching the shared local index.")
             
        retriever = _build_retriever(vector_store, search_kwargs)

        contextualize_q_system_prompt = (
            "Given a chat history and the latest user question "
            "which might reference context in the chat history, "
            "formulate a standalone question which can be understood "
            "without the chat history. Do NOT answer the question, "
            "just reformulate it if needed and otherwise return it as is."
        )
        contextualize_q_prompt = ChatPromptTemplate.from_messages([
            ("system", contextualize_q_system_prompt),
            MessagesPlaceholder(variable_name="chat_history"),
            ("human", "{input}"),
        ])
        
        history_aware_retriever = create_history_aware_retriever(
            llm, retriever, contextualize_q_prompt
        )

        prompt = ChatPromptTemplate.from_messages([
            ("system", SYSTEM_TEMPLATE),
            MessagesPlaceholder(variable_name="chat_history"),
            ("human", "{input}"),
        ])
        
        # Define how each document is formatted in the context string to include metadata
        document_prompt = ChatPromptTemplate.from_template("Source: {source}\nContent: {page_content}")

        combine_docs_chain = create_stuff_documents_chain(llm, prompt, document_prompt=document_prompt)
        retrieval_chain = create_retrieval_chain(history_aware_retriever, combine_docs_chain)

        response_dict = retrieval_chain.invoke({
            "input": question,
            "chat_history": langchain_chat_history
        })
        draft_answer = response_dict.get("answer", "No answer found.")
        actual_context_used = response_dict.get("context", [])
        sources = list(set([doc.metadata.get("source") for doc in actual_context_used if doc.metadata.get("source")]))

        user_facing, validation_result, done = apply_validation(
            question, draft_answer, actual_context_used, sources
        )
        answer_text = user_facing
        sources = done.get("sources") or []

        if not chat_history_list:
            cache.cache_response(question, answer_text, user_id or "")

        _log_validated_trace(
            question,
            actual_context_used,
            answer_text,
            start_time,
            validation_result,
        )
        ls_tracing.set_outputs(
            query_run,
            {
                "answer_chars": len(answer_text or ""),
                "validation_status": validation_result.get("status"),
                "source_count": len(sources or []),
                "streaming": False,
            },
        )
        return (answer_text, sources)

      except Exception as e:
        _log_failure("ERROR in Q&A Agent", e)
        raise e

def stream_answer_query(question: str, chat_history_list: list = None, user_id: str | None = None):
    """
    Generator function that streams exactly what answer_query returns.
    Follows Server-Sent Events (SSE) format to yield lines continuously.
    """
    start_time = time.time()
    
    chat_history_list = _bounded_history(chat_history_list)
        
    langchain_chat_history = []
    for msg in chat_history_list:
        if msg.get("role") == "user":
            langchain_chat_history.append(HumanMessage(content=msg.get("content", "")))
        elif msg.get("role") == "ai":
            langchain_chat_history.append(AIMessage(content=msg.get("content", "")))
            
    with ls_tracing.query_scope(question, streaming=True) as query_run:
      try:
        print(f"Q&A Agent: Streaming question: '{question}' with {len(langchain_chat_history)} history messages.")
        
        # 1. Check Cache
        if not chat_history_list:
            cached_result = cache.get_cached_response(question, user_id or "")
            if cached_result:
                ls_tracing.set_outputs(query_run, {"cache_hit": True, "streaming": True})
                yield _sse({"chunk": cached_result + " (Cached)", "status": "ok"})
                yield _sse({"done": True, "sources": [], "status": "ok"})
                return

        vector_store = get_vector_store_client()
        try:
            document_count = _document_count(user_id)
        except IndexUnavailable:
            ls_tracing.set_outputs(query_run, {"status": "index_unavailable", "streaming": True})
            yield _sse({"chunk": INDEX_UNAVAILABLE_MESSAGE, "status": "index_unavailable"})
            yield _sse({"done": True, "sources": [], "status": "index_unavailable"})
            return
        if document_count == 0:
            ls_tracing.set_outputs(query_run, {"status": "no_documents", "streaming": True})
            yield _sse({"chunk": NO_DOCUMENTS_MESSAGE, "status": "no_documents"})
            yield _sse({"done": True, "sources": [], "status": "no_documents"})
            return

        llm = _qa_llm()
        
        # --- Multi-Document Metadata Filtering ---
        search_kwargs = {"k": 8}
        target_files = extract_file_filters(question)
        early = _early_exit_message(question, vector_store, target_files, user_id)
        if early:
            message, status = early
            ls_tracing.set_outputs(query_run, {"status": status, "streaming": True})
            yield _sse({"chunk": message, "status": status})
            yield _sse({"done": True, "sources": [], "status": status})
            return
        scope = _scope_filter(user_id, target_files)
        if scope is not None:
            print(f"Q&A Agent (Streaming): Searching only this account's documents. Files={target_files or 'all of theirs'}")
            search_kwargs["filter"] = scope
        else:
            print("Q&A Agent (Streaming): No account on this call. Searching the shared local index.")
             
        retriever = _build_retriever(vector_store, search_kwargs)

        contextualize_q_system_prompt = (
            "Given a chat history and the latest user question "
            "which might reference context in the chat history, "
            "formulate a standalone question which can be understood "
            "without the chat history. Do NOT answer the question, "
            "just reformulate it if needed and otherwise return it as is."
        )
        contextualize_q_prompt = ChatPromptTemplate.from_messages([
            ("system", contextualize_q_system_prompt),
            MessagesPlaceholder(variable_name="chat_history"),
            ("human", "{input}"),
        ])
        
        history_aware_retriever = create_history_aware_retriever(
            llm, retriever, contextualize_q_prompt
        )

        prompt = ChatPromptTemplate.from_messages([
            ("system", SYSTEM_TEMPLATE),
            MessagesPlaceholder(variable_name="chat_history"),
            ("human", "{input}"),
        ])
        
        document_prompt = ChatPromptTemplate.from_template("Source: {source}\nContent: {page_content}")
        combine_docs_chain = create_stuff_documents_chain(llm, prompt, document_prompt=document_prompt)
        retrieval_chain = create_retrieval_chain(history_aware_retriever, combine_docs_chain)

        # We will collect the full answer as we stream it, so we can cache & log it later
        full_answer = ""
        sources = []
        actual_context_used = []

        with ExitStack() as generation:
            gen_run = None
            for chunk in retrieval_chain.stream({
                "input": question,
                "chat_history": langchain_chat_history
            }):
                if "context" in chunk:
                    actual_context_used = chunk["context"]
                    sources = list(set([doc.metadata.get("source") for doc in actual_context_used if doc.metadata.get("source")]))

                if "answer" in chunk:
                    if gen_run is None:
                        gen_run = generation.enter_context(
                            ls_tracing.span(
                                "generation",
                                "llm",
                                parent=query_run,
                                inputs={"model": groq_model_name()},
                                metadata={
                                    "operation": "query",
                                    "streaming": True,
                                    "model": groq_model_name(),
                                },
                                tags=["query", "generation"],
                            )
                        )
                    text_chunk = chunk["answer"]
                    full_answer += text_chunk
                    yield f"data: {json.dumps({'chunk': text_chunk})}\n\n"
            if gen_run is not None:
                ls_tracing.set_outputs(gen_run, {"streaming": True, "answer_chars": len(full_answer)})

        user_facing, validation_result, done = apply_validation(
            question, full_answer, actual_context_used, sources
        )

        if not chat_history_list:
            cache.cache_response(question, user_facing, user_id or "")

        _log_validated_trace(
            question,
            actual_context_used,
            user_facing,
            start_time,
            validation_result,
        )
        ls_tracing.set_outputs(
            query_run,
            {
                "answer_chars": len(user_facing or ""),
                "validation_status": validation_result.get("status"),
                "source_count": len(done.get("sources") or []),
                "streaming": True,
            },
        )
        yield _sse(done)

      except Exception as e:
        _log_failure("ERROR Streaming Q&A Agent", e)
        ls_tracing.mark_error(query_run, e)
        yield _sse(
            {
                "error": SERVICE_UNAVAILABLE_MESSAGE,
                "replace_answer": SERVICE_UNAVAILABLE_MESSAGE,
                "done": True,
                "status": "error",
                "sources": [],
            }
        )
