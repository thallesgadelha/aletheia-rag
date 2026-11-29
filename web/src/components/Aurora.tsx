/** Slow, blurred colour fields behind the stage — ambient light, never in the way. */
export function Aurora() {
  return (
    <div aria-hidden className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
      <div className="absolute -top-40 left-1/2 h-[38rem] w-[60rem] -translate-x-1/2 animate-aurora rounded-full bg-[radial-gradient(closest-side,rgb(167_139_250/0.35),transparent)] blur-3xl dark:bg-[radial-gradient(closest-side,rgb(99_102_241/0.28),transparent)]" />
      <div className="absolute top-24 -left-40 h-[28rem] w-[34rem] animate-aurora rounded-full bg-[radial-gradient(closest-side,rgb(251_191_36/0.22),transparent)] blur-3xl [animation-delay:-7s] dark:bg-[radial-gradient(closest-side,rgb(245_158_11/0.12),transparent)]" />
      <div className="absolute -right-32 bottom-0 h-[30rem] w-[36rem] animate-aurora rounded-full bg-[radial-gradient(closest-side,rgb(56_189_248/0.18),transparent)] blur-3xl [animation-delay:-13s] dark:bg-[radial-gradient(closest-side,rgb(56_189_248/0.1),transparent)]" />
      <div className="absolute inset-0 bg-[linear-gradient(to_bottom,transparent,var(--color-canvas)_85%)] dark:bg-[linear-gradient(to_bottom,transparent,var(--color-canvas-dark)_85%)]" />
    </div>
  );
}
