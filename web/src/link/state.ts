/** How the link to the control plane at `url` stands, as `LinkSession` reports it. */
export type LinkState =
  /** Connected, and greeted with the last `Hello`. */
  | { readonly kind: "connected"; readonly url: string }
  /** Down and being retried, since `since`, a `Date.now()` reading. */
  | { readonly kind: "reconnecting"; readonly url: string; readonly since: number }
  /** The control plane said it's shutting down; retried all the same. */
  | { readonly kind: "stopped"; readonly url: string }
  /** The control plane turned the token away, as `message` says; not retried. */
  | { readonly kind: "tokenRefused"; readonly url: string; readonly message: string }
  /** The connection can't be made safely, as `message` says; not retried. */
  | { readonly kind: "handshakeFailed"; readonly url: string; readonly message: string }
  /** The connection ended in a way reconnecting would only repeat, for `reason`. */
  | { readonly kind: "ended"; readonly url: string; readonly reason: string };
