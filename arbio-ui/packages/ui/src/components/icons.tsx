/**
 * Icons: Nucleo's free Micro Bold set (nucleo-micro-bold-essential), 20px grid, 2px stroke. Not lucide.
 * No icon here is hand-drawn. Where Micro Bold has no glyph, the export falls back to another free Nucleo set
 * and the fallback is listed below, so it can be swapped once a better source exists.
 *
 * Fallbacks (Micro Bold has no such glyph):
 *   nucleo-ui-essential-fill-18:   chevrons, X, plus, minus, search, bell, credit card, spinner, link
 *   nucleo-core-essential-fill-24: circle check; the sidebar panel (only a right-facing one exists, mirrored for left)
 *   No free Nucleo set has a "more" (three dots) icon. MoreHorizontalIcon is a stand-in (unordered list)
 *   until one is chosen.
 *
 * The shadcn CLI only knows lucide, tabler, hugeicons, phosphor and remixicon, so a component added with
 * `shadcn add` still imports from "lucide-react". After adding one, point its import here:
 *
 *   import { CheckIcon, ChevronDownIcon } from "@workspace/ui/components/icons"
 */
import { IconCircleCheckFill24, IconSidebarRightFill24 } from "nucleo-core-essential-fill-24"
import {
  IconArrowDoorOut,
  IconArrowDown,
  IconArrowLeft,
  IconArrowRight,
  IconArrowTrendUp,
  IconArrowUp,
  IconArrowUpRight,
  IconBadgeCheck,
  IconBarsFilter,
  IconBolt,
  IconBookmark,
  IconBoxArchive,
  IconBrightnessIncrease,
  IconChatBot,
  IconCheck,
  IconChevronExpandY,
  IconCircleInfo,
  IconCircleQuestion,
  IconCircleWarning,
  IconClipboard,
  IconClone,
  IconDownload,
  IconEnvelope,
  IconEye,
  IconFile,
  IconFolder,
  IconGear4,
  IconHeart,
  IconHistory,
  IconHouse2,
  IconLabel,
  IconLayers2,
  IconOrderedList,
  IconPage,
  IconPaperclip,
  IconPaperPlane2,
  IconPenWriting,
  IconPersonWalking,
  IconPhoto,
  IconRefresh,
  IconSlider,
  IconSquareLayoutGrid,
  IconStar,
  IconThumbsUp,
  IconTrash,
  IconTriangleWarning,
  IconUpload,
  IconUser,
  IconUsers,
  IconWindowCode2,
} from "nucleo-micro-bold-essential"
import {
  IconBellFill18,
  IconCalendarDaysFill18,
  IconCameraFill18,
  IconChevronDownFill18,
  IconChevronLeftFill18,
  IconChevronRightFill18,
  IconChevronUpFill18,
  IconCreditCardFill18,
  IconHeadsetFill18,
  IconLinkFill18,
  IconLoaderFill18,
  IconMagnifierFill18,
  IconMicrophoneFill18,
  IconMicrophoneSlashFill18,
  IconMinusFill18,
  IconPhoneFill18,
  IconPlusFill18,
  IconTimer2Fill18,
  IconUnorderedListFill18,
  IconVideoFill18,
  IconVolumeFill18,
  IconVolumeUpFill18,
  IconXmarkFill18,
} from "nucleo-ui-essential-fill-18"
import * as React from "react"

import { cn } from "@workspace/ui/lib/utils"

type IconProps = React.SVGProps<SVGSVGElement> & { size?: number | string; title?: string }

