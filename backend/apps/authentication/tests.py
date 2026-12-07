"""API tests for the authentication app."""
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

User = get_user_model()
TEST_PASSWORD = "test-pass-not-real-123"


def create_test_user(email="staff@example.com", role="STAFF", is_staff=False):
    """Create and return a minimal test user."""
    return User.objects.create_user(
        email=email,
        password=TEST_PASSWORD,
        role=role,
        is_staff=is_staff,
    )


class AuthTokenAPITests(APITestCase):
    """Tests for JWT login, token refresh, and unauthenticated access."""

    def setUp(self):
        self.user = create_test_user(email="pharmacist@example.com", role="PHARMACIST")
        self.token_url = reverse("token_obtain_pair")
        self.refresh_url = reverse("token_refresh")

    def test_login_issues_jwt_tokens_and_user_payload(self):
        response = self.client.post(
            self.token_url,
            {"email": self.user.email, "password": TEST_PASSWORD},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
        self.assertEqual(response.data["user"]["email"], self.user.email)
        self.assertEqual(response.data["user"]["role"], "PHARMACIST")

    def test_login_invalid_credentials_returns_401(self):
        response = self.client.post(
            self.token_url,
            {"email": self.user.email, "password": "wrong-password"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_token_refresh_returns_new_access_token(self):
        login_res = self.client.post(
            self.token_url,
            {"email": self.user.email, "password": TEST_PASSWORD},
            format="json",
        )
        refresh_res = self.client.post(
            self.refresh_url,
            {"refresh": login_res.data["refresh"]},
            format="json",
        )
        self.assertEqual(refresh_res.status_code, status.HTTP_200_OK)
        self.assertIn("access", refresh_res.data)

    def test_unauthenticated_request_returns_401(self):
        response = self.client.get(reverse("userprofile-list"))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class UserProfileAPITests(APITestCase):
    """Tests for UserProfile auto-creation, ownership, and UserViewSet RBAC."""

    def setUp(self):
        self.staff_user = create_test_user(email="staff1@example.com", role="STAFF")
        self.manager_user = create_test_user(email="manager@example.com", role="MANAGER")
        self.pharmacist_user = create_test_user(
            email="pharmacist@example.com", role="PHARMACIST"
        )
        self.admin_role_only = create_test_user(
            email="adminrole@example.com", role="ADMIN", is_staff=False
        )

    def test_profile_auto_created_and_listed_for_current_user(self):
        self.client.force_authenticate(user=self.staff_user)
        response = self.client.get(reverse("userprofile-list"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            response.data["results"][0]["profile_id"],
            str(self.staff_user.profile.profile_id),
        )

        # role='ADMIN' sees all auto-created profiles even when is_staff=False
        self.client.force_authenticate(user=self.admin_role_only)
        admin_res = self.client.get(reverse("userprofile-list"))
        self.assertEqual(admin_res.status_code, status.HTTP_200_OK)
        self.assertEqual(admin_res.data["count"], 4)

    def test_user_can_update_own_profile(self):
        self.client.force_authenticate(user=self.staff_user)
        url = reverse(
            "userprofile-detail",
            kwargs={"pk": self.staff_user.profile.profile_id},
        )
        response = self.client.patch(url, {"phone_number": "555-0100"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.staff_user.profile.refresh_from_db()
        self.assertEqual(self.staff_user.profile.phone_number, "555-0100")

    def test_user_cannot_access_other_users_profile(self):
        self.client.force_authenticate(user=self.staff_user)
        other_url = reverse(
            "userprofile-detail",
            kwargs={"pk": self.manager_user.profile.profile_id},
        )
        self.assertEqual(self.client.get(other_url).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(
            self.client.patch(other_url, {"phone_number": "555-9999"}, format="json").status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_admin_can_update_any_profile(self):
        self.client.force_authenticate(user=self.admin_role_only)
        target_url = reverse(
            "userprofile-detail",
            kwargs={"pk": self.staff_user.profile.profile_id},
        )
        response = self.client.patch(target_url, {"phone_number": "555-0200"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_create_profile_via_post_is_rejected(self):
        self.client.force_authenticate(user=self.staff_user)
        response = self.client.post(
            reverse("userprofile-list"),
            {"phone_number": "555-0199"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    def test_delete_profile_is_rejected(self):
        self.client.force_authenticate(user=self.staff_user)
        url = reverse(
            "userprofile-detail",
            kwargs={"pk": self.staff_user.profile.profile_id},
        )
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    def test_admin_role_user_can_list_users(self):
        self.client.force_authenticate(user=self.admin_role_only)
        response = self.client.get(reverse("user-list"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_non_admin_roles_cannot_manage_users(self):
        for non_admin in (self.staff_user, self.pharmacist_user, self.manager_user):
            self.client.force_authenticate(user=non_admin)
            response = self.client.get(reverse("user-list"))
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
