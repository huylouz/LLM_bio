/* ============================================================
   GLOBAL VARIABLES & CONFIG
============================================================ */
let firstQuestionAsked = false;
let currentUploadMode = '1'; // Mặc định là chế độ 1 file (Reset)

// Biến lưu trạng thái xử lý trùng lặp
let pendingFile = null;       // Lưu file đang chờ user quyết định
let pendingTargetFile = null; // Lưu tên file cũ bị trùng (để xóa nếu chọn Replace)

const orbVisuals = document.getElementById("orb-visuals");
const pagePreview = document.getElementById("page-preview");
const pageImagesWrapper = document.getElementById("page-images");

/* ============================================================
   UI LOGIC: MODE TOGGLE
============================================================ */

/**
 * Hàm thiết lập chế độ upload (1 hoặc n)
 * Được gọi khi click vào nút toggle trên giao diện
 */
function setUploadMode(mode) {
    currentUploadMode = mode;
    
    // Cập nhật giao diện (highlight nút được chọn)
    const allOptions = document.querySelectorAll('.toggle-option');
    allOptions.forEach(el => {
        if (el.getAttribute('data-mode') === mode) {
            el.classList.add('active');
        } else {
            el.classList.remove('active');
        }
    });

    console.log("Current Upload Mode:", currentUploadMode);
}

/* ============================================================
   CORE LOGIC: CHAT & QUESTION
============================================================ */

/**
 * Gửi câu hỏi lên Server (/ask)
 * @param {boolean} fromChat - True nếu gửi từ giao diện chat, False nếu từ màn hình chính
 */
async function sendQuestion(fromChat = false) {
  const input = fromChat 
    ? document.getElementById("chat-question") 
    : document.getElementById("question");

  const chatHistory = document.getElementById("chat-history");
  const question = input.value.trim();
  if (!question) return;

  // Xử lý chuyển đổi giao diện nếu là câu hỏi đầu tiên
  if (!firstQuestionAsked) {
    firstQuestionAsked = true;

    // Chuyển layout sang dạng Split (2 cột)
    const container = document.getElementById("main-container");
    if(container) container.classList.add("split");
    
    const chatSection = document.getElementById("chat-section");
    if(chatSection) chatSection.style.display = "flex";
    
    // Ẩn các thành phần của màn hình chào mừng
    const welcomeText = document.getElementById("welcome-text");
    if(welcomeText) welcomeText.style.display = "none";
    
    const startInput = document.getElementById("start-input");
    if(startInput) startInput.style.display = "none";

    // Ẩn Orb ngay lập tức khi vào giao diện chat
    if (orbVisuals) {
        orbVisuals.style.display = "none";
    }

    // Copy câu hỏi đầu vào lịch sử chat
    addMessageToChat(question, "user-msg");
  } else {
    // Thêm câu hỏi vào lịch sử chat
    addMessageToChat(question, "user-msg");
  }

  // Xóa ô nhập liệu
  input.value = "";
  scrollToBottom();

  // Tạo placeholder "Thinking..." cho AI
  const aiMsg = document.createElement("div");
  aiMsg.className = "ai-msg";
  aiMsg.innerText = "Thinking...";
  chatHistory.appendChild(aiMsg);
  scrollToBottom();

  try {
    // Gửi request lên Backend
    const res = await fetch("/ask", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ question })
    });

    const data = await res.json();
    
    // Hiển thị câu trả lời (Render Markdown)
    if (typeof marked !== 'undefined' && marked.parse) {
        aiMsg.innerHTML = marked.parse(data.answer);
    } else {
        aiMsg.innerText = data.answer;
    }
    
    scrollToBottom();

    // Hiển thị ảnh preview nếu có
    showPagePreview(data.page_images || []);

  } catch (err) {
    console.error(err);
    aiMsg.innerText = "Error: Không thể kết nối tới server.";
  }
}

/**
 * Hàm hỗ trợ thêm tin nhắn vào khung chat
 */
function addMessageToChat(text, className) {
    const chatHistory = document.getElementById("chat-history");
    const msgDiv = document.createElement("div");
    msgDiv.className = className;
    // Nếu là tin nhắn hệ thống có HTML tag (<b>, <i>...) thì dùng innerHTML
    if (text.includes("<")) {
        msgDiv.innerHTML = text;
    } else {
        msgDiv.innerText = text;
    }
    chatHistory.appendChild(msgDiv);
    scrollToBottom();
}

