import { useCallback, useEffect, useState } from 'react';

const STORAGE_KEY = 'wpms.sidebarOpen';
const MOBILE_QUERY = '(max-width: 900px)';

const readStored = (): boolean | null => {
  try {
    const v = window.localStorage.getItem(STORAGE_KEY);
    return v === null ? null : v === 'true';
  } catch {
    return null;
  }
};

const writeStored = (open: boolean) => {
  try {
    window.localStorage.setItem(STORAGE_KEY, String(open));
  } catch {
    /* storage unavailable – ignore */
  }
};

export const isMacPlatform = (): boolean =>
  typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

/**
 * Sidebar open/closed state, Claude-style:
 * - Desktop: sidebar collapses fully; choice is remembered between visits.
 * - Small screens: sidebar starts hidden and opens as an overlay.
 * - Cmd+B (Mac) / Ctrl+B (Windows/Linux) toggles it.
 */
export const useSidebar = () => {
  const [isMobile, setIsMobile] = useState<boolean>(() => window.matchMedia(MOBILE_QUERY).matches);
  const [isOpen, setIsOpen] = useState<boolean>(() =>
    window.matchMedia(MOBILE_QUERY).matches ? false : readStored() ?? true
  );

  useEffect(() => {
    const mq = window.matchMedia(MOBILE_QUERY);
    const onChange = (e: MediaQueryListEvent) => {
      setIsMobile(e.matches);
      setIsOpen(e.matches ? false : readStored() ?? true);
    };
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  const setOpen = useCallback(
    (open: boolean) => {
      setIsOpen(open);
      if (!isMobile) writeStored(open);
    },
    [isMobile]
  );

  const toggle = useCallback(() => setOpen(!isOpen), [isOpen, setOpen]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const mod = isMacPlatform() ? e.metaKey : e.ctrlKey;
      if (mod && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'b') {
        e.preventDefault();
        toggle();
      }
      if (e.key === 'Escape' && isMobile && isOpen) setOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [toggle, isMobile, isOpen, setOpen]);

  return { isOpen, isMobile, toggle, setOpen };
};