export const ArrowDownIcon = IconArrowDown
export const ArrowLeftIcon = IconArrowLeft
export const ArrowRightIcon = IconArrowRight
export const ArrowUpIcon = IconArrowUp
export const BadgeCheckIcon = IconBadgeCheck
export const BoltIcon = IconBolt
export const BookOpenIcon = IconPage
export const BookmarkIcon = IconBookmark
export const BotIcon = IconChatBot
export const BoxIcon = IconBoxArchive
export const CheckIcon = IconCheck
export const ChevronsUpDownIcon = IconChevronExpandY
export const CircleAlertIcon = IconCircleWarning
export const CircleHelpIcon = IconCircleQuestion
export const CircleXIcon = IconCircleWarning
export const ClipboardIcon = IconClipboard
export const CopyIcon = IconClone
export const DownloadIcon = IconDownload
export const EyeIcon = IconEye
export const FileIcon = IconFile
export const FilterIcon = IconBarsFilter
export const FolderIcon = IconFolder
export const FrameIcon = IconSquareLayoutGrid
export const HeartIcon = IconHeart
export const HistoryIcon = IconHistory
export const HouseIcon = IconHouse2
export const ImageIcon = IconPhoto
export const InfoIcon = IconCircleInfo
export const LayersIcon = IconLayers2
export const LifeBuoyIcon = IconCircleQuestion
export const ListOrderedIcon = IconOrderedList
export const LogOutIcon = IconArrowDoorOut
export const MailIcon = IconEnvelope
export const MapIcon = IconPersonWalking
export const OctagonXIcon = IconCircleWarning
export const PaperclipIcon = IconPaperclip
export const PenIcon = IconPenWriting
export const PieChartIcon = IconArrowTrendUp
export const RefreshIcon = IconRefresh
export const SendIcon = IconPaperPlane2
export const Settings2Icon = IconSlider
export const SettingsIcon = IconGear4
export const ShareIcon = IconArrowUpRight
export const SparklesIcon = IconStar
export const StarIcon = IconStar
export const SunMoonIcon = IconBrightnessIncrease
export const TagIcon = IconLabel
export const TerminalIcon = IconWindowCode2
export const TerminalSquareIcon = IconWindowCode2
export const ThumbsUpIcon = IconThumbsUp
export const Trash2Icon = IconTrash
export const TriangleAlertIcon = IconTriangleWarning
export const UploadIcon = IconUpload
export const UserIcon = IconUser
export const UsersIcon = IconUsers

/* fallbacks from other free Nucleo sets */
export const BellIcon = IconBellFill18
export const CalendarIcon = IconCalendarDaysFill18
export const CameraIcon = IconCameraFill18
export const ClockIcon = IconTimer2Fill18
export const ChevronDownIcon = IconChevronDownFill18
export const ChevronLeftIcon = IconChevronLeftFill18
export const ChevronRightIcon = IconChevronRightFill18
export const ChevronUpIcon = IconChevronUpFill18
export const CreditCardIcon = IconCreditCardFill18
export const HeadsetIcon = IconHeadsetFill18
export const LinkIcon = IconLinkFill18
export const Loader2Icon = IconLoaderFill18
export const MicIcon = IconMicrophoneFill18
export const MicOffIcon = IconMicrophoneSlashFill18
export const MinusIcon = IconMinusFill18
export const MoreHorizontalIcon = IconUnorderedListFill18
export const PhoneIcon = IconPhoneFill18
export const PlusIcon = IconPlusFill18
export const SearchIcon = IconMagnifierFill18
export const VideoIcon = IconVideoFill18
export const VolumeIcon = IconVolumeFill18
export const VolumeUpIcon = IconVolumeUpFill18
export const XIcon = IconXmarkFill18
export const CircleCheckIcon = IconCircleCheckFill24

function squircleBarPath(x: number, y: number, w: number, h: number) {
  const r = w / 2
  const c = 0.22
  const x2 = x + w
  const xm = x + r
  const y2 = y + h
  return [
    `M ${x} ${y + r}`,
    `C ${x} ${y + c} ${x + c} ${y} ${xm} ${y}`,
    `C ${x2 - c} ${y} ${x2} ${y + c} ${x2} ${y + r}`,
    `L ${x2} ${y2 - r}`,
    `C ${x2} ${y2 - c} ${x2 - c} ${y2} ${xm} ${y2}`,
    `C ${x + c} ${y2} ${x} ${y2 - c} ${x} ${y2 - r}`,
    "Z",
  ].join(" ")
}

const WAVE_BARS: readonly [number, number, number, number][] = [
  [1.35, 8.4, 1.8, 3.2],
  [4.45, 3.8, 1.8, 12.4],
  [7.55, 5.8, 1.8, 8.4],
  [10.65, 2.6, 1.8, 14.8],
  [13.75, 5.8, 1.8, 8.4],
  [16.85, 8.4, 1.8, 3.2],
]

/** 6-bar voice waveform icon with squircle-capped vertical bars on a 20px grid. */
export function AudioWaveIcon({ className, size = 20, title, ...props }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden={title ? undefined : true}
      className={className}
      {...props}
    >
      {title ? <title>{title}</title> : null}
      {WAVE_BARS.map(([x, y, w, h]) => (
        <path key={x} d={squircleBarPath(x, y, w, h)} fill="currentColor" />
      ))}
    </svg>
  )
}

const NUMPAD_DOTS: readonly [number, number][] = [
  [5, 4],
  [10, 4],
  [15, 4],
  [5, 8.5],
  [10, 8.5],
  [15, 8.5],
  [5, 13],
  [10, 13],
  [15, 13],
  [10, 17],
]

/** Classic 10-dot phone dialpad/numpad icon on a 20px grid. */
export function NumpadIcon({ className, size = 20, title, ...props }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden={title ? undefined : true}
      className={className}
      {...props}
    >
      {title ? <title>{title}</title> : null}
      {NUMPAD_DOTS.map(([cx, cy]) => (
        <circle key={`${cx}-${cy}`} cx={cx} cy={cy} r={1.65} fill="currentColor" />
      ))}
    </svg>
  )
}

