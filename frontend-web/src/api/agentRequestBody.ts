export function agentRequestBody(request: object, images: File[] = [], forceMultipart = false): BodyInit {
  if (!images.length && !forceMultipart) return JSON.stringify(request);
  const body = new FormData();
  body.append("request", JSON.stringify(request));
  for (const image of images) body.append("images", image);
  return body;
}
