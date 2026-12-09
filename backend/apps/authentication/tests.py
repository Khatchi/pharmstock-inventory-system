"""API tests for the authentication app."""
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import OperationalError
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.inventory.models import Category, InventoryItem, Medication, StockTransaction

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


class ProductionReadinessTests(APITestCase):
    """Tests for /health/, password validation, auth throttling, and JWT rotation/blacklist."""

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def test_health_check_returns_200_and_503_without_leaking_errors(self):
        res = self.client.get(reverse("health_check"))
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.json(), {"status": "ok"})

        with patch("pharmstock.urls.connection.cursor", side_effect=OperationalError("db secret detail")):
            err_res = self.client.get(reverse("health_check"))
        self.assertEqual(err_res.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(err_res.json(), {"status": "unavailable"})
        self.assertNotIn("db secret detail", err_res.content.decode("utf-8"))

    def test_weak_password_is_rejected_on_user_create_and_update(self):
        admin = create_test_user(email="pw-admin@example.com", role="ADMIN")
        self.client.force_authenticate(user=admin)

        create_res = self.client.post(
            reverse("user-list"),
            {"email": "newuser@example.com", "password": "123", "role": "STAFF"},
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("password", create_res.data)

        target = create_test_user(email="target@example.com", role="STAFF")
        update_res = self.client.patch(
            reverse("user-detail", kwargs={"pk": target.user_id}),
            {"password": "password"},
            format="json",
        )
        self.assertEqual(update_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("password", update_res.data)

    def test_throttle_config_and_auth_endpoint_rate_limit(self):
        self.assertIn("auth", settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"])
        self.assertIn(
            "rest_framework.throttling.AnonRateThrottle",
            settings.REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"],
        )
        self.assertIn(
            "rest_framework.throttling.UserRateThrottle",
            settings.REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"],
        )

        # Auth scope is 10/minute; 11th request must be throttled with 429
        cache.clear()
        token_url = reverse("token_obtain_pair")
        for _ in range(10):
            self.client.post(
                token_url,
                {"email": "nobody@example.com", "password": "wrong"},
                format="json",
            )
        throttled_res = self.client.post(
            token_url,
            {"email": "nobody@example.com", "password": "wrong"},
            format="json",
        )
        self.assertEqual(throttled_res.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_refresh_token_rotates_and_blacklists_previous_token(self):
        user = create_test_user(email="jwt-rot@example.com", role="STAFF")
        login_res = self.client.post(
            reverse("token_obtain_pair"),
            {"email": user.email, "password": TEST_PASSWORD},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        old_refresh = login_res.data["refresh"]

        refresh_res = self.client.post(
            reverse("token_refresh"),
            {"refresh": old_refresh},
            format="json",
        )
        self.assertEqual(refresh_res.status_code, status.HTTP_200_OK)
        self.assertIn("refresh", refresh_res.data)
        self.assertNotEqual(refresh_res.data["refresh"], old_refresh)

        # Reusing the rotated (blacklisted) refresh token must be rejected
        reuse_res = self.client.post(
            reverse("token_refresh"),
            {"refresh": old_refresh},
            format="json",
        )
        self.assertEqual(reuse_res.status_code, status.HTTP_401_UNAUTHORIZED)


class AccountManagementAPITests(APITestCase):
    """Tests for logout, /me/, /password/change/, UserViewSet CRUD, deactivation, and 409."""

    def setUp(self):
        self.admin = create_test_user(email="acct-admin@example.com", role="ADMIN")
        self.staff = create_test_user(email="acct-staff@example.com", role="STAFF")

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def test_logout_blacklists_refresh_token_and_rejects_invalid_tokens(self):
        login_res = self.client.post(
            reverse("token_obtain_pair"),
            {"email": self.staff.email, "password": TEST_PASSWORD},
            format="json",
        )
        refresh_token = login_res.data["refresh"]

        # Unauthenticated logout rejected
        self.assertEqual(
            self.client.post(reverse("auth_logout"), {"refresh": refresh_token}, format="json").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        self.client.force_authenticate(user=self.staff)
        # Missing / invalid token returns 400
        self.assertEqual(
            self.client.post(reverse("auth_logout"), {}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.client.post(reverse("auth_logout"), {"refresh": "not-a-token"}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Valid logout returns 205 and blocks reuse of the refresh token
        logout_res = self.client.post(
            reverse("auth_logout"), {"refresh": refresh_token}, format="json"
        )
        self.assertEqual(logout_res.status_code, status.HTTP_205_RESET_CONTENT)
        self.assertEqual(
            self.client.post(reverse("token_refresh"), {"refresh": refresh_token}, format="json").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_me_endpoint_get_and_patch_only_allowed_fields(self):
        self.client.force_authenticate(user=self.staff)
        get_res = self.client.get(reverse("auth_me"))
        self.assertEqual(get_res.status_code, status.HTTP_200_OK)
        self.assertEqual(get_res.data["email"], self.staff.email)

        patch_res = self.client.patch(
            reverse("auth_me"),
            {
                "first_name": "Ada",
                "last_name": "Lovelace",
                "role": "ADMIN",
                "is_active": False,
                "is_staff": True,
                "profile": {"phone_number": "555-7777"},
            },
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.staff.refresh_from_db()
        self.assertEqual(self.staff.first_name, "Ada")
        self.assertEqual(self.staff.last_name, "Lovelace")
        self.assertEqual(self.staff.role, "STAFF")
        self.assertTrue(self.staff.is_active)
        self.assertFalse(self.staff.is_staff)
        self.assertEqual(self.staff.profile.phone_number, "555-7777")

    def test_password_change_validates_old_and_new_password_and_blacklists_tokens(self):
        login_res = self.client.post(
            reverse("token_obtain_pair"),
            {"email": self.staff.email, "password": TEST_PASSWORD},
            format="json",
        )
        old_refresh = login_res.data["refresh"]

        self.client.force_authenticate(user=self.staff)
        # Wrong old password -> 400
        self.assertEqual(
            self.client.post(
                reverse("password_change"),
                {"old_password": "wrong-password", "new_password": "StrongNewPassword!99"},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        # Weak new password -> 400
        self.assertEqual(
            self.client.post(
                reverse("password_change"),
                {"old_password": TEST_PASSWORD, "new_password": "123"},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Valid change -> 200, old refresh blacklisted, new password logs in
        ok_res = self.client.post(
            reverse("password_change"),
            {"old_password": TEST_PASSWORD, "new_password": "StrongNewPassword!99"},
            format="json",
        )
        self.assertEqual(ok_res.status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.post(reverse("token_refresh"), {"refresh": old_refresh}, format="json").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            self.client.post(
                reverse("token_obtain_pair"),
                {"email": self.staff.email, "password": "StrongNewPassword!99"},
                format="json",
            ).status_code,
            status.HTTP_200_OK,
        )

    def test_user_viewset_crud_and_non_admin_forbidden(self):
        # Non-ADMIN gets 403 on POST, PATCH, DELETE
        self.client.force_authenticate(user=self.staff)
        self.assertEqual(
            self.client.post(
                reverse("user-list"),
                {"email": "x@example.com", "password": "StrongNewPassword!99", "role": "STAFF"},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.patch(
                reverse("user-detail", kwargs={"pk": self.staff.user_id}),
                {"first_name": "Nope"},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.delete(reverse("user-detail", kwargs={"pk": self.staff.user_id})).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # ADMIN can POST, PATCH, DELETE
        self.client.force_authenticate(user=self.admin)
        create_res = self.client.post(
            reverse("user-list"),
            {"email": "created@example.com", "password": "StrongNewPassword!99", "role": "PHARMACIST"},
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        detail_url = reverse("user-detail", kwargs={"pk": create_res.data["user_id"]})

        patch_res = self.client.patch(detail_url, {"first_name": "Updated"}, format="json")
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data["first_name"], "Updated")

        del_res = self.client.delete(detail_url)
        self.assertEqual(del_res.status_code, status.HTTP_204_NO_CONTENT)

    def test_deactivate_reactivate_self_and_last_admin_protections_and_protected_delete_409(self):
        login_res = self.client.post(
            reverse("token_obtain_pair"),
            {"email": self.staff.email, "password": TEST_PASSWORD},
            format="json",
        )
        staff_refresh = login_res.data["refresh"]

        # Self-deactivation and self-deletion rejected; last active ADMIN protected
        self.client.force_authenticate(user=self.admin)
        self.assertEqual(
            self.client.post(reverse("user-deactivate", kwargs={"pk": self.admin.user_id})).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.client.delete(reverse("user-detail", kwargs={"pk": self.admin.user_id})).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Another admin cannot deactivate or delete the last remaining active ADMIN
        admin2 = create_test_user(email="acct-admin2@example.com", role="ADMIN")
        self.client.force_authenticate(user=admin2)
        self.assertEqual(
            self.client.post(reverse("user-deactivate", kwargs={"pk": self.admin.user_id})).status_code,
            status.HTTP_200_OK,
        )
        # Now admin2 is the last active ADMIN; self-check blocks, and an
        # inactive admin trying to deactivate admin2 must get 400
        self.client.force_authenticate(user=self.admin)
        self.assertEqual(
            self.client.post(reverse("user-deactivate", kwargs={"pk": admin2.user_id})).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.client.delete(reverse("user-detail", kwargs={"pk": admin2.user_id})).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.client.force_authenticate(user=admin2)
        self.assertEqual(
            self.client.post(reverse("user-reactivate", kwargs={"pk": self.admin.user_id})).status_code,
            status.HTTP_200_OK,
        )

        # Deactivate staff -> login and refresh both rejected
        deact_res = self.client.post(reverse("user-deactivate", kwargs={"pk": self.staff.user_id}))
        self.assertEqual(deact_res.status_code, status.HTTP_200_OK)
        self.assertFalse(deact_res.data["is_active"])
        self.assertEqual(
            self.client.post(
                reverse("token_obtain_pair"),
                {"email": self.staff.email, "password": TEST_PASSWORD},
                format="json",
            ).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            self.client.post(
                reverse("token_refresh"),
                {"refresh": staff_refresh},
                format="json",
            ).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        # Reactivate staff -> login works again
        react_res = self.client.post(reverse("user-reactivate", kwargs={"pk": self.staff.user_id}))
        self.assertEqual(react_res.status_code, status.HTTP_200_OK)
        self.assertTrue(react_res.data["is_active"])
        self.assertEqual(
            self.client.post(
                reverse("token_obtain_pair"),
                {"email": self.staff.email, "password": TEST_PASSWORD},
                format="json",
            ).status_code,
            status.HTTP_200_OK,
        )

        # ProtectedError on DELETE when user has audit history -> 409 Conflict
        cat = Category.objects.create(name="AuthCat", code="AUTH-CAT")
        med = Medication.objects.create(
            name="AuthMed",
            generic_name="AuthMed",
            dosage_form="TAB",
            strength="10mg",
            active_ingredient="AuthMed",
            drug_code="NDC-AUTH-1",
            category=cat,
        )
        item = InventoryItem.objects.create(
            medication=med,
            current_stock=10,
            minimum_threshold=1,
            maximum_capacity=50,
            reorder_point=5,
            reorder_quantity=10,
            shelf_location="A1",
            unit_cost="1.00",
            selling_price="2.00",
        )
        StockTransaction.objects.create(
            inventory_item=item,
            transaction_type="IN",
            quantity=10,
            created_by=self.staff,
        )
        del_protected = self.client.delete(
            reverse("user-detail", kwargs={"pk": self.staff.user_id})
        )
        self.assertEqual(del_protected.status_code, status.HTTP_409_CONFLICT)
