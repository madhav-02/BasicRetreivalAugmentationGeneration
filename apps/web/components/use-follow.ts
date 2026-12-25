"use client";

import { type UIEvent, useCallback, useRef } from "react";

const NEAR_THE_END = 40; // pixels

/**
 * Keeps the end of a growing text in view, until you scroll up to read. Scrolling back down
 * to the end carries on. Give `scroller` and `onScroll` to the element that scrolls, whose
 * only child holds the text.
 */
export function useFollow() {
  const element = useRef<HTMLElement | null>(null);
  const following = useRef(true);
  const lastTop = useRef(0);

  const toEnd = useCallback(() => {
    const current = element.current;
    if (current !== null && following.current) {
      current.scrollTop = current.scrollHeight;
    }
  }, []);

  const scroller = useCallback(
    (current: HTMLElement | null) => {
      if (current === null) return;
      element.current = current;
      const observer = new ResizeObserver(toEnd);
      observer.observe(current); // the window or the question box changed size
      if (current.firstElementChild) observer.observe(current.firstElementChild);
      return () => {
        observer.disconnect();
        element.current = null;
      };
    },
    [toEnd],
  );

  const onScroll = useCallback((event: UIEvent<HTMLElement>) => {
    const { scrollTop, scrollHeight, clientHeight } = event.currentTarget;
    if (scrollHeight - clientHeight - scrollTop <= NEAR_THE_END) {
      following.current = true;
    } else if (scrollTop < lastTop.current) {
      // Not whenever the end is out of view: that also happens when more text arrives.
      following.current = false;
    }
    lastTop.current = scrollTop;
  }, []);

  /** Goes to the end and stays there, wherever you had scrolled to. */
  const follow = useCallback(() => {
    following.current = true;
    toEnd();
  }, [toEnd]);

  return { scroller, onScroll, follow };
}
