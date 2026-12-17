"""
Management command: reset_and_seed_navchetan

Wipes ALL data scoped to 'Navchetan Vidya Sankul, Ahmedabad' (School #8) —
teachers, students, classes, questions, papers, deliveries, attempts, PYQ docs/reports,
and audit logs — while keeping other schools and Global QBM intact, then seeds a
realistic, lived-in Gujarat (GSEB) school ecosystem:

  - 5 Teachers (Gujarati names, distinct subjects, backdated join dates)
  - 5 Classes (8-A, 9-A, 9-B, 10-A, 10-B)
    * Each of the 5 teachers is Class Teacher of 1 class AND Subject Teacher
      across the other 4 classes (ClassSubjectTeacher mappings)
  - 50–60 Gujarati Students per class (275 total across 5 classes)
    * Realistic mix: ~65% added by their Class Teacher, ~35% added by School Admin
    * Varied learning tiers (1..10), streaks, support flags, tier locks, progression logs
  - Multi-stage GSEB Question Bank (~80 questions across Std 8/9/10 & all 5 subjects)
    * Authored by DEO, Dual Role, and Teachers across APPROVED, SUBMITTED,
      UNDER_VALIDATION, CORRECTION_REQUIRED, DRAFT, REJECTED + validation history & variants
  - Historical & active Papers, Versions (regular + tiered), Deliveries (CLOSED/ACTIVE/PRINT),
    Attempts (EVALUATED, SUBMITTED awaiting manual grading, IN_PROGRESS, NOT_STARTED),
    Answers, Proctoring Logs, PYQ Papers/Reports, and backdated AuditLogs.

Usage:
    python manage.py reset_and_seed_navchetan
"""

from __future__ import annotations

import datetime
import hashlib
import logging
import random
from decimal import Decimal
from typing import Any

from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_delete, post_save
from django.utils import timezone

from attempts.models import Answer, Attempt, AttemptStatus
from content.models import (
    BankSource,
    Book,
    Chapter,
    Difficulty,
    LearnerLevel,
    Question,
    QuestionType,
    QuestionValidationHistory,
    QuestionVariant,
    Topic,
    ValidationAction,
    ValidationStatus,
)
from content_ingestion.models import IngestionJob
from core.models import AuditLog
from papers.models import (
    Delivery,
    DeliveryMode,
    DeliveryStatus,
    Paper,
    PaperExportJob,
    PaperGenerationJob,
    PaperStatus,
    PaperVersion,
    VersionStatus,
)
from pyq.models import PastPaperDocument, PyqAnalysisReport, PyqReportStatus, PyqSourceType
from schools.models import ClassSection, ClassSubjectTeacher, School
from users.capability_defaults import (
    grant_deo_and_validator_defaults,
    grant_deo_defaults,
    grant_qbm_defaults,
    grant_school_admin_defaults,
    grant_teacher_defaults,
    grant_validator_defaults,
)
from users.models import (
    Capability,
    CapabilityName,
    TierChangeDirection,
    TierProgressionLog,
    User,
    UserCapability,
)

SCHOOL_NAME = "Navchetan Vidya Sankul, Ahmedabad"
DEMO_PASSWORD = "Conclave@2026"
REF_PREFIX = "NVS_GJ_"

GUJARATI_MALE_FIRST = [
    "Aarav", "Vihaan", "Devansh", "Tirth", "Yug", "Parth", "Dhruv", "Darshan",
    "Rudra", "Smit", "Mihir", "Jeet", "Keyur", "Meet", "Harshil", "Rushabh",
    "Kush", "Jay", "Naitik", "Samarth", "Pranav", "Karan", "Manav", "Yash",
    "Ved", "Vraj", "Krish", "Harsh", "Rohan", "Het", "Aryan", "Kathan",
    "Nisarg", "Pujan", "Dev", "Shubh", "Om", "Ansh", "Moksh", "Daksh",
]

GUJARATI_FEMALE_FIRST = [
    "Diya", "Kavya", "Hetvi", "Mahi", "Prisha", "Krisha", "Heer", "Niyati",
    "Jahnvi", "Riya", "Tanvi", "Bansari", "Foram", "Priyanshi", "Maitri",
    "Nidhi", "Aayushi", "Devika", "Khushi", "Palak", "Hetal", "Kinjal",
    "Drashti", "Vishwa", "Dhruvi", "Shreya", "Kunjal", "Aesha", "Nandini",
    "Vaidehi", "Ananya", "Pari", "Prachi", "Riddhi", "Siddhi", "Vrunda",
    "Mishti", "Heli", "Jinal", "Tithi",
]

GUJARATI_LAST_NAMES = [
    "Patel", "Shah", "Mehta", "Desai", "Joshi", "Trivedi", "Bhatt", "Parikh",
    "Parekh", "Pandya", "Modi", "Chauhan", "Solanki", "Gajjar", "Kothari",
    "Vyas", "Parmar", "Gohil", "Jadeja", "Vaghela", "Panchal", "Soni",
    "Amin", "Thakkar", "Prajapati", "Raval", "Barot", "Kansara", "Upadhyay",
    "Dave", "Bhatiya", "Chaudhary", "Mistry", "Zala", "Patelia", "Rana",
]

TIER_CHOICES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
TIER_WEIGHTS = [5, 8, 11, 14, 16, 14, 11, 9, 7, 5]


