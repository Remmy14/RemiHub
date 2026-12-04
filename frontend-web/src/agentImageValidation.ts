export const AGENT_IMAGE_MAX_COUNT = 5;
export const AGENT_IMAGE_MAX_BYTES = 4 * 1024 * 1024;
export const AGENT_IMAGE_MAX_TOTAL_BYTES = 12 * 1024 * 1024;

type ImageDetails = { type: string; width: number; height: number };

function imageDetails(bytes: Uint8Array): ImageDetails {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (bytes.length >= 25 && bytes[0] === 137 && bytes[1] === 80 &&
      bytes[2] === 78 && bytes[3] === 71 &&
      String.fromCharCode(...bytes.slice(12, 16)) === "IHDR") {
    if (bytes[24] !== 8) throw new Error("Only 8-bit PNG images are supported.");
    for (let at = 8; at + 12 <= bytes.length;) {
      const length = view.getUint32(at);
      if (at + 12 + length > bytes.length) throw new Error("The PNG file is incomplete.");
      if (String.fromCharCode(...bytes.slice(at + 4, at + 8)) === "acTL") {
        throw new Error("Animated PNG images are not supported.");
      }
      at += 12 + length;
    }
    return { type: "image/png", width: view.getUint32(16), height: view.getUint32(20) };
  }
  if (bytes.length >= 12 && bytes[0] === 82 && bytes[1] === 73 &&
      bytes[2] === 70 && bytes[3] === 70 &&
      String.fromCharCode(...bytes.slice(8, 12)) === "WEBP") {
    let dimensions: ImageDetails | null = null;
    for (let at = 12; at + 8 <= bytes.length;) {
      const chunk = String.fromCharCode(...bytes.slice(at, at + 4));
      const length = view.getUint32(at + 4, true);
      const start = at + 8;
      if (start + length > bytes.length) throw new Error("The WebP file is incomplete.");
      if (chunk === "ANIM" || chunk === "ANMF" ||
          (chunk === "VP8X" && length >= 10 && (bytes[start] & 2))) {
        throw new Error("Animated WebP images are not supported.");
      }
      if (chunk === "VP8X" && length >= 10) {
        dimensions = { type: "image/webp",
          width: 1 + bytes[start + 4] + (bytes[start + 5] << 8) + (bytes[start + 6] << 16),
          height: 1 + bytes[start + 7] + (bytes[start + 8] << 8) + (bytes[start + 9] << 16) };
      } else if (chunk === "VP8 " && length >= 10 && !dimensions) {
        dimensions = { type: "image/webp", width: view.getUint16(start + 6, true) & 0x3fff,
          height: view.getUint16(start + 8, true) & 0x3fff };
      } else if (chunk === "VP8L" && length >= 5 && !dimensions) {
        dimensions = { type: "image/webp",
          width: 1 + (((bytes[start + 2] & 0x3f) << 8) | bytes[start + 1]),
          height: 1 + (((bytes[start + 4] & 0x0f) << 10) | (bytes[start + 3] << 2) | (bytes[start + 2] >> 6)) };
      }
      at = start + length + (length % 2);
    }
    if (dimensions) return dimensions;
  }
  if (bytes.length >= 4 && bytes[0] === 0xff && bytes[1] === 0xd8) {
    for (let at = 2; at + 4 <= bytes.length;) {
      if (bytes[at] !== 0xff) break;
      const marker = bytes[at + 1];
      if (marker === 0xd9 || marker === 0xda) break;
      if (marker === 0xff) { at++; continue; }
      if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) { at += 2; continue; }
      const length = view.getUint16(at + 2);
      if (length < 2 || at + 2 + length > bytes.length) break;
      if ([0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf].includes(marker) && length >= 7) {
        return { type: "image/jpeg", width: view.getUint16(at + 7), height: view.getUint16(at + 5) };
      }
      at += 2 + length;
    }
  }
  throw new Error("Choose a JPEG, 8-bit PNG, or static WebP image.");
}

export async function validateAgentImage(file: File): Promise<void> {
  if (file.size > AGENT_IMAGE_MAX_BYTES) throw new Error("Each image must be at most 4 MiB.");
  const details = imageDetails(new Uint8Array(await file.arrayBuffer()));
  if (file.type !== details.type) throw new Error(`The file type must be ${details.type}.`);
  if (!details.width || !details.height || details.width > 4096 || details.height > 4096 ||
      details.width * details.height > 16_000_000) {
    throw new Error("Images must be at most 4096 px per side and 16 megapixels.");
  }
}

export async function validateAgentImageSelection(existing: File[], incoming: File[]): Promise<void> {
  const all = [...existing, ...incoming];
  if (all.length > AGENT_IMAGE_MAX_COUNT) throw new Error("Attach at most five images.");
  if (all.reduce((total, file) => total + file.size, 0) > AGENT_IMAGE_MAX_TOTAL_BYTES) {
    throw new Error("Images must total at most 12 MiB.");
  }
  for (const file of incoming) {
    try { await validateAgentImage(file); }
    catch (caught) { throw new Error(`${file.name}: ${caught instanceof Error ? caught.message : "Invalid image."}`); }
  }
}
