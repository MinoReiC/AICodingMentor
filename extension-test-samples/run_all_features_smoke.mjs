/**
 * Automated end-to-end live smoke check across Module 1 MentorApiClient -> Module 2 Backend -> Module 3 AI/RAG -> PostgreSQL.
 * Run:
 *   cd D:\HKDN_MAIN\extension-test-samples
 *   node run_all_features_smoke.mjs
 */
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const esbuild = require(path.resolve(__dirname, '../module-1/node_modules/esbuild'));

function loadTs(relPath) {
  const result = esbuild.buildSync({
    entryPoints: [path.resolve(__dirname, '../module-1', relPath)],
    bundle: true,
    write: false,
    format: 'cjs',
    platform: 'node',
    external: ['vscode'],
  });
  const mod = { exports: {} };
  new Function('exports', 'require', 'module', result.outputFiles[0].text)(mod.exports, require, mod);
  return mod.exports;
}

const { MentorApiClient } = loadTs('src/services/apiClient.ts');
const { sanitizeTerminalLog } = loadTs('src/services/sanitizer.ts');

const baseUrl = process.env.MENTOR_BACKEND_URL || 'http://127.0.0.1:8000';
const clientId = randomUUID();
const client = new MentorApiClient(
  () => ({ useMockMode: false, backendBaseUrl: baseUrl, requestTimeoutMs: 30_000, maxCodeLines: 300 }),
  undefined,
  () => clientId
);

