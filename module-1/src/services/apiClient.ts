import * as http from 'http';
import * as https from 'https';
import {
  AnalyzeDebugRequest,
  BackendHealthStatus,
  DebugAnalyzeResponse,
  DocumentListResponse,
  PedagogicalLevel,
  ReferenceItem,
  SessionDetailResponse,
  SessionHistoryMessage,
  SessionListResponse,
  SessionSummary,
  UserDocumentItem,
} from '../types/contract';
import { MockMentorService } from './mockMentorService';

export interface SimpleHttpResponse {
  ok: boolean;
  status: number;
  text(): Promise<string>;
}

export interface MentorClientConfig {
  useMockMode: boolean;
  backendBaseUrl: string;
  authToken?: string;
  requestTimeoutMs?: number;
  maxCodeLines?: number;
  includeTerminalByDefault?: boolean;
  autoCollectDiagnostics?: boolean;
  clientId?: string;
}

export const DEFAULT_ANALYZE_TIMEOUT_MS = 30_000;
export const HEALTH_TIMEOUT_MS = 5_000;
export const MAX_PAYLOAD_BYTES = 102_400;
export const DEFAULT_MAX_CODE_LINES = 300;

export type ApiErrorCode =
  | 'ABORTED'
  | 'TIMEOUT'
  | 'NETWORK'
  | 'HTTP_ERROR'
  | 'API_ERROR'
  | 'SESSION_NOT_FOUND'
  | 'INVALID_RESPONSE'
  | 'PAYLOAD_TOO_LARGE'
  | 'USER_DOCS_REQUIRED'
  | 'USER_DOCS_NOT_READY'
  | 'USER_DOC_INVALID';

export class ApiClientError extends Error {
  public readonly code: ApiErrorCode;
  public readonly statusCode?: number;
  public readonly serverCode?: string;
  public readonly retryable: boolean;

  constructor(
    message: string,
    code: ApiErrorCode,
    statusCode?: number,
    serverCode?: string,
    retryable: boolean = true
  ) {
    super(message);
    this.name = 'ApiClientError';
    this.code = code;
    this.statusCode = statusCode;
    this.serverCode = serverCode;
    this.retryable = retryable;
  }
}

export function isApiClientError(err: unknown): err is ApiClientError {
  return (
    err instanceof ApiClientError ||
    (err instanceof Error &&
      err.name === 'ApiClientError' &&
      typeof (err as unknown as Record<string, unknown>).code === 'string')
  );
}

/**
 * REST client communicating with Backend Orchestrator (SRS v2.1 Contract 1)
 * or local MockMentorService. Attaches X-Client-Id and Content-Type on every HTTP request.
 */
export class MentorApiClient {
  private readonly getConfig: () => MentorClientConfig;
  private readonly mockService: MockMentorService;
  private readonly getClientIdFn?: () => string;

  constructor(
    getConfig: () => MentorClientConfig,
    mockService: MockMentorService = new MockMentorService(),
    getClientId?: () => string
  ) {
    this.getConfig = getConfig;
    this.mockService = mockService;
    this.getClientIdFn = getClientId;
  }

  public isMockMode(): boolean {
    return this.getConfig().useMockMode;
  }

  public getMaxCodeLines(): number {
    const raw = this.getConfig().maxCodeLines;
    return typeof raw === 'number' && Number.isFinite(raw) && raw > 0
      ? Math.floor(raw)
      : DEFAULT_MAX_CODE_LINES;
  }

  public getRequestTimeoutMs(): number {
    const raw = this.getConfig().requestTimeoutMs;
    return typeof raw === 'number' && Number.isFinite(raw) && raw >= 1000
      ? Math.floor(raw)
      : DEFAULT_ANALYZE_TIMEOUT_MS;
  }

