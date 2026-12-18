import type { User } from '../types';

/**
 * Resolves the set of class section IDs representing the logged-in teacher's
 * own class ("My Class").
 *
 * Prioritizes explicit Class Teacher assignments (`classTeacherSectionIds`) and
 * direct `user.class_section`, falling back to `user.managed_class_ids` when
 * no dedicated class teacher section is present.
 */
export function resolveTeacherClassIds(
  currentUser: User | null | undefined,
  classTeacherSectionIds: number[] = []
): Set<number> {
  const ids = new Set<number>();

  for (const id of classTeacherSectionIds) {
    if (typeof id === 'number' && Number.isFinite(id)) {
      ids.add(id);
    }
  }

  if (typeof currentUser?.class_section === 'number' && Number.isFinite(currentUser.class_section)) {
    ids.add(currentUser.class_section);
  }

  if (ids.size === 0 && Array.isArray(currentUser?.managed_class_ids)) {
    for (const id of currentUser.managed_class_ids) {
      if (typeof id === 'number' && Number.isFinite(id)) {
        ids.add(id);
      }
    }
  }

  return ids;
}

/**
 * Returns a new array of students stably sorted so students belonging to
 * `myClassIds` appear first while preserving existing relative order.
 */
export function sortStudentsByMyClass(
  students: User[],
  myClassIds: Set<number>
): User[] {
  if (myClassIds.size === 0 || students.length <= 1) {
    return students;
  }

  return [...students].sort((a, b) => {
    const aIsMyClass = typeof a.class_section === 'number' && myClassIds.has(a.class_section);
    const bIsMyClass = typeof b.class_section === 'number' && myClassIds.has(b.class_section);
    if (aIsMyClass === bIsMyClass) return 0;
    return aIsMyClass ? -1 : 1;
  });
}
