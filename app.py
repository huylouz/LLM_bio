import os
import re
import shutil
import unicodedata
import faiss
import fitz  # PyMuPDF
import numpy as np
import difflib
from flask import Flask, render_template, request, jsonify, url_for
from openai import OpenAI
from sentence_transformers import SentenceTransformer
from werkzeug.utils import secure_filename
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("OPENROUTER_API_KEY")
MODEL_NAME = "arcee-ai/trinity-mini:free"

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=API_KEY
)

app = Flask(__name__)

UPLOAD_FOLDER = os.path.join(os.getcwd(), "uploads")
PAGE_FOLDER = os.path.join("static", "pdf_pages")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(os.path.join(os.getcwd(), PAGE_FOLDER), exist_ok=True)

# BIẾN TOÀN CỤC
faiss_index = None
faiss_model = None
page_text_map = {}           
page_text_map_normalized = {} 
page_image_map = {}          
chunk_page_numbers = []      
doc_chunks = []              
TOTAL_PAGES = 0

# ==============================================================================
# HELPER FUNCTIONS
# ==============================================================================

def clean_folders():
    """Xóa sạch dữ liệu cũ (Mode 1)."""
    folder_abs = os.path.join(os.getcwd(), PAGE_FOLDER)
    if os.path.exists(folder_abs):
        shutil.rmtree(folder_abs)
    os.makedirs(folder_abs, exist_ok=True)

    if os.path.exists(UPLOAD_FOLDER):
        for f in os.listdir(UPLOAD_FOLDER):
            path = os.path.join(UPLOAD_FOLDER, f)
            try:
                if os.path.isfile(path):
                    os.unlink(path)
            except Exception as e:
                print(f"Lỗi khi xóa file {path}: {e}")

def process_pdf(pdf_path, start_page_id=1):
    doc = fitz.open(pdf_path)
    pages = []
    page_images = {}
    folder_abs = os.path.join(os.getcwd(), PAGE_FOLDER)
    
    for i, page in enumerate(doc):
        real_page_num = start_page_id + i
        text = page.get_text("text")
        pages.append({"page": real_page_num, "text": text})

        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
        image_name = f"page_{real_page_num}.png"
        pix.save(os.path.join(folder_abs, image_name))
        page_images[real_page_num] = image_name

    return pages, page_images

def normalize_text(text: str) -> str:
    if not text:
        return ""
    normalized = unicodedata.normalize("NFD", text.lower())
    no_accent = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    return no_accent.replace('y', 'i')

def chunk_pages(pages, max_length=250):
    chunks = []
    chunk_p_nums = []

    for page in pages:
        words = page["text"].split()
        current = []
        for word in words:
            current.append(word)
            if len(current) >= max_length:
                chunks.append(" ".join(current))
                chunk_p_nums.append(page["page"])
                current = []
        if current:
            chunks.append(" ".join(current))
            chunk_p_nums.append(page["page"])

    return chunks, chunk_p_nums

def create_faiss_index(chunks):
    model = SentenceTransformer("all-MiniLM-L6-v2")
    if not chunks:
        return None, model
    embeddings = model.encode(chunks)
    dim = embeddings.shape[1]
    index = faiss.IndexFlatL2(dim)
    index.add(np.array(embeddings))
    return index, model

def get_keyword_pages(question, limit=10):
    normalized_question = normalize_text(question).strip()
    if not normalized_question: return []
    tokens = re.findall(r"\w+", normalized_question, flags=re.UNICODE)
    if not tokens: return []
    bigrams = [" ".join(tokens[i:i+2]) for i in range(len(tokens) - 1)]
    page_scores = []
    for page, text_norm in page_text_map_normalized.items():
        if not text_norm: continue
        score = 0
        if normalized_question in text_norm: score += 10
        score += sum(3 for bg in bigrams if bg and bg in text_norm)
        score += sum(1 for token in tokens if token and token in text_norm)
        if score > 0: page_scores.append((score, page))
    page_scores.sort(reverse=True)
    return [page for _, page in page_scores[:limit]]