  public async checkHealth(): Promise<BackendHealthStatus> {
    const { useMockMode, backendBaseUrl } = this.getConfig();
    if (useMockMode) {
      return {
        mode: 'mock',
        status: 'mock',
        online: true,
      };
    }

    const baseUrl = this.normalizeBaseUrl(backendBaseUrl);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), HEALTH_TIMEOUT_MS);

    try {
      const response = await this.sendRequest(`${baseUrl}/api/v1/health`, {
        method: 'GET',
        headers: this.buildHeaders(),
        signal: controller.signal,
      });

      const rawText = await response.text();
      let parsed: Record<string, unknown> | null = null;
      if (rawText) {
        try {
          const json = JSON.parse(rawText);
          if (json && typeof json === 'object') {
            parsed = json as Record<string, unknown>;
          }
        } catch {
          parsed = null;
        }
      }

      const components = this.parseComponents(parsed?.components);
      const downComponents = Object.entries(components)
        .filter(([, val]) => String(val).toLowerCase() !== 'up')
        .map(([key]) => key);

      const rawStatus =
        typeof parsed?.status === 'string' ? parsed.status.toLowerCase() : '';
      const version =
        typeof parsed?.version === 'string' ? parsed.version : undefined;
      const timestamp =
        typeof parsed?.timestamp === 'string' ? parsed.timestamp : undefined;

      if (response.status === 503 || !response.ok || rawStatus === 'unhealthy') {
        const reason =
          downComponents.length > 0
            ? `Thành phần lỗi: ${downComponents.join(', ')}`
            : `HTTP ${response.status}`;
        return {
          mode: 'backend',
          status: 'unhealthy',
          online: false,
          backendUrl: baseUrl,
          version,
          timestamp,
          components,
          downComponents,
          detail: reason,
        };
      }

      if (rawStatus === 'degraded' || downComponents.length > 0) {
        return {
          mode: 'backend',
          status: 'degraded',
          online: true,
          backendUrl: baseUrl,
          version,
          timestamp,
          components,
          downComponents,
          detail:
            downComponents.length > 0
              ? downComponents.join(', ')
              : 'Một số thành phần đang suy giảm',
        };
      }

      return {
        mode: 'backend',
        status: 'healthy',
        online: true,
        backendUrl: baseUrl,
        version,
        timestamp,
        components,
        downComponents: [],
      };
    } catch (err) {
      return {
        mode: 'backend',
        status: 'unhealthy',
        online: false,
        backendUrl: baseUrl,
        detail: err instanceof Error ? err.message : 'Không thể kết nối máy chủ',
      };
    } finally {
      clearTimeout(timer);
    }
  }

  public async analyzeDebug(
    request: AnalyzeDebugRequest,
    signal?: AbortSignal
  ): Promise<DebugAnalyzeResponse> {
    const maxLines = this.getMaxCodeLines();
    const lineCount = request.code ? request.code.split(/\r?\n/).length : 0;
    if (lineCount > maxLines) {
      throw new ApiClientError(
        `Đoạn code có ${lineCount.toLocaleString('en-US')} dòng, vượt quá giới hạn ${maxLines.toLocaleString('en-US')} dòng. Vui lòng bôi đen riêng hàm hoặc đoạn code chứa lỗi (SELECTION) rồi gửi lại.`,
        'PAYLOAD_TOO_LARGE',
        413,
        'PAYLOAD_TOO_LARGE',
        false
      );
    }

    const serializedPayload = JSON.stringify(request);
    const payloadBytes = Buffer.byteLength(serializedPayload, 'utf8');
    if (payloadBytes > MAX_PAYLOAD_BYTES) {
      throw new ApiClientError(
        `Dung lượng gói tin (${payloadBytes.toLocaleString('en-US')} bytes) vượt quá giới hạn 100 KB (102,400 bytes). Vui lòng bôi đen riêng hàm hoặc đoạn code chứa lỗi (SELECTION) rồi gửi lại.`,
        'PAYLOAD_TOO_LARGE',
        413,
        'PAYLOAD_TOO_LARGE',
        false
      );
    }

    const { useMockMode, backendBaseUrl } = this.getConfig();
    if (useMockMode) {
      try {
        const mockRes = await this.mockService.analyze(request, signal);
        this.throwIfErrorPayload(mockRes, 400);
        return this.normalizeAnalyzeResponse(mockRes, request.selected_level);
      } catch (err) {
        if (err instanceof Error && err.name === 'AbortError') {
          throw new ApiClientError(
            'Đã dừng yêu cầu phân tích theo thao tác người dùng.',
            'ABORTED',
            undefined,
            undefined,
            false
          );
        }
        throw err;
      }
    }

    const baseUrl = this.normalizeBaseUrl(backendBaseUrl);
    const endpoint = `${baseUrl}/api/v1/debug/analyze`;
    const timeoutMs = this.getRequestTimeoutMs();

    const response = await this.fetchWithTimeoutAndAbort(
      endpoint,
      {
        method: 'POST',
        headers: this.buildHeaders(),
        body: serializedPayload,
      },
      timeoutMs,
      signal,
      baseUrl
    );

    const parsed = await this.parseJsonResponse(response);

    if (!response.ok) {
      throw this.buildHttpError(response.status, parsed);
    }

    this.throwIfErrorPayload(parsed, response.status);

    if (!this.isAnalyzeDebugResponse(parsed)) {
      throw new ApiClientError(
        'Dữ liệu phản hồi từ Backend không đúng cấu trúc Contract 1.',
        'INVALID_RESPONSE',
        response.status
      );
    }

    return this.normalizeAnalyzeResponse(parsed, request.selected_level);
  }

  private throwIfErrorPayload(parsed: unknown, statusCode: number): void {
    if (
      !parsed ||
      typeof parsed !== 'object' ||
      ((parsed as Record<string, unknown>).status !== 'error' &&
        ((parsed as Record<string, unknown>).error === null ||
          (parsed as Record<string, unknown>).error === undefined))
    ) {
      return;
    }

    const { code: serverCode, message: errMsg } = this.extractErrorInfo(parsed);
    if (serverCode === 'SESSION_NOT_FOUND') {
      throw new ApiClientError(
        errMsg || 'Phiên hội thoại không tồn tại hoặc đã hết hạn.',
        'SESSION_NOT_FOUND',
        404,
        'SESSION_NOT_FOUND',
        true
      );
    }
    if (
      serverCode === 'USER_DOCS_REQUIRED' ||
      serverCode === 'USER_DOCS_NOT_READY' ||
      serverCode === 'USER_DOC_INVALID'
    ) {
      throw new ApiClientError(
        errMsg || 'Cần tải lên và chọn tài liệu RAG hợp lệ trước khi phân tích.',
        serverCode,
        400,
        serverCode,
        false
      );
    }
    throw new ApiClientError(
      errMsg ?? 'Backend trả về trạng thái lỗi khi phân tích.',
      'API_ERROR',
      statusCode,
      serverCode,
      true
    );
  }

  public async listSessions(
    limit: number = 20,
    offset: number = 0,
    signal?: AbortSignal
  ): Promise<SessionListResponse> {
    if (this.isMockMode()) {
      return this.mockService.listSessions(limit, offset);
    }

    const baseUrl = this.normalizeBaseUrl(this.getConfig().backendBaseUrl);
    const endpoint = `${baseUrl}/api/v1/sessions?limit=${encodeURIComponent(String(limit))}&offset=${encodeURIComponent(String(offset))}`;
    const response = await this.fetchWithTimeoutAndAbort(
      endpoint,
      {
        method: 'GET',
        headers: this.buildHeaders(),
      },
      this.getRequestTimeoutMs(),
      signal,
      baseUrl
    );

    const parsed = await this.parseJsonResponse(response);
    if (!response.ok) {
      throw this.buildHttpError(response.status, parsed);
    }

    const sessionsRaw = Array.isArray(parsed)
      ? parsed
      : parsed && typeof parsed === 'object'
        ? ((parsed as Record<string, unknown>).sessions ??
          (parsed as Record<string, unknown>).items ??
          [])
        : [];

    const sessions: SessionSummary[] = Array.isArray(sessionsRaw)
      ? sessionsRaw
          .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
          .map((item) => ({
            session_id: String(item.session_id ?? item.id ?? ''),
            title: String(item.title ?? 'Phiên debug'),
            language: String(item.language ?? 'plaintext'),
            status: typeof item.status === 'string' ? item.status : undefined,
            created_at: String(item.created_at ?? ''),
            updated_at: String(item.updated_at ?? item.created_at ?? ''),
            message_count:
              typeof item.message_count === 'number' ? item.message_count : undefined,
          }))
          .filter((s) => s.session_id.length > 0)
      : [];

    return {
      sessions,
      limit,
      offset,
    };
  }

  public async getSessionDetail(
    sessionId: string,
    signal?: AbortSignal
  ): Promise<SessionDetailResponse> {
    if (this.isMockMode()) {
      const detail = await this.mockService.getSessionDetail(sessionId);
      if (!detail) {
        throw new ApiClientError(
          'Không tìm thấy phiên hội thoại trong Mock Mode.',
          'SESSION_NOT_FOUND',
          404,
          'SESSION_NOT_FOUND',
          false
        );
      }
      return detail;
    }

    const baseUrl = this.normalizeBaseUrl(this.getConfig().backendBaseUrl);
    const endpoint = `${baseUrl}/api/v1/sessions/${encodeURIComponent(sessionId)}`;
    const response = await this.fetchWithTimeoutAndAbort(
      endpoint,
      {
        method: 'GET',
        headers: this.buildHeaders(),
      },
      this.getRequestTimeoutMs(),
      signal,
      baseUrl
    );

    const parsed = await this.parseJsonResponse(response);
    if (!response.ok) {
      throw this.buildHttpError(response.status, parsed);
    }

    if (!parsed || typeof parsed !== 'object') {
      throw new ApiClientError(
        'Dữ liệu chi tiết phiên không hợp lệ.',
        'INVALID_RESPONSE',
        response.status
      );
    }

    const record = parsed as Record<string, unknown>;
    const rawMessages = Array.isArray(record.messages) ? record.messages : [];
    const messages: SessionHistoryMessage[] = rawMessages
      .filter((m): m is Record<string, unknown> => Boolean(m && typeof m === 'object'))
      .map((m) => ({
        message_id: typeof m.message_id === 'string' ? m.message_id : undefined,
        role: m.role === 'user' ? 'user' : 'assistant',
        level: this.normalizeLevelValue(m.level ?? m.hint_level ?? m.selected_level),
        content: String(m.content ?? m.answer ?? m.message ?? ''),
        suggested_code:
          typeof m.suggested_code === 'string' ? m.suggested_code : null,
        references: this.normalizeReferences(m.references),
        created_at: typeof m.created_at === 'string' ? m.created_at : undefined,
      }));

    return {
      session_id: String(record.session_id ?? sessionId),
      title: String(record.title ?? 'Phiên debug'),
      language: String(record.language ?? 'plaintext'),
      status: typeof record.status === 'string' ? record.status : undefined,
      created_at: String(record.created_at ?? ''),
      updated_at: String(record.updated_at ?? record.created_at ?? ''),
      messages,
    };
  }

  public async deleteSession(
    sessionId: string,
    signal?: AbortSignal
  ): Promise<void> {
    if (this.isMockMode()) {
      const deleted = await this.mockService.deleteSession(sessionId);
      if (!deleted) {
        throw new ApiClientError(
          'Không tìm thấy phiên cần xóa.',
          'SESSION_NOT_FOUND',
          404,
          'SESSION_NOT_FOUND',
          false
        );
      }
      return;
    }

    const baseUrl = this.normalizeBaseUrl(this.getConfig().backendBaseUrl);
    const endpoint = `${baseUrl}/api/v1/sessions/${encodeURIComponent(sessionId)}`;
    const response = await this.fetchWithTimeoutAndAbort(
      endpoint,
      {
        method: 'DELETE',
        headers: this.buildHeaders(),
      },
      this.getRequestTimeoutMs(),
      signal,
      baseUrl
    );

    const parsed = await this.parseJsonResponse(response);
    if (!response.ok) {
      throw this.buildHttpError(response.status, parsed);
    }
  }

  public async listDocuments(signal?: AbortSignal): Promise<DocumentListResponse> {
    if (this.isMockMode()) {
      return this.mockService.listDocuments();
    }

    const baseUrl = this.normalizeBaseUrl(this.getConfig().backendBaseUrl);
    const endpoint = `${baseUrl}/api/v1/documents`;
    const response = await this.fetchWithTimeoutAndAbort(
      endpoint,
      {
        method: 'GET',
        headers: this.buildHeaders(),
      },
      this.getRequestTimeoutMs(),
      signal,
      baseUrl
    );

    const parsed = await this.parseJsonResponse(response);
    if (!response.ok) {
      throw this.buildHttpError(response.status, parsed);
    }

    const docsRaw =
      parsed && typeof parsed === 'object' && Array.isArray((parsed as Record<string, unknown>).documents)
        ? ((parsed as Record<string, unknown>).documents as unknown[])
        : [];
    const documents = docsRaw
      .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
      .map((item) => this.normalizeDocumentItem(item))
      .filter((doc) => doc.document_id.length > 0);

    return {
      user_id:
        parsed && typeof parsed === 'object' && typeof (parsed as Record<string, unknown>).user_id === 'string'
          ? String((parsed as Record<string, unknown>).user_id)
          : undefined,
      documents,
    };
  }

  public async uploadDocument(
    fileName: string,
    content: Uint8Array,
    signal?: AbortSignal
  ): Promise<UserDocumentItem> {
    if (this.isMockMode()) {
      try {
        return await this.mockService.uploadDocument(fileName, content);
      } catch (err) {
        throw new ApiClientError(
          err instanceof Error ? err.message : 'Không thể tải tài liệu lên.',
          'HTTP_ERROR',
          400,
          'INVALID_FILE_TYPE',
          false
        );
      }
    }

    const baseUrl = this.normalizeBaseUrl(this.getConfig().backendBaseUrl);
    const endpoint = `${baseUrl}/api/v1/documents`;
    const boundary = `----AIMentorBoundary${Date.now().toString(16)}`;
    const body = this.buildMultipartBody(boundary, fileName, content);
    const headers = this.buildHeaders(false);
    headers['Content-Type'] = `multipart/form-data; boundary=${boundary}`;

    const response = await this.fetchWithTimeoutAndAbort(
      endpoint,
      {
        method: 'POST',
        headers,
        body: new Uint8Array(body),
      },
      this.getRequestTimeoutMs(),
      signal,
      baseUrl
    );

    const parsed = await this.parseJsonResponse(response);
    if (!response.ok) {
      throw this.buildHttpError(response.status, parsed);
    }
    if (!parsed || typeof parsed !== 'object') {
      throw new ApiClientError(
        'Phản hồi tải tài liệu không đúng định dạng.',
        'INVALID_RESPONSE',
        response.status
      );
    }
    return this.normalizeDocumentItem(parsed as Record<string, unknown>);
  }

  public async deleteDocument(
    documentId: string,
    signal?: AbortSignal
  ): Promise<void> {
    if (this.isMockMode()) {
      await this.mockService.deleteDocument(documentId);
      return;
    }

    const baseUrl = this.normalizeBaseUrl(this.getConfig().backendBaseUrl);
    const endpoint = `${baseUrl}/api/v1/documents/${encodeURIComponent(documentId)}`;
    const response = await this.fetchWithTimeoutAndAbort(
      endpoint,
      {
        method: 'DELETE',
        headers: this.buildHeaders(),
      },
      this.getRequestTimeoutMs(),
      signal,
      baseUrl
    );

    const parsed = await this.parseJsonResponse(response);
    if (!response.ok) {
      throw this.buildHttpError(response.status, parsed);
    }
  }

  private buildMultipartBody(
    boundary: string,
    fileName: string,
    content: Uint8Array
  ): Buffer {
    const cleanName = fileName.replace(/[\r\n"]/g, '_');
    const ext = cleanName.split('.').pop()?.toLowerCase() ?? '';
    const mimeByExt: Record<string, string> = {
      pdf: 'application/pdf',
      docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      md: 'text/markdown',
      txt: 'text/plain',
    };
    const mime = mimeByExt[ext] ?? 'application/octet-stream';
    const header = Buffer.from(
      `--${boundary}\r\n` +
        `Content-Disposition: form-data; name="file"; filename="${cleanName}"\r\n` +
        `Content-Type: ${mime}\r\n\r\n`,
      'utf8'
    );
    const footer = Buffer.from(`\r\n--${boundary}--\r\n`, 'utf8');
    return Buffer.concat([header, Buffer.from(content), footer]);
  }

  private normalizeDocumentItem(item: Record<string, unknown>): UserDocumentItem {
    const rawType = String(item.file_type ?? 'txt').toLowerCase();
    const fileType: UserDocumentItem['file_type'] =
      rawType === 'pdf' || rawType === 'docx' || rawType === 'md' ? rawType : 'txt';
    const rawStatus = String(item.status ?? 'PROCESSING').toUpperCase();
    const status: UserDocumentItem['status'] =
      rawStatus === 'SUCCESS' || rawStatus === 'FAILED' ? rawStatus : 'PROCESSING';
    return {
      document_id: String(item.document_id ?? ''),
      scope: item.scope === 'GLOBAL' ? 'GLOBAL' : 'USER',
      user_id: typeof item.user_id === 'string' ? item.user_id : null,
      file_name: String(item.file_name ?? 'document'),
      file_type: fileType,
      file_size_bytes: Number(item.file_size_bytes ?? 0),
      status,
      chunk_count: Number(item.chunk_count ?? 0),
      error_message: typeof item.error_message === 'string' ? item.error_message : null,
      created_at: String(item.created_at ?? ''),
      updated_at: String(item.updated_at ?? ''),
    };
  }

  private buildHeaders(includeJsonContentType: boolean = true): Record<string, string> {
    const headers: Record<string, string> = {
      Accept: 'application/json',
    };
    if (includeJsonContentType) {
      headers['Content-Type'] = 'application/json';
    }
    const clientId = this.getClientIdFn?.() ?? this.getConfig().clientId;
    if (clientId && clientId.trim().length > 0) {
      headers['X-Client-Id'] = clientId.trim();
    }
    const authToken = this.getConfig().authToken?.trim();
    if (authToken) {
      headers['Authorization'] = `Bearer ${authToken}`;
    }
    return headers;
  }

  private isLoopbackHost(hostname: string): boolean {
    const lower = hostname.toLowerCase();
    return lower === 'localhost' || lower === '127.0.0.1' || lower === '::1' || lower === '[::1]';
  }

  private toRequestBuffer(body: RequestInit['body']): Buffer | undefined {
    if (body === undefined || body === null) {
      return undefined;
    }
    if (typeof body === 'string') {
      return Buffer.from(body, 'utf8');
    }
    if (Buffer.isBuffer(body)) {
      return body;
    }
    if (body instanceof Uint8Array) {
      return Buffer.from(body.buffer, body.byteOffset, body.byteLength);
    }
    if (body instanceof ArrayBuffer) {
      return Buffer.from(body);
    }
    return Buffer.from(String(body), 'utf8');
  }

  private sendRequest(endpoint: string, init: RequestInit): Promise<SimpleHttpResponse> {
    const parsed = new URL(endpoint);
    if (!this.isLoopbackHost(parsed.hostname)) {
      return fetch(endpoint, init);
    }

    const transport = parsed.protocol === 'https:' ? https : http;
    const rawHeaders: Record<string, string> = {};
    if (init.headers) {
      if (init.headers instanceof Headers) {
        init.headers.forEach((value, key) => {
          rawHeaders[key] = value;
        });
      } else if (Array.isArray(init.headers)) {
        for (const [key, value] of init.headers) {
          rawHeaders[key] = value;
        }
      } else {
        for (const [key, value] of Object.entries(init.headers)) {
          if (value !== undefined) {
            rawHeaders[key] = String(value);
          }
        }
      }
    }

    const payload = this.toRequestBuffer(init.body);
    if (payload !== undefined && !Object.keys(rawHeaders).some((k) => k.toLowerCase() === 'content-length')) {
      rawHeaders['Content-Length'] = String(payload.byteLength);
    }

    return new Promise<SimpleHttpResponse>((resolve, reject) => {
      const signal = init.signal;
      if (signal?.aborted) {
        const abortErr = new Error('The operation was aborted.');
        abortErr.name = 'AbortError';
        reject(abortErr);
        return;
      }

      let settled = false;
      const onAbort = () => {
        const abortErr = new Error('The operation was aborted.');
        abortErr.name = 'AbortError';
        req.destroy(abortErr);
      };

      const cleanup = () => {
        signal?.removeEventListener('abort', onAbort);
      };

      const req = transport.request(
        {
          protocol: parsed.protocol,
          hostname: parsed.hostname.toLowerCase() === 'localhost' ? '127.0.0.1' : parsed.hostname.replace(/^\[|\]$/g, ''),
          port: parsed.port || (parsed.protocol === 'https:' ? 443 : 80),
          path: `${parsed.pathname}${parsed.search}`,
          method: init.method ?? 'GET',
          headers: rawHeaders,
          agent: false,
        },
        (res) => {
          const chunks: Buffer[] = [];
          res.on('data', (chunk: Buffer | string) => {
            chunks.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk));
          });
          res.on('end', () => {
            if (settled) {
              return;
            }
            settled = true;
            cleanup();
            const rawBody = Buffer.concat(chunks).toString('utf8');
            const status = res.statusCode ?? 0;
            resolve({
              ok: status >= 200 && status < 300,
              status,
              text: async () => rawBody,
            });
          });
          res.on('error', (err) => {
            if (settled) {
              return;
            }
            settled = true;
            cleanup();
            reject(err);
          });
        }
      );

      req.on('error', (err) => {
        if (settled) {
          return;
        }
        settled = true;
        cleanup();
        reject(err);
      });

      signal?.addEventListener('abort', onAbort, { once: true });

      if (payload !== undefined) {
        req.write(payload);
      }
      req.end();
    });
  }

  private async fetchWithTimeoutAndAbort(
    endpoint: string,
    init: RequestInit,
    timeoutMs: number,
    externalSignal: AbortSignal | undefined,
    baseUrl: string
  ): Promise<SimpleHttpResponse> {
    if (externalSignal?.aborted) {
      throw new ApiClientError(
        'Đã dừng yêu cầu theo thao tác người dùng.',
        'ABORTED',
        undefined,
        undefined,
        false
      );
    }

    const combinedController = new AbortController();
    let timedOut = false;
    let userAborted = false;

    const timer = setTimeout(() => {
      timedOut = true;
      combinedController.abort();
    }, timeoutMs);

    const onExternalAbort = () => {
      userAborted = true;
      combinedController.abort();
    };
    externalSignal?.addEventListener('abort', onExternalAbort, { once: true });

    try {
      return await this.sendRequest(endpoint, {
        ...init,
        signal: combinedController.signal,
      });
    } catch (err) {
      if (userAborted || externalSignal?.aborted) {
        throw new ApiClientError(
          'Đã dừng yêu cầu phân tích theo thao tác người dùng.',
          'ABORTED',
          undefined,
          undefined,
          false
        );
      }
      if (timedOut || (err instanceof Error && err.name === 'AbortError')) {
        throw new ApiClientError(
          `Hết thời gian chờ phản hồi từ Backend (quá ${Math.round(timeoutMs / 1000)} giây).`,
          'TIMEOUT',
          504,
          'TIMEOUT',
          true
        );
      }
      const reason = err instanceof Error ? err.message : 'Lỗi kết nối mạng';
      throw new ApiClientError(
        `Không thể kết nối tới Backend tại ${baseUrl} (${reason}). Hãy kiểm tra server hoặc bật Mock Mode.`,
        'NETWORK',
        undefined,
        'NETWORK_ERROR',
        true
      );
    } finally {
      clearTimeout(timer);
      externalSignal?.removeEventListener('abort', onExternalAbort);
    }
  }

  private async parseJsonResponse(response: SimpleHttpResponse): Promise<unknown> {
    const rawText = await response.text();
    if (!rawText) {
      return null;
    }
    try {
      return JSON.parse(rawText);
    } catch {
      if (!response.ok) {
        throw this.buildHttpError(response.status, { detail: rawText.slice(0, 200) });
      }
      throw new ApiClientError(
        'Phản hồi từ Backend không phải JSON hợp lệ.',
        'INVALID_RESPONSE',
        response.status
      );
    }
  }

  private buildHttpError(status: number, parsed: unknown): ApiClientError {
    const { code: serverCode, message: serverMessage } = this.extractErrorInfo(parsed);

    if (status === 404 || serverCode === 'SESSION_NOT_FOUND') {
      return new ApiClientError(
        serverMessage
          ? `Không tìm thấy phiên (HTTP 404): ${serverMessage}. Đã tự động đặt lại phiên mới.`
          : 'Phiên hội thoại không tồn tại trên Backend (404 SESSION_NOT_FOUND). Đã tự động đặt lại phiên mới.',
        'SESSION_NOT_FOUND',
        404,
        serverCode ?? 'SESSION_NOT_FOUND',
        true
      );
    }

    if (status === 413 || serverCode === 'PAYLOAD_TOO_LARGE') {
      return new ApiClientError(
        serverMessage ||
          'Gói tin vượt quá giới hạn dung lượng của Backend (413 PAYLOAD_TOO_LARGE). Vui lòng bôi đen đoạn code nhỏ hơn.',
        'PAYLOAD_TOO_LARGE',
        413,
        serverCode ?? 'PAYLOAD_TOO_LARGE',
        false
      );
    }

    if (
      status === 400 &&
      (serverCode === 'USER_DOCS_REQUIRED' ||
        serverCode === 'USER_DOCS_NOT_READY' ||
        serverCode === 'USER_DOC_INVALID')
    ) {
      return new ApiClientError(
        serverMessage || 'Cần tải lên và chọn tài liệu cá nhân RAG hợp lệ trước khi phân tích.',
        serverCode,
        400,
        serverCode,
        false
      );
    }

    const statusHints: Record<number, string> = {
      400: 'Yêu cầu không hợp lệ (HTTP 400)',
      401: 'Xác thực Client thất bại (HTTP 401 — kiểm tra X-Client-Id)',
      422: 'Dữ liệu đầu vào không đúng định dạng (HTTP 422)',
      502: 'Lỗi kết nối tới AI Engine (HTTP 502 Bad Gateway)',
      503: 'Dịch vụ Backend hoặc AI Engine tạm thời không khả dụng (HTTP 503)',
      504: 'Backend xử lý quá thời gian chờ (HTTP 504 Gateway Timeout)',
    };

    const prefix = statusHints[status] ?? `Backend trả về lỗi HTTP ${status}`;
    const fullMessage = serverMessage ? `${prefix}: ${serverMessage}` : `${prefix}.`;

    return new ApiClientError(
      fullMessage,
      'HTTP_ERROR',
      status,
      serverCode,
      status !== 400 && status !== 422 && status !== 401
    );
  }

  private parseComponents(raw: unknown): Record<string, string> {
    if (!raw || typeof raw !== 'object') {
      return {};
    }
    const result: Record<string, string> = {};
    for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
      result[k] = String(v);
    }
    return result;
  }

  private normalizeBaseUrl(url: string): string {
    const trimmed = url.trim();
    return (trimmed || 'http://localhost:8000').replace(/\/+$/, '');
  }

  private extractErrorInfo(payload: unknown): {
    code?: string;
    message?: string;
  } {
    if (!payload || typeof payload !== 'object') {
      return {};
    }
    const record = payload as Record<string, unknown>;
    if (record.error && typeof record.error === 'object') {
      const errObj = record.error as Record<string, unknown>;
      return {
        code: typeof errObj.code === 'string' ? errObj.code : undefined,
        message:
          typeof errObj.message === 'string' && errObj.message.trim()
            ? errObj.message
            : undefined,
      };
    }
    if (typeof record.error === 'string' && record.error.trim()) {
      return { message: record.error };
    }
    if (typeof record.detail === 'string' && record.detail.trim()) {
      return { message: record.detail };
    }
    if (typeof record.message === 'string' && record.message.trim()) {
      return { message: record.message };
    }
    return {};
  }

  private normalizeLevelValue(raw: unknown): PedagogicalLevel {
    if (raw === 'BASIC_HINT' || raw === 'Level 1') {
      return 'BASIC_HINT';
    }
    if (raw === 'DETAILED_EXPLANATION' || raw === 'Level 2') {
      return 'DETAILED_EXPLANATION';
    }
    if (raw === 'SOLUTION' || raw === 'Level 3') {
      return 'SOLUTION';
    }
    return 'BASIC_HINT';
  }

  private normalizeReferences(raw: unknown): ReferenceItem[] {
    if (!Array.isArray(raw)) {
      return [];
    }
    return raw
      .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
      .map((item) => ({
        title: String(item.title ?? ''),
        source: String(item.source ?? ''),
        programming_language: String(item.programming_language ?? ''),
      }));
  }

  private normalizeAnalyzeResponse(
    raw: DebugAnalyzeResponse,
    fallbackLevel: PedagogicalLevel
  ): DebugAnalyzeResponse {
    const level = this.normalizeLevelValue(raw.level ?? fallbackLevel);
    const suggestedCode =
      level === 'SOLUTION' && typeof raw.suggested_code === 'string'
        ? raw.suggested_code
        : null;

    return {
      request_id: raw.request_id,
      session_id: raw.session_id,
      status: raw.status,
      level,
      answer: raw.answer,
      suggested_code: suggestedCode,
      references: this.normalizeReferences(raw.references),
      analysis_mode: raw.analysis_mode === 'BUSINESS_DOCS' ? 'BUSINESS_DOCS' : 'STANDARD',
      used_user_docs: Array.isArray(raw.used_user_docs)
        ? raw.used_user_docs.map((item) => String(item))
        : [],
      error: raw.error ?? null,
    };
  }

  private isAnalyzeDebugResponse(payload: unknown): payload is DebugAnalyzeResponse {
    if (!payload || typeof payload !== 'object') {
      return false;
    }
    const obj = payload as Record<string, unknown>;
    return (
      typeof obj.request_id === 'string' &&
      typeof obj.session_id === 'string' &&
      typeof obj.status === 'string' &&
      typeof obj.answer === 'string' &&
      Array.isArray(obj.references)
    );
  }
}
