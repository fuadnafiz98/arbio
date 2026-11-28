import * as React from "react"
import { cn } from "cn"

import {
  ChevronLeftIcon,
  ChevronRightIcon,
  RefreshIcon,
  ShareIcon,
} from "@workspace/ui/components/icons"

const SAFARI_WIDTH = 1203
const SAFARI_HEIGHT = 753
const SCREEN_X = 1
const SCREEN_Y = 52
const SCREEN_WIDTH = 1200
const SCREEN_HEIGHT = 700

const LEFT_PCT = (SCREEN_X / SAFARI_WIDTH) * 100
const TOP_PCT = (SCREEN_Y / SAFARI_HEIGHT) * 100
const WIDTH_PCT = (SCREEN_WIDTH / SAFARI_WIDTH) * 100
const HEIGHT_PCT = (SCREEN_HEIGHT / SAFARI_HEIGHT) * 100

type SafariMode = "default" | "simple"

export interface SafariTabItem {
  id: string
  label: string
  url: string
}

export interface SafariProps extends React.HTMLAttributes<HTMLDivElement> {
  url?: string
  imageSrc?: string
  videoSrc?: string
  mode?: SafariMode
  /** Optional interactive tab strip shown under the Safari toolbar when rendering children. */
  tabs?: SafariTabItem[]
  activeTabId?: string
  onTabChange?: (tabId: string) => void
  onReload?: () => void
  onBack?: () => void
  onForward?: () => void
  /** Optional URL opened in a new browser tab from the toolbar share button. */
  openHref?: string
  /** Extra right-side toolbar slot. */
  toolbarActions?: React.ReactNode
}

