"""
Management command: seed_realistic_class_students

Populates each existing ClassSection with realistic varied student rosters
(between 52 and 68 students per class) distributed across proficiency tiers 1-10.
"""

from __future__ import annotations

import random

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db import transaction

from schools.models import ClassSection
from users.models import Capability, CapabilityName, User, UserCapability

FIRST_NAMES = [
    "Aarav", "Vivaan", "Aditya", "Vihaan", "Arjun", "Reyansh", "Mohammed", "Sai",
    "Krishna", "Ishaan", "Shaurya", "Atharv", "Advait", "Kabir", "Rudra", "Rohan",
    "Dev", "Karan", "Nikhil", "Pranav", "Siddharth", "Manav", "Harsh", "Yash",
    "Parth", "Darshan", "Jay", "Tirth", "Dhruv", "Om", "Ananya", "Diya", "Saanvi",
    "Aadhya", "Kiara", "Myra", "Pari", "Anika", "Navya", "Ira", "Riya", "Sneha",
    "Pooja", "Priya", "Kavya", "Meera", "Nandini", "Tanvi", "Shruti", "Neha",
    "Khushi", "Palak", "Mahi", "Krisha", "Hetal", "Bhumi", "Jhanvi", "Foram",
    "Prachi", "Muskan", "Zoya", "Ayesha", "Sana", "Vansh", "Naitik", "Samarth",
]

LAST_NAMES = [
    "Patel", "Shah", "Mehta", "Desai", "Joshi", "Trivedi", "Bhatt", "Parikh",
    "Sharma", "Verma", "Gupta", "Singh", "Kumar", "Nair", "Iyer", "Menon",
    "Kulkarni", "Jadhav", "Chauhan", "Rathod", "Solanki", "Vaghela", "Panchal",
    "Khatri", "Khan", "Shaikh", "Ansari", "Modi", "Soni", "Gohil", "Jadeja",
    "Choudhary", "Agarwal", "Bansal", "Mittal", "Tiwari", "Pandey", "Mishra",
    "Rao", "Reddy", "Das", "Bose", "Sen", "Kapoor", "Malhotra", "Khanna",
]

# Realistic classroom tier distribution weights for tiers 1..10
TIER_CHOICES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
TIER_WEIGHTS = [6, 9, 12, 14, 15, 13, 11, 9, 6, 5]


class Command(BaseCommand):
    help = "Seed 52-68 realistic random-tier students per ClassSection (idempotent)."

    def handle(self, *args, **options):
        classes = list(
            ClassSection.objects.select_related("school", "class_teacher").order_by("id")
        )
        if not classes:
            self.stdout.write(self.style.WARNING("No ClassSection records found."))
            return

        attempt_cap, _ = Capability.objects.get_or_create(name=CapabilityName.ATTEMPT_TEST)
        result_cap, _ = Capability.objects.get_or_create(name=CapabilityName.VIEW_OWN_RESULT)
        hashed_pw = make_password("password123")

        total_added = 0
        with transaction.atomic():
            for cls in classes:
                rng = random.Random(cls.id * 97 + 17)
                target_count = rng.randint(52, 68)

                existing_count = User.objects.filter(
                    class_section=cls, role__iexact="Student"
                ).count()
                if existing_count >= target_count:
                    self.stdout.write(
                        f"Class {cls.name} ({cls.school.name}): already has {existing_count} students (skipped)."
                    )
                    continue

                needed = target_count - existing_count
                school = cls.school

                # Raise ClassSection & School capacity limits cleanly if needed
                desired_class_cap = max(cls.max_students, target_count + 10)
                if cls.max_students < desired_class_cap:
                    cls.max_students = desired_class_cap
                    cls.save(update_fields=["max_students"])

                school_current = User.objects.filter(
                    school=school, role__iexact="Student"
                ).count()
                if school.max_students < school_current + needed + 20:
                    school.max_students = school_current + needed + 50
                    school.save(update_fields=["max_students"])

                creator = cls.class_teacher
                if creator is None:
                    creator = (
                        User.objects.filter(school=school, role__iexact="Teacher")
                        .order_by("id")
                        .first()
                    )

                existing_usernames = set(
                    User.objects.filter(username__startswith=f"stu_s{school.id}_c{cls.id}_")
                    .values_list("username", flat=True)
                )

                new_users = []
                seq = 1
                while len(new_users) < needed:
                    uname = f"stu_s{school.id}_c{cls.id}_{seq:02d}"
                    roll_num = seq
                    seq += 1
                    if uname in existing_usernames:
                        continue
                    existing_usernames.add(uname)

                    fname = rng.choice(FIRST_NAMES)
                    lname = rng.choice(LAST_NAMES)
                    tier = rng.choices(TIER_CHOICES, weights=TIER_WEIGHTS, k=1)[0]
                    mob_suffix = (cls.id * 10000 + roll_num * 37) % 100000000
                    mobile = f"+9198{mob_suffix:08d}"

                    new_users.append(
                        User(
                            username=uname,
                            email=f"{fname.lower()}.{lname.lower()}.{school.id}c{cls.id}{roll_num}@student.edu",
                            password=hashed_pw,
                            first_name=fname,
                            last_name=lname,
                            role="Student",
                            school=school,
                            class_section=cls,
                            created_by=creator,
                            mobile_number=mobile,
                            gr_number=f"GR{school.id:02d}{cls.standard:02d}{cls.section}{roll_num:03d}",
                            roll_number=str(roll_num),
                            proficiency_tier=tier,
                            is_active=True,
                        )
                    )

                User.objects.bulk_create(new_users)
                created_objs = list(
                    User.objects.filter(username__in=[u.username for u in new_users])
                )

                cap_links = []
                for stu in created_objs:
                    cap_links.append(
                        UserCapability(user=stu, capability=attempt_cap, granted_by=creator)
                    )
                    cap_links.append(
                        UserCapability(user=stu, capability=result_cap, granted_by=creator)
                    )
                UserCapability.objects.bulk_create(cap_links, ignore_conflicts=True)

                total_added += len(created_objs)
                final_count = User.objects.filter(
                    class_section=cls, role__iexact="Student"
                ).count()
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Class {cls.name} ({school.name}): added {len(created_objs)} -> {final_count} total students (cap {cls.max_students})"
                    )
                )

        self.stdout.write(
            self.style.SUCCESS(f"Completed seeding: {total_added} students added across {len(classes)} classes.")
        )
