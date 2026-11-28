/**
 * The squircle used by the mono theme's SVG figures (visual-explainer kit.js `sqrect`).
 * CSS `corner-shape: squircle` handles HTML boxes; use this for SVG shapes that need the same curve.
 *
 * Each corner is one cubic whose handles end 0.09r from the corner, matching the superellipse
 * at its ends and midpoint. A squircle reads smaller than a circle at the same radius, so r grows by 1.4.
 */
const f = (n: number) => +n.toFixed(2)

export function squirclePath(x: number, y: number, w: number, h: number, radius: number): string {
  const r = Math.min(radius * 1.4, w / 2, h / 2)
  const k = r * 0.09
  const X = x + w
  const Y = y + h
  return (
    `M${f(x + r)} ${f(y)}H${f(X - r)}` +
    `C${f(X - k)} ${f(y)} ${f(X)} ${f(y + k)} ${f(X)} ${f(y + r)}V${f(Y - r)}` +
    `C${f(X)} ${f(Y - k)} ${f(X - k)} ${f(Y)} ${f(X - r)} ${f(Y)}H${f(x + r)}` +
    `C${f(x + k)} ${f(Y)} ${f(x)} ${f(Y - k)} ${f(x)} ${f(Y - r)}V${f(y + r)}` +
    `C${f(x)} ${f(y + k)} ${f(x + k)} ${f(y)} ${f(x + r)} ${f(y)}Z`
  )
}
