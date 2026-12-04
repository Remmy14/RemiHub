import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { FormEvent, PointerEvent as ReactPointerEvent } from "react";
import {
  deleteBacklogItem, getBacklogItem, listBacklogItems, saveBacklogItem,
  sendBacklogToPlanning, reorderBacklogItems,
} from "./api/agentApi";
import type { BacklogItem, BacklogOrder, BacklogPriority } from "./api/agentApi";
import { focusBacklogEditButton, focusBacklogHandle, keyboardMove, moveItem } from "./backlogOrder";
import {
  confirmBacklogDiscard, confirmBacklogPromotion, confirmNewBacklogDraft, editorFromItem,
  hasUnsavedBacklogChanges, promoteBacklogItem, saveBacklogEditor,
} from "./backlogFlow";
import type { BacklogEditor } from "./backlogFlow";
import { AgentImagePicker, AgentSavedImages } from "./AgentImages";
import { backlogImageSaveOptions, canChangeImageContext } from "./agentImageFlow";
import type { BacklogImageMode } from "./agentImageFlow";

const emptyEditor: BacklogEditor = { title: "", prompt: "", priority: "Medium" };

export default function AgentBacklog({ onOpenCard, onDirtyChange }: {
  onOpenCard: (id: string) => void;
  onDirtyChange: (dirty: boolean) => void;
}) {
  const [items, setItems] = useState<BacklogItem[]>([]);
  const [order, setOrder] = useState<BacklogOrder>("custom");
  const [revision, setRevision] = useState(0);
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const [dropIndex, setDropIndex] = useState<number | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const drag = useRef<{ sourceId: string; original: BacklogItem[]; current: BacklogItem[] } | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const savingRef = useRef(false);
  const refreshId = useRef(0);
  const [editor, setEditor] = useState<BacklogEditor | null>(null);
  const [savedEditor, setSavedEditor] = useState<BacklogEditor | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [focusAfterSaveId, setFocusAfterSaveId] = useState<string | null>(null);
  const [images, setImages] = useState<File[]>([]);
  const [checkingImages, setCheckingImages] = useState(false);
  const [imageMode, setImageMode] = useState<BacklogImageMode>("preserve");

  useLayoutEffect(() => {
    if (!focusAfterSaveId || busy) return;
    focusBacklogEditButton(listRef.current, focusAfterSaveId);
    setFocusAfterSaveId(null);
  }, [focusAfterSaveId, busy]);

  const dirty = hasUnsavedBacklogChanges(editor, savedEditor) || images.length > 0 || imageMode !== "preserve" || checkingImages;
  const resetImages = () => { setImages([]); setImageMode("preserve"); };
  const beginNewDraft = () => {
    if (!confirmNewBacklogDraft(dirty, checkingImages, busy, window.confirm)) return;
    resetImages();
    setEditor({ ...emptyEditor });
    setSavedEditor({ ...emptyEditor });
  };
  useEffect(() => { onDirtyChange(dirty); }, [dirty, onDirtyChange]);
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (dirty) { event.preventDefault(); event.returnValue = ""; }
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const refresh = useCallback(async (showLoading = true) => {
    const requestId = ++refreshId.current;
    if (showLoading) setLoading(true);
    try {
      const result = await listBacklogItems(order);
      if (requestId === refreshId.current) {
        setItems(result.data); setRevision(result.revision); setError(null);
      }
    }
    catch (caught) {
      if (requestId === refreshId.current) setError(caught instanceof Error ? caught.message : "Unable to load backlog.");
    }
    finally { if (requestId === refreshId.current && showLoading) setLoading(false); }
  }, [order]);
  useEffect(() => { void refresh(); }, [refresh]);

  const persistOrder = async (next: BacklogItem[], previous: BacklogItem[], movedId: string, keyboard = false) => {
    if (next === previous || savingRef.current) return;
    savingRef.current = true;
    setBusy(true);
    setItems(next);
    try {
      setRevision(await reorderBacklogItems(next.map((item) => item.id), revision));
      setError(null);
      const moved = next.findIndex((item) => item.id === movedId);
      setAnnouncement(`Backlog order saved. ${next[moved]?.title ?? "Item"} is position ${moved + 1}.`);
    } catch (caught) {
      setItems(previous);
      await refresh();
      setError(caught instanceof Error ? `Unable to save backlog order: ${caught.message}. Current order reloaded.` : "Unable to save backlog order. Current order reloaded.");
      setAnnouncement("Backlog order could not be saved. Current order reloaded.");
    } finally {
      savingRef.current = false;
      setBusy(false);
      if (keyboard) requestAnimationFrame(() => focusBacklogHandle(listRef.current, movedId));
    }
  };

  const handlePointerDown = (event: ReactPointerEvent<HTMLButtonElement>, id: string) => {
    if (busy || savingRef.current || loading || order !== "custom" || event.button !== 0) return;
    listRef.current?.setPointerCapture(event.pointerId);
    drag.current = { sourceId: id, original: items, current: items };
    setDraggingId(id);
    setDropIndex(items.findIndex((item) => item.id === id));
  };

  const handlePointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    const target = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>("[data-backlog-id]");
    const targetId = target?.dataset.backlogId;
    if (!targetId) return;
    const next = moveItem(drag.current.current, drag.current.sourceId, targetId);
    if (next !== drag.current.current) {
      drag.current.current = next;
      setItems(next);
      setDropIndex(next.findIndex((item) => item.id === drag.current?.sourceId));
    }
  };

  const handlePointerUp = () => {
    const active = drag.current;
    drag.current = null;
    setDraggingId(null);
    setDropIndex(null);
    if (active && active.current.map((item) => item.id).join() !== active.original.map((item) => item.id).join()) {
      void persistOrder(active.current, active.original, active.sourceId);
    }
  };

  const handlePointerCancel = () => {
    if (drag.current) setItems(drag.current.original);
    drag.current = null;
    setDraggingId(null);
    setDropIndex(null);
  };

  const moveByKeyboard = (id: string, key: string) => {
    if (busy || savingRef.current || loading || order !== "custom") return;
    const next = keyboardMove(items, id, key);
    if (next) void persistOrder(next, items, id, true);
  };

  const closeEditor = () => {
    if (checkingImages) return;
    if (!confirmBacklogDiscard(dirty, window.confirm)) return;
    const editedId = editor?.id;
    setEditor(null);
    setSavedEditor(null);
    resetImages();
    if (editedId) requestAnimationFrame(() => focusBacklogEditButton(listRef.current, editedId));
  };

  const edit = async (id: string) => {
    if (busy || checkingImages || !confirmBacklogDiscard(dirty, window.confirm)) return;
    setBusy(true);
    try {
      const item = await getBacklogItem(id);
      const next = editorFromItem(item);
      setEditor(next);
      setSavedEditor(next);
      resetImages();
      setError(null);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to open item."); }
    finally { setBusy(false); }
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (!editor || busy || checkingImages || (editor.id && imageMode === "replace" && !images.length)) return;
    setBusy(true);
    try {
      const editedId = editor.id;
      await saveBacklogEditor(editor, saveBacklogItem,
        backlogImageSaveOptions(imageMode, images, Boolean(editor.id)));
      setEditor(null);
      setSavedEditor(null);
      resetImages();
      await refresh(false);
      if (editedId) setFocusAfterSaveId(editedId);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to save item."); }
    finally { setBusy(false); }
  };

  const remove = async (item: BacklogItem) => {
    if (busy || checkingImages || (editor?.id === item.id && !confirmBacklogDiscard(dirty, window.confirm)) ||
        !window.confirm(`Delete backlog item “${item.title}”?`)) return;
    setBusy(true);
    try {
      await deleteBacklogItem(item.id);
      if (editor?.id === item.id) { setEditor(null); setSavedEditor(null); resetImages(); }
      await refresh();
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to delete item."); }
    finally { setBusy(false); }
  };

  const promote = async (item: BacklogItem) => {
    if (busy || checkingImages || !confirmBacklogPromotion(item.title, dirty, window.confirm)) return;
    setBusy(true);
    try {
      await promoteBacklogItem(item, sendBacklogToPlanning,
        (id) => setItems((current) => current.filter((entry) => entry.id !== id)), onOpenCard);
      setEditor(null);
      setSavedEditor(null);
      resetImages();
      await refresh();
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to send item to Planning."); }
    finally { setBusy(false); }
  };

  const editorForm = editor && <form onSubmit={(event) => void save(event)} className="min-w-0 space-y-3 rounded-md border border-slate-200 bg-white p-4 shadow-sm">
      <h3 className="font-bold">{editor.id ? "Edit Backlog Item" : "New Backlog Item"}</h3>
      {error && <div role="alert" className="rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-800">{error}</div>}
      <label className="block text-sm font-semibold">Title
        <input autoFocus required value={editor.title} onChange={(event) => setEditor({ ...editor, title: event.target.value })}
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-base" />
      </label>
      {editor.title.length > 160 && <p role="alert" className="text-sm text-red-700">Title must be at most 160 characters.</p>}
      <label className="block text-sm font-semibold">Full prompt
        <textarea required value={editor.prompt} onChange={(event) => setEditor({ ...editor, prompt: event.target.value })}
          className="mt-1 min-h-64 w-full rounded-md border border-slate-300 px-3 py-2 text-base" />
      </label>
      <div className="text-right text-xs text-slate-500">{editor.prompt.length.toLocaleString()} / 20,000 characters</div>
      {editor.prompt.length > 20000 && <p role="alert" className="text-sm text-red-700">Prompt must be at most 20,000 characters.</p>}
      <label className="block text-sm font-semibold">Priority
        <select value={editor.priority} onChange={(event) => setEditor({ ...editor, priority: event.target.value as BacklogPriority })}
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-base">
          <option>High</option><option>Medium</option><option>Low</option>
        </select>
      </label>
      {editor.id && imageMode === "preserve" && <>
        <AgentSavedImages attachments={editor.attachments} />
        <p className="text-xs text-slate-600">Saved images stay attached unless you explicitly replace or remove the complete set.</p>
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={busy} onClick={() => { setImageMode("replace"); setImages([]); }}
            className="rounded border px-3 py-2 text-sm font-semibold">Replace images</button>
          {Boolean(editor.attachments?.length) && <button type="button" disabled={busy} onClick={() => { setImageMode("remove"); setImages([]); }}
            className="rounded border px-3 py-2 text-sm font-semibold">Remove all images</button>}
        </div>
      </>}
      {editor.id && imageMode !== "preserve" && <div className="rounded border border-blue-200 bg-blue-50 p-3">
        <p className="text-sm font-semibold">{imageMode === "remove" ? "All saved images will be removed when you save." : "New images will replace the complete saved set."}</p>
        <button type="button" disabled={!canChangeImageContext(checkingImages, busy)}
          onClick={() => { if (canChangeImageContext(checkingImages, busy)) resetImages(); }}
          className="mt-2 rounded border px-3 py-2 text-sm font-semibold">Keep saved images</button>
      </div>}
      {(!editor.id || imageMode === "replace") && <AgentImagePicker files={images} onChange={setImages} onCheckingChange={setCheckingImages}
        disabled={busy} label={imageMode === "replace" ? "Choose replacement images (at least one)" : "Attach images (optional)"} />}
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy || checkingImages || !editor.title.trim() || !editor.prompt.trim() || editor.title.length > 160 || editor.prompt.length > 20000 || (imageMode === "replace" && !images.length)}
          className="rounded-md bg-blue-600 px-4 py-2 text-sm font-bold text-white disabled:opacity-50">{busy ? "Saving…" : "Save to Backlog"}</button>
        <button type="button" onClick={closeEditor} disabled={busy || checkingImages} className="rounded-md border border-slate-300 px-4 py-2 text-sm font-bold">Cancel</button>
      </div>
    </form>;

  return <section className="space-y-4" aria-label="Agent backlog">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h2 className="text-xl font-black text-slate-950">Backlog</h2>
        <p className="text-sm text-slate-600">Saved requests stay inactive until you send one to Planning.</p>
      </div>
      <button type="button" disabled={busy || checkingImages} onClick={beginNewDraft}
        className="rounded-md bg-slate-950 px-4 py-2 text-sm font-bold text-white disabled:opacity-50">New Backlog Item</button>
    </div>
    {error && !editor && <div role="alert" className="rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-800">{error}</div>}
    {editor && !editor.id && editorForm}
    <label className="flex items-center gap-2 text-sm font-semibold">Sort by
      <select value={order} disabled={busy || !!draggingId} onChange={(event) => setOrder(event.target.value as BacklogOrder)}
        className="rounded-md border border-slate-300 bg-white px-3 py-2">
        <option value="custom">Custom Order</option><option value="priority">Priority</option><option value="created_at">Newest first</option>
      </select>
    </label>
    {order === "custom" && items.length > 1 && <p className="text-xs text-slate-600">Drag a handle to reorder. On a keyboard, focus a handle and press ↑ or ↓.</p>}
    <p className="sr-only" role="status" aria-live="polite">{announcement}</p>
    {loading ? <p className="text-sm text-slate-600">Loading backlog…</p> : items.length === 0 ?
      <div className="rounded-md border border-slate-200 bg-white p-6 text-center shadow-sm">
        <p className="mb-3 text-sm text-slate-600">No saved backlog items yet.</p>
        <button type="button" disabled={busy || checkingImages} onClick={beginNewDraft}
          className="rounded-md bg-blue-600 px-4 py-2 text-sm font-bold text-white disabled:opacity-50">New Backlog Item</button>
      </div> : <div ref={listRef} onPointerMove={handlePointerMove} onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerCancel} className={order === "custom" ? "grid gap-3" : "grid gap-3 md:grid-cols-2"}>
        {items.map((item, index) => <div key={item.id} className="min-w-0">
          {draggingId && dropIndex === index && <div aria-hidden="true" className="mb-2 flex items-center gap-2 text-xs font-bold text-blue-700">
            <span className="h-1 flex-1 rounded-full bg-blue-600" />Drop here<span className="h-1 flex-1 rounded-full bg-blue-600" />
          </div>}
          {editor?.id === item.id ? editorForm : <article data-backlog-id={item.id} className={`min-w-0 rounded-md border bg-white p-4 shadow-sm ${draggingId === item.id ? "border-blue-500 bg-blue-50 shadow-lg ring-2 ring-blue-200" : "border-slate-200"}`}>
          <div className="flex items-start justify-between gap-2">
            <div className="flex min-w-0 items-center gap-3">
              {order === "custom" && <>
                <button type="button" data-backlog-handle-id={item.id} disabled={items.length < 2}
                  aria-disabled={busy || loading} aria-label={`Move ${item.title}; position ${index + 1} of ${items.length}. Use arrow keys to reorder.`}
                  onKeyDown={(event) => {
                    if (event.key === "ArrowUp" || event.key === "ArrowDown") {
                      event.preventDefault(); moveByKeyboard(item.id, event.key);
                    }
                  }}
                  onPointerDown={(event) => handlePointerDown(event, item.id)}
                  className="shrink-0 cursor-grab touch-none rounded border border-slate-300 px-2 py-2 text-slate-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-700 disabled:cursor-default disabled:opacity-50 active:cursor-grabbing">☰</button>
                <span className="text-sm font-bold text-slate-500">{index + 1}.</span>
              </>}
              <h3 className="font-bold text-slate-950">{item.title}</h3>
            </div>
            <span className="rounded bg-slate-100 px-2 py-1 text-xs font-bold">{item.priority}</span>
          </div>
          <p className="mt-1 text-xs text-slate-500">Updated {new Date(item.updated_at).toLocaleDateString()}</p>
          <p className="mt-3 line-clamp-3 whitespace-pre-wrap text-sm text-slate-700">{item.prompt}</p>
          <AgentSavedImages attachments={item.attachments} />
          <div className="mt-4 flex flex-wrap gap-2">
          <button type="button" data-backlog-edit-id={item.id} disabled={busy || checkingImages} onClick={() => void edit(item.id)} className="rounded border px-3 py-2 text-sm font-semibold">Edit</button>
            <button type="button" disabled={busy || checkingImages} onClick={() => void remove(item)} className="rounded border px-3 py-2 text-sm font-semibold">Delete</button>
            <button type="button" disabled={busy || checkingImages} onClick={() => void promote(item)} className="rounded bg-blue-600 px-3 py-2 text-sm font-bold text-white disabled:opacity-50">{busy ? "Working…" : "Send to Planning"}</button>
          </div>
          </article>}
        </div>)}
      </div>}
  </section>;
}
