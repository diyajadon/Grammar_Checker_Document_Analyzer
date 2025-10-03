from fastapi import FastAPI, File, UploadFile, Form, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, HTMLResponse
import uvicorn
import os
import tempfile
from typing import Optional
from dotenv import load_dotenv
import requests

# File parsing imports
from docx import Document
import pdfplumber
from PIL import Image
import pytesseract
import language_tool_python

# Load environment variables from .env (if exists)
load_dotenv()

# Correctly get the API key from environment variable
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
if not GROQ_API_KEY:
    print("WARNING: GROQ_API_KEY environment variable is not set!")

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Change to your frontend domain in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/", response_class=HTMLResponse)
async def serve_ui(request: Request):
    try:
        with open("static_ui.html", "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    except FileNotFoundError:
        return HTMLResponse(content="<h1>UI file not found.</h1>", status_code=404)

lt_tool = language_tool_python.LanguageTool('en-US')

# File extractors
def extract_text_from_docx(file_path: str) -> str:
    doc = Document(file_path)
    return "\n".join([p.text for p in doc.paragraphs])

def extract_text_from_pdf(file_path: str) -> str:
    text = ""
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"
    return text

def extract_text_from_png(file_path: str) -> str:
    image = Image.open(file_path)
    return pytesseract.image_to_string(image)

def extract_text_from_txt(file_path: str) -> str:
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()

def analyze_scope(text: str, prompt: str):
    if not text or text.strip() == "":
        return ["No readable text extracted from the document."]
    
    if not GROQ_API_KEY:
        return ["GROQ_API_KEY is not set in environment."]

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }

    data = {
        "model": "llama-3.3-70b-versatile",  # Updated model here
        "messages": [
            {"role": "system", "content": "You are a document analysis assistant."},
            {"role": "user", "content": f"{prompt}\n\n{text}"}
        ],
        "max_tokens": 1000
    }

    try:
        response = requests.post("https://api.groq.com/openai/v1/chat/completions",
                                 headers=headers, json=data)
        print("Groq API response status:", response.status_code)
        print("Groq API response text:", response.text)

        if response.status_code != 200:
            return [f"Groq API error: {response.status_code} - {response.text}"]

        result = response.json()
        message_content = result.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
        print("Groq API message content:", message_content)
        return message_content.split("\n") if message_content else ["No meaningful response."]
    except Exception as e:
        return [f"Error calling Groq API: {str(e)}"]

@app.post("/check-grammar/")
async def check_grammar(
    text: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None)
):
    extracted_text = text

    if file:
        suffix = os.path.splitext(file.filename)[1].lower()
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(await file.read())
            tmp_path = tmp.name

        try:
            if suffix == ".docx":
                extracted_text = extract_text_from_docx(tmp_path)
            elif suffix == ".pdf":
                extracted_text = extract_text_from_pdf(tmp_path)
            elif suffix == ".png":
                extracted_text = extract_text_from_png(tmp_path)
            elif suffix in [".txt", ".md", ".rtf"]:
                extracted_text = extract_text_from_txt(tmp_path)
            else:
                return JSONResponse({"error": "Unsupported file type."}, status_code=400)
        finally:
            os.unlink(tmp_path)

    if not extracted_text or extracted_text.strip() == "":
        return JSONResponse({"error": "No text provided."}, status_code=400)

    matches = lt_tool.check(extracted_text)
    grammar_errors = [
        {
            "message": m.message,
            "offset": m.offset,
            "length": m.errorLength,
            "context": m.context,
            "suggestions": m.replacements
        } for m in matches
    ]

    return {
        "text": extracted_text,
        "grammar_errors": grammar_errors
    }

@app.post("/analyze-doc/")
async def analyze_doc(
    file: UploadFile = File(...),
    prompt: str = Form(...)
):
    suffix = os.path.splitext(file.filename)[1].lower()
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name

    try:
        if suffix == ".docx":
            text = extract_text_from_docx(tmp_path)
        elif suffix == ".pdf":
            text = extract_text_from_pdf(tmp_path)
        elif suffix == ".png":
            text = extract_text_from_png(tmp_path)
        elif suffix in [".txt", ".md", ".rtf"]:
            text = extract_text_from_txt(tmp_path)
        else:
            return JSONResponse({"error": "Unsupported file type."}, status_code=400)

        if not text or text.strip() == "":
            return JSONResponse({"error": "No readable text extracted from the file."}, status_code=400)

        scope_issues = analyze_scope(text, prompt)

        return {"scope_issues": scope_issues}

    finally:
        os.unlink(tmp_path)

if __name__ == "__main__":
    uvicorn.run("backend:app", host="0.0.0.0", port=8000, reload=True)
