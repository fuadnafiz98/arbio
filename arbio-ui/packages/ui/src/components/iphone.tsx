import * as React from "react"
import { cn } from "cn"

const PHONE_WIDTH = 433
const PHONE_HEIGHT = 882
const SCREEN_X = 18.5
const SCREEN_Y = 17.5
const SCREEN_WIDTH = 396
const SCREEN_HEIGHT = 847
const SCREEN_RADIUS = 56

const LEFT_PCT = (SCREEN_X / PHONE_WIDTH) * 100
const TOP_PCT = (SCREEN_Y / PHONE_HEIGHT) * 100
const WIDTH_PCT = (SCREEN_WIDTH / PHONE_WIDTH) * 100
const HEIGHT_PCT = (SCREEN_HEIGHT / PHONE_HEIGHT) * 100
const RADIUS_H = (SCREEN_RADIUS / SCREEN_WIDTH) * 100
const RADIUS_V = (SCREEN_RADIUS / SCREEN_HEIGHT) * 100

export interface IphoneProps extends React.HTMLAttributes<HTMLDivElement> {
  src?: string
  videoSrc?: string
  /** Show the iPhone 18 Pro Max status bar & Dynamic Island when rendering interactive children. */
  showStatusBar?: boolean
  /** Show the subtle bottom home indicator bar when rendering interactive children. */
  showHomeIndicator?: boolean
  /** Clock string shown in the status bar. */
  statusTime?: string
}

