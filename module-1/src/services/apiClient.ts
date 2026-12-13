import {
  AnalyzeDebugRequest,
  AnalyzeDebugResponse,
  BackendHealthStatus,
} from '../types/contract';
import { MockMentorService } from './mockMentorService';

export interface MentorClientConfig {
  useMockMode: boolean;
  backendBaseUrl: string;
}

export const ANALYZE_TIMEOUT_MS = 30_000;
export const HEALTH_TIMEOUT_MS = 5_000;
export const MAX_PAYLOAD_BYTES = 95_000;

export type ApiErrorCode =
  | 'TIMEOUT'
  | 'NETWORK'
  | 'HTTP_ERROR'
  | 'API_ERROR'
  | 'INVALID_RESPONSE'
  | 'PAYLOAD_TOO_LARGE';

export class ApiClientError extends Error {
  public readonly code: ApiErrorCode;
  public readonly statusCode?: number;

  constructor(
    message: string,
    code: ApiErrorCode,
    statusCode?: number
  ) {
    super(message);
    this.name = 'ApiClientError';
    this.code = code;
    this.statusCode = statusCode;
  }
}

/**
 * REST client communicating with Backend Orchestrator (Contract 1) or local MockMentorService.
 */
export class MentorApiClient {
  private readonly getConfig: () => MentorClientConfig;
  private readonly mockService: MockMentorService;

  constructor(
    getConfig: () => MentorClientConfig,
    mockService: MockMentorService = new MockMentorService()
  ) {
    this.getConfig = getConfig;
    this.mockService = mockService;
  }

  public isMockMode(): boolean {
    return this.getConfig().useMockMode;
  }

  public async checkHealth(): Promise<BackendHealthStatus> {
    const { useMockMode, backendBaseUrl } = this.getConfig();
    if (useMockMode) {
      return {
        mode: 'mock',
        online: true,
      };
    }

    const baseUrl = this.normalizeBaseUrl(backendBaseUrl);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), HEALTH_TIMEOUT_MS);

    try {
      const response = await fetch(`${baseUrl}/api/v1/health`, {
        method: 'GET',
        headers: { Accept: 'application/json' },
        signal: controller.signal,
      });

      if (!response.ok) {
        return {
          mode: 'backend',
          online: false,
          backendUrl: baseUrl,
          detail: `HTTP ${response.status}`,
        };
      }

      return {
        mode: 'backend',
        online: true,
        backendUrl: baseUrl,
      };
    } catch (err) {
      return {
        mode: 'backend',
        online: false,
        backendUrl: baseUrl,
        detail: err instanceof Error ? err.message : 'Connection failed',
      };
    } finally {
      clearTimeout(timer);
    }
  }

  public async analyzeDebug(
    request: AnalyzeDebugRequest
  ): Promise<AnalyzeDebugResponse> {
    const serializedPayload = JSON.stringify(request);
    const payloadBytes = Buffer.byteLength(serializedPayload, 'utf8');
    if (payloadBytes > MAX_PAYLOAD_BYTES) {
      throw new ApiClientError(
        `Dung lượng ngữ cảnh gửi đi (${payloadBytes.toLocaleString('en-US')} bytes) vượt quá giới hạn an toàn 95,000 bytes (~95 KB). Vui lòng bôi đen riêng đoạn code hoặc hàm bị lỗi rồi gửi lại.`,
        'PAYLOAD_TOO_LARGE'
      );
    }

    const { useMockMode, backendBaseUrl } = this.getConfig();
    if (useMockMode) {
      return this.mockService.analyze(request);
    }

    const baseUrl = this.normalizeBaseUrl(backendBaseUrl);
    const endpoint = `${baseUrl}/api/v1/debug/analyze`;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), ANALYZE_TIMEOUT_MS);

    let response: Response;
    try {
      response = await fetch(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
        },
        body: serializedPayload,
        signal: controller.signal,
      });
    } catch (err) {
      clearTimeout(timer);
      if (err instanceof Error && err.name === 'AbortError') {
        throw new ApiClientError(
          `Hết thời gian chờ phản hồi từ Backend (quá ${ANALYZE_TIMEOUT_MS / 1000} giây).`,
          'TIMEOUT'
        );
      }
      const reason = err instanceof Error ? err.message : 'Lỗi kết nối mạng';
      throw new ApiClientError(
        `Không thể kết nối tới Backend tại ${baseUrl} (${reason}). Hãy kiểm tra server hoặc bật Mock Mode.`,
        'NETWORK'
      );
    }

    clearTimeout(timer);

    const rawText = await response.text();
    let parsed: unknown = null;
    if (rawText) {
      try {
        parsed = JSON.parse(rawText);
      } catch {
        if (!response.ok) {
          throw new ApiClientError(
            `Backend trả về lỗi HTTP ${response.status}: ${rawText.slice(0, 200)}`,
            'HTTP_ERROR',
            response.status
          );
        }
        throw new ApiClientError(
          'Phản hồi từ Backend không phải JSON hợp lệ.',
          'INVALID_RESPONSE',
          response.status
        );
      }
    }

    if (!response.ok) {
      const serverMessage = this.extractErrorDetail(parsed);
      throw new ApiClientError(
        serverMessage
          ? `Backend lỗi (HTTP ${response.status}): ${serverMessage}`
          : `Backend trả về lỗi HTTP ${response.status}.`,
        'HTTP_ERROR',
        response.status
      );
    }

    if (
      parsed &&
      typeof parsed === 'object' &&
      ((parsed as Record<string, unknown>).status === 'error' ||
        typeof (parsed as Record<string, unknown>).error === 'string')
    ) {
      const errText =
        this.extractErrorDetail(parsed) ??
        'Backend trả về trạng thái lỗi khi phân tích.';
      throw new ApiClientError(errText, 'API_ERROR');
    }

    if (!this.isAnalyzeDebugResponse(parsed)) {
      throw new ApiClientError(
        'Dữ liệu phản hồi từ Backend không đúng cấu trúc Contract 1.',
        'INVALID_RESPONSE',
        response.status
      );
    }

    return parsed;
  }

  private normalizeBaseUrl(url: string): string {
    const trimmed = url.trim();
    return (trimmed || 'http://localhost:8000').replace(/\/+$/, '');
  }

  private extractErrorDetail(payload: unknown): string | null {
    if (!payload || typeof payload !== 'object') {
      return null;
    }
    const record = payload as Record<string, unknown>;
    if (typeof record.error === 'string' && record.error.trim()) {
      return record.error;
    }
    if (typeof record.detail === 'string' && record.detail.trim()) {
      return record.detail;
    }
    if (typeof record.message === 'string' && record.message.trim()) {
      return record.message;
    }
    return null;
  }

  private isAnalyzeDebugResponse(payload: unknown): payload is AnalyzeDebugResponse {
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
