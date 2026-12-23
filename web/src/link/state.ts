export type LinkState =
  | { readonly kind: "connected"; readonly url: string }
  | { readonly kind: "reconnecting"; readonly url: string; readonly since: number }
  | { readonly kind: "stopped"; readonly url: string }
  | { readonly kind: "tokenRefused"; readonly url: string; readonly message: string }
  | { readonly kind: "handshakeFailed"; readonly url: string; readonly message: string }
  | { readonly kind: "ended"; readonly url: string; readonly reason: string };
