import os
import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

os.environ.setdefault("GROQ_MODEL_NAME", "test-model")

from src.core import ls_tracing
from src.core.config import configure_langsmith, groq_model_name
from src.core.ls_tracing import GenerationTraceHandler, redact_run_inputs, safe_doc_summaries


class FakeDoc:
    def __init__(self, page_content, source="invoice.pdf"):
        self.page_content = page_content
        self.metadata = {"source": source}


class SpanRecorder:
    def __init__(self):
        self.names = []
        self.tree = []
        self.outputs = {}
        self.errors = {}
        self._stack = []

    @contextmanager
    def span(self, name, run_type="chain", **kwargs):
        parent = self._stack[-1] if self._stack else None
        self.names.append(name)
        self.tree.append((parent, name))
        run = ls_tracing._NoopRun()
        run.name = name
        self._stack.append(name)
        try:
            yield run
            self.outputs[name] = dict(run.outputs or {})
            if run.error:
                self.errors[name] = run.error
        except Exception as exc:
            self.errors[name] = repr(exc)
            raise
        finally:
            self._stack.pop()


class LangSmithSetupTests(unittest.TestCase):
    def test_groq_model_name_from_env(self):
        with patch.dict(os.environ, {"GROQ_MODEL_NAME": "from-env-model"}, clear=False):
            self.assertEqual(groq_model_name(), "from-env-model")

    def test_groq_model_name_required(self):
        with patch.dict(os.environ, {"GROQ_MODEL_NAME": ""}, clear=False):
            with self.assertRaises(RuntimeError):
                groq_model_name()

    def test_gpt_oss_kwargs_disable_tools_and_trim_reasoning(self):
        from src.core.config import groq_model_kwargs

        env = {"GROQ_MODEL_NAME": "openai/gpt-oss-20b", "GROQ_REASONING_EFFORT": "low"}
        with patch.dict(os.environ, env, clear=False):
            kwargs = groq_model_kwargs()
        self.assertTrue(kwargs["disable_tool_validation"])
        self.assertEqual(kwargs["reasoning_effort"], "low")
        self.assertFalse(kwargs["include_reasoning"])
        self.assertNotIn("reasoning_format", kwargs)

    def test_llama_kwargs_skip_reasoning_fields(self):
        from src.core.config import groq_model_kwargs

        with patch.dict(os.environ, {"GROQ_MODEL_NAME": "llama-3.1-8b-instant"}, clear=False):
            kwargs = groq_model_kwargs()
        self.assertTrue(kwargs["disable_tool_validation"])
        self.assertNotIn("reasoning_effort", kwargs)

    def test_groq_timeout_defaults_and_rejects_junk(self):
        from src.core.config import groq_timeout_seconds

        with patch.dict(os.environ, {"GROQ_TIMEOUT_SECONDS": ""}, clear=False):
            self.assertEqual(groq_timeout_seconds(), 45.0)
        with patch.dict(os.environ, {"GROQ_TIMEOUT_SECONDS": "nope"}, clear=False):
            self.assertEqual(groq_timeout_seconds(), 45.0)
        with patch.dict(os.environ, {"GROQ_TIMEOUT_SECONDS": "20"}, clear=False):
            self.assertEqual(groq_timeout_seconds(), 20.0)

    def test_placeholder_key_disables_tracing(self):
        env = {
            "LANGCHAIN_API_KEY": "your-langsmith-key",
            "LANGSMITH_API_KEY": "",
            "LANGCHAIN_TRACING_V2": "true",
            "LANGSMITH_TRACING": "true",
            "LANGCHAIN_PROJECT": "smartscan",
        }
        with patch.dict(os.environ, env, clear=False):
            ls_tracing._tracing_ready = False
            self.assertFalse(configure_langsmith())
            self.assertEqual(os.environ.get("LANGSMITH_TRACING"), "false")
            self.assertEqual(os.environ.get("LANGCHAIN_TRACING_V2"), "false")

    def test_langsmith_key_wins_over_legacy_placeholder(self):
        env = {
            "LANGCHAIN_API_KEY": "your-langsmith-key",
            "LANGSMITH_API_KEY": "lsv2_pt_test_not_used_for_upload",
            "LANGSMITH_TRACING": "true",
            "LANGSMITH_PROJECT": "smartscan",
            "LANGCHAIN_TRACING_V2": "false",
        }
        with patch.dict(os.environ, env, clear=False):
            ls_tracing._tracing_ready = False
            self.assertTrue(configure_langsmith())
            self.assertEqual(os.environ.get("LANGSMITH_TRACING"), "true")
            self.assertEqual(os.environ.get("LANGCHAIN_TRACING_V2"), "true")
            self.assertEqual(os.environ.get("LANGSMITH_PROJECT"), "smartscan")

    def test_safe_doc_summaries_omit_text(self):
        summaries = safe_doc_summaries([FakeDoc("SECRET INVOICE TOTAL 84500")], [0.42])
        self.assertEqual(summaries[0]["source"], "invoice.pdf")
        self.assertEqual(summaries[0]["char_count"], len("SECRET INVOICE TOTAL 84500"))
        self.assertEqual(summaries[0]["score"], 0.42)
        blob = str(summaries)
        self.assertNotIn("SECRET", blob)
        self.assertNotIn("84500", blob)

    def test_redact_run_inputs_hides_prompts(self):
        redacted = redact_run_inputs({"messages": [{"content": "private pdf text"}], "question": "total?"})
        self.assertEqual(redacted["question"], "total?")
        self.assertTrue(redacted["messages"]["redacted"])


