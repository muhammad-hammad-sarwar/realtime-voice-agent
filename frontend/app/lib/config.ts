const websocketScheme = (protocol: string): "ws:" | "wss:" =>
  protocol === "https:" ? "wss:" : "ws:";

export function getAudioWebSocketUrl(location: Location): string {
  const configuredUrl = process.env.NEXT_PUBLIC_WS_URL;

  if (configuredUrl) {
    let configured: URL;
    try {
      configured = new URL(configuredUrl);
    } catch {
      throw new Error("NEXT_PUBLIC_WS_URL must be a valid ws(s) URL");
    }

    if (configured.protocol !== "ws:" && configured.protocol !== "wss:") {
      throw new Error("NEXT_PUBLIC_WS_URL must use ws or wss");
    }

    if (configured.pathname !== "/ws/audio") {
      throw new Error("NEXT_PUBLIC_WS_URL must target /ws/audio");
    }

    return configured.toString();
  }

  const url = new URL("/ws/audio", location.origin);
  url.protocol = websocketScheme(location.protocol);
  return url.toString();
}