def check_similarity(new_pdf_stream, upload_folder):
    """
    [FIXED] So sánh file mới với các file cũ.
    """
    try:
        new_doc = fitz.open(stream=new_pdf_stream, filetype="pdf")
        new_text = ""
        for page in new_doc:
            new_text += page.get_text()
        
        if not new_text: return None, 0

        max_ratio = 0
        most_similar_file = None

        if not os.path.exists(upload_folder):
            return None, 0

        for filename in os.listdir(upload_folder):
            if filename.lower().endswith('.pdf'):
                path = os.path.join(upload_folder, filename)
                try:
                    old_doc = fitz.open(path)
                    old_text = ""
                    for page in old_doc:
                        old_text += page.get_text()
                    
                    ratio = difflib.SequenceMatcher(None, new_text, old_text).ratio()
                    
                    if ratio > max_ratio:
                        max_ratio = ratio
                        most_similar_file = filename
                except:
                    continue
        
        return most_similar_file, round(max_ratio * 100, 2)
    except Exception as e:
        print(f"Lỗi so sánh: {e}")
        return None, 0

# ==============================================================================
# 3. HÀM QUẢN LÝ HỆ THỐNG (SYSTEM MANAGER)
# ==============================================================================

def rebuild_index():
    """
    Hàm này xây dựng lại Index từ đầu.
    """
    global faiss_index, faiss_model, page_text_map, page_text_map_normalized
    global page_image_map, chunk_page_numbers, doc_chunks, TOTAL_PAGES

    print("--> [REBUILD] Đang xây dựng lại toàn bộ hệ thống...")

    faiss_index = None
    page_text_map = {}
    page_text_map_normalized = {}
    page_image_map = {}
    chunk_page_numbers = []
    doc_chunks = []
    TOTAL_PAGES = 0
    
    if faiss_model is None:
        faiss_model = SentenceTransformer("all-MiniLM-L6-v2")

    if not os.path.exists(UPLOAD_FOLDER):
        return False

    pdf_files = [f for f in os.listdir(UPLOAD_FOLDER) if f.lower().endswith(".pdf")]
    
    if not pdf_files:
        return False

    current_start_page = 1

    for filename in pdf_files:
        path = os.path.join(UPLOAD_FOLDER, filename)
        try:
            print(f"    + Đang xử lý file: {filename}...")
            new_pages, new_img_map = process_pdf(path, start_page_id=current_start_page)
            
            page_image_map.update(new_img_map)
            for p in new_pages:
                page_text_map[p["page"]] = p["text"]
                page_text_map_normalized[p["page"]] = normalize_text(p["text"])
            
            new_chunks, new_p_nums = chunk_pages(new_pages)
            doc_chunks.extend(new_chunks)
            chunk_page_numbers.extend(new_p_nums)
            
            count = len(new_pages)
            TOTAL_PAGES += count
            current_start_page += count
            
        except Exception as e:
            print(f"ERROR: Lỗi khi xử lý file {filename}: {e}")

    if doc_chunks:
        embeddings = faiss_model.encode(doc_chunks)
        dim = embeddings.shape[1]
        faiss_index = faiss.IndexFlatL2(dim)
        faiss_index.add(np.array(embeddings))
        print(f"--> [REBUILD] Hoàn tất! Tổng số trang: {TOTAL_PAGES}")
        return True
    else:
        return False