export function Iphone({
  src,
  videoSrc,
  children,
  showStatusBar = true,
  showHomeIndicator = true,
  statusTime = "10:00",
  className,
  style,
  ...props
}: IphoneProps) {
  const uid = React.useId().replace(/[^a-zA-Z0-9-]/g, "")
  const punchMaskId = `iphone-punch-${uid}`
  const hasChildren = children !== undefined && children !== null
  const hasVideo = !hasChildren && !!videoSrc
  const hasImage = !hasChildren && !hasVideo && !!src
  const hasScreenContent = hasChildren || hasVideo || hasImage

  return (
    <div
      data-slot="iphone"
      className={cn("relative inline-block w-full align-middle leading-none", className)}
      style={{
        aspectRatio: `${PHONE_WIDTH}/${PHONE_HEIGHT}`,
        ...style,
      }}
      {...props}
    >
      {hasChildren && (
        <div
          className="corner-round absolute z-10 flex flex-col overflow-hidden bg-background"
          style={{
            left: `${LEFT_PCT}%`,
            top: `${TOP_PCT}%`,
            width: `${WIDTH_PCT}%`,
            height: `${HEIGHT_PCT}%`,
            borderRadius: `${RADIUS_H}% / ${RADIUS_V}%`,
          }}
        >
          {showStatusBar && (
            <div
              aria-hidden="true"
              className="pointer-events-none flex h-9 shrink-0 items-center justify-between bg-background px-5 pt-1.5 text-title select-none"
            >
              <span className="text-[11px] font-semibold tracking-tight tabular-nums">
                {statusTime}
              </span>
              {/* iPhone 18 Pro Max compact Dynamic Island */}
              <div className="flex h-[18px] w-[74px] items-center justify-end rounded-full bg-sidebar pr-2 ring-1 ring-border/80">
                <span className="size-[7px] rounded-full bg-chip ring-1 ring-border/70" />
              </div>
              <div className="flex items-center gap-1.5 text-title/85">
                <svg width="13" height="9" viewBox="0 0 13 9" fill="none">
                  <rect x="0.5" y="5.5" width="2" height="3" rx="0.6" fill="currentColor" />
                  <rect x="3.8" y="3.8" width="2" height="4.7" rx="0.6" fill="currentColor" />
                  <rect x="7.1" y="2.1" width="2" height="6.4" rx="0.6" fill="currentColor" />
                  <rect x="10.4" y="0.5" width="2" height="8" rx="0.6" fill="currentColor" />
                </svg>
                <svg width="18" height="9" viewBox="0 0 18 9" fill="none">
                  <rect
                    x="0.6"
                    y="0.6"
                    width="14.3"
                    height="7.8"
                    rx="2.1"
                    stroke="currentColor"
                    strokeOpacity="0.45"
                    strokeWidth="1"
                  />
                  <rect x="2.1" y="2.1" width="11.3" height="4.8" rx="1" fill="currentColor" />
                  <path
                    d="M16 3.1v2.8a1.2 1.2 0 0 0 0-2.8Z"
                    fill="currentColor"
                    fillOpacity="0.45"
                  />
                </svg>
              </div>
            </div>
          )}

          <div className="relative min-h-0 flex-1 overflow-hidden">{children}</div>

          {showHomeIndicator && (
            <div
              aria-hidden="true"
              className="pointer-events-none flex h-4 shrink-0 items-center justify-center bg-background select-none"
            >
              <span className="h-[3.5px] w-[34%] rounded-full bg-foreground/20" />
            </div>
          )}
        </div>
      )}

      {hasVideo && (
        <div
          className="corner-round pointer-events-none absolute z-0 overflow-hidden"
          style={{
            left: `${LEFT_PCT}%`,
            top: `${TOP_PCT}%`,
            width: `${WIDTH_PCT}%`,
            height: `${HEIGHT_PCT}%`,
            borderRadius: `${RADIUS_H}% / ${RADIUS_V}%`,
          }}
        >
          <video
            className="block size-full object-cover"
            src={videoSrc}
            autoPlay
            loop
            muted
            playsInline
            preload="metadata"
          />
        </div>
      )}

      {hasImage && (
        <div
          className="corner-round pointer-events-none absolute z-0 overflow-hidden"
          style={{
            left: `${LEFT_PCT}%`,
            top: `${TOP_PCT}%`,
            width: `${WIDTH_PCT}%`,
            height: `${HEIGHT_PCT}%`,
            borderRadius: `${RADIUS_H}% / ${RADIUS_V}%`,
          }}
        >
          <img src={src} alt="" className="block size-full object-cover object-top" />
        </div>
      )}

      <svg
        viewBox={`0 0 ${PHONE_WIDTH} ${PHONE_HEIGHT}`}
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 z-20 size-full drop-shadow-[0_14px_32px_rgba(0,0,0,0.22)]"
        style={{ transform: "translateZ(0)" }}
      >
        <defs>
          <mask id={punchMaskId} maskUnits="userSpaceOnUse">
            <rect x="0" y="0" width={PHONE_WIDTH} height={PHONE_HEIGHT} fill="white" />
            <rect
              x={SCREEN_X}
              y={SCREEN_Y}
              width={SCREEN_WIDTH}
              height={SCREEN_HEIGHT}
              rx={SCREEN_RADIUS}
              ry={SCREEN_RADIUS}
              fill="black"
            />
          </mask>
        </defs>

        {/* Titanium outer rail & side hardware buttons */}
        <g mask={hasScreenContent ? `url(#${punchMaskId})` : undefined}>
          <path
            d="M2.5 73C2.5 32.9594 34.9594 0.5 75 0.5H357C397.041 0.5 429.5 32.9594 429.5 73V809C429.5 849.041 397.041 881.5 357 881.5H75C34.9594 881.5 2.5 849.041 2.5 809V73Z"
            className="fill-chip stroke-border"
            strokeWidth="1"
          />
          {/* Action button */}
          <path
            d="M0 171C0 170.448 0.447715 170 1 170H2.5V204H1C0.447715 204 0 203.552 0 203V171Z"
            className="fill-chip-hover"
          />
          {/* Volume up */}
          <path
            d="M0.5 234C0.5 233.448 0.947715 233 1.5 233H2.5V300H1.5C0.947715 300 0.5 299.552 0.5 299V234Z"
            className="fill-chip-hover"
          />
          {/* Volume down */}
          <path
            d="M0.5 319C0.5 318.448 0.947715 318 1.5 318H2.5V385H1.5C0.947715 385 0.5 384.552 0.5 384V319Z"
            className="fill-chip-hover"
          />
          {/* Side power button */}
          <path
            d="M429.5 279H431.5C432.052 279 432.5 279.448 432.5 280V384C432.5 384.552 432.052 385 431.5 385H429.5V279Z"
            className="fill-chip-hover"
          />
          {/* Camera Control button (Pro Max right lower edge) */}
          <path
            d="M429.5 558H431C431.552 558 432 558.448 432 559V628C432 628.552 431.552 629 431 629H429.5V558Z"
            className="fill-chip-hover"
          />
          {/* Inner bezel */}
          <path
            d="M6.5 74C6.5 35.6162 37.6162 4.5 76 4.5H356C394.384 4.5 425.5 35.6162 425.5 74V808C425.5 846.384 394.384 877.5 356 877.5H76C37.6162 877.5 6.5 846.384 6.5 808V74Z"
            className="fill-panel"
          />
        </g>

        {/* Earpiece micro-slit */}
        <path
          opacity="0.55"
          d="M180 6H252V6.6C252 7.5 251.2 8.2 250.3 8.2H181.7C180.8 8.2 180 7.5 180 6.6V6Z"
          className="fill-muted-foreground/45"
        />

        {/* Hairline screen glass edge */}
        <rect
          x={SCREEN_X}
          y={SCREEN_Y}
          width={SCREEN_WIDTH}
          height={SCREEN_HEIGHT}
          rx={SCREEN_RADIUS}
          ry={SCREEN_RADIUS}
          className={cn(
            "stroke-border stroke-[1]",
            hasScreenContent ? "fill-none" : "fill-background"
          )}
        />

        {/* Static SVG Dynamic Island when used with image/video media (no interactive status bar) */}
        {!hasChildren && (
          <g>
            <rect
              x="166"
              y="32"
              width="101"
              height="26"
              rx="13"
              className="fill-sidebar stroke-border"
              strokeWidth="0.75"
            />
            <circle cx="250" cy="45" r="5" className="fill-chip" />
          </g>
        )}
      </svg>
    </div>
  )
}
