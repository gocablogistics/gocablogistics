import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import Loader from "../components/Loader";

export default function Home() {
  const { user, loading } = useAuth();
  const navigate = useNavigate();

  const destination = user ? (user.role === "driver" ? "/driver" : "/rider") : "/login";

  // On a cold relaunch with a stored session, AuthContext's rehydration
  // (refresh token -> /auth/me) is still in flight here — `user` is still
  // null during that window, and LaunchScreen's own loading gate is
  // deliberately skipped whenever a refresh token exists in storage (see
  // App.tsx's shouldShowLaunchScreen), so nothing else was holding this
  // page back. Without this, a fast tap on Continue fired off the stale
  // null user and sent an already-logged-in returning user to /login
  // instead of straight back into their account. Once loading resolves
  // with a real user, skip this screen entirely too — a returning,
  // already-authenticated user shouldn't have to re-confirm intent to
  // open an app they already have an account in.
  useEffect(() => {
    if (!loading && user) navigate(destination, { replace: true });
  }, [loading, user, destination, navigate]);

  // `loading` can flip to false on the render *before* this effect actually
  // fires the navigate above — `user` is already set by then, so checking
  // it here too (not just `loading`) keeps the loader up through that one
  // extra render instead of letting the marketing page paint for a frame
  // first.
  if (loading || user) return <Loader />;

  // overflow-y-auto, not hidden: content is sized to fit exactly on a
  // normal phone viewport (no scrollbar appears there), but on a shorter
  // one — landscape, a larger accessibility font inflating the headline,
  // a shrinking mobile browser chrome bar — this lets the page scroll to
  // reach the Continue button instead of clipping the only way past this
  // screen with no way to recover it.
  return (
    <div
      className="relative w-full max-w-[480px] mx-auto overflow-y-auto overflow-x-hidden bg-[#20241f] flex flex-col text-slate-100"
      style={{ height: "calc(100svh - env(safe-area-inset-top) - env(safe-area-inset-bottom))" }}
    >
      <div className="relative bg-[#8c978f] pt-10 pb-16 px-6 flex flex-col items-center flex-[1.3] min-h-0 justify-between">
        {/* Logo */}
        <div className="flex flex-col items-center z-10 pt-2">
          <div className="flex items-center space-x-2">
            <img
              src="/gocab-logo.png"
              alt="GoCab"
              className="w-10 h-10 object-contain drop-shadow-md"
            />
            <div className="flex flex-col justify-center">
              <span className="text-white text-2xl font-bold tracking-tight leading-none">GoCab</span>
              <div className="flex items-center space-x-1 mt-0.5">
                <span className="w-4 h-[1.5px] bg-white/70" />
                <span className="text-white/90 text-[10px] tracking-widest font-medium uppercase">Logistics</span>
              </div>
            </div>
          </div>
        </div>

        {/* Rider illustration */}
        <div className="relative flex-1 min-h-0 w-full flex items-center justify-center animate-float z-10">
          <img
            src="/bike-rider.png"
            alt="GoCab Rider Illustration"
            className="max-h-full max-w-full object-contain drop-shadow-2xl"
          />
        </div>

        <div className="wave-divider">
          <svg viewBox="0 0 1200 120" preserveAspectRatio="none">
            <path
              d="M0,0 C150,90 350,-40 500,65 C650,140 900,10 1200,45 L1200,120 L0,120 Z"
              fill="#20241f"
            />
          </svg>
        </div>
      </div>

      <div className="relative bg-[#20241f] px-8 pt-2 pb-10 flex flex-col justify-between items-center text-center flex-1 min-h-0 z-20">
        <div className="flex items-center justify-center space-x-2 my-2">
          <span className="w-2.5 h-2.5 rounded-full bg-white opacity-80" />
          <span className="w-2.5 h-2.5 rounded-full bg-white opacity-80" />
          <span className="w-9 h-3 rounded-full bg-black" />
        </div>

        <div className="my-auto space-y-3 max-w-[320px]">
          <h1 className="text-white text-2xl sm:text-[26px] font-extrabold tracking-tight leading-snug">
            Bike Dispatch, <br />
            <span className="italic font-black text-white tracking-wide">On Demand</span>
          </h1>
          <p className="text-slate-300/80 text-sm font-normal leading-relaxed px-2">
            Parcels, packages, and people, moved fast by GoCab riders near you.
          </p>
        </div>

        <div className="w-full mt-10">
          {/* A plain button, not the slide-to-continue gesture this had
              before: that relied on the Pointer Events API, which turned
              out to be completely unsupported on some real budget Android
              WebViews (multiple testers reported it not responding at
              all) — a native click has worked on every browser/WebView for
              decades with zero custom event wiring, so it can't have that
              class of bug. appearance-none + flex centering: Safari's
              default <button> text-centering inside an explicit fixed
              height differs from Chrome's otherwise. */}
          <button
            type="button"
            onClick={() => navigate(destination)}
            className="appearance-none w-full h-[62px] bg-black text-white rounded-full flex items-center justify-center font-semibold text-base shadow-xl active:opacity-80"
          >
            Continue
          </button>
        </div>

      </div>
    </div>
  );
}
