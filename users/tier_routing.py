"""
Subject normalization and strict class+subject teacher routing helpers.

Routing priority for a (student, subject) tier request:
  1. Explicitly assigned ClassSubjectTeacher for (student.class_section, subject).
  2. Teacher who conducted the most recent evaluated exam for that student (or class_section)
     in that subject — never broadcasting to unrelated subject teachers in other classes.
  3. The student's class_section.class_teacher.
  4. First School Admin in the student's school (if class has no class_teacher).
  5. None (UNASSIGNED).
"""

from __future__ import annotations

import re
from typing import Optional, Tuple

from django.db.models import Q

from schools.models import ClassSubjectTeacher
from users.models import CapabilityName, StudentSubjectTier, User

_SUBJECT_ALIASES = {
    "math": "mathematics",
    "maths": "mathematics",
    "mathematics": "mathematics",
    "sci": "science",
    "science": "science",
    "eng": "english",
    "english": "english",
    "soc": "social science",
    "sst": "social science",
    "social studies": "social science",
    "social science": "social science",
    "phy": "physics",
    "physics": "physics",
    "chem": "chemistry",
    "chemistry": "chemistry",
    "bio": "biology",
    "biology": "biology",
    "cs": "computer science",
    "comp": "computer science",
    "computer": "computer science",
    "computer science": "computer science",
    "econ": "economics",
    "economics": "economics",
    "acct": "accountancy",
    "accounts": "accountancy",
    "accountancy": "accountancy",
}


def normalize_subject_key(raw: str | None) -> str:
    """Return a canonical lowercase key for matching subjects cleanly."""
    text = re.sub(r"\s+", " ", (raw or "").strip().lower())
    if not text:
        return ""
    return _SUBJECT_ALIASES.get(text, text)


def extract_paper_single_subject(paper) -> Optional[str]:
    """
    Return the subject display name if a Paper maps to a single clear subject;
    return None for empty or multi-subject papers.
    """
    if paper is None:
        return None

    subjects = getattr(paper, "subjects", None) or []
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in subjects:
        if isinstance(item, dict):
            name = (item.get("name") or item.get("subject") or item.get("title") or "").strip()
        else:
            name = str(item or "").strip()
        key = normalize_subject_key(name)
        if name and key and key not in seen:
            seen.add(key)
            cleaned.append(name)

    if len(cleaned) == 1:
        return cleaned[0]
    if len(cleaned) > 1:
        return None

    # Fallback: check linked chapter -> book -> subject
    chapter = getattr(paper, "chapter", None)
    book = getattr(chapter, "book", None) if chapter else None
    book_subject = (getattr(book, "subject", "") or "").strip()
    return book_subject or None


def get_or_create_student_subject_tier(student: User, subject: str) -> StudentSubjectTier:
    """
    Fetch or initialize a StudentSubjectTier for (student, subject), seeding its
    initial tier from student.proficiency_tier so existing placements carry over.
    """
    display = (subject or "").strip() or "General"
    key = normalize_subject_key(display) or "general"
    default_tier = max(1, min(10, int(getattr(student, "proficiency_tier", 1) or 1)))
    obj, _ = StudentSubjectTier.objects.get_or_create(
        student=student,
        subject_key=key,
        defaults={
            "subject": display,
            "proficiency_tier": default_tier,
        },
    )
    return obj


def _subject_matches(candidate: str, target_key: str) -> bool:
    return bool(target_key) and normalize_subject_key(candidate) == target_key


def resolve_teacher_for_student_subject(
    student: User,
    subject: str,
) -> Tuple[Optional[User], str]:
    """
    Resolve the single responsible teacher for (student, subject) without
    broadcasting to unrelated teachers of the same subject in other classes.
    """
    subject_key = normalize_subject_key(subject)
    class_section = getattr(student, "class_section", None)

    # 1. Explicit ClassSubjectTeacher assignment on the student's class
    if class_section is not None and subject_key:
        for mapping in (
            ClassSubjectTeacher.objects.filter(class_section=class_section)
            .select_related("teacher")
            .order_by("id")
        ):
            if _subject_matches(mapping.subject, subject_key) and mapping.teacher_id:
                return mapping.teacher, "CLASS_SUBJECT_TEACHER"

    # 2. Most recent exam-conducting teacher for THIS student (or THIS class) in THIS subject
    if subject_key:
        from attempts.models import Attempt

        student_attempts = (
            Attempt.objects.filter(student=student)
            .select_related(
                "delivery__created_by",
                "delivery__paper_version__paper__chapter__book",
            )
            .order_by("-submitted_at", "-created_at", "-id")[:25]
        )
        for att in student_attempts:
            delivery = att.delivery
            paper = delivery.paper_version.paper
            paper_subj = extract_paper_single_subject(paper)
            if paper_subj and _subject_matches(paper_subj, subject_key) and delivery.created_by_id:
                return delivery.created_by, "EXAM_CONDUCTOR"

        if class_section is not None:
            from papers.models import Delivery

            class_deliveries = (
                Delivery.objects.filter(
                    Q(target_class=class_section) | Q(assigned_students__class_section=class_section)
                )
                .select_related("created_by", "paper_version__paper__chapter__book")
                .distinct()
                .order_by("-created_at", "-id")[:25]
            )
            for delivery in class_deliveries:
                paper = delivery.paper_version.paper
                paper_subj = extract_paper_single_subject(paper)
                if paper_subj and _subject_matches(paper_subj, subject_key) and delivery.created_by_id:
                    return delivery.created_by, "EXAM_CONDUCTOR"

    # 3. Class Teacher fallback
    if class_section is not None and class_section.class_teacher_id:
        return class_section.class_teacher, "CLASS_TEACHER"

    # 4. School Admin final fallback
    if student.school_id is not None:
        admin_user = (
            User.objects.filter(
                school_id=student.school_id,
                user_capabilities__capability__name=CapabilityName.VIEW_SCHOOL_WIDE_CONTROLS,
            )
            .order_by("id")
            .first()
        )
        if admin_user is not None:
            return admin_user, "SCHOOL_ADMIN"

    return None, "UNASSIGNED"