# ==============================================================================
# 4. ROUTES
# ==============================================================================

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/upload", methods=["POST"])
def upload_file():
    global faiss_index, faiss_model, page_text_map, page_text_map_normalized
    global page_image_map, chunk_page_numbers, doc_chunks, TOTAL_PAGES

    if 'file' not in request.files:
        return jsonify({"error": "Không có file"}), 400
    
    file = request.files['file']
    mode = request.form.get('mode', '1')
    action = request.form.get('action', 'none')
    
    if file.filename == '':
        return jsonify({"error": "Chưa chọn file"}), 400
    
    if file and file.filename.lower().endswith('.pdf'):
        try:
            filename = secure_filename(file.filename)
            save_path = os.path.join(UPLOAD_FOLDER, filename)
            
            if mode == '1':
                clean_folders()
                file.save(save_path)
                success = rebuild_index()
                if success:
                    return jsonify({"message": f"Đã học xong: {filename}"})
                else:
                    return jsonify({"error": "Lỗi xử lý file."}), 500

            else:
                if action == 'none':
                    file_content = file.read()
                    similar_file, percent = check_similarity(file_content, UPLOAD_FOLDER)
                    file.seek(0)

                    if similar_file and percent >= 80.0:
                        return jsonify({
                            "status": "confirmation_needed",
                            "similar_file": similar_file,
                            "percent": percent,
                            "message": f"File này giống {percent}% so với '{similar_file}'."
                        })

                if action == 'cancel':
                    return jsonify({"message": "Đã hủy thao tác."})

                if action == 'replace':
                    target = request.form.get('target_file')
                    if target:
                        old_path = os.path.join(UPLOAD_FOLDER, target)
                        if os.path.exists(old_path): os.remove(old_path)
                    
                    file.save(save_path)
                    rebuild_index()
                    return jsonify({"message": f"Đã thay thế và cập nhật hệ thống."})

                file.save(save_path)
                
                if not page_text_map:
                    rebuild_index()
                else:
                    print(f"--> [APPEND] Thêm {filename}...")
                    current_max = max(page_text_map.keys()) if page_text_map else 0
                    start_page = current_max + 1
                    
                    new_pages, new_imgs = process_pdf(save_path, start_page_id=start_page)
                    if not new_pages: return jsonify({"error": "PDF trống"}), 400

                    page_image_map.update(new_imgs)
                    for p in new_pages:
                        page_text_map[p["page"]] = p["text"]
                        page_text_map_normalized[p["page"]] = normalize_text(p["text"])
                    
                    TOTAL_PAGES += len(new_pages)
                    
                    new_chunks, new_p_nums = chunk_pages(new_pages)
                    doc_chunks.extend(new_chunks)
                    chunk_page_numbers.extend(new_p_nums)

                    if new_chunks:
                        if faiss_model is None:
                             faiss_model = SentenceTransformer("all-MiniLM-L6-v2")
                        if faiss_index is None:
                             rebuild_index()
                        else:
                             new_emb = faiss_model.encode(new_chunks)
                             faiss_index.add(np.array(new_emb))

                return jsonify({"message": f"Đã thêm {filename}. Tổng trang: {TOTAL_PAGES}"})

        except Exception as e:
            print(e)
            return jsonify({"error": str(e)}), 500
            
    return jsonify({"error": "Chỉ nhận file PDF"}), 400

