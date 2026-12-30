"use client";

import { useEffect, useRef } from "react";

// A phone keyboard can pan and shrink the visual viewport without resizing 100dvh.
export function trackChatViewport(element: HTMLElement, viewport: VisualViewport) {
  function sync() {
    element.style.setProperty("--chat-height", viewport.height + "px");
    element.style.setProperty("--chat-top", viewport.offsetTop + "px");
  }

  sync();
  viewport.addEventListener("resize", sync);
  viewport.addEventListener("scroll", sync);
  return () => {
    viewport.removeEventListener("resize", sync);
    viewport.removeEventListener("scroll", sync);
    element.style.removeProperty("--chat-height");
    element.style.removeProperty("--chat-top");
  };
}

export function useChatViewport<T extends HTMLElement>(active: boolean) {
  const ref = useRef<T>(null);
  useEffect(() => {
    if (active && ref.current && window.visualViewport) {
      return trackChatViewport(ref.current, window.visualViewport);
    }
  }, [active]);
  return ref;
}
