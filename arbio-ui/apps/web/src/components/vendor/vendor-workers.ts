import type { DevPersona } from "@/data/types"

export type VendorRole = "technician" | "cleaner"

export interface CuratedWorker {
  id: string
  role: VendorRole
  personaSub: string
  name: string
  subtitle: string
  city: "Berlin" | "Vienna"
  avatarUrl?: string
  initials: string
  href: string
  aliases?: readonly string[]
}

export const CURATED_TECHNICIANS: readonly CuratedWorker[] = [
  {
    id: "lukas",
    role: "technician",
    personaSub: "worker:6",
    name: "Lukas Wendt",
    subtitle: "Arbio Field Ops · Berlin",
    city: "Berlin",
    avatarUrl: "/avatars/tech-lukas.webp",
    initials: "LW",
    href: "/technician/lukas",
  },
  {
    id: "sophie",
    role: "technician",
    personaSub: "worker:5",
    name: "Sophie Wendt",
    subtitle: "Arbio Field Ops · Berlin",
    city: "Berlin",
    initials: "SW",
    href: "/technician/sophie",
  },
  {
    id: "kowalczyk",
    role: "technician",
    personaSub: "vendor:1",
    name: "Haustechnik Kowalczyk",
    subtitle: "Heating & Plumbing · Berlin",
    city: "Berlin",
    avatarUrl: "/avatars/tech-kowalczyk.webp",
    initials: "HK",
    href: "/technician/kowalczyk",
  },
  {
    id: "stefan",
    role: "technician",
    personaSub: "worker:7",
    name: "Stefan Huber",
    subtitle: "Arbio Field Ops · Vienna",
    city: "Vienna",
    avatarUrl: "/avatars/tech-stefan.webp",
    initials: "SH",
    href: "/technician/stefan",
  },
] as const

export const CURATED_CLEANERS: readonly CuratedWorker[] = [
  {
    id: "olena",
    role: "cleaner",
    personaSub: "worker:1",
    name: "Olena Shevchenko",
    subtitle: "CleanCrew Berlin",
    city: "Berlin",
    avatarUrl: "/avatars/cleaner-olena.webp",
    initials: "OS",
    href: "/cleaner/olena",
  },
  {
    id: "ana",
    role: "cleaner",
    personaSub: "worker:2",
    name: "Ana Popescu",
    subtitle: "CleanCrew Berlin",
    city: "Berlin",
    avatarUrl: "/avatars/cleaner-ana.webp",
    initials: "AP",
    href: "/cleaner/ana",
  },
  {
    id: "mirela",
    role: "cleaner",
    personaSub: "worker:3",
    name: "Mirela Kovač",
    subtitle: "Sauber & Co Wien",
    city: "Vienna",
    avatarUrl: "/avatars/cleaner-mirela.webp",
    initials: "MK",
    href: "/cleaner/mirela",
  },
] as const

export function getCuratedWorkers(role: VendorRole): readonly CuratedWorker[] {
  return role === "technician" ? CURATED_TECHNICIANS : CURATED_CLEANERS
}

export function getInitials(name: string): string {
  const parts = name
    .trim()
    .split(/\s+/)
    .filter(Boolean)
  if (parts.length === 0) return "AR"
  if (parts.length === 1) return parts[0]!.slice(0, 2).toUpperCase()
  return `${parts[0]![0] ?? ""}${parts[parts.length - 1]![0] ?? ""}`.toUpperCase()
}

export interface ResolvedWorkerContext {
  worker: CuratedWorker
  persona?: DevPersona
  curatedOptions: readonly CuratedWorker[]
}

/**
 * Resolves a single active technician or cleaner from the clean URL param
 * (`/technician/:workerId` or `/cleaner/:workerId`) against live backend personas.
 */
export function resolveWorkerContext(
  role: VendorRole,
  workerIdParam: string | undefined,
  personas: DevPersona[]
): ResolvedWorkerContext {
  const curatedOptions = getCuratedWorkers(role)
  const vendorPersonas = personas.filter((p) => p.claims.role === "vendor")
  const normalized = workerIdParam?.trim().toLowerCase() ?? ""

  const byCurated =
    curatedOptions.find((w) => w.id === normalized) ??
    curatedOptions.find((w) => w.aliases?.includes(normalized)) ??
    curatedOptions.find((w) => w.personaSub.toLowerCase() === normalized) ??
    curatedOptions.find(
      (w) =>
        normalized.length > 0 &&
        (w.name.toLowerCase().includes(normalized) ||
          w.personaSub.split(":")[1] === normalized)
    )

  if (byCurated) {
    const persona =
      vendorPersonas.find((p) =>
        `${p.label} ${p.claims.name ?? ""}`
          .toLowerCase()
          .includes(byCurated.name.toLowerCase())
      ) ?? vendorPersonas.find((p) => p.claims.sub === byCurated.personaSub)
    return { worker: byCurated, persona, curatedOptions }
  }

  if (normalized) {
    const matchedPersona = vendorPersonas.find((p) => {
      const text = `${p.label} ${p.claims.name ?? ""} ${p.claims.sub}`.toLowerCase()
      return text.includes(normalized)
    })
    if (matchedPersona) {
      const name = matchedPersona.claims.name ?? matchedPersona.label
      const lower = `${matchedPersona.label} ${name}`.toLowerCase()
      const city: "Berlin" | "Vienna" =
        lower.includes("wien") || lower.includes("vienna") ? "Vienna" : "Berlin"
      return {
        worker: {
          id: normalized,
          role,
          personaSub: matchedPersona.claims.sub,
          name,
          subtitle: matchedPersona.label.replace(name, "").replace(/[()]/g, "").trim() || city,
          city,
          initials: getInitials(name),
          href: `/${role}/${encodeURIComponent(normalized)}`,
        },
        persona: matchedPersona,
        curatedOptions,
      }
    }
  }

  const primary = curatedOptions[0]!
  const primaryPersona =
    vendorPersonas.find((p) => p.claims.sub === primary.personaSub) ??
    vendorPersonas.find((p) =>
      `${p.label} ${p.claims.name ?? ""}`
        .toLowerCase()
        .includes(primary.name.toLowerCase())
    ) ??
    vendorPersonas[0]

  return {
    worker: primary,
    persona: primaryPersona,
    curatedOptions,
  }
}