@app.route("/ask", methods=["POST"])
def ask():
    if faiss_index is None or faiss_index.ntotal == 0:
        return jsonify({"answer": "Chưa có dữ liệu.", "page_images": []})

    data = request.json
    question = data.get("question", "")
    
    # ---------------------------------------------------------
    # BƯỚC 1: TÌM KIẾM (Retrieve) - ĐÃ TỐI ƯU HÓA RELEVANCE
    # ---------------------------------------------------------
    q_emb = faiss_model.encode([question])
    
    # 1. Vector Search: Tìm 5 đoạn văn giống nhất
    # D là khoảng cách, I là index. Index càng nhỏ càng giống (FAISS trả về theo thứ tự tốt nhất trước)
    D, I = faiss_index.search(np.array(q_emb), k=5)
    top_indices = I[0]

    context_pages_raw = []
    
    # Lấy các trang từ Vector Search (Giữ nguyên thứ tự để bảo toàn độ chính xác)
    for idx in top_indices:
        if idx < 0 or idx >= len(chunk_page_numbers): continue
        base_page = chunk_page_numbers[int(idx)]
        if base_page in page_text_map:
            context_pages_raw.append(base_page)

    # 2. Keyword Search: Tìm thêm 3 trang chứa từ khóa (có thể bổ sung nếu vector sót)
    keyword_pages = get_keyword_pages(question, limit=3)
    context_pages_raw.extend(keyword_pages)
    
    # [QUAN TRỌNG] Lọc trùng lặp nhưng GIỮ NGUYÊN THỨ TỰ (Preserve Order)
    # Code cũ dùng set() rồi sorted() làm mất thứ tự ưu tiên của FAISS -> dẫn đến hiện trang sai.
    seen = set()
    unique_pages_ordered = []
    for p in context_pages_raw:
        if p not in seen:
            unique_pages_ordered.append(p)
            seen.add(p)
    
    # Tạo text ngữ cảnh
    context_text = "\n\n".join(
        f"--- [TRANG {p}] ---\n{page_text_map.get(p, '')}" 
        for p in unique_pages_ordered if page_text_map.get(p)
    )

    # ---------------------------------------------------------
    # BƯỚC 2: GỌI AI (Generate)
    # ---------------------------------------------------------
    SYSTEM_PROMPT = """
    Bạn là trợ lý AI. Trả lời dựa trên tài liệu.
    
    QUY TẮC SỐ TRANG (QUAN TRỌNG):
    1. Khi trích dẫn, CHỈ DÙNG số trang được ghi trong header đoạn văn (ví dụ: `--- [TRANG 12] ---` thì ID là 12).
    2. Chỉ liệt kê các trang chứa thông tin CHÍNH XÁC mà bạn dùng để trả lời. KHÔNG liệt kê trang chỉ chứa từ khóa trùng lặp mà không có nội dung.
    3. Cuối câu trả lời, liệt kê ID trang theo định dạng chính xác: ### PAGES: [x, y] ###
    """
    try:
        resp = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Tài liệu:\n{context_text}\n\nCâu hỏi: {question}"}
            ],
            temperature=0.3
        )
        full_answer = resp.choices[0].message.content.strip()
    except Exception as e:
        return jsonify({"answer": f"Lỗi API: {str(e)}", "page_images": []})

    # ---------------------------------------------------------
    # BƯỚC 3: XỬ LÝ KẾT QUẢ
    # ---------------------------------------------------------
    match = re.search(r"### PAGES: \[?(.*?)\]? ###", full_answer)
    clean_answer = full_answer
    
    # [FIX] Mặc định fallback: Nếu AI không trả về trang, chỉ lấy trang ĐẦU TIÊN (giống nhất)
    # Code cũ lấy 3 trang đầu, dễ bị lẫn trang rác.
    final_pages_to_show = unique_pages_ordered[:1]

    if match:
        clean_answer = full_answer.replace(match.group(0), "").strip()
        try:
            pg_str = match.group(1)
            extracted = [int(s.strip()) for s in re.split(r'[,\s]+', pg_str) if s.strip().isdigit()]
            valid = [p for p in extracted if p in page_image_map]
            
            if valid:
                # Nếu AI tìm được trang, ta dùng list của AI (nhưng vẫn khử trùng lặp)
                final_pages_to_show = sorted(list(set(valid)))
        except Exception as e:
            print(f"Regex parsing error: {e}")

    # Tạo JSON
    preview_images = [{"page": p, "url": url_for("static", filename=f"pdf_pages/{page_image_map[p]}")} 
                      for p in final_pages_to_show if p in page_image_map]

    return jsonify({"answer": clean_answer, "page_images": preview_images})

if __name__ == "__main__":
    rebuild_index()
    app.run(debug=True)