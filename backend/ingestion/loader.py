import os
import pdfplumber

def load_documents(folder_path):
    documents = []
    for filename in os.listdir(folder_path):
        if filename.endswith(".txt"):
            path = os.path.join(folder_path, filename)
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
                documents.append({
                    "source": filename,
                    "text": text
                })
    return documents


def read_pdf(file, filename):
    with pdfplumber.open(file) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    return {"source": filename, "paper_id": os.path.splitext(filename)[0], "text": text}


def load_pdfs(folder_path):
    documents = []
    for filename in os.listdir(folder_path):
        if filename.lower().endswith(".pdf"):
            path = os.path.join(folder_path, filename)
            documents.append(read_pdf(path, filename))
    return documents


if __name__ == "__main__":
    docs = load_pdfs("../papers")
    print(f"loaded {len(docs)} PDFs")
    for doc in docs:
        print(f"- {doc['paper_id']}: {len(doc['text'])} characters")
