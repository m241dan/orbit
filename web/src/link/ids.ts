export const ID_BYTES = 16;

export function uuidFrom(bytes: Uint8Array): string {
  if (bytes.length !== ID_BYTES) {
    throw new RangeError(`A UUID takes ${ID_BYTES} bytes, not ${bytes.length}.`);
  }
  const hex = Array.from(bytes, (byte, index) => toHex(shapeByte(byte, index))).join("");
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    hex.slice(12, 16),
    hex.slice(16, 20),
    hex.slice(20),
  ].join("-");
}

function shapeByte(byte: number, index: number): number {
  if (index === 6) {
    return (byte & 0x0f) | 0x40;
  }
  if (index === 8) {
    return (byte & 0x3f) | 0x80;
  }
  return byte;
}

function toHex(byte: number): string {
  return byte.toString(16).padStart(2, "0");
}

/**
 * From `crypto.getRandomValues`, which, unlike `crypto.randomUUID`, browsers give pages served
 * over plain HTTP too.
 */
export function randomId(): string {
  return uuidFrom(crypto.getRandomValues(new Uint8Array(ID_BYTES)));
}
