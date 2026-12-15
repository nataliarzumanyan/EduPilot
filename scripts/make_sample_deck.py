"""Generate a small synthetic lecture deck (examples/sample_slides.pdf) used by the tests and the demo."""
import os
import sys
from reportlab.lib.pagesizes import landscape
from reportlab.pdfgen import canvas

SLIDES = [
    ("Retrieval-Augmented Generation", ["Lecture: RAG for NLP", "AUA NLP course"]),
    ("Why retrieval?", ["Neural networks store knowledge in their parameters", "Parameters are static and hard to update",
                        "Retrieval gives access to external, up-to-date documents", "Reduces hallucination by grounding answers"]),
    ("Sparse retrieval: BM25", ["Bag-of-words scoring of query against documents", "Term frequency saturates with parameter k1",
                                "Inverse document frequency down-weights common words", "Length normalization with parameter b"]),
    ("Dense retrieval", ["Dual encoder: separate query and passage encoders", "Similarity is the dot product of embeddings",
                         "DPR (Karpukhin et al., 2020) trains with in-batch negatives", "Index passages once, search with nearest neighbours"]),
    ("Sparse vs dense", ["Sparse: exact keyword match, no training, strong on rare terms", "Dense: semantic match, needs training data",
                         "Hybrid systems combine both rankings"]),
    ("RAG architecture (Lewis et al., 2020)", ["Retriever fetches top-k passages for the input", "Generator conditions on input plus passages",
                                               "RAG-Sequence vs RAG-Token marginalize over documents"]),
    ("Chunking and context limits", ["Split documents into chunks of a few hundred tokens", "Keep source identifiers for citations",
                                     "Lost in the middle: models use the start and end of long context best"]),
    ("Evaluating RAG", ["Retrieval quality: recall@k and MRR", "Answer quality: faithfulness to retrieved passages",
                        "Always check that cited sources really support the claim"]),
]


def make(path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    c = canvas.Canvas(path, pagesize=landscape((400, 300)))
    for i, (title, bullets) in enumerate(SLIDES, 1):
        c.setFont("Helvetica-Bold", 20); c.drawString(30, 250, title)
        c.setFont("Helvetica", 12)
        for j, b in enumerate(bullets):
            c.drawString(40, 210 - 25 * j, "- " + b)
        c.setFont("Helvetica", 8); c.drawString(30, 15, f"AUA NLP | RAG lecture | {i} / {len(SLIDES)}")
        c.showPage()
    c.save()


if __name__ == "__main__":
    make(sys.argv[1] if len(sys.argv) > 1 else "examples/sample_slides.pdf")
    print("written")
