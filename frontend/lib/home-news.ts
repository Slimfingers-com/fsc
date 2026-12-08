import { ApiError, searchArticles } from "./api";

/** Keep the editorial homepage usable when its optional live news feed times out.
 *
 * The visible degraded state is deliberately detected by Production uptime;
 * it must not disguise a persistent upstream outage as a healthy website.
 * Explicit searches, altered sorts and later result pages fail normally.
 */
export async function loadHomeNews(
  options: { q?: string; sort: string; page: number },
) {
  try {
    return await searchArticles(options);
  } catch (error) {
    if (
      !options.q
      && options.sort === "newest"
      && options.page === 1
      && error instanceof ApiError
      && error.status >= 500
    ) {
      // The API client already logged the correlated failure.
      return null;
    }
    throw error;
  }
}
