import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { createRequire } from 'node:module';
import esbuild from 'esbuild';

const require = createRequire(import.meta.url);

function loadTsModule(entryPoint) {
  const result = esbuild.buildSync({
    entryPoints: [entryPoint],
    bundle: true,
    write: false,
    format: 'cjs',
    platform: 'node',
    external: ['vscode'],
  });
  const mod = { exports: {} };
  const fn = new Function('exports', 'require', 'module', result.outputFiles[0].text);
  fn(mod.exports, require, mod);
  return mod.exports;
}

const { MentorApiClient, ApiClientError } = loadTsModule('src/services/apiClient.ts');

const baseUrl = process.env.MENTOR_BACKEND_URL || 'http://127.0.0.1:8000';
const clientId = randomUUID();

const client = new MentorApiClient(
  () => ({
    useMockMode: false,
    backendBaseUrl: baseUrl,
    requestTimeoutMs: 105_000,
    maxCodeLines: 300,
  }),
  undefined,
  () => clientId
);

async function main() {
  const health = await client.checkHealth();
  assert.equal(health.online, true, `Backend offline: ${JSON.stringify(health)}`);
  assert.equal(health.status, 'healthy', `Expected healthy, got: ${JSON.stringify(health)}`);
  assert.equal(health.components?.postgres, 'up');
  assert.equal(health.components?.ai_engine, 'up');

  const baseReq = {
    message: 'Phân tích lỗi truy cập chỉ số trong vòng lặp giúp tôi.',
    code: [
      'def sum_elements(arr):',
      '    total = 0',
      '    for i in range(len(arr) + 1):',
      '        total += arr[i]',
      '    return total',
    ].join('\n'),
    language: 'python',
    diagnostics: [
      {
        message: 'Variable index out of range',
        severity: 'Error',
        file: 'src/main.py',
        start_line: 3,
        start_column: 18,
        end_line: 3,
        end_column: 24,
        code: null,
        source: 'pylance',
      },
    ],
    terminal_log: 'IndexError: list index out of range',
    file_context: {
      relative_path: 'src/main.py',
      scope_mode: 'SELECTION',
      start_line: 1,
      end_line: 5,
      document_version: 1,
    },
  };

  let sessionId = null;
  const summary = [];

  for (const level of ['BASIC_HINT', 'DETAILED_EXPLANATION', 'SOLUTION']) {
    const res = await client.analyzeDebug({
      ...baseReq,
      request_id: randomUUID(),
      session_id: sessionId,
      selected_level: level,
    });
    assert.equal(res.status, 'success');
    assert.equal(res.level, level);
    assert.ok(res.session_id);
    assert.ok(res.answer.trim().length > 0);
    if (level === 'SOLUTION') {
      assert.equal(typeof res.suggested_code, 'string');
      assert.ok(res.suggested_code.includes('range(len(arr))'));
    } else {
      assert.equal(res.suggested_code, null);
    }
    sessionId = res.session_id;
    summary.push({
      level,
      referencesCount: res.references.length,
      hasSuggestedCode: res.suggested_code !== null,
    });
  }

  const sessions = await client.listSessions(20, 0);
  assert.ok(sessions.sessions.some((s) => s.session_id === sessionId));

  const detail = await client.getSessionDetail(sessionId);
  assert.equal(detail.messages.length, 6);

  await assert.rejects(
    () =>
      client.analyzeDebug({
        ...baseReq,
        request_id: randomUUID(),
        session_id: null,
        language: 'ruby',
        selected_level: 'BASIC_HINT',
      }),
    (err) => err instanceof ApiClientError && err.statusCode === 400 && err.serverCode === 'UNSUPPORTED_LANGUAGE'
  );

  await client.deleteSession(sessionId);

  console.log(
    JSON.stringify(
      {
        status: 'PASS',
        backendUrl: baseUrl,
        healthStatus: health.status,
        levels: summary,
        sessionMessagesVerified: detail.messages.length,
      },
      null,
      2
    )
  );
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
