"""API and service tests for the reports app."""
import csv
import io
import tempfile
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.inventory.models import BatchInfo, Category, InventoryItem, Medication, StockTransaction
from apps.reports.models import Report
from apps.suppliers.models import Supplier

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


class ReportGenerationAndDownloadTests(APITestCase):
    """Tests for report validation, synchronous CSV generation, FAILED handling, and downloads."""

    def setUp(self):
        self._tmp_media = tempfile.TemporaryDirectory()
        self._override = override_settings(MEDIA_ROOT=self._tmp_media.name)
        self._override.enable()

        self.admin = create_test_user("rep-admin@example.com", "ADMIN")
        self.manager = create_test_user("rep-manager@example.com", "MANAGER")
        self.pharmacist = create_test_user("rep-pharm@example.com", "PHARMACIST")
        self.staff = create_test_user("rep-staff@example.com", "STAFF")

        category = Category.objects.create(name="Painkillers", code="PAIN")
        med1 = Medication.objects.create(
            name="Paracetamol",
            generic_name="Acetaminophen",
            dosage_form="TAB",
            strength="500mg",
            active_ingredient="Paracetamol",
            drug_code="NDC-R1",
            category=category,
        )
        med2 = Medication.objects.create(
            name="Ibuprofen",
            generic_name="Ibuprofen",
            dosage_form="TAB",
            strength="200mg",
            active_ingredient="Ibuprofen",
            drug_code="NDC-R2",
            category=category,
        )
        self.normal_item = InventoryItem.objects.create(
            medication=med1,
            current_stock=50,
            minimum_threshold=10,
            maximum_capacity=200,
            reorder_point=20,
            reorder_quantity=50,
            shelf_location="A1",
            unit_cost="1.00",
            selling_price="2.00",
        )
        self.low_item = InventoryItem.objects.create(
            medication=med2,
            current_stock=5,
            minimum_threshold=10,
            maximum_capacity=100,
            reorder_point=15,
            reorder_quantity=40,
            shelf_location="B1",
            unit_cost="1.50",
            selling_price="3.00",
        )
        supplier = Supplier.objects.create(
            name="MedSupply",
            contact_name="Pat",
            email="pat@example.com",
            phone="555-0199",
            address="1 Supply Way",
        )
        self.expiring_batch = BatchInfo.objects.create(
            inventory_item=self.normal_item,
            batch_number="BATCH-EXP-SOON",
            manufacture_date=date.today() - timedelta(days=30),
            expiry_date=date.today() + timedelta(days=10),
            received_quantity=50,
            current_quantity=50,
            supplier=supplier,
        )
        self.tx = StockTransaction.objects.create(
            inventory_item=self.normal_item,
            batch_info=self.expiring_batch,
            transaction_type="IN",
            quantity=50,
            reference_number="PO-R1",
            created_by=self.manager,
        )

    def tearDown(self):
        self._override.disable()
        self._tmp_media.cleanup()
        super().tearDown()

    def _read_csv_rows(self, response):
        content = b"".join(response.streaming_content).decode("utf-8")
        return list(csv.reader(io.StringIO(content)))

    def test_client_cannot_set_status_and_invalid_date_range_is_rejected(self):
        self.client.force_authenticate(user=self.staff)
        today = date.today()
        bad_res = self.client.post(
            reverse("report-list"),
            {
                "report_type": "INVENTORY_LEVEL",
                "start_date": today.isoformat(),
                "end_date": (today - timedelta(days=1)).isoformat(),
                "file_format": "CSV",
            },
            format="json",
        )
        self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)

        create_res = self.client.post(
            reverse("report-list"),
            {
                "report_type": "INVENTORY_LEVEL",
                "start_date": (today - timedelta(days=1)).isoformat(),
                "end_date": today.isoformat(),
                "file_format": "CSV",
                "status": "FAILED",
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(create_res.data["status"], "COMPLETED")

    def test_all_four_implemented_report_types_produce_expected_csv_rows(self):
        self.client.force_authenticate(user=self.manager)
        today = date.today()

        # 1. INVENTORY_LEVEL
        res1 = self.client.post(
            reverse("report-list"),
            {
                "report_type": "INVENTORY_LEVEL",
                "start_date": today.isoformat(),
                "end_date": today.isoformat(),
                "file_format": "CSV",
            },
            format="json",
        )
        self.assertEqual(res1.data["status"], "COMPLETED")
        dl1 = self.client.get(reverse("report-download", kwargs={"pk": res1.data["report_id"]}))
        self.assertEqual(dl1.status_code, status.HTTP_200_OK)
        rows1 = self._read_csv_rows(dl1)
        self.assertEqual(len(rows1), 3)  # header + 2 items

        # 2. LOW_STOCK
        res2 = self.client.post(
            reverse("report-list"),
            {
                "report_type": "LOW_STOCK",
                "start_date": today.isoformat(),
                "end_date": today.isoformat(),
                "file_format": "CSV",
            },
            format="json",
        )
        dl2 = self.client.get(reverse("report-download", kwargs={"pk": res2.data["report_id"]}))
        rows2 = self._read_csv_rows(dl2)
        self.assertEqual(len(rows2), 2)  # header + low_item only
        self.assertEqual(rows2[1][0], "Ibuprofen")

        # 3. EXPIRATION
        res3 = self.client.post(
            reverse("report-list"),
            {
                "report_type": "EXPIRATION",
                "start_date": today.isoformat(),
                "end_date": (today + timedelta(days=30)).isoformat(),
                "file_format": "CSV",
            },
            format="json",
        )
        dl3 = self.client.get(reverse("report-download", kwargs={"pk": res3.data["report_id"]}))
        rows3 = self._read_csv_rows(dl3)
        self.assertEqual(len(rows3), 2)  # header + expiring_batch
        self.assertEqual(rows3[1][0], "BATCH-EXP-SOON")

        # 4. TRANSACTION_HISTORY
        res4 = self.client.post(
            reverse("report-list"),
            {
                "report_type": "TRANSACTION_HISTORY",
                "start_date": (today - timedelta(days=1)).isoformat(),
                "end_date": today.isoformat(),
                "file_format": "CSV",
            },
            format="json",
        )
        dl4 = self.client.get(reverse("report-download", kwargs={"pk": res4.data["report_id"]}))
        rows4 = self._read_csv_rows(dl4)
        self.assertEqual(len(rows4), 2)  # header + self.tx
        self.assertEqual(rows4[1][1], "IN")
        self.assertEqual(rows4[1][5], "PO-R1")

    def test_failed_handling_for_unsupported_type_and_unexpected_exception(self):
        self.client.force_authenticate(user=self.manager)
        today = date.today()

        unsupported_res = self.client.post(
            reverse("report-list"),
            {
                "report_type": "SUPPLIER_PERFORMANCE",
                "start_date": today.isoformat(),
                "end_date": today.isoformat(),
                "file_format": "CSV",
            },
            format="json",
        )
        self.assertEqual(unsupported_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(unsupported_res.data["status"], "FAILED")
        self.assertFalse(unsupported_res.data["is_available"])
        self.assertEqual(
            self.client.get(
                reverse("report-download", kwargs={"pk": unsupported_res.data["report_id"]})
            ).status_code,
            status.HTTP_404_NOT_FOUND,
        )

        with (
            self.assertLogs("apps.reports.services", level="ERROR"),
            patch(
                "apps.reports.services._build_inventory_level_rows",
                side_effect=RuntimeError("/secret/internal/db/path"),
            ),
        ):
            err_res = self.client.post(
                reverse("report-list"),
                {
                    "report_type": "INVENTORY_LEVEL",
                    "start_date": today.isoformat(),
                    "end_date": today.isoformat(),
                    "file_format": "CSV",
                },
                format="json",
            )
        self.assertEqual(err_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(err_res.data["status"], "FAILED")
        self.assertEqual(err_res.data["error_message"], "Report generation failed.")
        self.assertNotIn("/secret/internal", err_res.data["error_message"])

    def test_download_permissions_by_role(self):
        today = date.today()
        # STAFF creates their own report
        self.client.force_authenticate(user=self.staff)
        staff_res = self.client.post(
            reverse("report-list"),
            {
                "report_type": "INVENTORY_LEVEL",
                "start_date": today.isoformat(),
                "end_date": today.isoformat(),
                "file_format": "CSV",
            },
            format="json",
        )
        staff_dl_url = reverse("report-download", kwargs={"pk": staff_res.data["report_id"]})
        self.assertEqual(self.client.get(staff_dl_url).status_code, status.HTTP_200_OK)

        # PHARMACIST cannot download STAFF's report even by guessing the UUID
        self.client.force_authenticate(user=self.pharmacist)
        self.assertEqual(self.client.get(staff_dl_url).status_code, status.HTTP_404_NOT_FOUND)

        # PHARMACIST can download their own report
        pharm_res = self.client.post(
            reverse("report-list"),
            {
                "report_type": "LOW_STOCK",
                "start_date": today.isoformat(),
                "end_date": today.isoformat(),
                "file_format": "CSV",
            },
            format="json",
        )
        pharm_dl_url = reverse("report-download", kwargs={"pk": pharm_res.data["report_id"]})
        self.assertEqual(self.client.get(pharm_dl_url).status_code, status.HTTP_200_OK)

        # STAFF cannot download PHARMACIST's report
        self.client.force_authenticate(user=self.staff)
        self.assertEqual(self.client.get(pharm_dl_url).status_code, status.HTTP_404_NOT_FOUND)

        # ADMIN and MANAGER can download any report
        for privileged in (self.admin, self.manager):
            self.client.force_authenticate(user=privileged)
            self.assertEqual(self.client.get(staff_dl_url).status_code, status.HTTP_200_OK)
            self.assertEqual(self.client.get(pharm_dl_url).status_code, status.HTTP_200_OK)

    def test_csv_formula_injection_is_sanitized_without_altering_numbers(self):
        self.client.force_authenticate(user=self.manager)
        self.tx.reference_number = "=SUM(A1:A2)"
        self.tx.save(update_fields=["reference_number"])
        self.normal_item.medication.name = "+DangerousMed"
        self.normal_item.medication.save(update_fields=["name"])

        today = date.today()
        res = self.client.post(
            reverse("report-list"),
            {
                "report_type": "TRANSACTION_HISTORY",
                "start_date": (today - timedelta(days=1)).isoformat(),
                "end_date": today.isoformat(),
                "file_format": "CSV",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        dl = self.client.get(reverse("report-download", kwargs={"pk": res.data["report_id"]}))
        rows = self._read_csv_rows(dl)
        self.assertEqual(rows[1][2], "'+DangerousMed")
        self.assertEqual(rows[1][4], "50")  # numeric quantity untouched
        self.assertEqual(rows[1][5], "'=SUM(A1:A2)")