function scrollToBottom() {
    const chatHistory = document.getElementById("chat-history");
    if(chatHistory) chatHistory.scrollTop = chatHistory.scrollHeight;
}

/* ============================================================
   CORE LOGIC: UPLOAD & DUPLICATE HANDLING
============================================================ */

/**
 * Xử lý sự kiện khi người dùng chọn file
 */
async function handleFileUpload(inputElement) {
    const file = inputElement.files[0];
    if (!file) return;

    // Lưu file vào biến tạm để dùng lại nếu cần xác nhận
    pendingFile = file; 
    
    // Gọi hàm upload nội bộ với action mặc định là 'none'
    doUpload(file, 'none');

    // Reset input để có thể chọn lại file đó lần sau
    inputElement.value = "";
}

/**
 * Hàm thực hiện logic Upload thực sự
 * @param {File} file - File người dùng chọn
 * @param {String} action - 'none' | 'replace' | 'append' | 'cancel'
 */
async function doUpload(file, action) {
    const chatHistory = document.getElementById("chat-history");
    let loadingMsg = null;
    const isChatActive = document.getElementById("chat-section").style.display !== "none";

    // 1. Hiển thị thông báo đang xử lý (UI Feedback)
    if (isChatActive) {
        loadingMsg = document.createElement("div");
        loadingMsg.className = "ai-msg";
        let actionText = "";
        if (action === 'replace') actionText = " (Thay thế)";
        if (action === 'append') actionText = " (Thêm mới)";
        
        loadingMsg.innerHTML = `<i>System: Đang xử lý file ${file.name}${actionText}...</i>`;
        chatHistory.appendChild(loadingMsg);
        scrollToBottom();
    } else {
        // Nếu ở màn hình Start, khóa input
        const qInput = document.getElementById("question");
        if(qInput) {
            qInput.placeholder = "Uploading & Processing...";
            qInput.disabled = true;
        }
    }

    // 2. Chuẩn bị dữ liệu gửi đi
    const formData = new FormData();
    formData.append("file", file);
    formData.append("mode", currentUploadMode);
    formData.append("action", action); // Gửi kèm hành động
    
    // Nếu là replace, gửi kèm tên file cũ để server biết đường xóa
    if (action === 'replace' && pendingTargetFile) {
        formData.append("target_file", pendingTargetFile);
    }

    try {
        const res = await fetch("/upload", {
            method: "POST",
            body: formData
        });
        const data = await res.json();

        // Xóa tin nhắn loading tạm thời
        if(loadingMsg) loadingMsg.remove();

        // --- TRƯỜNG HỢP 1: Cần xác nhận trùng lặp ---
        if (data.status === "confirmation_needed") {
            // Lưu tên file cũ
            pendingTargetFile = data.similar_file; 
            
            // Cập nhật nội dung Modal
            const msgEl = document.getElementById("duplicateMsg");
            if(msgEl) {
                msgEl.innerText = `File mới giống ${data.percent}% so với file "${data.similar_file}".\nBạn muốn làm gì?`;
            }
            
            // Hiện Modal
            const modal = document.getElementById("duplicateModal");
            if(modal) modal.style.display = "flex";
            
            return; // Dừng hàm, chờ user bấm nút trong Modal
        }

        // --- TRƯỜNG HỢP 2: Thành công hoặc Lỗi ---
        if (res.ok) {
            // Thành công
            const successText = `✅ <b>System:</b> ${data.message}`;
            
            if (isChatActive) {
                addMessageToChat(successText, "ai-msg");
            } else {
                const qInput = document.getElementById("question");
                if(qInput) {
                    qInput.placeholder = "Ask anything about your PDF...";
                    qInput.disabled = false;
                }
                alert(data.message);
            }
        } else {
            // Lỗi server trả về
            const errorText = `❌ <b>Error:</b> ${data.error || "Lỗi không xác định"}`;
            if (isChatActive) {
                addMessageToChat(errorText, "ai-msg");
            } else {
                alert(data.error);
                resetStartInput();
            }
        }
    } catch (err) {
        console.error(err);
        const errorText = "❌ <b>Error:</b> Lỗi kết nối server.";
        if (isChatActive) {
            addMessageToChat(errorText, "ai-msg");
        } else {
            alert("Không thể kết nối tới server.");
            resetStartInput();
        }
    }
}

