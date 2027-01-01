/** Decorative brand activity indicator. The surrounding action/status supplies its accessible name. */
export function CloudLoader({ size = 20, contrast = false }: { size?: number; contrast?: boolean }) {
  return (
    <picture
      data-cloud-loader=""
      aria-hidden="true"
      className={`inline-flex shrink-0 items-center justify-center align-middle ${contrast ? "rounded bg-white" : ""}`}
    >
      <source media="(prefers-reduced-motion: no-preference)" srcSet="/branding/octalve-cloud-loader.gif" />
      {/* eslint-disable-next-line @next/next/no-img-element -- Native picture selects the static fallback without JavaScript. */}
      <img src="/branding/octalve-cloud-loader.svg" alt="" width={size} height={size} className="block object-contain" decoding="async" />
    </picture>
  );
}
