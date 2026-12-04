import { useEffect, useId, useRef, useState } from "react";
import { getAgentAttachment } from "./api/agentApi";
import type { AgentAttachment } from "./api/agentApi";
import { validateAgentImageSelection } from "./agentImageValidation";

function SelectedImage({ file, onRemove, disabled }: {
  file: File; onRemove: () => void; disabled: boolean;
}) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    const objectUrl = URL.createObjectURL(file);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [file]);
  return <li className="min-w-0 rounded border border-slate-200 p-2">
    {url && <img src={url} alt="" className="h-24 w-full rounded object-contain" />}
    <p className="mt-1 truncate text-xs" title={file.name}>{file.name}</p>
    <button type="button" disabled={disabled} onClick={onRemove}
      aria-label={`Remove ${file.name}`} className="mt-1 rounded border px-2 py-1 text-xs font-semibold disabled:opacity-50">Remove</button>
  </li>;
}

function SavedImage({ attachment }: { attachment: AgentAttachment }) {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    setUrl(null);
    setError(false);
    getAgentAttachment(attachment.id).then((blob) => {
      if (!active) return;
      objectUrl = URL.createObjectURL(blob);
      setUrl(objectUrl);
    }).catch(() => { if (active) setError(true); });
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [attachment.id]);
  return <li className="min-w-0 rounded border border-slate-200 p-2">
    {url ? <img src={url} alt={`Attached image, ${attachment.width} by ${attachment.height} pixels`}
      className="h-24 w-full rounded object-contain" /> :
      <div className="flex h-24 items-center justify-center rounded bg-slate-100 text-center text-xs text-slate-600"
        role="status">{error ? "Image unavailable" : "Loading image…"}</div>}
    <p className="mt-1 text-xs text-slate-600">{attachment.content_type.replace("image/", "").toUpperCase()} · {attachment.width} × {attachment.height}</p>
  </li>;
}

export function AgentSavedImages({ attachments }: { attachments?: AgentAttachment[] }) {
  if (!attachments?.length) return null;
  return <div className="mt-3">
    <p className="mb-2 text-sm font-semibold">Attached images ({attachments.length})</p>
    <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-5">
      {attachments.map((attachment) => <SavedImage key={attachment.id} attachment={attachment} />)}
    </ul>
  </div>;
}

export function AgentImagePicker({ files, onChange, onCheckingChange, disabled = false, label = "Attach images (optional)" }: {
  files: File[]; onChange: (files: File[]) => void; onCheckingChange?: (checking: boolean) => void;
  disabled?: boolean; label?: string;
}) {
  const id = useId();
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; onCheckingChange?.(false); };
  }, [onCheckingChange]);
  const add = async (incoming: File[]) => {
    if (!incoming.length) return;
    setChecking(true);
    onCheckingChange?.(true);
    setError(null);
    try {
      await validateAgentImageSelection(files, incoming);
      if (active.current) onChange([...files, ...incoming]);
    } catch (caught) {
      if (active.current) setError(caught instanceof Error ? caught.message : "Unable to read image.");
    } finally { if (active.current) { setChecking(false); onCheckingChange?.(false); } }
  };
  return <div className="mt-3 rounded-md border border-slate-200 bg-slate-50 p-3">
    <label htmlFor={id} className="block text-sm font-semibold">{label}</label>
    <input id={id} type="file" multiple accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp"
      disabled={disabled || checking || files.length >= 5}
      onChange={(event) => {
        const incoming = Array.from(event.currentTarget.files ?? []);
        event.currentTarget.value = "";
        void add(incoming);
      }} className="mt-2 block max-w-full text-sm" />
    <p className="mt-1 text-xs text-slate-600">JPEG, 8-bit PNG, or static WebP. Up to 5 images, 4 MiB each, 12 MiB total, 4096 px per side and 16 megapixels.</p>
    <p role="status" aria-live="polite" className="mt-1 text-xs text-slate-600">
      {checking ? "Checking images…" : disabled ? "Uploading or saving…" : `${files.length} of 5 images selected`}
    </p>
    {error && <p role="alert" className="mt-2 text-sm text-red-700">{error}</p>}
    {files.length > 0 && <ul className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-5">
      {files.map((file, index) => <SelectedImage key={`${file.name}-${file.lastModified}-${index}`} file={file}
        disabled={disabled || checking} onRemove={() => { onChange(files.filter((_, position) => position !== index)); setError(null); }} />)}
    </ul>}
  </div>;
}
