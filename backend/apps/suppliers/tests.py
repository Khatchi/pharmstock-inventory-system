"""Role-based permission tests for the suppliers app."""
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.suppliers.models import Supplier

User = get_user_model()
TEST_PASSWORD = "test-pass-not-real-123"


def create_test_user(email, role):
    """Create and return a minimal test user."""
    return User.objects.create_user(email=email, password=TEST_PASSWORD, role=role)


class SupplierRolePermissionsTests(APITestCase):
    """RBAC tests for SupplierViewSet."""

    def setUp(self):
        self.admin = create_test_user("admin@example.com", "ADMIN")
        self.manager = create_test_user("manager@example.com", "MANAGER")
        self.pharmacist = create_test_user("pharmacist@example.com", "PHARMACIST")
        self.staff = create_test_user("staff@example.com", "STAFF")
        self.supplier = Supplier.objects.create(
            name="Base Supplier",
            contact_name="Alex",
            email="base@example.com",
            phone="555-0100",
            address="1 Main St",
        )
        self.payload = {
            "name": "New Supplier",
            "contact_name": "Sam",
            "email": "new@example.com",
            "phone": "555-0102",
            "address": "2 Main St",
        }

    def test_any_authenticated_role_can_list_suppliers(self):
        for user in (self.staff, self.pharmacist, self.manager, self.admin):
            self.client.force_authenticate(user=user)
            res = self.client.get(reverse("supplier-list"))
            self.assertEqual(res.status_code, status.HTTP_200_OK)

    def test_staff_and_pharmacist_cannot_create_or_delete_supplier(self):
        detail_url = reverse("supplier-detail", kwargs={"pk": self.supplier.supplier_id})
        for user in (self.staff, self.pharmacist):
            self.client.force_authenticate(user=user)
            self.assertEqual(
                self.client.post(reverse("supplier-list"), self.payload, format="json").status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(self.client.delete(detail_url).status_code, status.HTTP_403_FORBIDDEN)

    def test_manager_can_create_and_update_but_cannot_delete_supplier(self):
        self.client.force_authenticate(user=self.manager)
        create_res = self.client.post(reverse("supplier-list"), self.payload, format="json")
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        detail_url = reverse("supplier-detail", kwargs={"pk": create_res.data["supplier_id"]})
        self.assertEqual(
            self.client.patch(detail_url, {"name": "Updated"}, format="json").status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(self.client.delete(detail_url).status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_can_delete_supplier(self):
        self.client.force_authenticate(user=self.admin)
        detail_url = reverse("supplier-detail", kwargs={"pk": self.supplier.supplier_id})
        self.assertEqual(self.client.delete(detail_url).status_code, status.HTTP_204_NO_CONTENT)
