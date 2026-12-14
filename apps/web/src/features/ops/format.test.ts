import { describe, expect, it } from "vitest";
import { NONE, codes, countWithShare, duration, ms, percent, usd } from "./format";

describe("system health formatting", () => {
  it("formats latency", () => {
    expect(ms(null)).toBe(NONE);
    expect(ms(12.4)).toBe("12 ms");
    expect(ms(1500)).toBe("1.5 s");
    expect(ms(30_000)).toBe("30 s");
  });

  it("formats shares and counts", () => {
    expect(percent(null)).toBe(NONE);
    expect(percent(0.5)).toBe("50%");
    expect(countWithShare(0, 10)).toBe("0");
    expect(countWithShare(1, 12)).toBe("1 (8%)");
    expect(countWithShare(3, 0)).toBe("3");
  });

  it("formats cost", () => {
    expect(usd(0)).toBe("$0");
    expect(usd(0.00117)).toBe("$0.00117");
    expect(usd(1.234)).toBe("$1.23");
  });

  it("formats uptime", () => {
    expect(duration(42)).toBe("42 s");
    expect(duration(9000)).toBe("2 h 30 min");
    expect(duration(90_061)).toBe("1 d 1 h");
  });

  it("lists failure codes most frequent first", () => {
    expect(codes({})).toBe(NONE);
    expect(codes({ rate_limited: 1, invalid_output: 3 })).toBe("invalid output 3, rate limited 1");
  });
});
