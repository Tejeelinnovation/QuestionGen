import type { CapabilityName, User } from '../types';

const hasCap = (user: User, cap: CapabilityName): boolean => {
  if (!Array.isArray(user.capabilities)) return false;
  return user.capabilities.some((c: any) =>
    typeof c === 'object' && c?.name ? c.name === cap : c === cap
  );
};

export const canEditUser = (currentUser: User | null, targetUser: User): boolean => {
  if (!currentUser) return false;
  // Super Admin (school is null or has CREATE_SCHOOL) can edit any user
  if (!currentUser.school || hasCap(currentUser, 'CREATE_SCHOOL')) {
    return true;
  }
  // School Admin (VIEW_SCHOOL_WIDE_CONTROLS) can edit any user in same school
  if (hasCap(currentUser, 'VIEW_SCHOOL_WIDE_CONTROLS')) {
    return targetUser.school === currentUser.school;
  }
  // Class Teacher can manage ALL students enrolled in their assigned class(es),
  // regardless of whether the student was added by the teacher or School Admin.
  if (hasCap(currentUser, 'CREATE_STUDENT')) {
    if (
      targetUser.class_section != null &&
      Array.isArray(currentUser.managed_class_ids)
    ) {
      return currentUser.managed_class_ids.includes(targetUser.class_section);
    }
    return targetUser.created_by === currentUser.id;
  }
  return false;
};
