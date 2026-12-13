import { describe, expect, it } from "vitest";
import { editorialPublicEnabled } from "./editorial-public-mode";

describe("public editorial rollout", () => {
  it("only switches on explicit true values", () => {
    for (const value of ["", "false", "0", "off", "unexpected"]) {
      expect(editorialPublicEnabled(value)).toBe(false);
    }
    for (const value of ["true", "TRUE", "1", "yes", "on"]) {
      expect(editorialPublicEnabled(value)).toBe(true);
    }
  });
});
