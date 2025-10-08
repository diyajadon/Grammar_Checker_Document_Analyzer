from fastapi import FastAPI, File, UploadFile, Form, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, HTMLResponse, FileResponse
import uvicorn
import os
import tempfile
from typing import Optional
from dotenv import load_dotenv
import requests
from docx import Document
import pdfplumber
from PIL import Image
import pytesseract
import language_tool_python

# --- Load environment variables ---
load_dotenv()
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
if not GROQ_API_KEY:
    print("⚠️ WARNING: GROQ_API_KEY environment variable not set!")

# --- Initialize FastAPI ---
app = FastAPI(title="CheckWise API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Change in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Serve the UI ---
@app.get("/", response_class=HTMLResponse)
async def serve_ui(request: Request):
    try:
        with open("static_ui.html", "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    except FileNotFoundError:
        return HTMLResponse("<h1>UI file not found.</h1>", status_code=404)

# --- LanguageTool ---
lt_tool = language_tool_python.LanguageTool('en-US')

# --- Text extractors ---
def extract_text_from_docx(path): 
    return "\n".join([p.text for p in Document(path).paragraphs])

def extract_text_from_pdf(path):
    text = ""
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            t = page.extract_text()
            if t: text += t + "\n"
    return text

def extract_text_from_png(path):
    return pytesseract.image_to_string(Image.open(path))

def extract_text_from_txt(path):
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()

# --- Groq AI Analysis ---
def analyze_scope(text: str, prompt: str) -> str:
    if not text.strip():
        return "No readable text extracted."
    if not GROQ_API_KEY:
        return "GROQ_API_KEY is not set."

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }

    data = {
        "model": "llama-3.3-70b-versatile",
        "messages": [
            {"role": "system", "content": "You are a helpful document analysis and improvement assistant."},
            {"role": "user", "content": f"{prompt}\n\n{text}"}
        ],
        "max_tokens": 1200
    }

    try:
        res = requests.post("https://api.groq.com/openai/v1/chat/completions",
                            headers=headers, json=data)
        if res.status_code != 200:
            return f"Groq API error: {res.status_code} - {res.text}"

        result = res.json()
        return result["choices"][0]["message"]["content"].strip()
    except Exception as e:
        return f"Error calling Groq API: {str(e)}"

# --- Save improved text to .docx file ---
def save_docx(text: str, output_path: str):
    doc = Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    doc.save(output_path)

# ======================================================
# ✅ GRAMMAR CHECKER ENDPOINT (TEXT or FILE)
# ======================================================
@app.post("/check-grammar/")
async def check_grammar(
    text: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None)
):
    if text and file:
        return JSONResponse({"error": "Provide either text or file, not both."}, status_code=400)

    if file:
        suffix = os.path.splitext(file.filename)[1].lower()
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(await file.read())
            tmp_path = tmp.name

        try:
            # Extract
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

            if not extracted_text.strip():
                return JSONResponse({"error": "No text extracted from the uploaded file."}, status_code=400)

            # Analyze via Groq
            prompt = "Please correct grammar, spelling, and improve clarity of this document:"
            improved_text = analyze_scope(extracted_text, prompt)

            # Save improved file
            filename = f"checked_{os.path.splitext(file.filename)[0]}.docx"
            output_path = os.path.join("temp_downloads", filename)
            os.makedirs("temp_downloads", exist_ok=True)
            save_docx(improved_text, output_path)

            # Return download URL
            return {
                "message": "File processed successfully.",
                "download_url": f"/download/{filename}"
            }

        finally:
            os.unlink(tmp_path)

    elif text:
        matches = lt_tool.check(text)
        grammar_errors = [
            {
                "message": m.message,
                "context": m.context,
                "offset": m.offset,
                "length": m.errorLength,
                "suggestions": m.replacements
            } for m in matches
        ]

        return {
            "text": text,
            "grammar_errors": grammar_errors
        }

    return JSONResponse({"error": "No input provided."}, status_code=400)

# ======================================================
# ✅ DOCUMENT DOWNLOAD ENDPOINT
# ======================================================
@app.get("/download/{filename}")
async def download_checked_doc(filename: str):
    file_path = os.path.join("temp_downloads", filename)
    if not os.path.exists(file_path):
        return JSONResponse({"error": "File not found."}, status_code=404)
    return FileResponse(path=file_path, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", filename=filename)

# ======================================================
# ✅ DOCUMENT ANALYZER ENDPOINT (unchanged)
# ======================================================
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

        if not text.strip():
            return JSONResponse({"error": "No readable text extracted."}, status_code=400)

        analyzed_text = analyze_scope(text, prompt)

        return {
            "analyzed_text": analyzed_text
        }

    finally:
        os.unlink(tmp_path)

# ======================================================
# ✅ START APP
# ======================================================
if __name__ == "__main__":
    uvicorn.run("backend:app", host="0.0.0.0", port=8000, reload=True)