export function Safari({
  imageSrc,
  videoSrc,
  url = "localhost:5173",
  mode = "default",
  tabs,
  activeTabId,
  onTabChange,
  onReload,
  onBack,
  onForward,
  openHref,
  toolbarActions,
  children,
  className,
  style,
  ...props
}: SafariProps) {
  const uid = React.useId().replace(/[^a-zA-Z0-9-]/g, "")
  const punchMaskId = `safari-punch-${uid}`
  const clipPathId = `safari-clip-${uid}`
  const hasChildren = children !== undefined && children !== null
  const hasVideo = !hasChildren && !!videoSrc
  const hasMedia = hasVideo || (!hasChildren && !!imageSrc)

  if (hasChildren) {
    return (
      <div
        data-slot="safari"
        className={cn(
          "flex h-full w-full flex-col overflow-hidden rounded-xl bg-panel ring-1 ring-border shadow-float",
          className
        )}
        style={style}
        {...props}
      >
        {/* Safari macOS window toolbar */}
        <div className="flex h-11 shrink-0 items-center gap-3 border-b border-border/80 bg-sidebar px-3.5 select-none">
          {/* Window traffic lights + back/forward */}
          <div className="flex shrink-0 items-center gap-3">
            <div className="flex items-center gap-1.5" aria-hidden="true">
              <span className="size-2.5 rounded-full bg-chip-hover ring-1 ring-border/70" />
              <span className="size-2.5 rounded-full bg-chip-hover ring-1 ring-border/70" />
              <span className="size-2.5 rounded-full bg-chip-hover ring-1 ring-border/70" />
            </div>

            {mode === "default" && (
              <div className="hidden items-center gap-0.5 sm:flex">
                <button
                  type="button"
                  onClick={onBack}
                  disabled={!onBack}
                  aria-label="Back"
                  className="inline-flex size-6 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 ease-out hover:bg-chip hover:text-foreground disabled:pointer-events-none disabled:opacity-35"
                >
                  <ChevronLeftIcon className="size-3.5" />
                </button>
                <button
                  type="button"
                  onClick={onForward}
                  disabled={!onForward}
                  aria-label="Forward"
                  className="inline-flex size-6 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 ease-out hover:bg-chip hover:text-foreground disabled:pointer-events-none disabled:opacity-35"
                >
                  <ChevronRightIcon className="size-3.5" />
                </button>
              </div>
            )}
          </div>

          {/* Unified Safari address pill */}
          <div className="mx-auto flex h-7 min-w-0 flex-1 max-w-lg items-center gap-2 rounded-lg bg-background px-2.5 ring-1 ring-border/80">
            <svg
              aria-hidden="true"
              width="10"
              height="12"
              viewBox="0 0 10 12"
              fill="none"
              className="shrink-0 text-faint"
            >
              <path
                d="M2 5.2V3.8a3 3 0 1 1 6 0v1.4h.4c.6 0 1.1.5 1.1 1.1v3.6c0 .6-.5 1.1-1.1 1.1H1.6c-.6 0-1.1-.5-1.1-1.1V6.3c0-.6.5-1.1 1.1-1.1H2Zm1.3 0h3.4V3.8a1.7 1.7 0 1 0-3.4 0v1.4Z"
                fill="currentColor"
              />
            </svg>
            <span className="min-w-0 flex-1 truncate text-center font-mono text-[11px] font-medium text-muted-foreground">
              {url}
            </span>
            {onReload ? (
              <button
                type="button"
                onClick={onReload}
                aria-label="Reload Safari tab"
                className="inline-flex size-5 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 ease-out hover:bg-chip hover:text-foreground"
              >
                <RefreshIcon className="size-3" />
              </button>
            ) : (
              <span className="size-3 shrink-0" aria-hidden="true" />
            )}
          </div>

          {/* Right controls */}
          <div className="flex shrink-0 items-center gap-1.5">
            {toolbarActions}
            {openHref && (
              <a
                href={openHref}
                target="_blank"
                rel="noreferrer"
                aria-label="Open in new browser tab"
                title="Open in new tab"
                className="inline-flex size-6 items-center justify-center rounded-md text-muted-foreground transition-colors duration-150 ease-out hover:bg-chip hover:text-foreground"
              >
                <ShareIcon className="size-3.5" />
              </a>
            )}
          </div>
        </div>

        {/* Optional Safari tab strip */}
        {tabs && tabs.length > 0 && (
          <div
            role="tablist"
            aria-label="Safari tabs"
            className="flex h-8 shrink-0 items-center gap-1 overflow-x-auto border-b border-border/70 bg-panel px-2 select-none"
          >
            {tabs.map((tab) => {
              const active = tab.id === activeTabId
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => onTabChange?.(tab.id)}
                  className={cn(
                    "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium whitespace-nowrap transition-[color,background-color,box-shadow] duration-150 ease-out",
                    active
                      ? "bg-background text-title ring-1 ring-border/80"
                      : "text-muted-foreground hover:bg-chip/70 hover:text-foreground"
                  )}
                >
                  <span
                    className={cn(
                      "size-1.5 rounded-full",
                      active ? "bg-brand" : "bg-faint/40"
                    )}
                  />
                  <span>{tab.label}</span>
                </button>
              )
            })}
          </div>
        )}

        {/* Viewport content */}
        <div className="relative min-h-0 flex-1 overflow-hidden bg-background">{children}</div>
      </div>
    )
  }

  return (
    <div
      data-slot="safari"
      className={cn("relative inline-block w-full align-middle leading-none", className)}
      style={{
        aspectRatio: `${SAFARI_WIDTH}/${SAFARI_HEIGHT}`,
        ...style,
      }}
      {...props}
    >
      {hasVideo && (
        <div
          className="pointer-events-none absolute z-0 overflow-hidden"
          style={{
            left: `${LEFT_PCT}%`,
            top: `${TOP_PCT}%`,
            width: `${WIDTH_PCT}%`,
            height: `${HEIGHT_PCT}%`,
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

      {!hasVideo && imageSrc && (
        <div
          className="pointer-events-none absolute z-0 overflow-hidden"
          style={{
            left: `${LEFT_PCT}%`,
            top: `${TOP_PCT}%`,
            width: `${WIDTH_PCT}%`,
            height: `${HEIGHT_PCT}%`,
            borderRadius: "0 0 11px 11px",
          }}
        >
          <img src={imageSrc} alt="" className="block size-full object-cover object-top" />
        </div>
      )}

      <svg
        viewBox={`0 0 ${SAFARI_WIDTH} ${SAFARI_HEIGHT}`}
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="pointer-events-none absolute inset-0 z-10 size-full"
        style={{ transform: "translateZ(0)" }}
      >
        <defs>
          <mask id={punchMaskId} maskUnits="userSpaceOnUse">
            <rect x="0" y="0" width={SAFARI_WIDTH} height={SAFARI_HEIGHT} fill="white" />
            <path
              d="M1 52H1201V741C1201 747.075 1196.08 752 1190 752H12C5.92486 752 1 747.075 1 741V52Z"
              fill="black"
            />
          </mask>

          <clipPath id={clipPathId}>
            <rect width={SAFARI_WIDTH} height={SAFARI_HEIGHT} fill="white" />
          </clipPath>
        </defs>

        <g clipPath={`url(#${clipPathId})`} mask={hasMedia ? `url(#${punchMaskId})` : undefined}>
          <path
            d="M0 52H1202V741C1202 747.627 1196.63 753 1190 753H12C5.37258 753 0 747.627 0 741V52Z"
            className="fill-chip"
          />
          <path
            fillRule="evenodd"
            clipRule="evenodd"
            d="M0 12C0 5.37258 5.37258 0 12 0H1190C1196.63 0 1202 5.37258 1202 12V52H0L0 12Z"
            className="fill-chip"
          />
          <path
            fillRule="evenodd"
            clipRule="evenodd"
            d="M1.06738 12C1.06738 5.92487 5.99225 1 12.0674 1H1189.93C1196.01 1 1200.93 5.92487 1200.93 12V51H1.06738V12Z"
            className="fill-sidebar"
          />
          <circle cx="27" cy="25" r="6" className="fill-chip-hover" />
          <circle cx="47" cy="25" r="6" className="fill-chip-hover" />
          <circle cx="67" cy="25" r="6" className="fill-chip-hover" />
          <path
            d="M286 17C286 13.6863 288.686 11 292 11H946C949.314 11 952 13.6863 952 17V35C952 38.3137 949.314 41 946 41H292C288.686 41 286 38.3137 286 35V17Z"
            className="fill-background"
          />
          <text
            x="619"
            y="30"
            textAnchor="middle"
            className="fill-muted-foreground font-mono text-[12px]"
          >
            {url}
          </text>
        </g>
      </svg>
    </div>
  )
}
