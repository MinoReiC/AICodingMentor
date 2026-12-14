import { randomUUID } from 'crypto';

export const CLIENT_ID_STORAGE_KEY = 'aiCodingMentor.clientId';

export interface KeyValueStore {
  get<T>(key: string): T | undefined;
  update(key: string, value: unknown): Thenable<void>;
}

/**
 * Manages the persistent anonymous X-Client-Id stored in VS Code globalState.
 */
export class ClientIdentityService {
  private clientId: string;

  constructor(private readonly store: KeyValueStore) {
    const existing = store.get<string>(CLIENT_ID_STORAGE_KEY);
    if (typeof existing === 'string' && existing.trim().length > 0) {
      this.clientId = existing.trim();
    } else {
      this.clientId = randomUUID();
      void store.update(CLIENT_ID_STORAGE_KEY, this.clientId);
    }
  }

  public async ensureInitialized(): Promise<string> {
    const existing = this.store.get<string>(CLIENT_ID_STORAGE_KEY);
    if (typeof existing === 'string' && existing.trim().length > 0) {
      this.clientId = existing.trim();
      return this.clientId;
    }
    this.clientId = randomUUID();
    await this.store.update(CLIENT_ID_STORAGE_KEY, this.clientId);
    return this.clientId;
  }

  public getClientId(): string {
    return this.clientId;
  }

  public async setClientId(nextId?: string): Promise<string> {
    const normalized =
      typeof nextId === 'string' && nextId.trim().length > 0
        ? nextId.trim()
        : randomUUID();
    this.clientId = normalized;
    await this.store.update(CLIENT_ID_STORAGE_KEY, normalized);
    return normalized;
  }
}