/** Filled play triangle icon on a 20px grid (rounded corners). */
export function PlayIcon({ className, size = 20, title, ...props }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden={title ? undefined : true}
      className={className}
      {...props}
    >
      {title ? <title>{title}</title> : null}
      <path
        d="M6.4 4.55c0-1.02 1.11-1.65 1.99-1.13l8.18 4.86c.86.51.86 1.75 0 2.26l-8.18 4.86c-.88.52-1.99-.11-1.99-1.13V4.55Z"
        fill="currentColor"
      />
    </svg>
  )
}

/** Filled pause bars icon on a 20px grid (rounded caps). */
export function PauseIcon({ className, size = 20, title, ...props }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden={title ? undefined : true}
      className={className}
      {...props}
    >
      {title ? <title>{title}</title> : null}
      <rect x="5" y="4" width="3.75" height="12" rx="1.4" fill="currentColor" />
      <rect x="11.25" y="4" width="3.75" height="12" rx="1.4" fill="currentColor" />
    </svg>
  )
}

/** Single check icon for sent message receipts. */
export function CheckSentIcon({ className, size = 16, title, ...props }: IconProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 256 256"
      fill="currentColor"
      aria-hidden={title ? undefined : true}
      className={className}
      {...props}
    >
      {title ? <title>{title}</title> : null}
      <path d="M232.49,80.49l-128,128a12,12,0,0,1-17,0l-56-56a12,12,0,1,1,17-17L96,183,215.51,63.51a12,12,0,0,1,17,17Z" />
    </svg>
  )
}

/** Double check icon for seen/read message receipts. */
export function CheckSeenIcon({ className, size = 16, title, ...props }: IconProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 256 256"
      fill="currentColor"
      aria-hidden={title ? undefined : true}
      className={className}
      {...props}
    >
      {title ? <title>{title}</title> : null}
      <path d="M152.41,88.56l-89.6,88a12,12,0,0,1-16.82,0L7.59,138.85a12,12,0,0,1,16.82-17.13l30,29.46,81.19-79.74a12,12,0,0,1,16.82,17.12Zm96.15-17a12,12,0,0,0-17-.15L150.4,151.18l-7.88-7.74a12,12,0,0,0-16.82,17.12l16.29,16a12,12,0,0,0,16.82,0l89.6-88A12,12,0,0,0,248.56,71.59Z" />
    </svg>
  )
}

/* Nucleo's free sets only have a right-hand sidebar icon; flipped for the left sidebar */
export function PanelLeftIcon({ className, ...props }: IconProps) {
  return <IconSidebarRightFill24 className={cn("-scale-x-100", className)} {...props} />
}

/*
  The sidebar trigger. Not redrawn: IconSidebarRightFill24's path split into its two subpaths, the frame
  and the hollow it cuts out. Closed, it is Nucleo's glyph as drawn, with the thick bar. Open, a second
  copy of the hollow slides 2 units right inside the mask and thins the bar to 4 units. It lasts as long as the sidebar's slide but uses
  ease-in-out: on the drawer curve a 2-unit change lands in the first few frames and reads as a jump.
  Mirrored, so the bar always sits on the left, the side the sidebar opens from.
*/
const SIDEBAR_FRAME =
  "m20,3H4c-1.654,0-3,1.346-3,3v12c0,1.654,1.346,3,3,3h16c1.654,0,3-1.346,3-3V6c0-1.654-1.346-3-3-3Z"
const SIDEBAR_HOLLOW = "M3,18V6c0-.551.449-1,1-1h11v14H4c-.551,0-1-.449-1-1Z"

export function SidebarToggleIcon({
  open,
  className,
  size = 24,
  ...props
}: IconProps & { open: boolean }) {
  const mask = `sidebar-toggle-${React.useId().replace(/[^a-zA-Z0-9-]/g, "")}`
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      className={cn("-scale-x-100", className)}
      {...props}
    >
      <mask id={mask}>
        <path d={SIDEBAR_FRAME} fill="white" />
        <path d={SIDEBAR_HOLLOW} fill="black" />
        <path
          d={SIDEBAR_HOLLOW}
          fill="black"
          className={cn(
            "transition-transform duration-300 ease-(--ease-in-out) group-data-instant/sidebar-wrapper:transition-none motion-reduce:transition-none",
            open && "translate-x-[2px]"
          )}
        />
      </mask>
      <path d={SIDEBAR_FRAME} fill="currentColor" mask={`url(#${mask})`} />
    </svg>
  )
}

export type { IconProps }
