import assert from "node:assert/strict";
import test from "node:test";
import { agentRequestBody } from "../src/api/agentRequestBody.ts";
import { validateAgentImageSelection } from "../src/agentImageValidation.ts";
import { saveBacklogEditor } from "../src/backlogFlow.ts";
import { backlogImageSaveOptions, canChangeImageContext } from "../src/agentImageFlow.ts";

function png(width = 10, height = 10, bitDepth = 8, animated = false) {
  const bytes = new Uint8Array(animated ? 65 : 45);
  bytes.set([137, 80, 78, 71, 13, 10, 26, 10], 0);
  const view = new DataView(bytes.buffer);
  view.setUint32(8, 13);
  bytes.set([73, 72, 68, 82], 12);
  view.setUint32(16, width); view.setUint32(20, height);
  bytes[24] = bitDepth; bytes[25] = 2;
  if (animated) { view.setUint32(33, 8); bytes.set([97, 99, 84, 76], 37); }
  return new File([bytes], "sample.png", { type: "image/png" });
}

function webp(animated = false) {
  const bytes = new Uint8Array(30);
  bytes.set([82, 73, 70, 70, 22, 0, 0, 0, 87, 69, 66, 80, 86, 80, 56, 88, 10, 0, 0, 0], 0);
  bytes[20] = animated ? 2 : 0;
  bytes[24] = 9; bytes[27] = 9;
  return new File([bytes], "sample.webp", { type: "image/webp" });
}

function jpeg() {
  return new File([new Uint8Array([255, 216, 255, 192, 0, 11, 8, 0, 10, 0, 10, 1, 1, 17, 0])],
    "sample.jpg", { type: "image/jpeg" });
}

test("JSON remains unchanged and multipart has one request and repeated images", () => {
  const request = { title: "Card", description: "Inspect this", client_message_id: "abc" };
  assert.equal(agentRequestBody(request), JSON.stringify(request));
  const first = png();
  const second = png();
  const body = agentRequestBody(request, [first, second]);
  assert.ok(body instanceof FormData);
  assert.deepEqual([...body.keys()], ["request", "images", "images"]);
  assert.deepEqual(JSON.parse(body.get("request")), request);
  assert.deepEqual(body.getAll("images"), [first, second]);
  const removeAll = agentRequestBody({ title: "Draft", replace_images: true }, [], true);
  assert.deepEqual([...removeAll.keys()], ["request"]);
  assert.equal(JSON.parse(removeAll.get("request")).replace_images, true);
});

test("picker rejects unsupported, animated, oversized, and excessive inputs", async () => {
  await validateAgentImageSelection([], [png()]);
  await validateAgentImageSelection([], [jpeg(), webp()]);
  await assert.rejects(validateAgentImageSelection([], [webp(true)]), /Animated WebP/);
  await assert.rejects(validateAgentImageSelection([], [png(4097)]), /4096/);
  await assert.rejects(validateAgentImageSelection([], [png(4000, 4001)]), /16 megapixels/);
  await assert.rejects(validateAgentImageSelection([], [png(10, 10, 16)]), /8-bit/);
  await assert.rejects(validateAgentImageSelection([], [png(10, 10, 8, true)]), /Animated PNG/);
  await assert.rejects(validateAgentImageSelection([], [new File(["GIF89a"], "a.gif", { type: "image/gif" })]), /Choose a JPEG/);
  await assert.rejects(validateAgentImageSelection([], [new File(["%PDF"], "a.pdf", { type: "application/pdf" })]), /Choose a JPEG/);
  await assert.rejects(validateAgentImageSelection(Array(5).fill(png()), [png()]), /five images/);
  const large = new File([new Uint8Array(4 * 1024 * 1024 + 1)], "large.png", { type: "image/png" });
  await assert.rejects(validateAgentImageSelection([], [large]), /4 MiB/);
  await assert.rejects(validateAgentImageSelection(Array(3).fill(new File([new Uint8Array(4 * 1024 * 1024)], "old.png")),
    [png()]), /12 MiB/);
});

test("backlog helper forwards replacement intent only when explicitly supplied", async () => {
  const editor = { id: "draft-1", title: "Title", prompt: "Instruction", priority: "Medium" };
  const calls = [];
  const save = async (...args) => { calls.push(args); return editor; };
  await saveBacklogEditor(editor, save);
  await saveBacklogEditor(editor, save, { images: [], replaceImages: true });
  assert.deepEqual(calls[0], [{ title: "Title", prompt: "Instruction", priority: "Medium" }, "draft-1"]);
  assert.deepEqual(calls[1][2], { images: [], replaceImages: true });
});

test("action switches wait for validation of an image-capable action", () => {
  const pendingAction = "retry";
  const nextAction = "return_to_implementation";
  // The operator clicks another action while the file's asynchronous check is pending.
  const switchedWhileChecking = canChangeImageContext(true, false) ? nextAction : pendingAction;
  assert.equal(switchedWhileChecking, pendingAction);
  assert.equal(canChangeImageContext(false, false), true);
  assert.equal(canChangeImageContext(false, true), false);
});

test("Backlog preserve choice cannot submit a late validated replacement", () => {
  const lateImage = png();
  assert.equal(canChangeImageContext(true, false), false);
  assert.deepEqual(backlogImageSaveOptions("preserve", [lateImage], true),
    { images: [], replaceImages: false });
  assert.deepEqual(backlogImageSaveOptions("replace", [lateImage], true),
    { images: [lateImage], replaceImages: true });
  assert.deepEqual(backlogImageSaveOptions("remove", [lateImage], true),
    { images: [], replaceImages: true });
});
