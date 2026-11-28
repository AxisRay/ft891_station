export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

export function basePath(): string {
  return (
    document
      .querySelector<HTMLMetaElement>('meta[name="station-base"]')
      ?.content.replace(/\/$/, '') || ''
  );
}

export function stationPath(path: string): string {
  return `${basePath()}${path}`;
}

export async function request<T>(
  path: string,
  options: {
    body?: unknown;
    timeout?: number;
    signal?: AbortSignal;
    redirectOnUnauthorized?: boolean;
  } = {},
): Promise<T> {
  const timeout = AbortSignal.timeout(options.timeout ?? 8000);
  const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
  const response = await fetch(stationPath(path), {
    method: options.body === undefined ? 'GET' : 'POST',
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
    headers: options.body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && options.redirectOnUnauthorized !== false) {
      location.replace(stationPath('/login'));
    }
    throw new ApiError(
      typeof data?.detail === 'string' ? data.detail : `请求失败（${response.status}）`,
      response.status,
    );
  }
  return data as T;
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败，请重试';
}
