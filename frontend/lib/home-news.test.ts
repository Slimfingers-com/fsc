import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("./api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api")>();
  return { ...actual, searchArticles: vi.fn() };
});

import { ApiError, searchArticles } from "./api";
import { loadHomeNews } from "./home-news";

afterEach(() => vi.resetAllMocks());

describe("default homepage news degradation", () => {
  const options = { sort: "newest", page: 1 };

  it("preserves healthy German news results", async () => {
    const page = { items: [], total: 0, page: 1, page_size: 20, pages: 0 };
    vi.mocked(searchArticles).mockResolvedValueOnce(page);
    expect(await loadHomeNews(options)).toEqual(page);
    expect(searchArticles).toHaveBeenCalledWith(options);
  });

  it.each([503, 504])("keeps the default homepage usable on HTTP %i", async (status) => {
    vi.mocked(searchArticles).mockRejectedValueOnce(
      new ApiError(status, "Backend zeitweise nicht erreichbar", "id"),
    );
    expect(await loadHomeNews(options)).toBeNull();
  });

  it("never hides failed searches, filters or later pages", async () => {
    for (const filtered of [
      { q: "Berlin", sort: "newest", page: 1 },
      { sort: "oldest", page: 1 },
      { sort: "newest", page: 2 },
    ]) {
      vi.mocked(searchArticles).mockRejectedValueOnce(
        new ApiError(504, "Backend-Zeitüberschreitung.", "id"),
      );
      await expect(loadHomeNews(filtered)).rejects.toMatchObject({ status: 504 });
    }
  });

  it("never disguises client errors or programming bugs", async () => {
    vi.mocked(searchArticles).mockRejectedValueOnce(
      new ApiError(400, "Bad request", "id"),
    );
    await expect(loadHomeNews(options)).rejects.toMatchObject({ status: 400 });

    vi.mocked(searchArticles).mockRejectedValueOnce(new TypeError("Unexpected value"));
    await expect(loadHomeNews(options)).rejects.toThrow(TypeError);
  });
});