/**
 * Xử lý sự kiện khi user bấm nút trong Modal Duplicate
 * @param {String} choice - 'replace' | 'append' | 'cancel'
 */
function resolveDuplicate(choice) {
    // Ẩn modal
    const modal = document.getElementById("duplicateModal");
    if(modal) modal.style.display = "none";
    
    if (choice === 'cancel') {
        addMessageToChat("System: Đã hủy thao tác upload.", "ai-msg");
        // Reset biến tạm
        pendingFile = null;
        pendingTargetFile = null;
        
        // Mở lại input start nếu đang ở màn hình chính
        resetStartInput();
        return;
    }

    // Thực hiện lại upload với action đã chọn
    if (pendingFile) {
        doUpload(pendingFile, choice);
    }
}

function resetStartInput() {
    const qInput = document.getElementById("question");
    if(qInput) {
        qInput.disabled = false;
        qInput.placeholder = "Ask anything about your PDF...";
    }
}

/* ============================================================
   UI LOGIC: PAGE PREVIEW
============================================================ */

/**
 * Hiển thị danh sách ảnh Preview
 */
function showPagePreview(images) {
  if (!pagePreview || !pageImagesWrapper) return;

  if (!images || !images.length) {
    // Nếu không có ảnh và đang ở chế độ Start (chưa split), hiện lại Orb
    const container = document.getElementById("main-container");
    if (container && !container.classList.contains("split")) {
        pagePreview.classList.remove("active");
        pagePreview.style.display = "none";
        if (orbVisuals) orbVisuals.style.display = "flex";
    }
    return;
  }

  // Xóa ảnh cũ
  pageImagesWrapper.innerHTML = "";
  
  images.forEach(item => {
    const card = document.createElement("div");
    card.className = "page-image-card";

    if (item.page) {
      const title = document.createElement("h4");
      title.textContent = `Trang ${item.page}`;
      card.appendChild(title);
    }

    const img = document.createElement("img");
    img.src = item.url;
    img.alt = `PDF page ${item.page || ""}`;
    img.onclick = () => window.open(item.url, '_blank');
    img.style.cursor = "pointer";
    
    card.appendChild(img);
    pageImagesWrapper.appendChild(card);
  });

  // Hiển thị khung preview
  pagePreview.classList.add("active");
  pagePreview.style.display = "flex";
  pagePreview.scrollTop = 0;

  // Ẩn Orb đi
  if (orbVisuals) orbVisuals.style.display = "none";
}

/* ============================================================
   VISUAL EFFECTS: CANVAS (ORB)
============================================================ */
window.onload = function() {
  canvasApp();
}

function canvasApp() {
  const canvas = document.getElementById("canvasOne");
  if (!canvas || !canvas.getContext) return;

  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;

  let particles = [];
  const numParticles = 80;
  const centerX = w / 2;
  const centerY = h / 2;

  function randomRange(min, max) {
    return (Math.random() * (max - min)) + min;
  }

  function Particle() {
    this.angle = randomRange(0, 2 * Math.PI);
    this.radius = randomRange(100, 200);
    this.size = randomRange(2, 5);
    this.speed = randomRange(0.002, 0.004);
    this.opacity = randomRange(0.3, 1);
  }

  function drawParticle(p) {
    const x = centerX + Math.cos(p.angle) * p.radius;
    const y = centerY + Math.sin(p.angle) * p.radius;
    
    ctx.beginPath();
    ctx.arc(x, y, p.size, 0, Math.PI * 2, false);
    ctx.fillStyle = `rgba(15,15,255,${p.opacity})`;
    ctx.fill();
    
    p.angle += p.speed;
  }

  function animate() {
    // Chỉ vẽ khi Orb đang hiển thị
    const container = document.getElementById("orb-visuals");
    if (container && container.style.display !== "none") {
        ctx.clearRect(0, 0, w, h);
        particles.forEach(drawParticle);
    }
    requestAnimationFrame(animate);
  }

  for (let i = 0; i < numParticles; i++) {
    particles.push(new Particle());
  }

  animate();
}