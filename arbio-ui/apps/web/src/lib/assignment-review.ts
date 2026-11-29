export function isAssignmentReview(kind?: string | null): boolean {
  return kind === "lock_work_review" || kind === "work_assignment_review"
}
