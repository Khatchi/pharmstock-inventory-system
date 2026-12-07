"""Role-scoped queryset tests for the reports app."""
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.reports.models import Report

User = get_user_model()
TEST_PASSWORD = "test-pass-not-real-123"


def create_test_user(email, role):
    """Create and return a minimal test user."""
    return User.objects.create_user(email=email, password=TEST_PASSWORD, role=role)


class ReportRoleScopingTests(APITestCase):
    """Ensure ADMIN/MANAGER see all reports while PHARMACIST/STAFF see only their own."""

    def setUp(self):
        self.admin = create_test_user("admin@example.com", "ADMIN")
        self.manager = create_test_user("manager@example.com", "MANAGER")
        self.pharmacist = create_test_user("pharmacist@example.com", "PHARMACIST")
        self.staff = create_test_user("staff@example.com", "STAFF")

        today = date.today()
        self.staff_report = Report.objects.create(
            report_type="INVENTORY_LEVEL",
            generated_by=self.staff,
            start_date=today - timedelta(days=7),
            end_date=today,
            file_format="CSV",
        )
        self.pharmacist_report = Report.objects.create(
            report_type="LOW_STOCK",
            generated_by=self.pharmacist,
            start_date=today - timedelta(days=7),
            end_date=today,
            file_format="JSON",
        )

    def test_admin_and_manager_see_all_reports(self):
        for user in (self.admin, self.manager):
            self.client.force_authenticate(user=user)
            res = self.client.get(reverse("report-list"))
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            self.assertEqual(res.data["count"], 2)

    def test_pharmacist_and_staff_see_only_own_reports(self):
        self.client.force_authenticate(user=self.staff)
        staff_list = self.client.get(reverse("report-list"))
        self.assertEqual(staff_list.status_code, status.HTTP_200_OK)
        self.assertEqual(staff_list.data["count"], 1)
        self.assertEqual(
            staff_list.data["results"][0]["report_id"],
            str(self.staff_report.report_id),
        )
        other_url = reverse("report-detail", kwargs={"pk": self.pharmacist_report.report_id})
        self.assertEqual(self.client.get(other_url).status_code, status.HTTP_404_NOT_FOUND)

        self.client.force_authenticate(user=self.pharmacist)
        pharm_list = self.client.get(reverse("report-list"))
        self.assertEqual(pharm_list.status_code, status.HTTP_200_OK)
        self.assertEqual(pharm_list.data["count"], 1)
        self.assertEqual(
            pharm_list.data["results"][0]["report_id"],
            str(self.pharmacist_report.report_id),
        )
