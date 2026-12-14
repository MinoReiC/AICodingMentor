"use strict";

const form = document.querySelector("#request-form");
const token = document.querySelector("#token");
const payload = document.querySelector("#payload");
const result = document.querySelector("#result");
const progress = document.querySelector("#progress");
const send = document.querySelector("#send");
const copy = document.querySelector("#copy");
const reset = document.querySelector("#reset");
let rawResponse = "";

function loadExample() {
  const example = {
    request_id: crypto.randomUUID(),
    session_id: null,
    user_id: "demo-user",
    project_id: "demo-project",
    hint_level: "Level 3",
    language: "python",
    user_message: "Vì sao truy cập phần tử cuối của list lại bị IndexError?",
    code_context: {
      content: "items = [10, 20]\nindex = len(items)\nvalue = items[index]\nprint(value)\n",
      relative_path: "src/main.py",
      start_line: 21,
      end_line: 24,
    },
    parsed_error: {error_type: "IndexError", message: "list index out of range", error_line: 23},
    raw_diagnostics: [],
    terminal_log: 'Traceback (most recent call last):\n  File "src/main.py", line 23, in <module>\nIndexError: list index out of range',
    execution_trace: null,
    conversation_history: [],
  };
  payload.value = JSON.stringify(example, null, 2);
}

function show(id, text, state = "") {
  const field = document.querySelector("#" + id);
  field.textContent = text;
  field.dataset.state = state;
}

function showResponse(response, data, milliseconds) {
  show("http", `HTTP ${response.status} · ${(milliseconds / 1000).toFixed(2)} s`, response.ok ? "ok" : "error");
  const ragStatus = response.headers.get("X-Test-Rag-Status");
  const chunkCount = response.headers.get("X-Test-Rag-Chunks");
  const references = Array.isArray(data?.references) ? data.references.length : 0;
  const ragLabels = {
    used: `${chunkCount} chunk vào prompt · ${references} nguồn được dẫn`,
    empty: "Không có chunk phù hợp",
    unavailable: "Kho RAG lỗi hoặc hết thời gian",
  };
  show("rag", ragLabels[ragStatus] ?? "Chưa truy xuất", ragStatus === "used" ? "ok" : "");
  const contract = response.headers.get("X-Test-Contract");
  const contractLabels = {
    passed: "Khớp JSON Schema", failed: "Sai JSON Schema",
    unavailable: "Không đọc được schema",
  };
  show("contract", contractLabels[contract] ?? "Chưa kiểm tra", contract === "passed" ? "ok" : contract === "failed" ? "error" : "");
  const validation = data?.validation;
  const label = validation?.status === "passed" ? "Đạt" : "Thất bại";
  show("validation", validation ? `${label} · ${validation.retries} retry` : "Chưa kiểm tra",
       validation?.status === "passed" ? "ok" : validation?.status === "failed" ? "error" : "");
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const object = JSON.parse(payload.value);
    if (object === null || typeof object !== "object" || Array.isArray(object)) {
      throw new Error("Request phải là một JSON object.");
    }
  } catch (error) {
    progress.textContent = `JSON đầu vào không hợp lệ. ${error.message}`;
    payload.focus();
    return;
  }

  rawResponse = "";
  copy.disabled = true;
  send.disabled = true;
  reset.disabled = true;
  progress.textContent = "Đang đợi Module 3…";
  result.textContent = "Đang xử lý request…";
  for (const id of ["http", "rag", "contract", "validation"]) show(id, "Đang xử lý");
  const started = performance.now();
  try {
    const response = await fetch("/internal/v1/ai/diagnose", {
      method: "POST",
      headers: {"Authorization": `Bearer ${token.value.trim()}`, "Content-Type": "application/json"},
      cache: "no-store",
      body: payload.value,
    });
    rawResponse = await response.text();
    let data = null;
    try { data = JSON.parse(rawResponse); } catch { /* Show the original non-JSON response. */ }
    result.textContent = data === null ? rawResponse : JSON.stringify(data, null, 2);
    showResponse(response, data, performance.now() - started);
    progress.textContent = response.ok ? "Đã nhận response." : "Module 3 trả về lỗi.";
    copy.disabled = !rawResponse;
  } catch {
    result.textContent = "Không kết nối được với API Module 3. Kiểm tra tiến trình Uvicorn.";
    for (const id of ["http", "rag", "contract", "validation"]) show(id, "Không có kết quả");
    progress.textContent = "Gửi request thất bại.";
  } finally {
    send.disabled = false;
    reset.disabled = false;
  }
});

copy.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(rawResponse);
    progress.textContent = "Đã sao chép response.";
  } catch {
    progress.textContent = "Không truy cập được clipboard. Có thể chọn và sao chép JSON trong khung response.";
  }
});
reset.addEventListener("click", loadExample);
loadExample();
