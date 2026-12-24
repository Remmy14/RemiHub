// Focus a newly mounted Humidor task only when an explicit navigation requested it.
// A missing target is expected while batch details are loading.
export function focusHumidorTarget(root: ParentNode, name: string): boolean {
  const target = Array.from(root.querySelectorAll<HTMLElement>('[data-hum-focus]'))
    .find(element => element.dataset.humFocus === name);
  if (!target) return false;
  target.scrollIntoView({ block: 'start' });
  const heading = target.matches('h1,h2') ? target : target.querySelector<HTMLElement>('h1,h2');
  const origin = heading ?? target.querySelector<HTMLElement>('button') ?? target;
  if (!origin.hasAttribute('tabindex')) origin.setAttribute('tabindex', '-1');
  origin.focus({ preventScroll: true });
  return true;
}

export function restoreHumidorFocus(origin: HTMLElement | null, fallback: HTMLElement | null): void {
  const destination = origin?.isConnected ? origin : fallback;
  destination?.scrollIntoView({ block: 'center' });
  destination?.focus({ preventScroll: true });
}

export function closePlacementMenus(root: ParentNode, except?: HTMLDetailsElement): void {
  root.querySelectorAll<HTMLDetailsElement>('details.hum-more[open]').forEach(menu => {
    if (menu !== except) menu.open = false;
  });
}

export function dismissPlacementMenuOnEscape(root: ParentNode, event: KeyboardEvent): boolean {
  if (event.key !== 'Escape') return false;
  const open = root.querySelector<HTMLDetailsElement>('details.hum-more[open]');
  if (!open) return false;
  event.preventDefault();
  event.stopPropagation();
  const trigger = open.querySelector<HTMLElement>('summary');
  closePlacementMenus(root);
  trigger?.focus({ preventScroll: true });
  return true;
}

export function focusPlacementOrInventory(root: ParentNode, placementId: string): boolean {
  const trigger = Array.from(root.querySelectorAll<HTMLElement>('[data-hum-placement-trigger]'))
    .find(element => element.dataset.humPlacementTrigger === placementId);
  if (trigger?.isConnected) {
    trigger.scrollIntoView({ block: 'center' });
    trigger.focus({ preventScroll: true });
    return true;
  }
  return focusHumidorTarget(root, 'inventory');
}
