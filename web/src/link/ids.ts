/** How many random bytes a command id is made of. */
export const ID_BYTES = 16;

/**
 * The version 4 UUID that the 16 bytes `bytes` make, its version and variant bits set as RFC
 * 9562 says, such as `"00010203-0405-4607-8809-0a0b0c0d0e0f"`.
 */
export function uuidFrom(bytes: Uint8Array): string {
  if (bytes.length !== ID_BYTES) {
    throw new RangeError(`A UUID takes ${ID_BYTES} bytes, not ${bytes.length}.`);
  }
  const hex = Array.from(bytes, (byte, index) => hexOf(shapeByte(byte, index))).join("");
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    hex.slice(12, 16),
    hex.slice(16, 20),
    hex.slice(20),
  ].join("-");
}

/** The byte `byte` at `index` of a UUID, with the version or variant bits set where they go. */
function shapeByte(byte: number, index: number): number {
  if (index === 6) {
    return (byte & 0x0f) | 0x40;
  }
  if (index === 8) {
    return (byte & 0x3f) | 0x80;
  }
  return byte;
}

/** `byte` as two hex digits. */
function hexOf(byte: number): string {
  return byte.toString(16).padStart(2, "0");
}

/**
 * A new random command id, from `crypto.getRandomValues`, which, unlike `crypto.randomUUID`,
 * browsers give pages served over plain HTTP too, as `orbit web --allow-host` serves them.
 */
export function randomId(): string {
  return uuidFrom(crypto.getRandomValues(new Uint8Array(ID_BYTES)));
}
