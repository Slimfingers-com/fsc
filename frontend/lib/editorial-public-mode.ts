/** Shared runtime deployment switch. Default and unknown values are closed. */
export function editorialPublicEnabled(value = process.env.EDITORIAL_PUBLICATION_ENABLED): boolean {
  return ["true", "1", "yes", "on", "t", "y"].includes((value ?? "").trim().toLowerCase());
}
