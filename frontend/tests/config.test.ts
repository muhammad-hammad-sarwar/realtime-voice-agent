import { afterEach, describe, expect, it } from "vitest";

import { getAudioWebSocketUrl } from "../app/lib/config";

const location = {
  origin: "http://localhost:3301",
  protocol: "http:",
} as Location;

const originalUrl = process.env.NEXT_PUBLIC_WS_URL;

afterEach(() => {
  if (originalUrl === undefined) {
    delete process.env.NEXT_PUBLIC_WS_URL;
  } else {
    process.env.NEXT_PUBLIC_WS_URL = originalUrl;
  }
});

describe("getAudioWebSocketUrl", () => {
  it("uses NEXT_PUBLIC_WS_URL", () => {
    process.env.NEXT_PUBLIC_WS_URL = "ws://127.0.0.1:3300/ws/audio";
    expect(getAudioWebSocketUrl(location)).toBe("ws://127.0.0.1:3300/ws/audio");
  });

  it("falls back to the current origin when NEXT_PUBLIC_WS_URL is absent", () => {
    delete process.env.NEXT_PUBLIC_WS_URL;
    expect(getAudioWebSocketUrl(location)).toBe("ws://localhost:3301/ws/audio");
  });

  it("rejects a configured URL outside the audio route", () => {
    process.env.NEXT_PUBLIC_WS_URL = "ws://127.0.0.1:3300/other";
    expect(() => getAudioWebSocketUrl(location)).toThrow(
      "NEXT_PUBLIC_WS_URL must target /ws/audio",
    );
  });
});
