from django.core import mail
from django.contrib.auth.tokens import default_token_generator
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from schools.models import School
from users.capability_defaults import (
    grant_school_admin_defaults,
    grant_student_defaults,
    grant_super_admin_defaults,
    grant_teacher_defaults,
)
from users.models import Capability, CapabilityName, User, UserCapability


class RolePermissionBoundaryTests(TestCase):
    """
    Test suite verifying the 4-role hierarchy permission boundaries:
    Super Admin -> School Admin -> Teacher -> Student.
    10 total capabilities across the system.
    """

    def setUp(self):
        self.client = APIClient()

        # Ensure all standard capabilities exist
        for cap_name in CapabilityName.values:
            Capability.objects.get_or_create(name=cap_name)

        # Schools
        self.school1 = School.objects.create(name="School One")
        self.school2 = School.objects.create(name="School Two")

        # 1. Super Admin (all 10 caps, school=None)
        self.superadmin = User.objects.create_user(
            username="superadmin_test",
            email="sa@test.com",
            password="password123",
            role="Super Admin",
            is_staff=True,
            is_superuser=True,
            school=None,
        )
        grant_super_admin_defaults(self.superadmin)

        # 2. School Admin 1 (School 1: 3 caps)
        self.school_admin1 = User.objects.create_user(
            username="schooladmin1_test",
            email="admin1@school1.edu",
            password="password123",
            role="School Admin",
            school=self.school1,
            created_by=self.superadmin,
        )
        grant_school_admin_defaults(self.school_admin1, granted_by=self.superadmin)

        # School Admin 2 (School 2: 3 caps)
        self.school_admin2 = User.objects.create_user(
            username="schooladmin2_test",
            email="admin2@school2.edu",
            password="password123",
            role="School Admin",
            school=self.school2,
            created_by=self.superadmin,
        )
        grant_school_admin_defaults(self.school_admin2, granted_by=self.superadmin)

        # 3. Teacher 1 (School 1: 4 caps)
        self.teacher1 = User.objects.create_user(
            username="teacher1_test",
            email="teacher1@school1.edu",
            password="password123",
            role="Teacher",
            school=self.school1,
            created_by=self.school_admin1,
        )
        grant_teacher_defaults(self.teacher1, granted_by=self.school_admin1)

        # 4. Student 1 (School 1: 2 caps)
        self.student1 = User.objects.create_user(
            username="student1_test",
            email="student1@school1.edu",
            password="password123",
            role="Student",
            school=self.school1,
            created_by=self.teacher1,
        )
        grant_student_defaults(self.student1, granted_by=self.teacher1)

    # ------------------------------------------------------------------
    # Super Admin Scope Tests
    # ------------------------------------------------------------------

    def test_superadmin_cannot_grant_out_of_scope_to_teacher(self):
        """Super Admin cannot grant CREATE_SCHOOL or CREATE_SCHOOL_ADMIN to Teacher."""
        self.client.force_authenticate(user=self.superadmin)

        url = f"/api/users/{self.teacher1.id}/permissions/"
        res = self.client.post(url, {"capability_name": "CREATE_SCHOOL"}, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("out of scope", res.data["detail"])

        res2 = self.client.post(url, {"capability_name": "CREATE_SCHOOL_ADMIN"}, format="json")
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)

        res3 = self.client.post(url, {"capability_name": "VIEW_SCHOOL_WIDE_CONTROLS"}, format="json")
        self.assertEqual(res3.status_code, status.HTTP_400_BAD_REQUEST)

    def test_superadmin_cannot_grant_out_of_scope_to_school_admin(self):
        """Super Admin cannot grant CREATE_SCHOOL or CREATE_PAPER to School Admin."""
        self.client.force_authenticate(user=self.superadmin)

        url = f"/api/users/{self.school_admin1.id}/permissions/"
        res = self.client.post(url, {"capability_name": "CREATE_SCHOOL"}, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        res2 = self.client.post(url, {"capability_name": "CREATE_PAPER"}, format="json")
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)

    def test_superadmin_can_modify_allowed_teacher_grants(self):
        """Super Admin can revoke and grant allowed teacher capabilities."""
        self.client.force_authenticate(user=self.superadmin)

        # Teacher has CREATE_STUDENT by default
        self.assertTrue(self.teacher1.has_capability("CREATE_STUDENT"))

        # Revoke CREATE_STUDENT
        res = self.client.delete(f"/api/users/{self.teacher1.id}/permissions/CREATE_STUDENT/")
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(self.teacher1.has_capability("CREATE_STUDENT"))

        # Role label remains "Teacher" (does NOT mutate to "Custom")
        self.teacher1.refresh_from_db()
        self.assertEqual(self.teacher1.role_label, "Teacher")

        # Re-grant CREATE_STUDENT
        res2 = self.client.post(
            f"/api/users/{self.teacher1.id}/permissions/",
            {"capability_name": "CREATE_STUDENT"},
            format="json",
        )
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        self.assertTrue(self.teacher1.has_capability("CREATE_STUDENT"))

    # ------------------------------------------------------------------
    # School Admin Scope & Hierarchy Tests
    # ------------------------------------------------------------------

    def test_school_admin_can_modify_teacher_in_same_school(self):
        """School Admin can revoke and grant allowed capabilities for Teacher in own school."""
        self.client.force_authenticate(user=self.school_admin1)

        # Revoke CREATE_PAPER from Teacher 1
        res = self.client.delete(f"/api/users/{self.teacher1.id}/permissions/CREATE_PAPER/")
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(self.teacher1.has_capability("CREATE_PAPER"))

        # Re-grant CREATE_PAPER
        res2 = self.client.post(
            f"/api/users/{self.teacher1.id}/permissions/",
            {"capability_name": "CREATE_PAPER"},
            format="json",
        )
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        self.assertTrue(self.teacher1.has_capability("CREATE_PAPER"))

    def test_school_admin_cannot_grant_out_of_scope_to_teacher(self):
        """School Admin cannot grant out-of-scope capabilities to Teacher."""
        self.client.force_authenticate(user=self.school_admin1)

        url = f"/api/users/{self.teacher1.id}/permissions/"
        res = self.client.post(url, {"capability_name": "VIEW_SCHOOL_WIDE_CONTROLS"}, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("out of scope", res.data["detail"])

    def test_school_admin_cannot_modify_other_school_admin_or_superadmin(self):
        """School Admin cannot modify another School Admin or Super Admin."""
        self.client.force_authenticate(user=self.school_admin1)

        # Attempt to modify Super Admin
        res1 = self.client.delete(f"/api/users/{self.superadmin.id}/permissions/CREATE_SCHOOL/")
        # Not found in scoped queryset or forbidden
        self.assertIn(res1.status_code, [status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND])

        # Attempt to modify another School Admin in different school
        res2 = self.client.delete(f"/api/users/{self.school_admin2.id}/permissions/CREATE_TEACHER/")
        self.assertIn(res2.status_code, [status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND])

    # ------------------------------------------------------------------
    # Teacher & Student Unauthorized Management Tests
    # ------------------------------------------------------------------

    def test_teacher_cannot_manage_permissions(self):
        """Teachers cannot grant or revoke permissions for anyone."""
        self.client.force_authenticate(user=self.teacher1)

        # Attempt to modify Student 1
        res = self.client.delete(f"/api/users/{self.student1.id}/permissions/ATTEMPT_TEST/")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)


