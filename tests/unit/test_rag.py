import pytest

from backend.rag.filing_parser import html_to_text, split_sections
from backend.rag.retrieval import Chunk, Retriever, chunk_text
from tests import fixtures


def test_filing_sections_skip_table_of_contents_and_hidden_xbrl():
    text = html_to_text(fixtures.FILING_HTML)
    assert "hidden xbrl" not in text
    sections = split_sections(text)
    assert "autonomous warehouse robots" in sections["business"]
    assert "lidar sensors" in sections["risk_factors"]
    assert "Demand for warehouse" in sections["mdna"]


def chunk(text, section="business", year=2025, form="10-K", ticker="ACME"):
    return Chunk(text, ticker, form, year, section, "acc", "url", "2025-01-01", 0)


def test_metadata_filters_apply_before_ranking():
    retriever = Retriever()
    retriever.add([chunk("lidar supplier risk " * 3, "risk_factors", 2025) for _ in range(5)])
    retriever.add([chunk("lidar supplier mention", "mdna", 2024, "10-Q")])
    hits = retriever.search("lidar supplier", k=1, forms=["10-Q"], fiscal_years=[2023, 2024])
    assert [h.section for h in hits] == ["mdna"]
    assert retriever.search("lidar", ticker="OTHER") == []
    assert retriever.search("zebra") == []


def test_chunking_bounds():
    chunks = chunk_text("\n".join("word " * 60 for _ in range(30)) + "\n" + "x" * 3000, size=800)
    assert len(chunks) > 5 and all(len(c) <= 800 + 1 for c in chunks)


def test_vector_fusion_and_fallback():
    class Embed:
        def embed_documents(self, texts):
            return [[1.0, 0.0] if "robot" in t else [0.0, 1.0] for t in texts]

        def embed_query(self, text):
            return [1.0, 0.0]

    retriever = Retriever(Embed())
    retriever.add([chunk("cash"), chunk("robot")])
    pytest.importorskip("faiss")
    assert retriever.search("automation", k=1)[0].text == "robot"  # no lexical overlap

    class Broken:
        def embed_documents(self, texts):
            raise RuntimeError("model missing")

    broken = Retriever(Broken())
    broken.add([chunk("robot arm")])
    assert broken.search("robot")[0].text == "robot arm"
