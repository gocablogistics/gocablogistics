import { useEffect, useRef, useState } from "react";

interface SlideToContinueProps {
  label: string;
  successLabel: string;
  onComplete: () => void;
}

export default function SlideToContinue({ label, successLabel, onComplete }: SlideToContinueProps) {
  const trackRef = useRef<HTMLDivElement>(null);
  const knobRef = useRef<HTMLDivElement>(null);
  const draggingRef = useRef(false);
  const activePointerIdRef = useRef<number | null>(null);
  const startXRef = useRef(0);
  const maxTranslateRef = useRef(0);
  const completeTimeoutRef = useRef<number | null>(null);

  const [translateX, setTranslateX] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [succeeded, setSucceeded] = useState(false);

  function measureMaxTranslate() {
    const track = trackRef.current;
    const knob = knobRef.current;
    if (!track || !knob) return;
    maxTranslateRef.current = track.offsetWidth - knob.offsetWidth - 12;
  }

  // Keyboard/screen-reader activation (handleKnobKeyDown) never fires
  // handlePointerDown, so measure once up front too — otherwise
  // maxTranslateRef.current stays 0 and the slide-in animation has
  // nowhere to translate to. Also re-measure on resize/rotation: without
  // it, activating via keyboard after a viewport change animates to a
  // stale pre-resize track width instead of the control's current bounds.
  useEffect(() => {
    measureMaxTranslate();
    window.addEventListener("resize", measureMaxTranslate);
    return () => {
      window.removeEventListener("resize", measureMaxTranslate);
      // Without this, a slide that completes right as this component
      // unmounts (e.g. Home's own effect navigates away first because
      // auth state resolved mid-animation) still fires the stale
      // onComplete 500ms later — on Home.tsx that's a bare `navigate()`
      // with no `replace`, so it could yank an already-redirected user
      // back to wherever this slide was pointed at.
      if (completeTimeoutRef.current !== null) window.clearTimeout(completeTimeoutRef.current);
    };
  }, []);

  function handlePointerDown(e: React.PointerEvent) {
    if (succeeded) return;
    // Ignore a second finger/pointer landing on the knob mid-drag — letting
    // it through overwrites startXRef and corrupts the first pointer's drag
    // math, and the second pointer's up/cancel then clears draggingRef out
    // from under the still-active first one.
    if (draggingRef.current) return;
    measureMaxTranslate();
    if (!trackRef.current || !knobRef.current) return;
    draggingRef.current = true;
    activePointerIdRef.current = e.pointerId;
    startXRef.current = e.clientX;
    setDragging(true);
    (e.target as Element).setPointerCapture(e.pointerId);
  }

  function handlePointerMove(e: React.PointerEvent) {
    if (!draggingRef.current || e.pointerId !== activePointerIdRef.current) return;
    const walk = e.clientX - startXRef.current;
    const clamped = Math.max(0, Math.min(walk, maxTranslateRef.current));
    setTranslateX(clamped);
  }

  function complete() {
    if (succeeded) return;
    setSucceeded(true);
    setTranslateX(maxTranslateRef.current);
    completeTimeoutRef.current = window.setTimeout(onComplete, 500);
  }

  function finishDrag(e: React.PointerEvent) {
    if (!draggingRef.current || e.pointerId !== activePointerIdRef.current) return;
    draggingRef.current = false;
    activePointerIdRef.current = null;
    setDragging(false);

    // Only a real drag past 65% of the track completes it — a plain tap
    // deliberately does nothing here (that's the point of a slide-to-
    // confirm control: filtering out accidental taps), so keyboard/
    // screen-reader activation (handleKnobKeyDown) is the only shortcut.
    // The `> 0` guard matters on a layout where the knob is nearly as
    // wide as the track (long label, narrow viewport): maxTranslateRef
    // would be <= 0, translateX stays clamped to 0, and 0 is greater than
    // a *negative* threshold — without this guard that falsely completes
    // on pointer-up with no movement at all.
    if (maxTranslateRef.current > 0 && translateX > maxTranslateRef.current * 0.65) {
      complete();
    } else {
      setTranslateX(0);
    }
  }

  function handleKnobKeyDown(e: React.KeyboardEvent) {
    if (e.key !== "Enter" && e.key !== " ") return;
    e.preventDefault();
    complete();
  }

  // A screen reader's own activation gesture (VoiceOver/TalkBack
  // double-tap) fires a native `click` on the focused element, not a
  // pointerdown/move/up drag sequence and not a physical keydown — without
  // this, a touch screen-reader user could never get past this control at
  // all (the plain <button> this replaced responded to any click; this
  // drag control didn't). `detail === 0` is the standard way to tell a
  // real pointer-derived click (detail >= 1) apart from one synthesized by
  // assistive tech or a `.click()` call, so a plain tap still doesn't
  // complete the slide — only AT activation does.
  function handleKnobClick(e: React.MouseEvent) {
    if (e.detail !== 0) return;
    complete();
  }

  const progress = maxTranslateRef.current > 0 ? translateX / maxTranslateRef.current : 0;

  return (
    <div
      ref={trackRef}
      className="relative w-full h-[62px] bg-white rounded-full p-1.5 flex items-center justify-between select-none shadow-xl"
    >
      <div
        ref={knobRef}
        role="button"
        tabIndex={0}
        aria-label={label}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={finishDrag}
        onPointerCancel={finishDrag}
        onKeyDown={handleKnobKeyDown}
        onClick={handleKnobClick}
        className="h-full bg-black text-white px-7 rounded-full flex items-center justify-center font-semibold text-sm z-10 shadow-md cursor-grab active:cursor-grabbing touch-none"
        style={{
          transform: `translateX(${translateX}px)`,
          transition: dragging ? "none" : "transform 0.3s ease",
        }}
      >
        <span>{label}</span>
      </div>

      <div
        className="flex items-center space-x-2 pr-6 text-neutral-800 font-medium italic text-sm"
        style={{ opacity: 1 - progress, transition: dragging ? "none" : "opacity 0.3s ease" }}
      >
        <span>Slide</span>
        <i className="fa-solid fa-arrow-right text-xs" />
      </div>

      <div
        className="absolute inset-0 bg-[#1be451] rounded-full flex items-center justify-center font-bold text-neutral-900 text-base pointer-events-none transition-opacity duration-300"
        style={{ opacity: succeeded ? 1 : 0 }}
      >
        <span>{successLabel}</span>
      </div>
    </div>
  );
}