async function run() {
  const createdSessions = [];
  const uploadedDocs = [];
  try {
    // 1. Health check
    const health = await client.checkHealth();
    assert.equal(health.online, true, 'Backend must be online');
    assert.equal(health.status, 'healthy', `Expected healthy, got ${JSON.stringify(health)}`);
    console.log('[PASS] 1. Health check:', health.status, health.components);

    // 2. Client-side 100 KB Payload Guard check using 08_payload_over_100kb.py
    const largeCode = readFileSync(path.join(__dirname, 'python/08_payload_over_100kb.py'), 'utf8');
    await assert.rejects(
      () =>
        client.analyzeDebug({
          request_id: randomUUID(),
          session_id: null,
          message: 'Kiểm tra file > 100KB',
          code: largeCode,
          language: 'python',
          selected_level: 'BASIC_HINT',
          diagnostics: [],
          terminal_log: null,
          file_context: { relative_path: '08_payload_over_100kb.py', scope_mode: 'ACTIVE_FILE', start_line: 1, end_line: 121, document_version: 1 },
        }),
      (err) => err.code === 'PAYLOAD_TOO_LARGE' && err.statusCode === 413
    );
    console.log('[PASS] 2. Client 100 KB payload guard blocks 08_payload_over_100kb.py');

    // 3. Unsupported Language check using unsupported_sample.rb
    const rubyCode = readFileSync(path.join(__dirname, 'unsupported/unsupported_sample.rb'), 'utf8');
    await assert.rejects(
      () =>
        client.analyzeDebug({
          request_id: randomUUID(),
          session_id: null,
          message: 'Fix Ruby loop',
          code: rubyCode,
          language: 'ruby',
          selected_level: 'BASIC_HINT',
          diagnostics: [],
          terminal_log: null,
          file_context: { relative_path: 'unsupported_sample.rb', scope_mode: 'ACTIVE_FILE', start_line: 1, end_line: 9, document_version: 1 },
        }),
      (err) => err.statusCode === 400
    );
    console.log('[PASS] 3. Unsupported language Ruby returns HTTP 400');

    // 4. Secret redaction check
    const rawShell = 'API_KEY="sk-live_1234567890abcdef123456"\nBearer mysecrettoken123\nIndexError: list index out of range';
    const cleaned = sanitizeTerminalLog(rawShell);
    assert.ok(cleaned && !cleaned.includes('sk-live_') && !cleaned.includes('mysecrettoken123') && cleaned.includes('[REDACTED]'));
    console.log('[PASS] 4. Terminal log sanitizer redacts secrets cleanly');

    // 5. Business Docs Precheck (0 docs -> blocked at Backend 400 USER_DOCS_REQUIRED before LLM)
    const bizCode = readFileSync(path.join(__dirname, 'python/07_order_business_rule_bug.py'), 'utf8');
    await assert.rejects(
      () =>
        client.analyzeDebug({
          request_id: randomUUID(),
          session_id: null,
          message: 'Kiểm tra hàm tính giá theo tài liệu cá nhân',
          code: bizCode,
          language: 'python',
          selected_level: 'BASIC_HINT',
          diagnostics: [],
          terminal_log: null,
          file_context: { relative_path: '07_order_business_rule_bug.py', scope_mode: 'SELECTION', start_line: 12, end_line: 26, document_version: 1 },
          analysis_mode: 'BUSINESS_DOCS',
        }),
      (err) => err.code === 'USER_DOCS_REQUIRED' && err.statusCode === 400
    );
    console.log('[PASS] 5. Backend precheck blocks BUSINESS_DOCS when no user doc exists (0 AI tokens spent)');

    // 6. Upload .md, .txt, .pdf, .docx user documents + verify invalid upload rejection
    for (const fileName of ['order_business_rules.md', 'inventory_shipping_rules.txt', 'discount_policy.pdf', 'refund_policy.docx']) {
      const bytes = readFileSync(path.join(__dirname, 'business-docs', fileName));
      const up = await client.uploadDocument(fileName, bytes);
      assert.equal(up.status, 'SUCCESS', `Expected SUCCESS for ${fileName}, got ${JSON.stringify(up)}`);
      uploadedDocs.push(up);
    }
    const emptyBytes = readFileSync(path.join(__dirname, 'business-docs/invalid_empty_doc.txt'));
    await assert.rejects(() => client.uploadDocument('invalid_empty_doc.txt', emptyBytes), (err) => err.statusCode === 400);
    const csvBytes = readFileSync(path.join(__dirname, 'business-docs/unsupported_format.csv'));
    await assert.rejects(() => client.uploadDocument('unsupported_format.csv', csvBytes), (err) => err.statusCode === 400);
    console.log('[PASS] 6. Uploaded .md/.txt/.pdf/.docx business docs + rejected empty & unsupported formats');

    // 7. Business Docs live diagnosis referencing uploaded PDF + Markdown specs
    const bizResp = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: null,
      message: 'Kiểm tra xem calculate_order_total có vi phạm quy tắc nghiệp vụ nào trong tài liệu không?',
      code: bizCode,
      language: 'python',
      selected_level: 'BASIC_HINT',
      diagnostics: [],
      terminal_log: null,
      file_context: { relative_path: '07_order_business_rule_bug.py', scope_mode: 'SELECTION', start_line: 12, end_line: 26, document_version: 1 },
      analysis_mode: 'BUSINESS_DOCS',
      selected_document_ids: [uploadedDocs[0].document_id, uploadedDocs[2].document_id],
    });
    createdSessions.push(bizResp.session_id);
    assert.equal(bizResp.analysis_mode, 'BUSINESS_DOCS');
    assert.equal(bizResp.suggested_code, null);
    assert.ok(bizResp.used_user_docs && bizResp.used_user_docs.length === 2);
    console.log('[PASS] 7. Business Docs Level 1 diagnosis:', bizResp.used_user_docs, 'refs=', bizResp.references.map((r) => r.title));

    // 8. Standard Python 3-level flow + PostgreSQL session verification
    const pyCode = readFileSync(path.join(__dirname, 'python/01_index_error.py'), 'utf8');
    const l1 = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: null,
      message: 'Tại sao sum_elements bị IndexError?',
      code: pyCode,
      language: 'python',
      selected_level: 'BASIC_HINT',
      diagnostics: [],
      terminal_log: 'Traceback (most recent call last):\n  File "01_index_error.py", line 11, in sum_elements\nIndexError: list index out of range',
      file_context: { relative_path: '01_index_error.py', scope_mode: 'SELECTION', start_line: 8, end_line: 12, document_version: 1 },
      analysis_mode: 'STANDARD',
    });
    createdSessions.push(l1.session_id);
    assert.equal(l1.analysis_mode, 'STANDARD');
    assert.equal(l1.suggested_code, null);

    const l3 = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: l1.session_id,
      message: 'Đưa giải pháp sửa lỗi vòng lặp.',
      code: pyCode,
      language: 'python',
      selected_level: 'SOLUTION',
      diagnostics: [],
      terminal_log: 'IndexError: list index out of range',
      file_context: { relative_path: '01_index_error.py', scope_mode: 'SELECTION', start_line: 8, end_line: 12, document_version: 1 },
      analysis_mode: 'STANDARD',
    });
    assert.equal(l3.level, 'SOLUTION');
    assert.ok(l3.suggested_code && l3.suggested_code.includes('range(len(arr))'));

    const detail = await client.getSessionDetail(l1.session_id);
    assert.equal(detail.messages.length, 4);
    console.log('[PASS] 8. Standard Level 1 -> Level 3 + PostgreSQL session persistence verified');

    console.log('\nALL LIVE EXTENSION FEATURE SMOKE CHECKS PASSED!');
  } finally {
    for (const sid of createdSessions) {
      await client.deleteSession(sid).catch(() => {});
    }
    for (const doc of uploadedDocs) {
      await client.deleteDocument(doc.document_id).catch(() => {});
    }
  }
}

run().catch((err) => {
  console.error('[FAIL]', err);
  process.exit(1);
});
