"""
Service module for isolated Demo Account sandbox launch.

Enables Super Administrators to provision and launch live demo personas
(Teacher, Student, School Admin, QBM) in isolated browser contexts without
session clashing, token blacklisting, or credential exposure.
"""

from __future__ import annotations

import logging
import secrets
from typing import Any

from django.core.cache import cache
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.db import transaction

from schools.models import ClassSection, ClassSubjectTeacher, School
from users.capability_defaults import (
    grant_deo_and_validator_defaults,
    grant_deo_defaults,
    grant_qbm_defaults,
    grant_school_admin_defaults,
    grant_student_defaults,
    grant_teacher_defaults,
    grant_validator_defaults,
)
from users.models import User

logger = logging.getLogger(__name__)

TICKET_SALT = "qgs-demo-launch-ticket"

DEMO_PERSONAS: dict[str, dict[str, Any]] = {
    "teacher": {
        "username": "neha.desai",
        "email": "neha.desai@navchetan.edu.in",
        "first_name": "Neha",
        "last_name": "Desai",
        "role": "Teacher",
        "mobile_number": "+919825011301",
        "primary_subject": "Mathematics",
        "redirect_url": "/dashboard/teacher",
    },
    "student": {
        "username": "aarav.patel",
        "email": "aarav.patel@navchetan.edu.in",
        "first_name": "Aarav",
        "last_name": "Patel",
        "role": "Student",
        "mobile_number": "+919825033101",
        "redirect_url": "/dashboard/student",
    },
    "school_admin": {
        "username": "prashant.mehta",
        "email": "prashant.mehta@navchetan.edu.in",
        "first_name": "Prashantbhai",
        "last_name": "Mehta",
        "role": "School Admin",
        "mobile_number": "+919825011201",
        "redirect_url": "/dashboard/school-admin",
    },
    "qbm": {
        "username": "siddharth.dave",
        "email": "siddharth.dave@gsebqbm.edu.in",
        "first_name": "Siddharth",
        "last_name": "Dave",
        "role": "Question Bank Manager",
        "mobile_number": "+919825022104",
        "redirect_url": "/dashboard/qbm",
    },
    "deo": {
        "username": "jignesh.parmar",
        "email": "jignesh.parmar@navchetan.edu.in",
        "first_name": "Jignesh",
        "last_name": "Parmar",
        "role": "Data Entry Operator",
        "mobile_number": "+919825022101",
        "redirect_url": "/dashboard/qbm",
    },
    "validator": {
        "username": "meenakshi.bhatt",
        "email": "meenakshi.bhatt@navchetan.edu.in",
        "first_name": "Meenakshi",
        "last_name": "Bhatt",
        "role": "Validator",
        "mobile_number": "+919825022102",
        "redirect_url": "/dashboard/qbm",
    },
    "dual": {
        "username": "komal.vyas",
        "email": "komal.vyas@navchetan.edu.in",
        "first_name": "Komal",
        "last_name": "Vyas",
        "role": "DEO & Validator",
        "mobile_number": "+919825022103",
        "redirect_url": "/dashboard/qbm",
    },
}


def ensure_demo_school() -> School:
    """Ensure the GSEB Conclave demo school exists with all workflow capabilities enabled."""
    school, _ = School.objects.get_or_create(
        name="Navchetan Vidya Sankul, Ahmedabad",
        defaults={
            "config": {
                "board": "GSEB",
                "curriculum": "GSEB (Gujarat State Board)",
                "city": "Ahmedabad, Gujarat",
                "pyq_access_policy": {"teachers": True, "students": True},
            },
            "question_bank_enabled": True,
            "validation_workflow_enabled": True,
            "pyq_analysis_enabled": True,
            "max_students": 500,
            "max_teachers": 50,
        },
    )
    updated_fields = []
    if not school.question_bank_enabled:
        school.question_bank_enabled = True
        updated_fields.append("question_bank_enabled")
    if not school.validation_workflow_enabled:
        school.validation_workflow_enabled = True
        updated_fields.append("validation_workflow_enabled")
    if not school.pyq_analysis_enabled:
        school.pyq_analysis_enabled = True
        updated_fields.append("pyq_analysis_enabled")
    if updated_fields:
        school.save(update_fields=updated_fields)
    return school


