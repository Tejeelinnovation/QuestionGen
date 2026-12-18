import { useEffect, useMemo, useState } from 'react';
import { classesApi } from '../api/classes';
import type { ClassSection, User } from '../types';
import { resolveTeacherClassIds } from '../utils/studentSort';

interface UseTeacherMyClassResult {
  myClassIds: Set<number>;
  myClassLabel: string | null;
  hasMyClass: boolean;
  isLoadingMyClass: boolean;
}

/**
 * Loads the authenticated teacher's Class Teacher section assignments and
 * combines them with `currentUser` metadata to identify their own class(es).
 */
export function useTeacherMyClass(
  currentUser: User | null | undefined
): UseTeacherMyClassResult {
  const [classTeacherSections, setClassTeacherSections] = useState<ClassSection[]>([]);
  const [isLoadingMyClass, setIsLoadingMyClass] = useState<boolean>(true);

  useEffect(() => {
    let isMounted = true;

    const loadMyClass = async () => {
      try {
        const data = await classesApi.getMyAssignments();
        if (isMounted) {
          setClassTeacherSections(data.class_teacher_sections || []);
        }
      } catch {
        // Fall back silently to currentUser class metadata if endpoint is unavailable
      } finally {
        if (isMounted) {
          setIsLoadingMyClass(false);
        }
      }
    };

    loadMyClass();
    return () => {
      isMounted = false;
    };
  }, [currentUser?.id]);

  const myClassIds = useMemo(
    () =>
      resolveTeacherClassIds(
        currentUser,
        classTeacherSections.map((section) => section.id)
      ),
    [currentUser, classTeacherSections]
  );

  const myClassLabel = useMemo(() => {
    const names = classTeacherSections
      .map((section) => section.name)
      .filter((name): name is string => Boolean(name));
    if (names.length > 0) {
      return names.join(', ');
    }
    return currentUser?.class_section_name || null;
  }, [classTeacherSections, currentUser?.class_section_name]);

  return {
    myClassIds,
    myClassLabel,
    hasMyClass: myClassIds.size > 0,
    isLoadingMyClass,
  };
}