class QueryTraceTests(unittest.TestCase):
    def test_retrieval_span_tree_and_qdrant_error(self):
        from src.agents.qa_agent import ExpandedRetriever

        recorder = SpanRecorder()
        class BoomStore:
            def similarity_search_with_score(self, query, **kwargs):
                raise RuntimeError("qdrant down")

        with patch("src.core.ls_tracing.span", recorder.span):
            retriever = ExpandedRetriever(vector_store=BoomStore(), search_kwargs={"k": 4})
            docs = retriever._get_relevant_documents("payment date")
        self.assertEqual(docs, [])
        self.assertEqual(recorder.names, ["retrieval", "query_preparation", "qdrant_search"])
        self.assertIn("qdrant_search", recorder.errors)

    def test_retrieval_records_sources_not_contents(self):
        from src.agents.qa_agent import ExpandedRetriever

        recorder = SpanRecorder()
        class Store:
            def similarity_search_with_score(self, query, **kwargs):
                return [(FakeDoc("full private receipt text", "receipt.pdf"), 0.88)]

        with patch("src.core.ls_tracing.span", recorder.span):
            retriever = ExpandedRetriever(vector_store=Store(), search_kwargs={"k": 4})
            docs = retriever._get_relevant_documents("payment date")
        self.assertEqual(len(docs), 1)
        qdrant_out = recorder.outputs["qdrant_search"]
        self.assertEqual(qdrant_out["hit_count"], 1)
        self.assertEqual(qdrant_out["documents"][0]["source"], "receipt.pdf")
        self.assertNotIn("full private", str(qdrant_out))

    def test_generation_handler_one_span_after_retrieval(self):
        recorder = SpanRecorder()
        handler = GenerationTraceHandler(streaming=True)
        ls_tracing.bind_generation_handler(handler)
        try:
            with patch("src.core.ls_tracing.span", recorder.span):
                handler.on_chat_model_start({}, [])
                self.assertEqual(recorder.names, [])
                ls_tracing.mark_retrieval_done()
                handler.on_chat_model_start({}, [])
                handler.on_llm_end(MagicMock(llm_output={"token_usage": {"prompt_tokens": 3, "completion_tokens": 5}}))
            self.assertEqual(recorder.names, ["generation"])
            self.assertEqual(recorder.outputs["generation"]["token_usage"]["prompt_tokens"], 3)
        finally:
            ls_tracing.bind_generation_handler(None)

    def test_empty_retrieval_still_traces_search(self):
        from src.agents.qa_agent import ExpandedRetriever

        recorder = SpanRecorder()
        class EmptyStore:
            def similarity_search_with_score(self, query, **kwargs):
                return []

        with patch("src.core.ls_tracing.span", recorder.span):
            retriever = ExpandedRetriever(vector_store=EmptyStore(), search_kwargs={"k": 4})
            docs = retriever._get_relevant_documents("president of india")
        self.assertEqual(docs, [])
        self.assertEqual(recorder.outputs["qdrant_search"]["hit_count"], 0)
        self.assertNotIn("qdrant_search", recorder.errors)

    def test_expand_queries_adds_merchant_name(self):
        from src.agents.qa_agent import _expand_retrieval_queries

        queries = _expand_retrieval_queries("total bill at TechGear Direct")
        self.assertIn("TechGear Direct", queries)
        self.assertIn("total bill at TechGear Direct", queries)

    def test_validation_pass_and_fail_trees(self):
        from src.agents.validation_agent import validate_answer

        recorder = SpanRecorder()
        with patch("src.core.ls_tracing.span", recorder.span):
            with patch("src.agents.validation_agent.ChatGroq") as mock_groq:
                mock_groq.return_value.invoke.return_value = MagicMock(
                    content='{"status":"PASS","grounded":true,"supported_claims":1,"unsupported_claims":0,"issues":[]}'
                )
                passed = validate_answer(
                    "What is the invoice total?",
                    "The invoice total is ₹84,500.",
                    [FakeDoc("The invoice total is ₹84,500.")],
                )
        self.assertEqual(passed["status"], "PASS")
        self.assertEqual(
            recorder.names,
            ["validation", "deterministic_validation", "grounding_validation"],
        )

        recorder = SpanRecorder()
        with patch("src.core.ls_tracing.span", recorder.span):
            failed = validate_answer(
                "What is the invoice total?",
                "The invoice total is ₹84,500.",
                [],
            )
        self.assertEqual(failed["status"], "FAIL")
        self.assertEqual(
            recorder.names,
            ["validation", "deterministic_validation", "grounding_validation"],
        )
        self.assertIn("validation", recorder.errors)

    def test_query_scope_survives_generator_yields(self):
        def gen():
            with ls_tracing.query_scope("payment date", streaming=True) as run:
                yield "one"
                ls_tracing.mark_retrieval_done()
                yield "two"
                ls_tracing.set_outputs(run, {"ok": True})

        self.assertEqual(list(gen()), ["one", "two"])

    def test_iterate_sync_generator_preserves_chunks(self):
        async def collect():
            def sync_gen():
                yield "data: 1\n\n"
                yield "data: 2\n\n"
            return [item async for item in ls_tracing.iterate_sync_generator(sync_gen())]

        import asyncio
        chunks = asyncio.run(collect())
        self.assertEqual(chunks, ["data: 1\n\n", "data: 2\n\n"])
        from src.agents import qa_agent

        recorder = SpanRecorder()

        class BoomChain:
            def stream(self, *_args, **_kwargs):
                raise RuntimeError("llm failed")

        with patch("src.core.ls_tracing.span", recorder.span), patch.object(
            qa_agent, "get_vector_store_client", return_value=MagicMock()
        ), patch.object(qa_agent, "indexed_document_count", return_value=2), patch.object(
            qa_agent, "extract_file_filters", return_value=[]
        ), patch.object(qa_agent, "_early_exit_message", return_value=None), patch.object(
            qa_agent, "_qa_llm", return_value=MagicMock()
        ), patch.object(qa_agent, "create_history_aware_retriever", return_value=MagicMock()), patch.object(
            qa_agent, "create_stuff_documents_chain", return_value=MagicMock()
        ), patch.object(qa_agent, "create_retrieval_chain", return_value=BoomChain()):
            events = list(qa_agent.stream_answer_query("payment date"))
        self.assertTrue(any('"error"' in event for event in events))
        self.assertIn("smartscan_query", recorder.names)
        self.assertIn("smartscan_query", recorder.errors)


