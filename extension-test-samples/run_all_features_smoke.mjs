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
  () => ({ useMockMode: false, backendBaseUrl: baseUrl, requestTimeoutMs: 105_000, maxCodeLines: 300 }),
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
      terminal_log: 'Traceback (most recent call last):\n  File "01_index_error.py", line 11, in sum_elements\nIndexError: list index out of range',
      file_context: { relative_path: '01_index_error.py', scope_mode: 'SELECTION', start_line: 8, end_line: 12, document_version: 1 },
      analysis_mode: 'STANDARD',
    });
    assert.equal(l3.level, 'SOLUTION');
    assert.ok(
      l3.suggested_code &&
        !l3.suggested_code.includes('len(arr) + 1') &&
        (l3.suggested_code.includes('range(len(arr))') || /\bfor\s+\w+\s+in\s+arr\b|sum\(arr\)/.test(l3.suggested_code)),
      `Expected valid fix in suggested_code, got: ${l3.suggested_code}`
    );

    const detail = await client.getSessionDetail(l1.session_id);
    assert.equal(detail.messages.length, 4);
    console.log('[PASS] 8. Standard Level 1 -> Level 3 + PostgreSQL session persistence verified');

    // 9. Python syntax error (03_syntax_and_mutable_default.py lines 9-12) + cSpell Hint noise filtering
    const pySyntaxSnippet = [
      'def check_positive(value)',
      '    if value > 0',
      '        return True',
      '    return False',
    ].join('\n');
    const cSpellNoise = [
      {
        file: 'python/03_syntax_and_mutable_default.py',
        source: 'cSpell',
        message: '"Kiểm": Unknown word.',
        start_line: 2,
        end_line: 2,
        severity: 'Hint',
      },
    ];
    const synL2 = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: null,
      message: 'Hàm này có lỗi gì?',
      code: pySyntaxSnippet,
      language: 'python',
      selected_level: 'DETAILED_EXPLANATION',
      diagnostics: cSpellNoise,
      terminal_log: null,
      file_context: { relative_path: 'python/03_syntax_and_mutable_default.py', scope_mode: 'SELECTION', start_line: 9, end_line: 12, document_version: 1 },
      analysis_mode: 'STANDARD',
    });
    createdSessions.push(synL2.session_id);
    assert.equal(synL2.suggested_code, null);
    assert.ok(!/chấm phẩy|\(\s*;\s*\)/i.test(synL2.answer), `Level 2 must not claim semicolon in Python: ${synL2.answer}`);

    const synL3 = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: synL2.session_id,
      message: 'Hàm này có lỗi gì?',
      code: pySyntaxSnippet,
      language: 'python',
      selected_level: 'SOLUTION',
      diagnostics: cSpellNoise,
      terminal_log: null,
      file_context: { relative_path: 'python/03_syntax_and_mutable_default.py', scope_mode: 'SELECTION', start_line: 9, end_line: 12, document_version: 1 },
      analysis_mode: 'STANDARD',
    });
    assert.ok(synL3.suggested_code && synL3.suggested_code.includes('if value > 0:') && synL3.suggested_code.includes('def check_positive(value):'));
    assert.ok(!synL3.suggested_code.includes(';'));
    assert.ok(!/chấm phẩy|\(\s*;\s*\)|suggested_code/i.test(synL3.answer), `Level 3 answer must stay clean: ${synL3.answer}`);
    console.log('[PASS] 9. Python AST SyntaxError (check_positive + cSpell noise) fixed with colons cleanly:\n--- L2 ---\n' + synL2.answer + '\n--- L3 suggested_code ---\n' + synL3.suggested_code);

    // 10. SELECTION scope isolation: append_item (lines 4-6) must NOT inherit line 9 SyntaxError diagnostic
    const appendSnippet = [
      'def append_item(item, bucket=[]):',
      '    bucket.append(item)',
      '    return bucket',
    ].join('\n');
    const appendRes = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: null,
      message: 'Hàm này có vấn đề gì khi gọi nhiều lần?',
      code: appendSnippet,
      language: 'python',
      selected_level: 'DETAILED_EXPLANATION',
      diagnostics: [
        {
          file: 'python/03_syntax_and_mutable_default.py',
          source: 'compile',
          message: "SyntaxError: expected ':' (line 9)",
          start_line: 9,
          end_line: 9,
          severity: 'Error',
        },
      ],
      terminal_log: null,
      file_context: { relative_path: 'python/03_syntax_and_mutable_default.py', scope_mode: 'SELECTION', start_line: 4, end_line: 6, document_version: 1 },
      analysis_mode: 'STANDARD',
    });
    createdSessions.push(appendRes.session_id);
    assert.ok(!/thiếu dấu hai chấm|check_positive/i.test(appendRes.answer), `SELECTION lines 4-6 must not diagnose line 9 SyntaxError: ${appendRes.answer}`);
    assert.ok(/bucket|mặc định|mutable|danh sách|dùng chung|chia sẻ/i.test(appendRes.answer), `Must explain mutable default bug: ${appendRes.answer}`);
    console.log('[PASS] 10. SELECTION scope filtered out line-9 SyntaxError -> diagnosed mutable default cleanly:\n' + appendRes.answer);

    // 11. Same-session switch from check_positive -> append_item must NOT poison answer with missing ':' or check_positive
    const sameSessionSwitch = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: synL3.session_id,
      message: 'Hàm này có vấn đề gì khi gọi nhiều lần?',
      code: appendSnippet,
      language: 'python',
      selected_level: 'DETAILED_EXPLANATION',
      diagnostics: [],
      terminal_log: null,
      file_context: { relative_path: 'python/03_syntax_and_mutable_default.py', scope_mode: 'SELECTION', start_line: 4, end_line: 6, document_version: 1 },
      analysis_mode: 'STANDARD',
    });
    assert.equal(sameSessionSwitch.suggested_code, null);
    assert.ok(!/thiếu dấu hai chấm|không có dấu hai chấm|check_positive|SyntaxError/i.test(sameSessionSwitch.answer), `Same session switch must not hallucinate missing colon: ${sameSessionSwitch.answer}`);
    assert.ok(/bucket|mặc định|mutable|dùng chung|chia sẻ/i.test(sameSessionSwitch.answer), `Same session switch must explain mutable default: ${sameSessionSwitch.answer}`);
    console.log('[PASS] 11. Reusing check_positive session for append_item did NOT poison answer with missing colon:\n' + sameSessionSwitch.answer);

    // 12. ACTIVE_FILE whole-file multi-bug detection & fix (without highlighting, zero IDE diagnostics)
    const full03Code = readFileSync(path.join(__dirname, 'python/03_syntax_and_mutable_default.py'), 'utf8');
    const full03LineCount = full03Code.split(/\r?\n/).length;
    const wholeL2 = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: null,
      message: 'Kiểm tra toàn bộ file này giúp mình xem có những lỗi gì?',
      code: full03Code,
      language: 'python',
      selected_level: 'DETAILED_EXPLANATION',
      diagnostics: [],
      terminal_log: null,
      file_context: { relative_path: 'python/03_syntax_and_mutable_default.py', scope_mode: 'ACTIVE_FILE', start_line: 1, end_line: full03LineCount, document_version: 1 },
      analysis_mode: 'STANDARD',
    });
    createdSessions.push(wholeL2.session_id);
    assert.equal(wholeL2.suggested_code, null);
    assert.ok(/append_item/i.test(wholeL2.answer) && /bucket|mặc định|mutable|dùng chung/i.test(wholeL2.answer), `Whole-file L2 must report append_item mutable default: ${wholeL2.answer}`);
    assert.ok(/check_positive/i.test(wholeL2.answer) && /cú pháp|hai chấm|syntax|:/i.test(wholeL2.answer), `Whole-file L2 must also report check_positive missing colon: ${wholeL2.answer}`);
    assert.ok(!/hàm append_item[^.\n]*thiếu dấu hai chấm|thiếu dấu hai chấm[^.\n]*hàm append_item/i.test(wholeL2.answer), `Whole-file L2 must NOT falsely claim append_item misses colon: ${wholeL2.answer}`);

    const wholeL3 = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: wholeL2.session_id,
      message: 'Kiểm tra toàn bộ file này giúp mình xem có những lỗi gì?',
      code: full03Code,
      language: 'python',
      selected_level: 'SOLUTION',
      diagnostics: [],
      terminal_log: null,
      file_context: { relative_path: 'python/03_syntax_and_mutable_default.py', scope_mode: 'ACTIVE_FILE', start_line: 1, end_line: full03LineCount, document_version: 1 },
      analysis_mode: 'STANDARD',
    });
    assert.ok(wholeL3.suggested_code, 'Whole-file L3 must return suggested_code');
    assert.ok(wholeL3.suggested_code.includes('def append_item'), 'Whole-file L3 must keep append_item');
    assert.ok(wholeL3.suggested_code.includes('def check_positive(value):'), 'Whole-file L3 must fix check_positive header');
    assert.ok(wholeL3.suggested_code.includes('if value > 0:'), 'Whole-file L3 must fix if value > 0:');
    assert.ok(!/def\s+append_item\s*\([^)]*=\s*\[\s*\]/.test(wholeL3.suggested_code), `Whole-file L3 must replace mutable default bucket=[]: ${wholeL3.suggested_code}`);
    assert.ok(/def\s+append_item\s*\(\s*item\s*,\s*bucket\s*=\s*None\s*\)/.test(wholeL3.suggested_code), `Whole-file L3 must use bucket=None: ${wholeL3.suggested_code}`);
    assert.ok(!wholeL3.suggested_code.includes(';'), 'Whole-file L3 must not inject semicolons');
    console.log('[PASS] 12. ACTIVE_FILE whole-file analysis detected BOTH bugs & fixed BOTH functions cleanly:\n--- L2 ---\n' + wholeL2.answer + '\n--- L3 ---\n' + wholeL3.suggested_code);

    // 13. Loop mutation bug (remove_negative_scores): Level 1 -> Level 2 -> Level 3 must NOT 502 and must diagnose index shift cleanly
    const loopMutCode = [
      'def remove_negative_scores(scores):',
      '    for score in scores:',
      '        if score < 0:',
      '            scores.remove(score)',
      '    return scores',
    ].join('\n');
    const mutL1 = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: null,
      message: 'Hàm này chạy không báo lỗi nhưng đôi khi vẫn còn sót số âm, tại sao vậy?',
      code: loopMutCode,
      language: 'python',
      selected_level: 'BASIC_HINT',
      diagnostics: [],
      terminal_log: null,
      file_context: { relative_path: 'python/09_mutate_list_in_loop.py', scope_mode: 'SELECTION', start_line: 6, end_line: 10, document_version: 1 },
      analysis_mode: 'STANDARD',
    });
    createdSessions.push(mutL1.session_id);
    assert.equal(mutL1.suggested_code, null);
    assert.ok(!/chỉ số truy cập.*nhỏ hơn số phần tử|danh sách.*rỗng/i.test(mutL1.answer), `Loop mutation L1 must not copy IndexError/empty-list: ${mutL1.answer}`);

    const mutL2 = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: mutL1.session_id,
      message: 'Tiếp tục từ gợi ý trước đó, hãy giải thích chi tiết nguyên nhân và cách tự kiểm tra cho vấn đề: Hàm này chạy không báo lỗi nhưng đôi khi vẫn còn sót số âm, tại sao vậy?',
      code: loopMutCode,
      language: 'python',
      selected_level: 'DETAILED_EXPLANATION',
      diagnostics: [],
      terminal_log: null,
      file_context: { relative_path: 'python/09_mutate_list_in_loop.py', scope_mode: 'SELECTION', start_line: 6, end_line: 10, document_version: 1 },
      analysis_mode: 'STANDARD',
    });
    assert.equal(mutL2.suggested_code, null);
    assert.ok(!/danh sách.*rỗng|if scores else/i.test(mutL2.answer), `Loop mutation L2 must not blame empty list: ${mutL2.answer}`);
    assert.ok(/dịch|dồn|bỏ sót|bỏ qua|liền kề|kế tiếp|nhảy cóc/i.test(mutL2.answer), `Loop mutation L2 must explain shifted/skipped items: ${mutL2.answer}`);

    const mutL3 = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: mutL1.session_id,
      message: 'Tiếp tục từ gợi ý và giải thích trước đó, hãy đưa ra hướng sửa và mã nguồn đề xuất tối thiểu cho vấn đề: Hàm này chạy không báo lỗi nhưng đôi khi vẫn còn sót số âm, tại sao vậy?',
      code: loopMutCode,
      language: 'python',
      selected_level: 'SOLUTION',
      diagnostics: [],
      terminal_log: null,
      file_context: { relative_path: 'python/09_mutate_list_in_loop.py', scope_mode: 'SELECTION', start_line: 6, end_line: 10, document_version: 1 },
      analysis_mode: 'STANDARD',
    });
    assert.ok(mutL3.suggested_code, 'Loop mutation L3 must return suggested_code');
    assert.ok(mutL3.suggested_code.includes('def remove_negative_scores'), `Loop mutation L3 must define remove_negative_scores: ${mutL3.suggested_code}`);
    assert.ok(
      !(/for\s+score\s+in\s+scores\s*:/.test(mutL3.suggested_code) && /(?:scores\.(?:remove|pop|clear)|del\s+scores)/.test(mutL3.suggested_code)),
      `Loop mutation L3 must not mutate scores directly while iterating: ${mutL3.suggested_code}`
    );
    console.log('[PASS] 13. Loop mutation L1 -> L2 -> L3 diagnosed & fixed cleanly without 502:\n--- L1 ---\n' + mutL1.answer + '\n--- L2 ---\n' + mutL2.answer + '\n--- L3 ---\n' + mutL3.suggested_code);

    // 14. Java SELECTION (lines 6-10 unbalanced class brace) L2 -> L3 with Business Docs must NOT 503
    const javaSelCode = [
      'public class OrderService {',
      '    public int countItems(List<String> items) {',
      '        // Bug: NullPointerException nếu items == null',
      '        return items.size();',
      '    }',
    ].join('\n');
    const javaL2 = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: null,
      message: 'kiểm tra hàm này lỗi gì và giải thích',
      code: javaSelCode,
      language: 'java',
      selected_level: 'DETAILED_EXPLANATION',
      diagnostics: [],
      terminal_log: null,
      file_context: { relative_path: 'java/OrderService.java', scope_mode: 'SELECTION', start_line: 6, end_line: 10, document_version: 1 },
      analysis_mode: 'BUSINESS_DOCS',
      selected_document_ids: [uploadedDocs[0].document_id],
    });
    createdSessions.push(javaL2.session_id);
    assert.equal(javaL2.suggested_code, null);

    const javaL3 = await client.analyzeDebug({
      request_id: randomUUID(),
      session_id: javaL2.session_id,
      message: 'Tiếp tục từ gợi ý và giải thích trước đó, hãy đưa ra hướng sửa và mã nguồn đề xuất tối thiểu cho vấn đề: kiểm tra hàm này lỗi gì và giải thích',
      code: javaSelCode,
      language: 'java',
      selected_level: 'SOLUTION',
      diagnostics: [],
      terminal_log: null,
      file_context: { relative_path: 'java/OrderService.java', scope_mode: 'SELECTION', start_line: 6, end_line: 10, document_version: 1 },
      analysis_mode: 'BUSINESS_DOCS',
      selected_document_ids: [uploadedDocs[0].document_id],
    });
    assert.ok(javaL3.suggested_code && javaL3.suggested_code.includes('countItems') && /items\s*==\s*null|Objects\.isNull/i.test(javaL3.suggested_code), `Java SELECTION L3 must fix null check cleanly: ${javaL3.suggested_code}`);
    console.log('[PASS] 14. Java SELECTION (OrderService.java 6-10) L2 -> L3 succeeded cleanly:\n--- L3 ---\n' + javaL3.suggested_code);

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
