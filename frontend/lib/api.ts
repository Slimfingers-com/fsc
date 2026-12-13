import { cache } from "react";
import type { PublicEditorialDetail, PublicEditorialList } from "./editorial-types";

import type {
  Page,
  SearchHit,
  StoryAnalysis,
  StoryDetail,
  StorySummary,
  ReadyAnalysisSummary,
} from "./types";

const API_URL = (
  process.env.FSC_API_URL
  ?? "http://localhost:8000"
).replace(/\/$/, "");

const configuredTimeout = Number.parseInt(
  process.env.FSC_API_TIMEOUT_MS
  ?? "8000",
  10,
);
const API_TIMEOUT_MS = (
  Number.isFinite(configuredTimeout)
  && configuredTimeout >= 250
  && configuredTimeout <= 60_000
)
  ? configuredTimeout
  : 8_000;

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly requestId: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function logFailure({
  requestId,
  path,
  status,
  durationMs,
  errorName,
}: {
  requestId: string;
  path: string;
  status: number;
  durationMs: number;
  errorName?: string;
}) {
  console.error(
    JSON.stringify({
      event: "frontend_api_error",
      request_id: requestId,
      path,
      status,
      duration_ms: durationMs,
      ...(errorName
        ? { error_name: errorName }
        : {}),
    }),
  );
}

async function request<T>(
  path: string,
  params?: URLSearchParams,
  options: { publicRevalidateSeconds?: number } = {},
): Promise<T> {
  const suffix = params?.size
    ? `?${params.toString()}`
    : "";
  const requestId = crypto.randomUUID();
  const started = Date.now();

  let response: Response;
  try {
    response = await fetch(
      `${API_URL}${path}${suffix}`,
      {
        // Cache only explicitly opted-in, anonymous, public German listings.
        ...(options.publicRevalidateSeconds === undefined
          ? { cache: "no-store" as const }
          : { next: { revalidate: options.publicRevalidateSeconds } }),
        signal: AbortSignal.timeout(
          API_TIMEOUT_MS
        ),
        // A random request header prevents identical public GET cache hits.
        // Backend still generates a correlation ID for uncached cache misses.
        headers: options.publicRevalidateSeconds === undefined
          ? {
              Accept: "application/json",
              "X-Request-ID": requestId,
            }
          : { Accept: "application/json" },
      },
    );
  } catch (error) {
    const durationMs = (
      Date.now() - started
    );
    const errorName = (
      error instanceof Error
        ? error.name
        : "UnknownError"
    );
    const isTimeout = (
      errorName === "TimeoutError"
      || errorName === "AbortError"
    );
    const status = isTimeout
      ? 504
      : 503;

    logFailure({
      requestId,
      path,
      status,
      durationMs,
      errorName,
    });

    throw new ApiError(
      status,
      isTimeout
        ? "Backend-Zeitüberschreitung."
        : "Backend ist nicht erreichbar.",
      requestId,
    );
  }

  const responseRequestId = (
    response.headers.get(
      "X-Request-ID"
    )
    ?? requestId
  );

  if (!response.ok) {
    let message = (
      `Backend antwortete mit HTTP ${response.status}`
    );
    try {
      const body = (
        await response.json()
      ) as {
        detail?: string;
      };
      if (body.detail) {
        message = body.detail;
      }
    } catch {
      // Keep the status fallback
      // for non-JSON responses.
    }

    logFailure({
      requestId: responseRequestId,
      path,
      status: response.status,
      durationMs: (
        Date.now() - started
      ),
    });

    throw new ApiError(
      response.status,
      message,
      responseRequestId,
    );
  }

  return (
    await response.json()
  ) as T;
}

function set(
  params: URLSearchParams,
  key: string,
  value: string
  | number
  | undefined,
) {
  if (
    value !== undefined
    && value !== ""
  ) {
    params.set(
      key,
      String(value),
    );
  }
}

export async function searchArticles(
  options: {
    q?: string;
    sort?: string;
    page?: number;
  },
): Promise<Page<SearchHit>> {
  const params = new URLSearchParams();
  // Product presentation is German-first. The backend corpus stays
  // multilingual and can still cluster cross-language events.
  set(params, "language", "de");
  set(params, "q", options.q);
  set(
    params,
    "sort",
    options.sort ?? "relevance",
  );
  set(
    params,
    "page",
    options.page ?? 1,
  );
  // The unfiltered first-page news feed is common to all homepage visits.
  // Cache only this anonymous German newest-first cohort for 60 seconds;
  // keyword searches, other sorts and later pages must stay live.
  const defaultPublicNews = (
    !options.q?.trim()
    && (options.sort ?? "relevance") === "newest"
    && (options.page ?? 1) === 1
  );
  return request<Page<SearchHit>>(
    "/search",
    params,
    defaultPublicNews ? { publicRevalidateSeconds: 60 } : {},
  );
}

export async function listStories(
  options: {
    sort?: string;
    page?: number;
    minSources?: number;
  },
): Promise<Page<StorySummary>> {
  const params = new URLSearchParams();
  set(params, "language", "de");
  set(
    params,
    "sort",
    options.sort ?? "newest",
  );
  set(
    params,
    "page",
    options.page ?? 1,
  );
  set(
    params,
    "min_sources",
    options.minSources ?? 1,
  );
  // Only the default public listing (shared by /stories and homepage
  // highlights) gets a short 60-second Data Cache. The full corpus is
  // never cached here; filtered views and exact analyses remain live.
  const defaultPublicListing = (
    (options.sort ?? "newest") === "newest"
    && (options.page ?? 1) === 1
    && (options.minSources ?? 1) === 2
  );
  return request<Page<StorySummary>>(
    "/stories",
    params,
    defaultPublicListing ? { publicRevalidateSeconds: 60 } : {},
  );
}

export const getStory = cache(
  async (
    storyId: string,
  ): Promise<StoryDetail> => (
    request<StoryDetail>(
      `/stories/${encodeURIComponent(
        storyId,
      )}`,
    )
  ),
);

export async function getStoryAnalysis(
  storyId: string,
): Promise<StoryAnalysis | null> {
  try {
    return await request<StoryAnalysis>(
      `/stories/${encodeURIComponent(
        storyId,
      )}/analysis`,
    );
  } catch (error) {
    if (
      error instanceof ApiError
      && error.status === 404
    ) {
      return null;
    }
    throw error;
  }
}


/** Only fully current analyses with at least two visible German sources. */
export async function listReadyAnalyses(
  limit = 6,
): Promise<ReadyAnalysisSummary[]> {
  const params = new URLSearchParams();
  set(params, "limit", limit);
  return request<ReadyAnalysisSummary[]>("/analyses/ready", params);
}


// No public cache opt-in: authorization and source freshness must be current.
export async function listPublicEditorialGenerations(): Promise<PublicEditorialList> {
  return request<PublicEditorialList>("/editorial/generations", new URLSearchParams({ limit: "8" }));
}

export const getPublicEditorialGeneration = cache(async (id: string): Promise<PublicEditorialDetail | null> => {
  try {
    return await request<PublicEditorialDetail>(`/editorial/generations/${encodeURIComponent(id)}`);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
});