def get_or_create_demo_user(role_key: str) -> User:
    """
    Safely retrieve or provision a demo user corresponding to the persona key.
    Ensures related academic structures (classes, subject mappings) exist so
    dashboards and exam workflows render cleanly without serializer errors.
    """
    cfg = DEMO_PERSONAS.get(role_key)
    if not cfg:
        raise ValueError(f"Unknown demo persona key: '{role_key}'")

    school = ensure_demo_school()

    with transaction.atomic():
        user, created = User.objects.get_or_create(
            username=cfg["username"],
            defaults={
                "email": cfg["email"],
                "first_name": cfg["first_name"],
                "last_name": cfg["last_name"],
                "role": cfg["role"],
                "mobile_number": cfg["mobile_number"],
                "school": None if role_key == "qbm" else school,
            },
        )

        if not created:
            user.first_name = cfg["first_name"]
            user.last_name = cfg["last_name"]
            user.role = cfg["role"]
            user.mobile_number = cfg["mobile_number"]
            if role_key != "qbm" and user.school != school:
                user.school = school
            user.save()

        # Persona-specific associations
        if role_key == "teacher":
            user.primary_subject = cfg["primary_subject"]
            user.save(update_fields=["primary_subject"])
            grant_teacher_defaults(user)

            # Ensure ClassSection 10-A exists and teacher is mapped
            class_10a, _ = ClassSection.objects.get_or_create(
                school=school,
                standard=10,
                section="A",
                defaults={
                    "max_students": 40,
                    "class_teacher": user,
                    "class_teacher_subject": "Mathematics",
                },
            )
            if class_10a.class_teacher != user:
                class_10a.class_teacher = user
                class_10a.class_teacher_subject = "Mathematics"
                class_10a.save()

            ClassSubjectTeacher.objects.get_or_create(
                class_section=class_10a,
                subject="Mathematics",
                defaults={"teacher": user},
            )

        elif role_key == "student":
            class_10a, _ = ClassSection.objects.get_or_create(
                school=school,
                standard=10,
                section="A",
                defaults={"max_students": 45},
            )
            if user.class_section_id != class_10a.id:
                user.class_section = class_10a
                user.save(update_fields=["class_section"])
            grant_student_defaults(user)

        elif role_key == "school_admin":
            grant_school_admin_defaults(user)

        elif role_key == "qbm":
            grant_qbm_defaults(user)

        elif role_key == "deo":
            grant_deo_defaults(user)

        elif role_key == "validator":
            grant_validator_defaults(user)

        elif role_key == "dual":
            grant_deo_and_validator_defaults(user)

    return user


def generate_demo_ticket(role_key: str) -> tuple[str, str, str]:
    """
    Generate an ephemeral cryptographic signed ticket for the requested demo persona.
    Valid for 60 seconds.
    Returns: (ticket, username, target_url)
    """
    role = role_key.lower().strip()
    if role not in DEMO_PERSONAS:
        raise ValueError(f"Invalid demo persona '{role}'. Expected one of: {list(DEMO_PERSONAS.keys())}")

    user = get_or_create_demo_user(role)
    signer = TimestampSigner(salt=TICKET_SALT)
    nonce = secrets.token_hex(8)
    payload = f"{user.id}:{role}:{nonce}"
    ticket = signer.sign(payload)
    target_url = DEMO_PERSONAS[role]["redirect_url"]

    logger.info("Generated demo launch ticket for user=%s role=%s nonce=%s", user.username, role, nonce)
    return ticket, user.username, target_url


def consume_demo_ticket(ticket: str) -> tuple[User, str]:
    """
    Validate and consume a signed demo launch ticket.
    Prevents replay within the validity window using a short cache lock.
    Returns: (User instance, redirect_url)
    """
    signer = TimestampSigner(salt=TICKET_SALT)
    try:
        payload = signer.unsign(ticket, max_age=60)
    except (BadSignature, SignatureExpired) as exc:
        raise ValueError("The demo launch link is invalid or has expired (valid for 60s). Please launch again from Super Admin.") from exc

    parts = payload.split(":")
    if len(parts) != 3:
        raise ValueError("Malformed demo launch ticket.")

    user_id_str, role, nonce = parts

    # Replay protection check
    cache_key = f"demo_ticket_consumed_{nonce}"
    if cache.get(cache_key):
        raise ValueError("This demo launch ticket has already been used. Please launch a fresh session from Super Admin.")
    cache.set(cache_key, True, timeout=120)

    try:
        user = User.objects.get(id=int(user_id_str))
    except (User.DoesNotExist, ValueError):
        raise ValueError("The requested demo account could not be found.")

    redirect_url = DEMO_PERSONAS.get(role, {}).get("redirect_url", "/dashboard/teacher")
    logger.info("Successfully consumed demo launch ticket for user=%s role=%s", user.username, role)
    return user, redirect_url