class Command(BaseCommand):
    help = "Wipe all Navchetan Vidya Sankul (School #8) data and seed a realistic historical Gujarati school."

    def _log(self, msg: str):
        self.stdout.write(msg)
        self.stdout.flush()

    def handle(self, *args, **options):
        logging.getLogger("django.db.backends").setLevel(logging.WARNING)
        rng = random.Random(20261217)
        now = timezone.now()

        self._ensure_capabilities()

        from users.views import _on_capability_saved_or_deleted, _on_user_saved_or_deleted

        post_delete.disconnect(_on_capability_saved_or_deleted, sender=UserCapability)
        post_save.disconnect(_on_capability_saved_or_deleted, sender=UserCapability)
        post_delete.disconnect(_on_user_saved_or_deleted, sender=User)
        post_save.disconnect(_on_user_saved_or_deleted, sender=User)
        try:
            with transaction.atomic():
                school = self._get_or_create_school()
                self._wipe_school_data(school)
                self._log("1/7 Seeding staff & 5 teachers...")
                staff = self._seed_staff_and_teachers(school, now)
                self._log("2/7 Seeding 5 classes & cross-class subject mappings...")
                classes = self._seed_classes_and_subject_mappings(school, staff, now)
                self._log("3/7 Seeding 275 Gujarati students (50-60 per class)...")
                students_by_class = self._seed_students(school, classes, staff, rng, now)
                self._log("4/7 Seeding multi-stage GSEB question bank...")
                questions_by_subject = self._seed_question_bank(school, staff, rng, now)
                self._log("5/7 Seeding historical & active papers, versions, deliveries...")
                deliveries_info = self._seed_papers_and_deliveries(
                    school, classes, staff, students_by_class, questions_by_subject, rng, now
                )
                self._log("6/7 Seeding student attempts, grading & tier progression logs...")
                self._seed_attempts_grading_and_progression(
                    school, classes, staff, students_by_class, deliveries_info, rng, now
                )
                self._log("7/7 Seeding PYQ papers/reports & audit logs...")
                self._seed_pyq_data(school, staff, now)
                self._seed_audit_logs(school, staff, students_by_class, deliveries_info, rng, now)

            cache.delete("user_stats_global")
            cache.delete(f"user_stats_school_{school.id}")
        finally:
            post_delete.connect(_on_capability_saved_or_deleted, sender=UserCapability)
            post_save.connect(_on_capability_saved_or_deleted, sender=UserCapability)
            post_delete.connect(_on_user_saved_or_deleted, sender=User)
            post_save.connect(_on_user_saved_or_deleted, sender=User)

        total_students = sum(len(v) for v in students_by_class.values())
        self._log(self.style.SUCCESS("\n[OK] Navchetan Vidya Sankul wiped and reseeded cleanly!"))
        self._log(f"School: {school.name} (ID={school.id})")
        self._log(f"Teachers: 5 | Classes: 5 | Students: {total_students}")
        self._log(f"Demo Password for all seeded accounts: {DEMO_PASSWORD}")

    def _ensure_capabilities(self):
        existing = set(Capability.objects.values_list("name", flat=True))
        missing = [Capability(name=c) for c in CapabilityName.values if c not in existing]
        if missing:
            Capability.objects.bulk_create(missing)

    def _get_or_create_school(self) -> School:
        school, _ = School.objects.get_or_create(
            name=SCHOOL_NAME,
            defaults={
                "max_students": 500,
                "max_teachers": 50,
                "question_bank_enabled": True,
                "validation_workflow_enabled": True,
                "pyq_analysis_enabled": True,
                "config": {
                    "board": "GSEB",
                    "curriculum": "GSEB (Gujarat State Board)",
                    "city": "Ahmedabad, Gujarat",
                    "pyq_access_policy": {"teachers": True, "students": True},
                },
            },
        )
        cfg = dict(school.config or {})
        cfg.update({
            "board": "GSEB",
            "curriculum": "GSEB (Gujarat State Board)",
            "city": "Ahmedabad, Gujarat",
            "pyq_access_policy": {"teachers": True, "students": True},
        })
        school.max_students = 500
        school.max_teachers = 50
        school.question_bank_enabled = True
        school.validation_workflow_enabled = True
        school.pyq_analysis_enabled = True
        school.config = cfg
        school.save()
        return school

    def _wipe_school_data(self, school: School):
        self._log(f"Wiping all existing data for '{school.name}' (ID={school.id})...")
        school_user_ids = list(User.objects.filter(school=school).values_list("id", flat=True))

        AuditLog.objects.filter(
            Q(user_id__in=school_user_ids)
            | Q(target_type="schools.school", target_id=str(school.id))
        ).delete()
        TierProgressionLog.objects.filter(
            Q(student_id__in=school_user_ids) | Q(changed_by_id__in=school_user_ids)
        ).delete()

        Answer.objects.filter(
            Q(attempt__student_id__in=school_user_ids)
            | Q(attempt__delivery__paper_version__paper__school=school)
        ).delete()
        Attempt.objects.filter(
            Q(student_id__in=school_user_ids)
            | Q(delivery__paper_version__paper__school=school)
        ).delete()

        Delivery.objects.filter(
            Q(paper_version__paper__school=school) | Q(created_by_id__in=school_user_ids)
        ).delete()
        PaperExportJob.objects.filter(
            Q(paper__school=school) | Q(created_by_id__in=school_user_ids)
        ).delete()
        PaperGenerationJob.objects.filter(
            Q(paper__school=school) | Q(created_by_id__in=school_user_ids)
        ).delete()
        PaperVersion.objects.filter(paper__school=school).delete()
        Paper.objects.filter(Q(school=school) | Q(created_by_id__in=school_user_ids)).delete()

        PyqAnalysisReport.objects.filter(school=school).delete()
        PastPaperDocument.objects.filter(school=school).delete()
        IngestionJob.objects.filter(school=school).delete()

        school_qs = Question.objects.filter(
            Q(school=school)
            | Q(created_by_id__in=school_user_ids)
            | Q(source_reference__startswith="CONCLAVE_GJ_")
            | Q(source_reference__startswith=REF_PREFIX)
        )
        QuestionValidationHistory.objects.filter(question__in=school_qs).delete()
        QuestionVariant.objects.filter(parent_question__in=school_qs).delete()
        school_qs.delete()

        ClassSubjectTeacher.objects.filter(class_section__school=school).delete()
        ClassSection.objects.filter(school=school).delete()

        UserCapability.objects.filter(user_id__in=school_user_ids).delete()
        User.objects.filter(school=school).delete()

    def _create_user(
        self,
        *,
        username: str,
        email: str,
        first_name: str,
        last_name: str,
        role: str,
        mobile: str,
        school: School | None,
        hashed_pw: str,
        date_joined: datetime.datetime,
        created_by: User | None = None,
        primary_subject: str = "",
        class_section: ClassSection | None = None,
        gr_number: str = "",
        roll_number: str = "",
        proficiency_tier: int = 1,
    ) -> User:
        return User.objects.create(
            username=username,
            email=email,
            password=hashed_pw,
            first_name=first_name,
            last_name=last_name,
            role=role,
            mobile_number=mobile,
            school=school,
            created_by=created_by,
            primary_subject=primary_subject,
            class_section=class_section,
            gr_number=gr_number,
            roll_number=roll_number,
            proficiency_tier=proficiency_tier,
            is_active=True,
            date_joined=date_joined,
        )

    def _grant_cap(self, user: User, cap_name: str, granted_by: User | None):
        cap = Capability.objects.get(name=cap_name)
        UserCapability.objects.get_or_create(
            user=user,
            capability=cap,
            defaults={"granted_by": granted_by},
        )

    def _seed_staff_and_teachers(self, school: School, now: datetime.datetime) -> dict[str, Any]:
        hashed_pw = make_password(DEMO_PASSWORD)
        super_ref = User.objects.filter(is_superuser=True).first()

        qbm, _ = User.objects.get_or_create(
            username="siddharth.dave",
            defaults={
                "email": "siddharth.dave@gsebqbm.edu.in",
                "first_name": "Siddharth",
                "last_name": "Dave",
                "role": "Question Bank Manager",
                "mobile_number": "+919825022104",
                "school": None,
                "password": hashed_pw,
                "is_active": True,
            },
        )
        grant_qbm_defaults(qbm, granted_by=super_ref)

        sa = self._create_user(
            username="prashant.mehta",
            email="prashant.mehta@navchetan.edu.in",
            first_name="Prashantbhai",
            last_name="Mehta",
            role="School Admin",
            mobile="+919825011201",
            school=school,
            hashed_pw=hashed_pw,
            date_joined=now - datetime.timedelta(days=240),
            created_by=super_ref,
        )
        grant_school_admin_defaults(sa, granted_by=super_ref)
        self._grant_cap(sa, CapabilityName.UPLOAD_STUDY_MATERIAL, super_ref)
        self._grant_cap(sa, CapabilityName.VIEW_PYQ_INSIGHTS, super_ref)
        self._grant_cap(sa, CapabilityName.MANAGE_PYQ_PAPERS, super_ref)

        deo = self._create_user(
            username="jignesh.parmar",
            email="jignesh.parmar@navchetan.edu.in",
            first_name="Jignesh",
            last_name="Parmar",
            role="Data Entry Operator",
            mobile="+919825022101",
            school=school,
            hashed_pw=hashed_pw,
            date_joined=now - datetime.timedelta(days=195),
            created_by=sa,
        )
        grant_deo_defaults(deo, granted_by=sa)

        val = self._create_user(
            username="meenakshi.bhatt",
            email="meenakshi.bhatt@navchetan.edu.in",
            first_name="Meenakshi",
            last_name="Bhatt",
            role="Validator",
            mobile="+919825022102",
            school=school,
            hashed_pw=hashed_pw,
            date_joined=now - datetime.timedelta(days=190),
            created_by=sa,
        )
        grant_validator_defaults(val, granted_by=sa)

        dual = self._create_user(
            username="komal.vyas",
            email="komal.vyas@navchetan.edu.in",
            first_name="Komal",
            last_name="Vyas",
            role="DEO & Validator",
            mobile="+919825022103",
            school=school,
            hashed_pw=hashed_pw,
            date_joined=now - datetime.timedelta(days=185),
            created_by=sa,
        )
        grant_deo_and_validator_defaults(dual, granted_by=sa)

        teacher_specs = [
            ("neha.desai", "Neha", "Desai", "+919825011301", "Mathematics", 210),
            ("harsh.joshi", "Harshvardhan", "Joshi", "+919825011302", "Science", 205),
            ("krunal.trivedi", "Krunal", "Trivedi", "+919825011303", "Computer Science", 198),
            ("bhumi.shah", "Bhumi", "Shah", "+919825011304", "English", 188),
            ("chirag.pandya", "Chirag", "Pandya", "+919825011305", "Social Science", 175),
        ]
        teachers: dict[str, User] = {}
        for uname, fn, ln, mob, subj, days_ago in teacher_specs:
            t = self._create_user(
                username=uname,
                email=f"{uname}@navchetan.edu.in",
                first_name=fn,
                last_name=ln,
                role="Teacher",
                mobile=mob,
                school=school,
                hashed_pw=hashed_pw,
                date_joined=now - datetime.timedelta(days=days_ago),
                created_by=sa,
                primary_subject=subj,
            )
            grant_teacher_defaults(t, granted_by=sa)
            self._grant_cap(t, CapabilityName.UPLOAD_STUDY_MATERIAL, sa)
            self._grant_cap(t, CapabilityName.VIEW_PYQ_INSIGHTS, sa)
            self._grant_cap(t, CapabilityName.MANAGE_PYQ_PAPERS, sa)
            teachers[uname] = t

        return {
            "qbm": qbm,
            "school_admin": sa,
            "deo": deo,
            "validator": val,
            "dual": dual,
            "teachers": teachers,
        }

    def _seed_classes_and_subject_mappings(
        self, school: School, staff: dict[str, Any], now: datetime.datetime
    ) -> dict[str, ClassSection]:
        teachers = staff["teachers"]

        class_specs = [
            ("10-A", 10, "A", "neha.desai", "Mathematics", 65),
            ("10-B", 10, "B", "harsh.joshi", "Science", 65),
            ("9-A", 9, "A", "krunal.trivedi", "Computer Science", 65),
            ("9-B", 9, "B", "bhumi.shah", "English", 65),
            ("8-A", 8, "A", "chirag.pandya", "Social Science", 65),
        ]

        classes: dict[str, ClassSection] = {}
        for key, std, sec, ct_uname, ct_subj, cap in class_specs:
            cs = ClassSection.objects.create(
                school=school,
                standard=std,
                section=sec,
                max_students=cap,
                class_teacher=teachers[ct_uname],
                class_teacher_subject=ct_subj,
            )
            classes[key] = cs

        ClassSection.objects.filter(school=school).update(
            created_at=now - datetime.timedelta(days=170)
        )

        subject_teacher_map = [
            ("Mathematics", "neha.desai"),
            ("Science", "harsh.joshi"),
            ("Computer Science", "krunal.trivedi"),
            ("English", "bhumi.shah"),
            ("Social Science", "chirag.pandya"),
        ]
        mappings = [
            ClassSubjectTeacher(
                class_section=cls,
                subject=subj,
                teacher=teachers[t_uname],
            )
            for cls in classes.values()
            for subj, t_uname in subject_teacher_map
        ]
        ClassSubjectTeacher.objects.bulk_create(mappings)

        return classes

    def _seed_students(
        self,
        school: School,
        classes: dict[str, ClassSection],
        staff: dict[str, Any],
        rng: random.Random,
        now: datetime.datetime,
    ) -> dict[str, list[User]]:
        sa = staff["school_admin"]
        hashed_pw = make_password(DEMO_PASSWORD)
        attempt_cap = Capability.objects.get(name=CapabilityName.ATTEMPT_TEST)
        result_cap = Capability.objects.get(name=CapabilityName.VIEW_OWN_RESULT)

        class_counts = {
            "10-A": 56,
            "10-B": 54,
            "9-A": 58,
            "9-B": 52,
            "8-A": 55,
        }

        existing_usernames = set(User.objects.values_list("username", flat=True))
        all_new_users: list[User] = []
        cls_key_per_user: list[str] = []
        mob_counter = 33101

        for cls_key, count in class_counts.items():
            cls = classes[cls_key]
            ct = cls.class_teacher

            for roll in range(1, count + 1):
                if cls_key == "10-A" and roll == 1:
                    fn, ln = "Aarav", "Patel"
                    uname = "aarav.patel"
                    creator = ct
                    tier = 5
                else:
                    is_female = rng.random() < 0.48
                    fn = rng.choice(GUJARATI_FEMALE_FIRST if is_female else GUJARATI_MALE_FIRST)
                    ln = rng.choice(GUJARATI_LAST_NAMES)
                    base_uname = f"{fn.lower()}.{ln.lower()}"
                    uname = base_uname
                    suffix = 2
                    while uname in existing_usernames:
                        uname = f"{base_uname}{suffix}"
                        suffix += 1
                    creator = sa if rng.random() < 0.35 else ct
                    tier = rng.choices(TIER_CHOICES, weights=TIER_WEIGHTS, k=1)[0]

                existing_usernames.add(uname)
                mob = f"+9198250{mob_counter:05d}"
                mob_counter += 1
                joined_days = rng.randint(25, 165)

                all_new_users.append(
                    User(
                        username=uname,
                        email=f"{uname}@navchetan.edu.in",
                        password=hashed_pw,
                        first_name=fn,
                        last_name=ln,
                        role="Student",
                        mobile_number=mob,
                        school=school,
                        created_by=creator,
                        class_section=cls,
                        gr_number=f"NVS-{cls.standard:02d}{cls.section}-{roll:03d}",
                        roll_number=str(roll),
                        proficiency_tier=tier,
                        is_active=True,
                        date_joined=now - datetime.timedelta(days=joined_days),
                    )
                )
                cls_key_per_user.append(cls_key)

        created_students = User.objects.bulk_create(all_new_users, batch_size=300)

        cap_links = []
        students_by_class: dict[str, list[User]] = {k: [] for k in class_counts}
        for stu, c_key in zip(created_students, cls_key_per_user):
            students_by_class[c_key].append(stu)
            cap_links.append(UserCapability(user=stu, capability=attempt_cap, granted_by=stu.created_by))
            cap_links.append(UserCapability(user=stu, capability=result_cap, granted_by=stu.created_by))
        UserCapability.objects.bulk_create(cap_links, batch_size=600, ignore_conflicts=True)

        return students_by_class

    def _seed_question_bank(
        self,
        school: School,
        staff: dict[str, Any],
        rng: random.Random,
        now: datetime.datetime,
    ) -> dict[str, list[Question]]:
        deo = staff["deo"]
        val = staff["validator"]
        dual = staff["dual"]
        teachers = staff["teachers"]

        books_spec = [
            ("Mathematics for Class 10 (GSEB)", "Mathematics", "Class 10", [
                (4, "Quadratic Equations & Arithmetic Progressions", ["Discriminant & Roots", "Arithmetic Progressions"]),
                (8, "Introduction to Trigonometry", ["Trigonometric Ratios", "Identities & Heights"]),
            ]),
            ("Science & Technology for Class 10 (GSEB)", "Science", "Class 10", [
                (1, "Chemical Reactions and Equations", ["Balancing & Redox", "Acids, Bases & Salts"]),
                (12, "Electricity & Magnetic Effects", ["Ohm's Law & Circuits", "Electric Power & Heating"]),
            ]),
            ("Mathematics for Class 9 (GSEB)", "Mathematics", "Class 9", [
                (2, "Polynomials & Linear Equations", ["Remainder Theorem", "Linear Graphs"]),
                (6, "Lines, Angles & Triangles", ["Congruence Criteria", "Angle Sum Properties"]),
            ]),
            ("Science & Technology for Class 9 (GSEB)", "Science", "Class 9", [
                (8, "Motion, Force & Laws of Motion", ["Equations of Motion", "Newton's Laws"]),
            ]),
            ("Computer Studies for Class 9 & 10 (GSEB)", "Computer Science", "Class 10", [
                (3, "Python Programming & Data Structures", ["Loops & Functions", "Lists & Dictionaries"]),
                (5, "Web Technologies & Networking", ["HTML5 & Semantic Tags", "Network Topologies"]),
            ]),
            ("English First Language Class 9 & 10 (GSEB)", "English", "Class 10", [
                (1, "Prose, Grammar & Composition", ["Tenses & Voice", "Reading Comprehension"]),
            ]),
            ("Social Science for Class 8 & 9 (GSEB)", "Social Science", "Class 8", [
                (2, "Indian Freedom Movement & Constitution", ["1857 to Gandhi Era", "Fundamental Rights"]),
                (4, "Resources, Agriculture & Geography of Gujarat", ["Soil & Water Conservation", "Major Crops & Ports"]),
            ]),
        ]

        topics: dict[str, list[Topic]] = {}
        for title, subj, grade, chapters in books_spec:
            book, _ = Book.objects.get_or_create(
                title=title,
                subject=subj,
                grade=grade,
                board="GSEB",
                defaults={"publisher": "Gujarat State Board of School Textbooks (GSBSTB)"},
            )
            topics.setdefault(subj, [])
            for ch_order, ch_title, topic_names in chapters:
                ch, _ = Chapter.objects.get_or_create(
                    book=book,
                    chapter_order=ch_order,
                    defaults={"title": ch_title},
                )
                for tname in topic_names:
                    top, _ = Topic.objects.get_or_create(chapter=ch, name=tname)
                    topics[subj].append(top)

        q_templates: dict[str, list[tuple[str, str, str, float, str, dict | None, str, str]]] = {
            "Mathematics": [
                (QuestionType.MCQ, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 r"For the quadratic equation $2x^2 - 5x + 3 = 0$, what is the discriminant $D$?",
                 {"A": "1", "B": "49", "C": "-1", "D": "25"}, "A", r"$D = (-5)^2 - 4(2)(3) = 1$."),
                (QuestionType.MCQ, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 r"Find the $10^{\text{th}}$ term of the AP $3, 7, 11, 15, \dots$",
                 {"A": "35", "B": "39", "C": "43", "D": "47"}, "B", r"$a_{10} = 3 + 9(4) = 39$."),
                (QuestionType.MCQ, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 1,
                 r"If $\sin A = \frac{3}{5}$ for acute angle $A$, what is $\cos A$?",
                 {"A": r"$\frac{4}{5}$", "B": r"$\frac{3}{4}$", "C": r"$\frac{5}{4}$", "D": r"$\frac{2}{5}$"}, "A",
                 r"$\cos A = \sqrt{1 - 9/25} = 4/5$."),
                (QuestionType.MCQ, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 1,
                 r"If $kx^2 - 6x + 9 = 0$ has equal real roots, find $k$.",
                 {"A": "0", "B": "1", "C": "3", "D": "9"}, "B", r"$36 - 36k = 0 \implies k = 1$."),
                (QuestionType.MCQ, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 r"What is the remainder when $p(x) = x^2 - 4x + 7$ is divided by $(x - 2)$?",
                 {"A": "1", "B": "3", "C": "5", "D": "7"}, "B", r"$p(2) = 4 - 8 + 7 = 3$."),
                (QuestionType.MCQ, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 1,
                 r"If two supplementary angles differ by $36^\circ$, find the smaller angle.",
                 {"A": "54°", "B": "72°", "C": "108°", "D": "62°"}, "B", r"$x + (x + 36) = 180 \implies x = 72^\circ$."),
                (QuestionType.ONE_WORD, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 r"Write the value of $\tan 45^\circ + \cot 45^\circ$.", None, "2", r"$1 + 1 = 2$."),
                (QuestionType.FILL_IN_THE_BLANKS, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 1,
                 r"The sum of all interior angles of a triangle is ______ degrees.", None, "180",
                 "By the angle sum property of triangles."),
                (QuestionType.SHORT_ANSWER, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 3,
                 r"Find the sum of the first $20$ terms of the AP $2, 7, 12, 17, \dots$", None, "990",
                 r"$S_{20} = 10[4 + 19(5)] = 990$."),
                (QuestionType.SHORT_ANSWER, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 3,
                 r"Evaluate: $2\tan^2 45^\circ + \cos^2 30^\circ - \sin^2 60^\circ$.", None, "2",
                 r"$2(1)^2 + 3/4 - 3/4 = 2$."),
                (QuestionType.LONG_ANSWER, Difficulty.HARD, LearnerLevel.ADVANCED, 5,
                 r"An express train from Ahmedabad to Vadodara takes $1$ hour less than a passenger train to cover $132\text{ km}$. If the express speed is $11\text{ km/h}$ higher, find both speeds.",
                 None, "Passenger: 33 km/h, Express: 44 km/h",
                 r"$\frac{132}{x} - \frac{132}{x+11} = 1 \implies x = 33\text{ km/h}$."),
                (QuestionType.LONG_ANSWER, Difficulty.HARD, LearnerLevel.ADVANCED, 5,
                 r"Prove that $\frac{\cos A}{1 + \sin A} + \frac{1 + \sin A}{\cos A} = 2\sec A$.",
                 None, "LHS simplifies to 2/(cos A) = 2 sec A = RHS",
                 "Combine fractions and apply sin^2 A + cos^2 A = 1."),
            ],
            "Science": [
                (QuestionType.MCQ, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 "Which gas is evolved when zinc granules react with dilute hydrochloric acid?",
                 {"A": "Oxygen", "B": "Hydrogen", "C": "Chlorine", "D": "Nitrogen"}, "B",
                 "Zn + 2HCl -> ZnCl2 + H2(g)."),
                (QuestionType.MCQ, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 "What is the SI unit of electrical resistance?",
                 {"A": "Volt", "B": "Ampere", "C": "Ohm", "D": "Watt"}, "C",
                 "Resistance R = V/I is measured in Ohms (Ω)."),
                (QuestionType.MCQ, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 1,
                 "In the reaction CuO + H2 -> Cu + H2O, which substance is reduced?",
                 {"A": "H2", "B": "CuO", "C": "H2O", "D": "Cu"}, "B",
                 "CuO loses oxygen to form Cu, so CuO is reduced."),
                (QuestionType.MCQ, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 1,
                 "If three resistors of 2 Ω, 3 Ω, and 6 Ω are connected in parallel, their equivalent resistance is:",
                 {"A": "11 Ω", "B": "1 Ω", "C": "2 Ω", "D": "0.5 Ω"}, "B",
                 "1/R = 1/2 + 1/3 + 1/6 = 1 -> R = 1 Ω."),
                (QuestionType.MCQ, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 "Which law explains why passengers lurch forward when a moving bus stops suddenly?",
                 {"A": "Newton's First Law", "B": "Newton's Third Law", "C": "Ohm's Law", "D": "Boyle's Law"}, "A",
                 "Inertia of motion (Newton's First Law)."),
                (QuestionType.ONE_WORD, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 "Name the pH value of a neutral aqueous solution at 25°C.", None, "7",
                 "Pure water has pH = 7."),
                (QuestionType.SHORT_ANSWER, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 3,
                 "State Ohm's Law and describe the V–I relationship for an ohmic conductor.", None,
                 "V = I * R at constant temperature; V is directly proportional to I.",
                 "Linear graph passing through origin with slope R."),
                (QuestionType.SHORT_ANSWER, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 3,
                 "Explain exothermic and endothermic reactions with one balanced chemical equation each.", None,
                 "Exothermic releases heat (CH4 + 2O2 -> CO2 + 2H2O); endothermic absorbs heat (CaCO3 -> CaO + CO2).",
                 "Provide balanced equations and enthalpy sign."),
                (QuestionType.LONG_ANSWER, Difficulty.HARD, LearnerLevel.ADVANCED, 5,
                 "Derive the formula for electrical energy consumed in a resistor R carrying current I for time t, and calculate the cost of running a 2 kW heater for 4 hours daily for 30 days at ₹6/unit.",
                 None, "H = I^2 R t; Energy = 240 kWh; Cost = ₹1,440",
                 "2 kW * 4 h * 30 = 240 units * ₹6 = ₹1,440."),
            ],
            "Computer Science": [
                (QuestionType.MCQ, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 "Which Python keyword is used to define a reusable function?",
                 {"A": "func", "B": "def", "C": "define", "D": "lambda"}, "B",
                 "`def` defines named functions in Python."),
                (QuestionType.MCQ, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 1,
                 "What is the output of `len({'a': 1, 'b': 2, 'c': 3})` in Python?",
                 {"A": "2", "B": "3", "C": "6", "D": "Error"}, "B",
                 "Dictionary has 3 key-value pairs."),
                (QuestionType.MCQ, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 "Which HTML5 tag defines the primary navigation block of a webpage?",
                 {"A": "<nav>", "B": "<header>", "C": "<section>", "D": "<aside>"}, "A",
                 "`<nav>` semantically marks navigation links."),
                (QuestionType.MCQ, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 1,
                 "Which network topology connects every node to a central switch or hub?",
                 {"A": "Ring", "B": "Bus", "C": "Star", "D": "Mesh"}, "C",
                 "Star topology uses a central switch/hub."),
                (QuestionType.ONE_WORD, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 "Which built-in Python data structure stores unique, unordered elements?", None, "set",
                 "Python `set` stores unique unordered items."),
                (QuestionType.SHORT_ANSWER, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 3,
                 "Differentiate between a Python `list` and a `tuple` with two practical examples.", None,
                 "Lists are mutable [1,2]; tuples are immutable (1,2) and faster for fixed records.",
                 "Mention mutability, syntax, and use-case."),
                (QuestionType.LONG_ANSWER, Difficulty.HARD, LearnerLevel.ADVANCED, 5,
                 "Write a Python function `grade_distribution(scores)` that counts distinctions (>=75), passes (40-74), and needs-support (<40) and explain its time complexity.",
                 None, "Single O(n) loop returning dict {'distinction': ..., 'pass': ..., 'support': ...}.",
                 "O(n) time, O(1) extra space."),
            ],
            "English": [
                (QuestionType.MCQ, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 "Choose the correct passive voice of: 'The teacher praised the students.'",
                 {"A": "The students are praised by the teacher.", "B": "The students were praised by the teacher.",
                  "C": "The students had been praised.", "D": "The teacher was praised."}, "B",
                 "Simple past active changes to 'were + past participle'."),
                (QuestionType.MCQ, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 1,
                 "Identify the figure of speech in: 'The wind whispered secrets through the neem trees.'",
                 {"A": "Simile", "B": "Metaphor", "C": "Personification", "D": "Alliteration"}, "C",
                 "Human quality 'whispered' is given to wind."),
                (QuestionType.MCQ, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 "Select the correctly punctuated sentence:",
                 {"A": "Ahmedabad, the largest city in Gujarat is vibrant.",
                  "B": "Ahmedabad, the largest city in Gujarat, is vibrant.",
                  "C": "Ahmedabad the largest city in Gujarat, is vibrant.",
                  "D": "Ahmedabad; the largest city in Gujarat is vibrant."}, "B",
                 "Appositive phrase requires commas on both sides."),
                (QuestionType.FILL_IN_THE_BLANKS, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 1,
                 "She has been studying for the board examination ______ three hours.", None, "for",
                 "'For' is used with durations of time."),
                (QuestionType.SHORT_ANSWER, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 3,
                 "Convert into indirect speech: Rohan said to Meera, 'Have you completed the science project today?'",
                 None, "Rohan asked Meera if she had completed the science project that day.",
                 "Change tense to past perfect and 'today' to 'that day'."),
                (QuestionType.LONG_ANSWER, Difficulty.HARD, LearnerLevel.ADVANCED, 5,
                 "Draft a formal letter to the Principal of Navchetan Vidya Sankul requesting a Science & Robotics Exhibition during National Science Day.",
                 None, "Formal letter format: sender/receiver address, subject, salutation, body, sign-off.",
                 "Award marks for format (2), clarity & tone (2), grammar (1)."),
            ],
            "Social Science": [
                (QuestionType.MCQ, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 "In which year did Mahatma Gandhi lead the historic Dandi Salt March from Sabarmati Ashram?",
                 {"A": "1920", "B": "1930", "C": "1942", "D": "1947"}, "B",
                 "The Dandi March took place in March–April 1930."),
                (QuestionType.MCQ, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 "Which port in Gujarat is India's largest major port by cargo volume (Deendayal Port)?",
                 {"A": "Kandla", "B": "Porbandar", "C": "Bhavnagar", "D": "Veraval"}, "A",
                 "Deendayal Port is at Kandla, Kachchh."),
                (QuestionType.MCQ, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 1,
                 "Which Article of the Indian Constitution guarantees the Right to Constitutional Remedies?",
                 {"A": "Article 14", "B": "Article 19", "C": "Article 21", "D": "Article 32"}, "D",
                 "Dr. B.R. Ambedkar called Article 32 the heart and soul of the Constitution."),
                (QuestionType.ONE_WORD, Difficulty.EASY, LearnerLevel.BEGINNER, 1,
                 "Name the black soil region in Gujarat famous for cotton cultivation.", None, "Regur",
                 "Black soil is also known as Regur soil."),
                (QuestionType.SHORT_ANSWER, Difficulty.MEDIUM, LearnerLevel.INTERMEDIATE, 3,
                 "Explain three major causes of soil erosion in semi-arid regions of Gujarat and suggest two conservation measures.",
                 None, "Causes: overgrazing, deforestation, wind/runoff. Measures: contour bunding, shelterbelts.",
                 "3 causes + 2 concrete conservation steps."),
                (QuestionType.LONG_ANSWER, Difficulty.HARD, LearnerLevel.ADVANCED, 5,
                 "Analyze the role of the Non-Cooperation Movement (1920–1922) and Bardoli Satyagraha (1928) in mobilizing Gujarat during India's freedom struggle.",
                 None, "Discuss Gandhi's call for Swadeshi, Sardar Patel's leadership in Bardoli, peasant unity, and impact.",
                 "Cover both movements with key leaders and outcomes."),
            ],
        }

        subject_teacher_map = {
            "Mathematics": teachers["neha.desai"],
            "Science": teachers["harsh.joshi"],
            "Computer Science": teachers["krunal.trivedi"],
            "English": teachers["bhumi.shah"],
            "Social Science": teachers["chirag.pandya"],
        }

        pipeline_statuses = [
            ValidationStatus.APPROVED, ValidationStatus.APPROVED, ValidationStatus.APPROVED,
            ValidationStatus.APPROVED, ValidationStatus.APPROVED, ValidationStatus.APPROVED,
            ValidationStatus.SUBMITTED, ValidationStatus.UNDER_VALIDATION,
            ValidationStatus.CORRECTION_REQUIRED, ValidationStatus.DRAFT, ValidationStatus.REJECTED,
        ]

        q_objs: list[Question] = []
        q_meta: list[tuple[str, int, Any]] = []
        q_counter = 1

        for subj, tmpls in q_templates.items():
            subj_topics = topics[subj]
            subj_teacher = subject_teacher_map[subj]
            for pass_idx in range(2):
                for qt, diff, lvl, mk, txt, opts, ans, expl in tmpls:
                    top = rng.choice(subj_topics)
                    creator = rng.choice([deo, dual, subj_teacher])
                    bank_src = BankSource.TEACHER if creator == subj_teacher else BankSource.ORGANIZATION
                    if pass_idx == 0:
                        v_status = ValidationStatus.APPROVED
                        q_text = txt
                    else:
                        v_status = rng.choice(pipeline_statuses)
                        q_text = f"[Practice Set] {txt}"

                    rev = 2 if v_status in (ValidationStatus.CORRECTION_REQUIRED, ValidationStatus.APPROVED) and pass_idx == 1 else 1
                    q_objs.append(
                        Question(
                            topic=top,
                            question_text=q_text,
                            question_type=qt,
                            marks=Decimal(str(mk)),
                            difficulty=diff,
                            learner_level=lvl,
                            bank_source=bank_src,
                            school=school,
                            created_by=creator,
                            options=opts,
                            correct_answer=ans,
                            explanation=expl,
                            source_reference=f"{REF_PREFIX}{subj[:3].upper()}_{q_counter:03d}",
                            is_active=True,
                            validation_status=v_status,
                            revision=rev,
                        )
                    )
                    q_meta.append((subj, pass_idx, top))
                    q_counter += 1

        created_qs = Question.objects.bulk_create(q_objs, batch_size=200)

        m2m_links = []
        hist_objs: list[QuestionValidationHistory] = []
        var_objs: list[QuestionVariant] = []
        questions_by_subject: dict[str, list[Question]] = {s: [] for s in q_templates}

        ThroughModel = Question.topics.through
        for q, (subj, pass_idx, top) in zip(created_qs, q_meta):
            created_days = rng.randint(8, 95)
            q.created_at = now - datetime.timedelta(days=created_days)
            q.updated_at = now - datetime.timedelta(days=max(1, created_days - 2))
            m2m_links.append(ThroughModel(question_id=q.id, topic_id=top.id))

            if q.validation_status != ValidationStatus.DRAFT:
                hist_objs.append(
                    QuestionValidationHistory(
                        question=q,
                        actor=q.created_by,
                        action=ValidationAction.SUBMIT,
                        comment="Submitted GSEB curriculum question for review.",
                        revision=1,
                    )
                )
            if q.validation_status == ValidationStatus.APPROVED:
                hist_objs.append(
                    QuestionValidationHistory(
                        question=q,
                        actor=rng.choice([val, dual]),
                        action=ValidationAction.APPROVE,
                        comment="Verified against GSEB marking scheme and approved.",
                        revision=q.revision,
                    )
                )
                questions_by_subject[subj].append(q)
            elif q.validation_status == ValidationStatus.CORRECTION_REQUIRED:
                hist_objs.append(
                    QuestionValidationHistory(
                        question=q,
                        actor=val,
                        action=ValidationAction.SEND_FOR_CORRECTION,
                        comment="Please clarify units/stepwise rubric before final approval.",
                        revision=1,
                    )
                )
            elif q.validation_status == ValidationStatus.REJECTED:
                hist_objs.append(
                    QuestionValidationHistory(
                        question=q,
                        actor=val,
                        action=ValidationAction.REJECT,
                        comment="Duplicate concept covered in existing approved bank item.",
                        revision=1,
                    )
                )

            if pass_idx == 0 and q.validation_status == ValidationStatus.APPROVED and float(q.marks) >= 3:
                mk_val = float(q.marks)
                var_objs.append(
                    QuestionVariant(
                        parent_question=q,
                        variant_type=QuestionType.SHORT_ANSWER if mk_val == 5 else QuestionType.MCQ,
                        marks=Decimal("2.00") if mk_val == 5 else Decimal("1.00"),
                        difficulty=q.difficulty,
                        question_text=f"Quick Check Variant: {q.question_text[:120]}",
                        options={"A": "Option 1", "B": "Option 2", "C": "Option 3", "D": "Option 4"} if mk_val == 3 else None,
                        correct_answer="A" if mk_val == 3 else q.correct_answer,
                        explanation=q.explanation,
                    )
                )

        Question.objects.bulk_update(created_qs, ["created_at", "updated_at"], batch_size=200)
        ThroughModel.objects.bulk_create(m2m_links, ignore_conflicts=True)
        QuestionValidationHistory.objects.bulk_create(hist_objs, batch_size=200)
        QuestionVariant.objects.bulk_create(var_objs, batch_size=100)

        return questions_by_subject

    def _build_snapshot(self, qs: list[Question]) -> list[dict[str, Any]]:
        return [
            {
                "question_id": q.id,
                "question_text": q.question_text,
                "question_type": q.question_type,
                "marks": float(q.marks),
                "difficulty": q.difficulty,
                "learner_level": q.learner_level,
                "options": q.options,
                "correct_answer": q.correct_answer,
                "explanation": q.explanation,
                "topic_name": q.topic.name,
            }
            for q in qs
        ]

    def _seed_papers_and_deliveries(
        self,
        school: School,
        classes: dict[str, ClassSection],
        staff: dict[str, Any],
        students_by_class: dict[str, list[User]],
        questions_by_subject: dict[str, list[Question]],
        rng: random.Random,
        now: datetime.datetime,
    ) -> list[dict[str, Any]]:
        teachers = staff["teachers"]

        paper_plans = [
            ("neha.desai", "Mathematics", "10-A", "Std 10-A Mathematics — Unit Test 1 (Quadratic & AP)",
             PaperStatus.FINALIZED, DeliveryMode.ONLINE, DeliveryStatus.CLOSED, 52, False),
            ("neha.desai", "Mathematics", "10-A", "Std 10-A Mathematics — Mid-Term Evaluation",
             PaperStatus.FINALIZED, DeliveryMode.ONLINE, DeliveryStatus.CLOSED, 26, True),
            ("neha.desai", "Mathematics", "10-B", "Std 10-B Mathematics — Trigonometry & Roots Quiz",
             PaperStatus.FINALIZED, DeliveryMode.ONLINE, DeliveryStatus.ACTIVE, 4, False),
            ("neha.desai", "Mathematics", "9-A", "Std 9-A Mathematics — Polynomials Practice Sheet",
             PaperStatus.FINALIZED, DeliveryMode.PRINT, DeliveryStatus.ACTIVE, 12, False),
            ("neha.desai", "Mathematics", "10-A", "Std 10-A Mathematics — Pre-Board Mock Blueprint",
             PaperStatus.DRAFT, None, None, 2, False),

            ("harsh.joshi", "Science", "10-B", "Std 10-B Science — Chemical Reactions & Acids Test",
             PaperStatus.FINALIZED, DeliveryMode.ONLINE, DeliveryStatus.CLOSED, 44, False),
            ("harsh.joshi", "Science", "10-A", "Std 10-A Science — Electricity & Circuits Assessment",
             PaperStatus.FINALIZED, DeliveryMode.ONLINE, DeliveryStatus.ACTIVE, 5, True),
            ("harsh.joshi", "Science", "9-A", "Std 9-A Science — Laws of Motion Print Paper",
             PaperStatus.FINALIZED, DeliveryMode.PRINT, DeliveryStatus.ACTIVE, 18, False),

            ("krunal.trivedi", "Computer Science", "9-A", "Std 9-A Computer Studies — Python Basics Quiz",
             PaperStatus.FINALIZED, DeliveryMode.ONLINE, DeliveryStatus.CLOSED, 36, False),
            ("krunal.trivedi", "Computer Science", "10-A", "Std 10-A Computer Studies — Data Structures & Web",
             PaperStatus.FINALIZED, DeliveryMode.ONLINE, DeliveryStatus.ACTIVE, 6, False),
            ("krunal.trivedi", "Computer Science", "9-B", "Std 9-B Computer Studies — Networking Draft",
             PaperStatus.DRAFT, None, None, 3, False),

            ("bhumi.shah", "English", "9-B", "Std 9-B English — Grammar & Voice Diagnostic",
             PaperStatus.FINALIZED, DeliveryMode.ONLINE, DeliveryStatus.CLOSED, 40, False),
            ("bhumi.shah", "English", "10-B", "Std 10-B English — Literature & Composition Exam",
             PaperStatus.FINALIZED, DeliveryMode.ONLINE, DeliveryStatus.ACTIVE, 3, False),
            ("bhumi.shah", "English", "8-A", "Std 8-A English — Comprehension Worksheet",
             PaperStatus.FINALIZED, DeliveryMode.PRINT, DeliveryStatus.ACTIVE, 15, False),

            ("chirag.pandya", "Social Science", "8-A", "Std 8-A Social Science — Freedom Movement Test",
             PaperStatus.FINALIZED, DeliveryMode.ONLINE, DeliveryStatus.CLOSED, 32, False),
            ("chirag.pandya", "Social Science", "9-B", "Std 9-B Social Science — Geography & Constitution",
             PaperStatus.FINALIZED, DeliveryMode.ONLINE, DeliveryStatus.ACTIVE, 4, False),
            ("chirag.pandya", "Social Science", "10-A", "Std 10-A Social Science — Gujarat Heritage Draft",
             PaperStatus.DRAFT, None, None, 1, False),
        ]

        deliveries_info: list[dict[str, Any]] = []
        papers_to_backdate: list[Paper] = []
        versions_to_backdate: list[PaperVersion] = []
        deliveries_to_backdate: list[Delivery] = []

        for t_uname, subj, cls_key, title, p_status, d_mode, d_status, days_ago, tiered in paper_plans:
            teacher = teachers[t_uname]
            cls = classes[cls_key]
            avail_qs = questions_by_subject.get(subj) or []
            if not avail_qs:
                continue
            sample_qs = avail_qs[: min(8, len(avail_qs))]
            first_topic = sample_qs[0].topic

            created_dt = now - datetime.timedelta(days=days_ago + 3)
            paper = Paper.objects.create(
                title=title,
                instructions="Attempt all questions carefully. Show working steps for subjective answers.",
                created_by=teacher,
                school=school,
                chapter=first_topic.chapter,
                subjects=[subj],
                duration_minutes=45 if len(sample_qs) <= 6 else 60,
                total_question_count=len(sample_qs),
                specifications={"board": "GSEB", "standard": cls.standard, "class": cls.name},
                status=p_status,
            )
            paper.created_at = created_dt
            paper.updated_at = created_dt
            papers_to_backdate.append(paper)

            if p_status == PaperStatus.DRAFT:
                pv = PaperVersion.objects.create(
                    paper=paper,
                    version_label="A",
                    question_snapshot=self._build_snapshot(sample_qs[:4]),
                    status=VersionStatus.DRAFT,
                )
                pv.created_at = created_dt
                versions_to_backdate.append(pv)
                continue

            class_students = students_by_class[cls_key]

            if tiered:
                tier_buckets = [
                    (2, [s for s in class_students if s.proficiency_tier <= 3]),
                    (5, [s for s in class_students if 4 <= s.proficiency_tier <= 7]),
                    (8, [s for s in class_students if s.proficiency_tier >= 8]),
                ]
                for idx_t, (tier_num, bucket_students) in enumerate(tier_buckets):
                    if not bucket_students:
                        continue
                    qs_slice = sample_qs if idx_t == 1 else list(reversed(sample_qs))
                    pv = PaperVersion.objects.create(
                        paper=paper,
                        version_label=f"T{tier_num}-S1",
                        proficiency_tier=tier_num,
                        variant_index=1,
                        question_snapshot=self._build_snapshot(qs_slice),
                        status=VersionStatus.FINALIZED,
                    )
                    pv.created_at = created_dt
                    versions_to_backdate.append(pv)

                    avail_from = now - datetime.timedelta(days=days_ago)
                    avail_until = (
                        avail_from + datetime.timedelta(days=4)
                        if d_status == DeliveryStatus.CLOSED
                        else now + datetime.timedelta(days=6)
                    )
                    deliv = Delivery.objects.create(
                        paper_version=pv,
                        mode=d_mode,
                        target_class=cls,
                        status=d_status,
                        available_from=avail_from,
                        available_until=avail_until,
                        created_by=teacher,
                    )
                    deliv.assigned_students.set(bucket_students)
                    deliv.created_at = avail_from
                    deliveries_to_backdate.append(deliv)
                    deliveries_info.append({
                        "delivery": deliv,
                        "students": bucket_students,
                        "days_ago": days_ago,
                        "is_closed": d_status == DeliveryStatus.CLOSED,
                    })
            else:
                pv = PaperVersion.objects.create(
                    paper=paper,
                    version_label="A",
                    question_snapshot=self._build_snapshot(sample_qs),
                    status=VersionStatus.FINALIZED,
                )
                pv.created_at = created_dt
                versions_to_backdate.append(pv)

                avail_from = now - datetime.timedelta(days=days_ago)
                avail_until = (
                    avail_from + datetime.timedelta(days=5)
                    if d_status == DeliveryStatus.CLOSED
                    else now + datetime.timedelta(days=7)
                )
                deliv = Delivery.objects.create(
                    paper_version=pv,
                    mode=d_mode,
                    target_class=cls,
                    status=d_status,
                    available_from=avail_from,
                    available_until=avail_until,
                    created_by=teacher,
                )
                deliv.created_at = avail_from
                deliveries_to_backdate.append(deliv)
                if d_mode == DeliveryMode.ONLINE:
                    deliv.assigned_students.set(class_students)
                    deliveries_info.append({
                        "delivery": deliv,
                        "students": class_students,
                        "days_ago": days_ago,
                        "is_closed": d_status == DeliveryStatus.CLOSED,
                    })

        Paper.objects.bulk_update(papers_to_backdate, ["created_at", "updated_at"])
        PaperVersion.objects.bulk_update(versions_to_backdate, ["created_at"])
        Delivery.objects.bulk_update(deliveries_to_backdate, ["created_at"])

        return deliveries_info

    def _seed_attempts_grading_and_progression(
        self,
        school: School,
        classes: dict[str, ClassSection],
        staff: dict[str, Any],
        students_by_class: dict[str, list[User]],
        deliveries_info: list[dict[str, Any]],
        rng: random.Random,
        now: datetime.datetime,
    ):
        ordered = sorted(deliveries_info, key=lambda d: d["days_ago"], reverse=True)

        attempt_objs: list[Attempt] = []
        pending_answers_per_attempt: list[list[tuple[int, dict, str, bool | None, float | None]]] = []

        for d_info in ordered:
            deliv: Delivery = d_info["delivery"]
            students: list[User] = d_info["students"]
            days_ago: int = d_info["days_ago"]
            is_closed: bool = d_info["is_closed"]
            snap = deliv.paper_version.question_snapshot or []
            max_marks = float(deliv.paper_version.total_marks or sum(q.get("marks", 1) for q in snap))

            for stu in students:
                if is_closed:
                    stage = AttemptStatus.NOT_STARTED if rng.random() < 0.10 else AttemptStatus.EVALUATED
                else:
                    if stu.username == "aarav.patel":
                        stage = rng.choice([AttemptStatus.NOT_STARTED, AttemptStatus.EVALUATED])
                    else:
                        r = rng.random()
                        if r < 0.38:
                            stage = AttemptStatus.EVALUATED
                        elif r < 0.62:
                            stage = AttemptStatus.SUBMITTED
                        elif r < 0.78:
                            stage = AttemptStatus.IN_PROGRESS
                        else:
                            stage = AttemptStatus.NOT_STARTED

                if stage == AttemptStatus.NOT_STARTED:
                    continue

                started_at = now - datetime.timedelta(days=days_ago, hours=rng.randint(1, 5))
                submitted_at = (
                    started_at + datetime.timedelta(minutes=rng.randint(18, 42))
                    if stage in (AttemptStatus.SUBMITTED, AttemptStatus.EVALUATED)
                    else None
                )

                base_skill = 0.32 + (stu.proficiency_tier * 0.06) + rng.uniform(-0.14, 0.14)
                base_skill = min(0.97, max(0.18, base_skill))
                warnings = rng.choices([0, 0, 0, 1, 2, 3], weights=[50, 20, 10, 12, 5, 3], k=1)[0]
                proc_logs = [
                    {"event": "TAB_SWITCH", "timestamp": (started_at + datetime.timedelta(minutes=5 * (i + 1))).isoformat()}
                    for i in range(warnings)
                ]

                total_awarded = 0.0
                ans_tuples: list[tuple[int, dict, str, bool | None, float | None]] = []
                for idx_q, q_item in enumerate(snap):
                    q_id = q_item["question_id"]
                    q_type = q_item["question_type"]
                    q_marks = float(q_item.get("marks", 1))
                    correct_ans = str(q_item.get("correct_answer", "A"))

                    if stage == AttemptStatus.IN_PROGRESS and idx_q >= len(snap) // 2:
                        continue

                    is_obj = q_type in (QuestionType.MCQ, QuestionType.ONE_WORD, QuestionType.FILL_IN_THE_BLANKS)
                    got_right = rng.random() < base_skill

                    if is_obj:
                        if q_type == QuestionType.MCQ:
                            wrong_opts = [k for k in ("A", "B", "C", "D") if k != correct_ans]
                            resp = correct_ans if got_right else rng.choice(wrong_opts or ["B"])
                        else:
                            resp = correct_ans if got_right else "Attempted answer"

                        is_corr = got_right if stage != AttemptStatus.IN_PROGRESS else None
                        m_aw = q_marks if (got_right and stage != AttemptStatus.IN_PROGRESS) else (0.0 if stage != AttemptStatus.IN_PROGRESS else None)
                    else:
                        resp = (
                            "Step 1: Given values identified. Step 2: Applied standard GSEB formula and verified result."
                            if got_right
                            else "Tried solving using partial formula."
                        )
                        if stage == AttemptStatus.EVALUATED:
                            frac = rng.uniform(0.75, 1.0) if got_right else rng.uniform(0.15, 0.50)
                            m_aw = round(q_marks * frac * 2) / 2
                            is_corr = m_aw >= (q_marks * 0.6)
                        else:
                            m_aw = None
                            is_corr = None

                    if m_aw is not None:
                        total_awarded += m_aw
                    ans_tuples.append((q_id, q_item, resp, is_corr, m_aw))

                att = Attempt(
                    delivery=deliv,
                    student=stu,
                    status=stage,
                    started_at=started_at,
                    submitted_at=submitted_at,
                    score=Decimal(str(round(total_awarded, 2))) if stage in (AttemptStatus.SUBMITTED, AttemptStatus.EVALUATED) else None,
                    max_score=Decimal(str(round(max_marks, 2))),
                    warning_count=warnings,
                    proctoring_logs=proc_logs,
                    progression_evaluated=(stage == AttemptStatus.EVALUATED),
                )
                att.created_at = started_at
                attempt_objs.append(att)
                pending_answers_per_attempt.append(ans_tuples)

        created_attempts = Attempt.objects.bulk_create(attempt_objs, batch_size=300)
        # Re-apply backdated created_at since auto_now_add overrides on insert
        for att, orig in zip(created_attempts, attempt_objs):
            att.created_at = orig.created_at
        Attempt.objects.bulk_update(created_attempts, ["created_at"], batch_size=300)

        answer_objs: list[Answer] = []
        eval_by_student: dict[int, list[Attempt]] = {}
        for att, ans_tuples in zip(created_attempts, pending_answers_per_attempt):
            if att.status == AttemptStatus.EVALUATED:
                eval_by_student.setdefault(att.student_id, []).append(att)
            for q_id, q_item, resp, is_corr, m_aw in ans_tuples:
                answer_objs.append(
                    Answer(
                        attempt=att,
                        question_id=q_id,
                        question_snapshot=q_item,
                        student_response=resp,
                        is_correct=is_corr,
                        marks_awarded=Decimal(str(round(m_aw, 2))) if m_aw is not None else None,
                    )
                )
        Answer.objects.bulk_create(answer_objs, batch_size=800)

        sa = staff["school_admin"]
        prog_logs_to_create: list[TierProgressionLog] = []
        prog_dates: list[datetime.datetime] = []
        students_to_update: list[User] = []

        for cls_key, stu_list in students_by_class.items():
            ct = classes[cls_key].class_teacher
            for stu in stu_list:
                eval_atts = eval_by_student.get(stu.id, [])
                r = rng.random()
                if r < 0.12 and stu.proficiency_tier < 10:
                    old_t = max(1, stu.proficiency_tier - 1)
                    new_t = stu.proficiency_tier
                    trig = eval_atts[-1] if eval_atts else None
                    log_dt = now - datetime.timedelta(days=rng.randint(4, 24))
                    prog_logs_to_create.append(
                        TierProgressionLog(
                            student=stu,
                            from_tier=old_t,
                            to_tier=new_t,
                            direction=TierChangeDirection.UP,
                            reason=f"Friendly Challenge upgrade after strong evaluated performances (rolling avg {rng.randint(84, 94)}%).",
                            trigger_attempt=trig,
                            exam_percentage=Decimal(str(rng.randint(84, 96))),
                            rolling_average=Decimal(str(rng.randint(84, 93))),
                            streak_count=3,
                        )
                    )
                    prog_dates.append(log_dt)
                    stu.tier_last_changed_at = log_dt
                    stu.tier_streak_up = rng.choice([0, 1])
                    stu.tier_exams_since_change = len(eval_atts)
                    students_to_update.append(stu)

                elif r < 0.22:
                    old_t = max(1, min(10, stu.proficiency_tier + rng.choice([-1, 1])))
                    if old_t != stu.proficiency_tier:
                        actor = ct if rng.random() < 0.8 else sa
                        log_dt = now - datetime.timedelta(days=rng.randint(6, 30))
                        prog_logs_to_create.append(
                            TierProgressionLog(
                                student=stu,
                                from_tier=old_t,
                                to_tier=stu.proficiency_tier,
                                direction=TierChangeDirection.TEACHER_MANUAL,
                                reason=f"Manual tier placement by {actor.first_name} {actor.last_name} after classroom review.",
                                changed_by=actor,
                            )
                        )
                        prog_dates.append(log_dt)
                        stu.tier_last_changed_at = log_dt
                    if rng.random() < 0.55:
                        stu.tier_locked = True
                    stu.tier_exams_since_change = len(eval_atts)
                    students_to_update.append(stu)

                elif r < 0.34 and stu.proficiency_tier <= 4:
                    stu.tier_streak_down = rng.choice([2, 3, 4])
                    stu.tier_support_flag = stu.tier_streak_down >= 3
                    stu.tier_exams_since_change = len(eval_atts)
                    students_to_update.append(stu)

                else:
                    stu.tier_streak_up = rng.choices([0, 1, 2], weights=[50, 30, 20], k=1)[0]
                    stu.tier_exams_since_change = len(eval_atts)
                    students_to_update.append(stu)

        created_logs = TierProgressionLog.objects.bulk_create(prog_logs_to_create, batch_size=200)
        for lg, dt in zip(created_logs, prog_dates):
            lg.created_at = dt
        if created_logs:
            TierProgressionLog.objects.bulk_update(created_logs, ["created_at"], batch_size=200)

        User.objects.bulk_update(
            students_to_update,
            ["tier_last_changed_at", "tier_locked", "tier_streak_up", "tier_streak_down", "tier_support_flag", "tier_exams_since_change"],
            batch_size=300,
        )

    def _seed_pyq_data(self, school: School, staff: dict[str, Any], now: datetime.datetime):
        sa = staff["school_admin"]
        neha = staff["teachers"]["neha.desai"]
        harsh = staff["teachers"]["harsh.joshi"]

        doc_specs = [
            ("GSEB SSC Mathematics Board Paper 2023", 10, "Mathematics", 2023, "March", neha, [
                {"question_no": 1, "question_text": "Find roots of x^2 - 7x + 12 = 0.", "marks": 2, "question_type": "SHORT_ANSWER", "topic_name": "Discriminant & Roots", "concept_tag": "Factorisation"},
                {"question_no": 2, "question_text": "Find 15th term of AP 5, 10, 15, ...", "marks": 2, "question_type": "SHORT_ANSWER", "topic_name": "Arithmetic Progressions", "concept_tag": "nth Term"},
                {"question_no": 3, "question_text": "Prove (sin A + cosec A)^2 + (cos A + sec A)^2 = 7 + tan^2 A + cot^2 A.", "marks": 4, "question_type": "LONG_ANSWER", "topic_name": "Identities & Heights", "concept_tag": "Trig Identities"},
            ]),
            ("GSEB SSC Mathematics Board Paper 2024", 10, "Mathematics", 2024, "March", neha, [
                {"question_no": 1, "question_text": "Discriminant of 3x^2 - 2x + 1/3 = 0.", "marks": 1, "question_type": "MCQ", "topic_name": "Discriminant & Roots", "concept_tag": "Discriminant"},
                {"question_no": 2, "question_text": "Sum of first n natural numbers.", "marks": 2, "question_type": "SHORT_ANSWER", "topic_name": "Arithmetic Progressions", "concept_tag": "Sum of AP"},
            ]),
            ("GSEB SSC Science Board Paper 2024", 10, "Science", 2024, "March", harsh, [
                {"question_no": 1, "question_text": "Balance Fe + H2O -> Fe3O4 + H2.", "marks": 2, "question_type": "SHORT_ANSWER", "topic_name": "Balancing & Redox", "concept_tag": "Balanced Equations"},
                {"question_no": 2, "question_text": "State Ohm's law and factors affecting resistance.", "marks": 3, "question_type": "SHORT_ANSWER", "topic_name": "Ohm's Law & Circuits", "concept_tag": "Resistance"},
            ]),
        ]

        docs = []
        for title, std, subj, yr, sess, uploader, qlist in doc_specs:
            digest = hashlib.sha256(f"{school.id}-{title}-{yr}".encode()).hexdigest()
            doc = PastPaperDocument.objects.create(
                school=school,
                uploaded_by=uploader,
                source_type=PyqSourceType.SCHOOL_UPLOAD,
                title=title,
                board="GSEB",
                standard=std,
                subject=subj,
                medium="English",
                exam_year=yr,
                exam_session=sess,
                content_hash=digest,
                questions_json=qlist,
                question_count=len(qlist),
                total_marks=float(sum(q["marks"] for q in qlist)),
            )
            docs.append(doc)
        PastPaperDocument.objects.filter(school=school).update(created_at=now - datetime.timedelta(days=28))

        PyqAnalysisReport.objects.create(
            school=school,
            created_by=neha,
            title="GSEB Class 10 Mathematics — High-Yield PYQ Trends (2023–2024)",
            board="GSEB",
            standard=10,
            subject="Mathematics",
            medium="English",
            include_global_stock=True,
            textbook_enriched=True,
            matched_textbook_titles=["Mathematics for Class 10 (GSEB)"],
            paper_ids=[docs[0].id, docs[1].id],
            years_covered=[2023, 2024],
            papers_analyzed_count=2,
            total_questions_analyzed=5,
            topic_stats_json=[
                {"topic_name": "Discriminant & Roots", "question_count": 2, "total_marks": 3, "weightage_pct": 30.0},
                {"topic_name": "Arithmetic Progressions", "question_count": 2, "total_marks": 4, "weightage_pct": 40.0},
                {"topic_name": "Identities & Heights", "question_count": 1, "total_marks": 4, "weightage_pct": 30.0},
            ],
            summary_notes_json=[
                {"topic": "Discriminant & Roots", "summary": "Discriminant D = b^2 - 4ac appears consistently in 1-mark MCQs and 2-mark nature-of-roots problems."},
                {"topic": "Arithmetic Progressions", "summary": "Practice both nth-term and S_n word problems; frequently tested across 2023–2024 papers."},
            ],
            status=PyqReportStatus.PUBLISHED,
        )

        PyqAnalysisReport.objects.create(
            school=school,
            created_by=sa,
            title="GSEB Class 10 Science — Board Revision Digest",
            board="GSEB",
            standard=10,
            subject="Science",
            medium="English",
            include_global_stock=True,
            textbook_enriched=True,
            matched_textbook_titles=["Science & Technology for Class 10 (GSEB)"],
            paper_ids=[docs[2].id],
            years_covered=[2024],
            papers_analyzed_count=1,
            total_questions_analyzed=2,
            topic_stats_json=[
                {"topic_name": "Balancing & Redox", "question_count": 1, "total_marks": 2, "weightage_pct": 40.0},
                {"topic_name": "Ohm's Law & Circuits", "question_count": 1, "total_marks": 3, "weightage_pct": 60.0},
            ],
            summary_notes_json=[
                {"topic": "Ohm's Law & Circuits", "summary": "Focus on series/parallel resistance derivations and numerical power billing problems."},
            ],
            status=PyqReportStatus.PUBLISHED,
        )

    def _seed_audit_logs(
        self,
        school: School,
        staff: dict[str, Any],
        students_by_class: dict[str, list[User]],
        deliveries_info: list[dict[str, Any]],
        rng: random.Random,
        now: datetime.datetime,
    ):
        sa = staff["school_admin"]
        teachers = list(staff["teachers"].values())
        deo = staff["deo"]
        val = staff["validator"]

        entries = [
            (sa, "school.classes_configured", "schools.school", str(school.id), 168, {"classes": 5, "teachers": 5}),
            (deo, "question.batch_submitted", "schools.school", str(school.id), 64, {"subject": "Mathematics", "count": 12}),
            (val, "question.validated", "schools.school", str(school.id), 60, {"approved": 10, "correction_required": 2}),
        ]
        for t in teachers:
            entries.append((t, "paper.finalized", "users.user", str(t.id), rng.randint(15, 50), {"teacher": t.username}))

        for d_info in deliveries_info[:6]:
            deliv = d_info["delivery"]
            entries.append((
                deliv.created_by,
                "delivery.created",
                "papers.delivery",
                str(deliv.id),
                d_info["days_ago"],
                {"mode": deliv.mode, "class": deliv.target_class.name if deliv.target_class else ""},
            ))

        sample_students = students_by_class["10-A"][:5] + students_by_class["10-B"][:3]
        for st in sample_students:
            entries.append((st, "attempt.submitted", "users.user", str(st.id), rng.randint(2, 25), {"student": st.username}))

        logs_to_create = [
            AuditLog(user=actor, action=action, target_type=ttype, target_id=tid, metadata=meta)
            for actor, action, ttype, tid, _, meta in entries
        ]
        created_logs = AuditLog.objects.bulk_create(logs_to_create)
        for lg, (_, _, _, _, days_ago, _) in zip(created_logs, entries):
            lg.timestamp = now - datetime.timedelta(days=days_ago, hours=rng.randint(0, 12))
        AuditLog.objects.bulk_update(created_logs, ["timestamp"])