class CompulsoryMobileAndEmailTests(TestCase):
    """
    Test suite verifying compulsory email and +91 10-digit mobile number rules.
    """

    def setUp(self):
        self.client = APIClient()
        for cap_name in CapabilityName.values:
            Capability.objects.get_or_create(name=cap_name)
        self.school = School.objects.create(name="Demo School")
        self.school_admin = User.objects.create_user(
            username="school_admin_test",
            email="admin@demo.com",
            mobile_number="+919876543210",
            role="School Admin",
            school=self.school,
        )
        grant_school_admin_defaults(self.school_admin)
        self.client.force_authenticate(user=self.school_admin)

    def test_create_user_fails_without_email(self):
        res = self.client.post(
            "/api/users/",
            {
                "username": "no_email_user",
                "password": "password123!",
                "mobile_number": "+919876543210",
                "profile": "teacher",
                "school": self.school.id,
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("email", res.data)

    def test_create_user_fails_without_mobile_number(self):
        res = self.client.post(
            "/api/users/",
            {
                "username": "no_mob_user",
                "password": "password123!",
                "email": "valid@email.com",
                "profile": "teacher",
                "school": self.school.id,
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("mobile_number", res.data)

    def test_create_user_fails_with_invalid_mobile(self):
        # 1. Missing +91
        res1 = self.client.post(
            "/api/users/",
            {
                "username": "bad_mob1",
                "password": "password123!",
                "email": "test@domain.com",
                "mobile_number": "9876543210",
                "profile": "teacher",
                "school": self.school.id,
            },
            format="json",
        )
        self.assertEqual(res1.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("mobile_number", res1.data)

        # 2. 9 digits
        res2 = self.client.post(
            "/api/users/",
            {
                "username": "bad_mob2",
                "password": "password123!",
                "email": "test@domain.com",
                "mobile_number": "+91987654321",
                "profile": "teacher",
                "school": self.school.id,
            },
            format="json",
        )
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)

    def test_create_user_succeeds_with_valid_mobile_and_email(self):
        res = self.client.post(
            "/api/users/",
            {
                "username": "valid_teacher",
                "password": "password123!",
                "email": "valid_teacher@domain.com",
                "mobile_number": "+919876543219",
                "profile": "teacher",
                "school": self.school.id,
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["mobile_number"], "+919876543219")
        self.assertEqual(res.data["email"], "valid_teacher@domain.com")


class UnifiedSchoolAndAdminCreationTests(TestCase):
    """
    Test suite verifying atomic creation of School and School Admin in a single flow.
    """

    def setUp(self):
        self.client = APIClient()
        self.superadmin = User.objects.create_user(
            username="super_admin_creator",
            email="creator@system.local",
            mobile_number="+919876543210",
            role="Super Admin",
        )
        grant_super_admin_defaults(self.superadmin)
        self.client.force_authenticate(user=self.superadmin)

    def test_create_school_with_admin_at_once(self):
        payload = {
            "name": "Delhi Public Academy",
            "config": {"board": "CBSE", "curriculum": "NCERT", "timezone": "Asia/Kolkata"},
            "admin": {
                "username": "dpa_admin",
                "password": "password123!",
                "email": "admin@dpa.edu",
                "mobile_number": "+919811223344",
                "first_name": "Rajesh",
                "last_name": "Kumar",
            },
        }
        res = self.client.post("/api/schools/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["name"], "Delhi Public Academy")
        self.assertIn("admin", res.data)
        self.assertEqual(res.data["admin"]["username"], "dpa_admin")
        self.assertEqual(res.data["admin"]["mobile_number"], "+919811223344")

        # Verify DB records
        created_school = School.objects.get(name="Delhi Public Academy")
        admin_user = User.objects.get(username="dpa_admin")
        self.assertEqual(admin_user.school_id, created_school.id)
        self.assertEqual(admin_user.role_label, "School Admin")
        self.assertEqual(admin_user.created_by, self.superadmin)

    def test_create_school_without_admin_fails_because_both_required(self):
        payload = {
            "name": "Solo School Without Admin",
            "config": {"board": "ICSE", "curriculum": "ICSE Syllabus"},
        }
        res = self.client.post("/api/schools/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("admin", res.data)
        self.assertFalse(School.objects.filter(name="Solo School Without Admin").exists())

    def test_create_school_admin_standalone_is_forbidden(self):
        demo_school = School.objects.create(name="Existing School")
        res = self.client.post(
            "/api/users/",
            {
                "username": "standalone_admin",
                "password": "password123!",
                "email": "sa@existing.edu",
                "mobile_number": "+919876543210",
                "profile": "school_admin",
                "school": demo_school.id,
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("detail", res.data)
        self.assertIn("School Admins cannot be created separately", res.data["detail"])

    def test_create_school_with_invalid_admin_rolls_back_school(self):
        payload = {
            "name": "Should Rollback School",
            "config": {"board": "CBSE"},
            "admin": {
                "username": "bad_admin",
                "password": "password123!",
                "email": "not-valid-email",
                "mobile_number": "12345",  # Invalid mobile number
            },
        }
        res = self.client.post("/api/schools/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        # Verify rollback: school was NOT created in DB
        self.assertFalse(School.objects.filter(name="Should Rollback School").exists())


class RoleModificationAndQuestionBankTests(TestCase):
    """
    Test suite verifying role modifications and question bank configuration:
    - Super Admin cannot directly create teachers
    - School / Coaching Class Admin can create teachers within their own school
    - Super Admin can configure question_bank_enabled on an organization
    - Teacher cannot be granted GENERATE_SELECT_QUESTIONS if organization question_bank_enabled is False
    - Teacher can be granted GENERATE_SELECT_QUESTIONS if organization question_bank_enabled is True
    """

    def setUp(self):
        self.client = APIClient()
        for cap_name in CapabilityName.values:
            Capability.objects.get_or_create(name=cap_name)

        self.school = School.objects.create(name="Apex Coaching", question_bank_enabled=False)
        self.superadmin = User.objects.create_user(
            username="super_admin_p0",
            email="sa_p0@system.local",
            mobile_number="+919876543210",
            role="Super Admin",
        )
        grant_super_admin_defaults(self.superadmin)

        self.school_admin = User.objects.create_user(
            username="apex_admin",
            email="admin@apex.local",
            mobile_number="+919876543211",
            role="School Admin",
            school=self.school,
        )
        grant_school_admin_defaults(self.school_admin, granted_by=self.superadmin)

    def test_super_admin_cannot_directly_create_teacher(self):
        self.client.force_authenticate(user=self.superadmin)
        res = self.client.post(
            "/api/users/",
            {
                "username": "new_teacher",
                "password": "password123!",
                "email": "teacher@apex.local",
                "mobile_number": "+919876543212",
                "profile": "teacher",
                "school": self.school.id,
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("Super Admins cannot directly create teachers", res.data["detail"])

    def test_school_admin_can_create_teacher(self):
        self.client.force_authenticate(user=self.school_admin)
        res = self.client.post(
            "/api/users/",
            {
                "username": "apex_math_teacher",
                "password": "password123!",
                "email": "math@apex.local",
                "mobile_number": "+919876543213",
                "profile": "teacher",
                "school": self.school.id,
                "primary_subject": "Mathematics",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        teacher = User.objects.get(username="apex_math_teacher")
        self.assertEqual(teacher.school_id, self.school.id)
        # Verify GENERATE_SELECT_QUESTIONS was NOT granted because question_bank_enabled is False
        self.assertFalse(teacher.has_capability(CapabilityName.GENERATE_SELECT_QUESTIONS))

    def test_super_admin_can_toggle_question_bank_enabled(self):
        self.client.force_authenticate(user=self.superadmin)
        res = self.client.patch(
            f"/api/schools/{self.school.id}/",
            {"question_bank_enabled": True},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.school.refresh_from_db()
        self.assertTrue(self.school.question_bank_enabled)

    def test_granting_question_bank_to_teacher_respects_organization_enablement(self):
        teacher = User.objects.create_user(
            username="science_teacher",
            email="science@apex.local",
            mobile_number="+919876543214",
            role="Teacher",
            school=self.school,
        )
        grant_teacher_defaults(teacher, granted_by=self.school_admin)

        self.client.force_authenticate(user=self.school_admin)
        # 1. When organization question_bank_enabled is False -> rejected
        res = self.client.post(
            f"/api/users/{teacher.id}/permissions/",
            {"capability_name": CapabilityName.GENERATE_SELECT_QUESTIONS},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Question Bank capability is not enabled for this organization", res.data["detail"])

        # 2. When Super Admin enables question_bank_enabled -> grant succeeds
        self.school.question_bank_enabled = True
        self.school.save()

        res2 = self.client.post(
            f"/api/users/{teacher.id}/permissions/",
            {"capability_name": CapabilityName.GENERATE_SELECT_QUESTIONS},
            format="json",
        )
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        self.assertTrue(teacher.has_capability(CapabilityName.GENERATE_SELECT_QUESTIONS))

    def test_school_admin_can_manage_deo_and_validator_permissions(self):
        from users.capability_defaults import grant_deo_and_validator_defaults

        dual_user = User.objects.create_user(
            username="dual_test_user",
            email="dual@apex.local",
            mobile_number="+919876543219",
            role="DEO & Validator",
            school=self.school,
        )
        self.school.validation_workflow_enabled = True
        self.school.save()
        grant_deo_and_validator_defaults(dual_user, granted_by=self.school_admin)

        self.client.force_authenticate(user=self.school_admin)

        # School Admin can revoke VALIDATOR from dual user
        res = self.client.delete(
            f"/api/users/{dual_user.id}/permissions/VALIDATOR/"
        )
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(dual_user.has_capability(CapabilityName.VALIDATOR))

        # School Admin can re-grant VALIDATOR to dual user
        res2 = self.client.post(
            f"/api/users/{dual_user.id}/permissions/",
            {"capability_name": CapabilityName.VALIDATOR},
            format="json",
        )
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        self.assertTrue(dual_user.has_capability(CapabilityName.VALIDATOR))

    def test_granting_deo_to_teacher_is_rejected_out_of_scope(self):
        teacher = User.objects.create_user(
            username="candidate_teacher",
            email="candidate@apex.local",
            mobile_number="+919876543220",
            role="Teacher",
            school=self.school,
        )
        grant_teacher_defaults(teacher, granted_by=self.school_admin)

        self.client.force_authenticate(user=self.school_admin)

        # Granting DEO to a Teacher must be rejected as out of scope
        res = self.client.post(
            f"/api/users/{teacher.id}/permissions/",
            {"capability_name": CapabilityName.DATA_ENTRY_OPERATOR},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("out of scope for role 'Teacher'", res.data["detail"])
        self.assertFalse(teacher.has_capability(CapabilityName.DATA_ENTRY_OPERATOR))


class ChangePasswordViewTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="student_tester",
            email="student_tester@school.edu",
            password="InitialPassword123!",
            role="Student",
        )

    def test_change_password_with_canonical_fields(self):
        self.client.force_authenticate(user=self.user)
        response = self.client.post(
            "/api/auth/change-password/",
            {
                "current_password": "InitialPassword123!",
                "new_password": "NewSecurePassword456!",
                "confirm_password": "NewSecurePassword456!",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("NewSecurePassword456!"))

    def test_change_password_with_alias_fields(self):
        self.client.force_authenticate(user=self.user)
        response = self.client.post(
            "/api/auth/change-password/",
            {
                "old_password": "InitialPassword123!",
                "new_password": "NewSecurePassword789!",
                "new_password_confirm": "NewSecurePassword789!",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("NewSecurePassword789!"))

    def test_change_password_incorrect_current_password(self):
        self.client.force_authenticate(user=self.user)
        response = self.client.post(
            "/api/auth/change-password/",
            {
                "current_password": "WrongPassword!",
                "new_password": "NewSecurePassword456!",
                "confirm_password": "NewSecurePassword456!",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("current_password", response.data)


class PasswordResetFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="student_reset_tester",
            email="reset_student@school.edu",
            password="OldPassword123!",
            role="Student",
        )

    def test_request_password_reset_sends_email_without_leaking_tokens(self):
        mail.outbox.clear()
        response = self.client.post(
            "/api/auth/password-reset/request/",
            {"email": "reset_student@school.edu"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # Verify tokens and URLs are NOT leaked in response body
        self.assertNotIn("token", response.data)
        self.assertNotIn("uid", response.data)
        self.assertNotIn("reset_url", response.data)
        self.assertIn("detail", response.data)

        # Verify an actual email was dispatched
        self.assertEqual(len(mail.outbox), 1)
        sent_email = mail.outbox[0]
        self.assertIn("reset_student@school.edu", sent_email.to)
        self.assertIn("Reset Your Password", sent_email.subject)
        self.assertIn("/reset-password?uid=", sent_email.body)

    def test_confirm_password_reset_success(self):
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        token = default_token_generator.make_token(self.user)

        response = self.client.post(
            "/api/auth/password-reset/confirm/",
            {
                "uid": uid,
                "token": token,
                "new_password": "BrandNewPassword999!",
                "confirm_password": "BrandNewPassword999!",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("BrandNewPassword999!"))

        # Test single-use security: token cannot be reused
        repeat_response = self.client.post(
            "/api/auth/password-reset/confirm/",
            {
                "uid": uid,
                "token": token,
                "new_password": "AnotherNewPassword111!",
                "confirm_password": "AnotherNewPassword111!",
            },
            format="json",
        )
        self.assertEqual(repeat_response.status_code, status.HTTP_400_BAD_REQUEST)


class DemoAccountLaunchTests(TestCase):
    """
    Test suite for the isolated demo account ticket provisioning and consumption workflow.
    """

    def setUp(self):
        self.client = APIClient()

        # Ensure all standard capabilities exist
        for cap_name in CapabilityName.values:
            Capability.objects.get_or_create(name=cap_name)

        # Super Admin user
        self.superadmin = User.objects.create_user(
            username="sa_demo_tester",
            email="sa_demo@test.com",
            password="password123",
            role="Super Admin",
            is_staff=True,
            is_superuser=True,
        )
        grant_super_admin_defaults(self.superadmin)

        # Non-SuperAdmin user (e.g., student)
        self.student = User.objects.create_user(
            username="student_tester",
            email="student@test.com",
            password="password123",
            role="Student",
        )
        grant_student_defaults(self.student)

    def test_superadmin_can_generate_demo_ticket(self):
        self.client.force_authenticate(user=self.superadmin)
        for role in ["teacher", "student", "school_admin", "qbm", "deo", "validator", "dual"]:
            response = self.client.post("/api/auth/demo-ticket/", {"role": role}, format="json")
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertIn("ticket", response.data)
            self.assertEqual(response.data["role"], role)
            self.assertTrue(bool(response.data["target_url"]))

    def test_non_superadmin_forbidden_from_generating_ticket(self):
        # Authenticated as normal student
        self.client.force_authenticate(user=self.student)
        response = self.client.post("/api/auth/demo-ticket/", {"role": "teacher"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        # Unauthenticated
        self.client.force_authenticate(user=None)
        response = self.client.post("/api/auth/demo-ticket/", {"role": "teacher"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_unsupported_role_rejected(self):
        self.client.force_authenticate(user=self.superadmin)
        response = self.client.post("/api/auth/demo-ticket/", {"role": "hacker_role"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_consume_valid_demo_ticket(self):
        # 1. Super Admin generates ticket for teacher
        self.client.force_authenticate(user=self.superadmin)
        gen_res = self.client.post("/api/auth/demo-ticket/", {"role": "teacher"}, format="json")
        self.assertEqual(gen_res.status_code, status.HTTP_200_OK)
        ticket = gen_res.data["ticket"]

        # 2. Consume ticket as anonymous new tab
        self.client.force_authenticate(user=None)
        consume_res = self.client.post("/api/auth/demo-consume/", {"ticket": ticket}, format="json")
        self.assertEqual(consume_res.status_code, status.HTTP_200_OK)
        self.assertIn("access", consume_res.data)
        self.assertIn("refresh", consume_res.data)
        self.assertEqual(consume_res.data["redirect_url"], "/dashboard/teacher")

    def test_consumed_ticket_cannot_be_replayed(self):
        self.client.force_authenticate(user=self.superadmin)
        gen_res = self.client.post("/api/auth/demo-ticket/", {"role": "student"}, format="json")
        ticket = gen_res.data["ticket"]

        self.client.force_authenticate(user=None)
        res1 = self.client.post("/api/auth/demo-consume/", {"ticket": ticket}, format="json")
        self.assertEqual(res1.status_code, status.HTTP_200_OK)

        # Second attempt must be rejected
        res2 = self.client.post("/api/auth/demo-consume/", {"ticket": ticket}, format="json")
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already been used", res2.data["detail"])

    def test_invalid_ticket_rejected(self):
        self.client.force_authenticate(user=None)
        res = self.client.post("/api/auth/demo-consume/", {"ticket": "corrupted_fake_ticket_123"}, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)


class ProficiencyTierTests(TestCase):
    """Phase 1 tests for 10-tier student proficiency assignment & protection."""

    def setUp(self):
        self.client = APIClient()
        for cap_name in CapabilityName.values:
            Capability.objects.get_or_create(name=cap_name)
        self.school = School.objects.create(name="Tier Academy")
        self.teacher = User.objects.create_user(
            username="tier_teacher",
            email="teacher@tier.edu",
            password="Password123!",
            role="Teacher",
            school=self.school,
        )
        grant_teacher_defaults(self.teacher)

        self.other_teacher = User.objects.create_user(
            username="other_teacher",
            email="other@tier.edu",
            password="Password123!",
            role="Teacher",
            school=self.school,
        )
        grant_teacher_defaults(self.other_teacher)

        self.student1 = User.objects.create_user(
            username="tier_st1",
            email="st1@tier.edu",
            password="Password123!",
            role="Student",
            school=self.school,
            created_by=self.teacher,
        )
        grant_student_defaults(self.student1)

        self.student2 = User.objects.create_user(
            username="tier_st2",
            email="st2@tier.edu",
            password="Password123!",
            role="Student",
            school=self.school,
            created_by=self.teacher,
        )
        grant_student_defaults(self.student2)

    def test_default_student_tier_is_starter_and_metadata_endpoint_works(self):
        self.assertEqual(self.student1.proficiency_tier, 1)
        self.assertEqual(self.student1.proficiency_label, "Starter")

        self.client.force_authenticate(user=self.student1)
        me_res = self.client.get("/api/auth/me/")
        self.assertEqual(me_res.status_code, status.HTTP_200_OK)
        self.assertEqual(me_res.data["proficiency_tier"], 1)
        self.assertEqual(me_res.data["proficiency_label"], "Starter")

        tiers_res = self.client.get("/api/users/tiers/")
        self.assertEqual(tiers_res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(tiers_res.data["tiers"]), 10)
        self.assertEqual(tiers_res.data["tiers"][0]["label"], "Starter")
        self.assertEqual(tiers_res.data["tiers"][7]["label"], "Bright")
        self.assertEqual(tiers_res.data["tiers"][9]["label"], "Excellent")

    def test_teacher_can_update_and_bulk_assign_tiers_while_student_cannot_self_edit(self):
        # Student cannot self-edit proficiency_tier
        self.client.force_authenticate(user=self.student1)
        self_patch = self.client.patch("/api/auth/me/", {"proficiency_tier": 10}, format="json")
        self.assertEqual(self_patch.status_code, status.HTTP_403_FORBIDDEN)

        # Student cannot call bulk-tier
        bulk_forbidden = self.client.post(
            "/api/users/bulk-tier/",
            {"student_ids": [self.student1.id], "proficiency_tier": 9},
            format="json",
        )
        self.assertEqual(bulk_forbidden.status_code, status.HTTP_403_FORBIDDEN)

        # Teacher can update individual student tier
        self.client.force_authenticate(user=self.teacher)
        patch_res = self.client.patch(
            f"/api/users/{self.student1.id}/",
            {"proficiency_tier": 8},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data["proficiency_tier"], 8)
        self.assertEqual(patch_res.data["proficiency_label"], "Bright")

        # Teacher can bulk-assign multiple scoped students
        bulk_res = self.client.post(
            "/api/users/bulk-tier/",
            {"student_ids": [self.student1.id, self.student2.id], "proficiency_tier": 10},
            format="json",
        )
        self.assertEqual(bulk_res.status_code, status.HTTP_200_OK)
        self.assertEqual(bulk_res.data["updated_count"], 2)
        self.student1.refresh_from_db()
        self.student2.refresh_from_db()
        self.assertEqual(self.student1.proficiency_label, "Excellent")
        self.assertEqual(self.student2.proficiency_label, "Excellent")

        # Other teacher cannot bulk-assign students they didn't create
        self.client.force_authenticate(user=self.other_teacher)
        out_res = self.client.post(
            "/api/users/bulk-tier/",
            {"student_ids": [self.student1.id], "proficiency_tier": 2},
            format="json",
        )
        self.assertEqual(out_res.status_code, status.HTTP_403_FORBIDDEN)

    def test_bulk_excel_import_parses_learning_tier(self):
        import io
        import openpyxl
        from schools.services.bulk_importer import BulkImporter

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Student Name", "GR Number", "Roll Number", "Standard", "Division", "Phone Number", "Learning Tier"])
        ws.append(["Riya Shah", "GR-T1", "1", "10", "A", "+919811111111", "Bright"])
        ws.append(["Karan Patel", "GR-T2", "2", "10", "A", "+919822222222", "6"])
        ws.append(["Neha Joshi", "GR-T3", "3", "10", "A", "+919833333333", ""])
        buf = io.BytesIO()
        wb.save(buf)

        report = BulkImporter.import_students_from_excel(buf.getvalue(), self.school.id, self.teacher)
        self.assertEqual(report["summary"]["created_count"], 3)
        created_by_gr = {item["gr_number"]: item for item in report["created"]}
        self.assertEqual(created_by_gr["GR-T1"]["proficiency_tier"], 8)
        self.assertEqual(created_by_gr["GR-T1"]["proficiency_label"], "Bright")
        self.assertEqual(created_by_gr["GR-T2"]["proficiency_tier"], 6)
        self.assertEqual(created_by_gr["GR-T3"]["proficiency_tier"], 1)


class ClassTeacherStudentScopeTests(TestCase):
    """
    Verify:
    1. Class Teacher can enroll students only into their assigned class.
    2. Class Teacher can manage (edit, tier, lock) ALL students in their class,
       including students added by the School Admin.
    3. Teachers have read-only access (retrieve & progression-history) to students
       in other classes of the same school, without write access.
    """

    def setUp(self):
        from schools.models import ClassSection

        self.client = APIClient()
        for cap_name in CapabilityName.values:
            Capability.objects.get_or_create(name=cap_name)

        self.school = School.objects.create(name="Navchetan Scope Test School")
        self.school_admin = User.objects.create_user(
            username="scope_admin",
            email="admin@scope.edu",
            mobile_number="+919825000001",
            password="Password123!",
            role="School Admin",
            school=self.school,
        )
        grant_school_admin_defaults(self.school_admin)

        self.teacher_a = User.objects.create_user(
            username="scope_teacher_a",
            email="ta@scope.edu",
            mobile_number="+919825000002",
            password="Password123!",
            role="Teacher",
            school=self.school,
            created_by=self.school_admin,
        )
        grant_teacher_defaults(self.teacher_a)

        self.teacher_b = User.objects.create_user(
            username="scope_teacher_b",
            email="tb@scope.edu",
            mobile_number="+919825000003",
            password="Password123!",
            role="Teacher",
            school=self.school,
            created_by=self.school_admin,
        )
        grant_teacher_defaults(self.teacher_b)

        self.teacher_unassigned = User.objects.create_user(
            username="scope_teacher_c",
            email="tc@scope.edu",
            mobile_number="+919825000004",
            password="Password123!",
            role="Teacher",
            school=self.school,
            created_by=self.school_admin,
        )
        grant_teacher_defaults(self.teacher_unassigned)

        self.class_a = ClassSection.objects.create(
            school=self.school, standard=10, section="A", class_teacher=self.teacher_a, max_students=60
        )
        self.class_b = ClassSection.objects.create(
            school=self.school, standard=10, section="B", class_teacher=self.teacher_b, max_students=60
        )

        # Student in Class A added by School Admin (NOT teacher_a)
        self.stu_a_by_admin = User.objects.create_user(
            username="stu_a_admin",
            email="stua@scope.edu",
            mobile_number="+919825000010",
            password="Password123!",
            role="Student",
            school=self.school,
            class_section=self.class_a,
            created_by=self.school_admin,
        )
        grant_student_defaults(self.stu_a_by_admin)

        # Student in Class B added by teacher_b
        self.stu_b = User.objects.create_user(
            username="stu_b",
            email="stub@scope.edu",
            mobile_number="+919825000011",
            password="Password123!",
            role="Student",
            school=self.school,
            class_section=self.class_b,
            created_by=self.teacher_b,
        )
        grant_student_defaults(self.stu_b)

    def test_class_teacher_enrollment_restricted_to_own_class(self):
        # Teacher A cannot enroll into Class B
        self.client.force_authenticate(user=self.teacher_a)
        res_other = self.client.post(
            "/api/users/",
            {
                "username": "new_stu_wrong_cls",
                "password": "Password123!",
                "email": "wrong@scope.edu",
                "mobile_number": "+919825000021",
                "profile": "student",
                "school": self.school.id,
                "class_section": self.class_b.id,
            },
            format="json",
        )
        self.assertEqual(res_other.status_code, status.HTTP_403_FORBIDDEN)

        # Teacher without any class cannot enroll students
        self.client.force_authenticate(user=self.teacher_unassigned)
        res_no_cls = self.client.post(
            "/api/users/",
            {
                "username": "new_stu_unassigned",
                "password": "Password123!",
                "email": "un@scope.edu",
                "mobile_number": "+919825000022",
                "profile": "student",
                "school": self.school.id,
                "class_section": self.class_a.id,
            },
            format="json",
        )
        self.assertEqual(res_no_cls.status_code, status.HTTP_403_FORBIDDEN)

        # Teacher A CAN enroll into Class A (even omitting class_section defaults to Class A)
        self.client.force_authenticate(user=self.teacher_a)
        res_ok = self.client.post(
            "/api/users/",
            {
                "username": "new_stu_own_cls",
                "password": "Password123!",
                "email": "own@scope.edu",
                "mobile_number": "+919825000023",
                "profile": "student",
                "school": self.school.id,
                "class_section": self.class_a.id,
            },
            format="json",
        )
        self.assertEqual(res_ok.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res_ok.data["class_section"], self.class_a.id)

    def test_class_teacher_can_manage_admin_added_student_in_own_class(self):
        self.client.force_authenticate(user=self.teacher_a)
        # Can PATCH student created by School Admin in Class A
        patch_res = self.client.patch(
            f"/api/users/{self.stu_a_by_admin.id}/",
            {"proficiency_tier": 6},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data["proficiency_tier"], 6)

        # Can toggle tier lock
        lock_res = self.client.post(
            f"/api/users/{self.stu_a_by_admin.id}/toggle-tier-lock/",
            {"tier_locked": True},
            format="json",
        )
        self.assertEqual(lock_res.status_code, status.HTTP_200_OK)
        self.assertTrue(lock_res.data["tier_locked"])

        # Can bulk update tier
        bulk_res = self.client.post(
            "/api/users/bulk-tier/",
            {"student_ids": [self.stu_a_by_admin.id], "proficiency_tier": 7},
            format="json",
        )
        self.assertEqual(bulk_res.status_code, status.HTTP_200_OK)
        self.assertEqual(bulk_res.data["updated_count"], 1)

        # Cannot move student out of Class A
        move_res = self.client.patch(
            f"/api/users/{self.stu_a_by_admin.id}/",
            {"class_section": self.class_b.id},
            format="json",
        )
        self.assertEqual(move_res.status_code, status.HTTP_403_FORBIDDEN)

    def test_teacher_has_read_only_access_to_other_class_students_in_school(self):
        self.client.force_authenticate(user=self.teacher_a)

        # Read-only retrieve & progression-history for Class B student succeed (200 OK)
        get_res = self.client.get(f"/api/users/{self.stu_b.id}/")
        self.assertEqual(get_res.status_code, status.HTTP_200_OK)
        self.assertEqual(get_res.data["username"], "stu_b")

        hist_res = self.client.get(f"/api/users/{self.stu_b.id}/progression-history/")
        self.assertEqual(hist_res.status_code, status.HTTP_200_OK)
        self.assertEqual(hist_res.data["student"]["username"], "stu_b")

        # Write operations on Class B student remain forbidden (403)
        patch_res = self.client.patch(
            f"/api/users/{self.stu_b.id}/",
            {"proficiency_tier": 5},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_403_FORBIDDEN)

        lock_res = self.client.post(
            f"/api/users/{self.stu_b.id}/toggle-tier-lock/",
            {},
            format="json",
        )
        self.assertEqual(lock_res.status_code, status.HTTP_403_FORBIDDEN)

        bulk_res = self.client.post(
            "/api/users/bulk-tier/",
            {"student_ids": [self.stu_b.id], "proficiency_tier": 5},
            format="json",
        )
        self.assertEqual(bulk_res.status_code, status.HTTP_403_FORBIDDEN)