class IndexTraceTests(unittest.TestCase):
    def test_index_and_ocr_span_tree(self):
        from src.agents import indexing_agent, ocr_agent

        recorder = SpanRecorder()
        with patch("src.core.ls_tracing.span", recorder.span), patch(
            "src.core.loader.fitz.open", side_effect=RuntimeError("cannot open")
        ), patch.object(ocr_agent, "convert_from_path", return_value=[MagicMock()]), patch(
            "src.agents.ocr_agent.pytesseract.image_to_string", return_value="scanned text " * 20
        ), patch("src.agents.indexing_agent.get_vector_store_client") as mock_vs:
            mock_vs.return_value.add_documents.return_value = None
            ok = indexing_agent.process_and_store_pdf("tmp.pdf", original_filename="invoice.pdf")
        self.assertTrue(ok)
        self.assertEqual(recorder.names[0], "smartscan_index_document")
        self.assertIn("document_loading", recorder.names)
        self.assertIn("OCR", recorder.names)
        self.assertIn("chunking", recorder.names)
        self.assertIn("Qdrant_indexing", recorder.names)
        self.assertIn("client_preparation", recorder.names)
        self.assertNotIn("scanned text", str(recorder.outputs))

    def test_qdrant_index_child_spans(self):
        from src.core.vector_store_client import instrument_qdrant_add

        recorder = SpanRecorder()

        class FakeEmb:
            encode_kwargs = {}

            def embed_documents(self, texts):
                return [[0.1, 0.2] for _ in texts]

        class FakeClient:
            def upsert(self, collection_name=None, points=None, **kwargs):
                return True

        class FakeStore:
            def __init__(self):
                self._embeddings = FakeEmb()
                self._client = FakeClient()
                self.collection_name = "intelliagent-collection"

            def _build_payloads(self, texts, metadatas, content_key, metadata_key):
                return [{content_key: text} for text in texts]

            def add_documents(self, docs):
                texts = [doc.page_content for doc in docs]
                self._embeddings.embed_documents(texts)
                self._build_payloads(texts, None, "page_content", "metadata")
                self._client.upsert(collection_name=self.collection_name, points=list(range(len(docs))))

        store = FakeStore()
        docs = [FakeDoc("chunk a"), FakeDoc("chunk b")]
        with patch("src.core.ls_tracing.span", recorder.span):
            with instrument_qdrant_add(store):
                store.add_documents(docs)

        self.assertEqual(
            recorder.names,
            ["embedding_generation", "payload_preparation", "qdrant_upsert"],
        )
        self.assertEqual(recorder.outputs["embedding_generation"]["chunk_count"], 2)
        self.assertIn("latency_seconds", recorder.outputs["embedding_generation"])
        self.assertEqual(recorder.outputs["qdrant_upsert"]["point_count"], 2)
        self.assertIn("latency_seconds", recorder.outputs["qdrant_upsert"])

    def test_ocr_error_marks_span_without_raising(self):
        from src.agents import ocr_agent

        recorder = SpanRecorder()
        with patch("src.core.ls_tracing.span", recorder.span), patch.object(
            ocr_agent, "convert_from_path", side_effect=RuntimeError("tesseract missing")
        ):
            text = ocr_agent.extract_text_from_scanned_pdf("tmp.pdf")
        self.assertEqual(text, "")
        self.assertIn("OCR", recorder.errors)


if __name__ == "__main__":
    unittest.main()
