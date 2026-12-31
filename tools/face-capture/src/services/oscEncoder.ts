/**
 * Pure TypeScript OSC 1.0 Packet Encoder (No External Libraries)
 * Formats:
 *   - /W i f : Face Cap blendshapes (int32 index 0..51, float32 weight 0..1)
 *   - /HR f f f : Head rotation (float32 yaw, pitch, roll in degrees)
 *   - /HT f f f : Head translation (float32 x, y, z)
 *   - #bundle : OSC bundle packing all 52 shapes and head rotation into one packet
 */

/** Pad buffer to multiple of 4 bytes */
function pad4(length: number): number {
  const rem = length % 4;
  return rem === 0 ? length : length + (4 - rem);
}

/** Encode null-terminated ASCII string padded to 4 bytes */
function encodeString(str: string): Uint8Array {
  const enc = new TextEncoder();
  const bytes = enc.encode(str);
  const totalLen = pad4(bytes.length + 1); // +1 for null terminator
  const buf = new Uint8Array(totalLen);
  buf.set(bytes, 0);
  buf[bytes.length] = 0; // null terminator
  return buf;
}

/**
 * Builds an OSC Message: `/W <int: index> <float: weight>`
 * Address: "/W\0\0" (4 bytes)
 * TypeTag: ",if\0" (4 bytes)
 * Arguments: index (int32 BE, 4 bytes), weight (float32 BE, 4 bytes)
 * Total: 16 bytes
 */
export function encodeOscW(index: number, weight: number): Uint8Array {
  const buffer = new Uint8Array(16);
  const view = new DataView(buffer.buffer);

  // Address: "/W\0\0"
  buffer[0] = 0x2f; // '/'
  buffer[1] = 0x57; // 'W'
  buffer[2] = 0x00;
  buffer[3] = 0x00;

  // TypeTag: ",if\0"
  buffer[4] = 0x2c; // ','
  buffer[5] = 0x69; // 'i'
  buffer[6] = 0x66; // 'f'
  buffer[7] = 0x00;

  // Int32 index (Big-Endian)
  view.setInt32(8, index, false);

  // Float32 weight (Big-Endian)
  view.setFloat32(12, weight, false);

  return buffer;
}

/**
 * Builds an OSC Message: `/HR <float: yaw> <float: pitch> <float: roll>`
 * Address: "/HR\0" (4 bytes)
 * TypeTag: ",fff\0\0\0\0" (8 bytes)
 * Arguments: 3 x float32 (12 bytes)
 * Total: 24 bytes
 */
export function encodeOscHR(yaw: number, pitch: number, roll: number): Uint8Array {
  const buffer = new Uint8Array(24);
  const view = new DataView(buffer.buffer);

  // Address: "/HR\0"
  buffer[0] = 0x2f; // '/'
  buffer[1] = 0x48; // 'H'
  buffer[2] = 0x52; // 'R'
  buffer[3] = 0x00;

  // TypeTag: ",fff\0\0\0\0"
  buffer[4] = 0x2c; // ','
  buffer[5] = 0x66; // 'f'
  buffer[6] = 0x66; // 'f'
  buffer[7] = 0x66; // 'f'
  buffer[8] = 0x00;
  buffer[9] = 0x00;
  buffer[10] = 0x00;
  buffer[11] = 0x00;

  // Arguments (Big-Endian)
  view.setFloat32(12, yaw, false);
  view.setFloat32(16, pitch, false);
  view.setFloat32(20, roll, false);

  return buffer;
}

/**
 * Builds an OSC Message: `/HT <float: x> <float: y> <float: z>`
 */
export function encodeOscHT(x: number, y: number, z: number): Uint8Array {
  const buffer = new Uint8Array(24);
  const view = new DataView(buffer.buffer);

  buffer[0] = 0x2f; // '/'
  buffer[1] = 0x48; // 'H'
  buffer[2] = 0x54; // 'T'
  buffer[3] = 0x00;

  buffer[4] = 0x2c; // ','
  buffer[5] = 0x66; // 'f'
  buffer[6] = 0x66; // 'f'
  buffer[7] = 0x66; // 'f'
  buffer[8] = 0x00;
  buffer[9] = 0x00;
  buffer[10] = 0x00;
  buffer[11] = 0x00;

  view.setFloat32(12, x, false);
  view.setFloat32(16, y, false);
  view.setFloat32(20, z, false);

  return buffer;
}

/**
 * Builds an OSC Bundle containing multiple OSC messages.
 * Header: "#bundle\0" (8 bytes)
 * TimeTag: 64-bit uint (8 bytes, 0x0000000000000001 for immediate)
 * Each element: int32 size (4 bytes) + element bytes
 */
export function encodeOscBundle(messages: Uint8Array[]): Uint8Array {
  let totalSize = 16; // 8 bytes header + 8 bytes timetag
  for (const msg of messages) {
    totalSize += 4 + msg.length;
  }

  const bundle = new Uint8Array(totalSize);
  const view = new DataView(bundle.buffer);

  // Header: "#bundle\0"
  bundle[0] = 0x23; // '#'
  bundle[1] = 0x62; // 'b'
  bundle[2] = 0x75; // 'u'
  bundle[3] = 0x6e; // 'n'
  bundle[4] = 0x64; // 'd'
  bundle[5] = 0x6c; // 'l'
  bundle[6] = 0x65; // 'e'
  bundle[7] = 0x00;

  // TimeTag: 1 (Immediate)
  view.setUint32(8, 0, false);
  view.setUint32(12, 1, false);

  let offset = 16;
  for (const msg of messages) {
    view.setInt32(offset, msg.length, false);
    offset += 4;
    bundle.set(msg, offset);
    offset += msg.length;
  }

  return bundle;
}

/**
 * Encodes a complete Faceit Mocap Frame:
 * 52 Blendshapes + Head Rotation
 */
export function encodeFrame(
  weights: number[],
  rotation?: [number, number, number],
  translation?: [number, number, number],
  asBundle: boolean = true,
): Uint8Array | Uint8Array[] {
  const messages: Uint8Array[] = [];

  // Encode 52 blendshapes (/W i f)
  for (let idx = 0; idx < Math.min(52, weights.length); idx++) {
    const w = Math.max(0.0, Math.min(1.0, weights[idx] ?? 0.0));
    messages.push(encodeOscW(idx, w));
  }

  // Encode head rotation (/HR yaw pitch roll)
  if (rotation) {
    messages.push(encodeOscHR(rotation[0], rotation[1], rotation[2]));
  }

  // Encode head translation (/HT x y z) if present
  if (translation) {
    messages.push(encodeOscHT(translation[0], translation[1], translation[2]));
  }

  if (asBundle) {
    return encodeOscBundle(messages);
  }

  return messages;
}

/**
 * Helper to convert Uint8Array to formatted hex string (for debug UI)
 */
export function toHexString(buf: Uint8Array, maxBytes: number = 32): string {
  let hex = '';
  const limit = Math.min(buf.length, maxBytes);
  for (let i = 0; i < limit; i++) {
    hex += buf[i].toString(16).padStart(2, '0').toUpperCase() + ' ';
  }
  if (buf.length > maxBytes) {
    hex += `... (+${buf.length - maxBytes} bytes)`;
  }
  return hex.trim();
}
