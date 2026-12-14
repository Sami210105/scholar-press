from pathlib import Path

# Criteria live at backend/knowledge/{concepts,evaluation}/*.md. This module is
# backend/llm/okf_loader.py, so Path(__file__).parent is backend/llm — the old
# value (parent / "knowledge") pointed at the non-existent backend/llm/knowledge
# and silently returned '' for every aspect, leaving prompts with an empty
# criteria section.
KNOWLEDGE_DIR = Path(__file__).parent.parent / "knowledge"

ASPECT_MAP = {
    "methodology": ["methodology.md", "strong-methodology.md", "weak-methodology.md"],
    "results":     ["results.md", "dataset-quality.md"],
    "dataset":     ["dataset.md", "dataset-quality.md"],
    "limitations": ["limitations.md", "weak-methodology.md"],
}

def load_for_aspects(aspects: list[str]) -> str:
    seen = set()
    content = ""

    for aspect in aspects:
        for filename in ASPECT_MAP.get(aspect, []):
            if filename in seen:
                continue
            seen.add(filename)

            matches = list(KNOWLEDGE_DIR.rglob(filename))
            if matches:
                content += f"\n\n### {filename}\n"
                content += matches[0].read_text(encoding="utf-8")

    return content


def load_all() -> str:
    """Fallback — load every OKF file"""
    content = ""
    for file in sorted(KNOWLEDGE_DIR.rglob("*.md")):
        content += f"\n\n### {file.stem}\n"
        content += file.read_text(encoding="utf-8")
    return content