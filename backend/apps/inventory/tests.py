"""API tests for the inventory app."""
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.inventory import services
from apps.inventory.models import (
    BatchInfo,
    Category,
    InventoryItem,
    Medication,
    StockAlert,
    StockTransaction,
    StockTransfer,
)
from apps.suppliers.models import Supplier

User = get_user_model()
TEST_PASSWORD = "test-pass-not-real-123"


def create_test_user(email="staff@example.com", role="STAFF"):
    """Create and return a minimal test user."""
    return User.objects.create_user(email=email, password=TEST_PASSWORD, role=role)


def create_base_inventory_fixtures():
    """Create minimal Category, Medication, InventoryItem, and Supplier fixtures."""
    category = Category.objects.create(name="Analgesics", code="ANALG")
    medication = Medication.objects.create(
        name="Paracetamol",
        generic_name="Acetaminophen",
        dosage_form="TAB",
        strength="500mg",
        active_ingredient="Paracetamol",
        drug_code="NDC-0001",
        category=category,
    )
    item = InventoryItem.objects.create(
        medication=medication,
        current_stock=50,
        minimum_threshold=10,
        maximum_capacity=200,
        reorder_point=20,
        reorder_quantity=50,
        shelf_location="A1",
        unit_cost="1.50",
        selling_price="2.50",
    )
    supplier = Supplier.objects.create(
        name="Acme Pharma",
        contact_name="Jane Doe",
        email="supplier@example.com",
        phone="555-0101",
        address="123 Supply St",
    )
    return category, medication, item, supplier


class InventoryCRUDAPITests(APITestCase):
    """Baseline CRUD tests for categories, medications, inventory items, batches, and transactions."""

    def setUp(self):
        self.manager = create_test_user(email="manager@example.com", role="MANAGER")
        self.pharmacist = create_test_user(email="pharmacist@example.com", role="PHARMACIST")
        self.category, self.medication, self.item, self.supplier = (
            create_base_inventory_fixtures()
        )
        self.batch = BatchInfo.objects.create(
            inventory_item=self.item,
            batch_number="BATCH-001",
            manufacture_date=date.today() - timedelta(days=30),
            expiry_date=date.today() + timedelta(days=365),
            received_quantity=100,
            current_quantity=50,
            supplier=self.supplier,
        )

    def test_unauthenticated_access_returns_401(self):
        response = self.client.get(reverse("medication-list"))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_create_and_list_category(self):
        self.client.force_authenticate(user=self.manager)
        create_res = self.client.post(
            reverse("category-list"),
            {"name": "Antibiotics", "code": "ANTIB"},
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)

        list_res = self.client.get(reverse("category-list"))
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(list_res.data["count"], 2)

    def test_create_and_list_medication(self):
        self.client.force_authenticate(user=self.manager)
        create_res = self.client.post(
            reverse("medication-list"),
            {
                "name": "Ibuprofen",
                "generic_name": "Ibuprofen",
                "dosage_form": "TAB",
                "strength": "200mg",
                "active_ingredient": "Ibuprofen",
                "drug_code": "NDC-0002",
                "category_id": str(self.category.category_id),
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)

        list_res = self.client.get(reverse("medication-list"))
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(list_res.data["count"], 2)

    def test_create_and_list_inventory_item(self):
        self.client.force_authenticate(user=self.manager)
        med2 = Medication.objects.create(
            name="Amoxicillin",
            generic_name="Amoxicillin",
            dosage_form="CAP",
            strength="500mg",
            active_ingredient="Amoxicillin",
            drug_code="NDC-0003",
            category=self.category,
        )
        create_res = self.client.post(
            reverse("inventoryitem-list"),
            {
                "medication_id": str(med2.medication_id),
                "current_stock": 999,
                "minimum_threshold": 5,
                "maximum_capacity": 100,
                "reorder_point": 15,
                "reorder_quantity": 30,
                "shelf_location": "B2",
                "unit_cost": "3.00",
                "selling_price": "5.00",
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(create_res.data["current_stock"], 0)

        list_res = self.client.get(reverse("inventoryitem-list"))
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(list_res.data["count"], 2)

    def test_create_and_list_batch_starts_at_zero_and_loads_via_in_transaction(self):
        self.client.force_authenticate(user=self.pharmacist)
        create_res = self.client.post(
            reverse("batchinfo-list"),
            {
                "inventory_item_id": str(self.item.inventory_item_id),
                "batch_number": "BATCH-002",
                "manufacture_date": (date.today() - timedelta(days=10)).isoformat(),
                "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
                "received_quantity": 20,
                "current_quantity": 999,
                "supplier_id": str(self.supplier.supplier_id),
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(create_res.data["current_quantity"], 0)

        # Initial stock enters only via an IN transaction
        tx_res = self.client.post(
            reverse("stocktransaction-list"),
            {
                "inventory_item_id": str(self.item.inventory_item_id),
                "batch_info_id": create_res.data["id"],
                "transaction_type": "IN",
                "quantity": 20,
            },
            format="json",
        )
        self.assertEqual(tx_res.status_code, status.HTTP_201_CREATED)
        self.item.refresh_from_db()
        self.assertEqual(self.item.current_stock, 70)

        list_res = self.client.get(reverse("batchinfo-list"))
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(list_res.data["count"], 2)

    def test_create_and_list_stock_transaction(self):
        self.client.force_authenticate(user=self.pharmacist)
        create_res = self.client.post(
            reverse("stocktransaction-list"),
            {
                "inventory_item_id": str(self.item.inventory_item_id),
                "batch_info_id": self.batch.id,
                "transaction_type": "IN",
                "quantity": 10,
                "reference_number": "PO-100",
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(create_res.data["created_by"], self.pharmacist.email)

        list_res = self.client.get(reverse("stocktransaction-list"))
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(list_res.data["count"], 1)


class InventoryRolePermissionsTests(APITestCase):
    """Role-based access control tests for inventory endpoints."""

    def setUp(self):
        self.admin = create_test_user(email="admin@example.com", role="ADMIN")
        self.manager = create_test_user(email="manager@example.com", role="MANAGER")
        self.pharmacist = create_test_user(email="pharmacist@example.com", role="PHARMACIST")
        self.staff = create_test_user(email="staff@example.com", role="STAFF")
        self.category, self.medication, self.item, self.supplier = (
            create_base_inventory_fixtures()
        )
        self.alert = StockAlert.objects.create(
            inventory_item=self.item,
            alert_type="LOW_STOCK",
            priority="HIGH",
            message="Low stock test",
        )
        self.transfer = StockTransfer.objects.create(
            from_location="A1",
            to_location="B1",
            inventory_item=self.item,
            quantity=5,
        )

    def test_any_authenticated_role_can_read_inventory_and_medications(self):
        for user in (self.staff, self.pharmacist, self.manager, self.admin):
            self.client.force_authenticate(user=user)
            self.assertEqual(self.client.get(reverse("medication-list")).status_code, status.HTTP_200_OK)
            self.assertEqual(self.client.get(reverse("inventoryitem-list")).status_code, status.HTTP_200_OK)

    def test_staff_cannot_create_catalog_or_operational_records(self):
        self.client.force_authenticate(user=self.staff)
        cat_res = self.client.post(reverse("category-list"), {"name": "X", "code": "X"}, format="json")
        tx_res = self.client.post(
            reverse("stocktransaction-list"),
            {"inventory_item_id": str(self.item.inventory_item_id), "transaction_type": "IN", "quantity": 1},
            format="json",
        )
        resolve_res = self.client.post(reverse("stockalert-resolve", kwargs={"pk": self.alert.id}))
        self.assertEqual(cat_res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(tx_res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(resolve_res.status_code, status.HTTP_403_FORBIDDEN)

    def test_staff_user_cannot_delete_medication(self):
        self.client.force_authenticate(user=self.staff)
        url = reverse("medication-detail", kwargs={"pk": self.medication.medication_id})
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_pharmacist_permissions(self):
        self.client.force_authenticate(user=self.pharmacist)
        # Forbidden: create/delete categories or medications
        cat_res = self.client.post(reverse("category-list"), {"name": "X", "code": "X"}, format="json")
        self.assertEqual(cat_res.status_code, status.HTTP_403_FORBIDDEN)
        del_res = self.client.delete(reverse("medication-detail", kwargs={"pk": self.medication.medication_id}))
        self.assertEqual(del_res.status_code, status.HTTP_403_FORBIDDEN)

        # Allowed: resolve alerts, transactions, counts, transfers
        resolve_res = self.client.post(reverse("stockalert-resolve", kwargs={"pk": self.alert.id}))
        tx_res = self.client.post(
            reverse("stocktransaction-list"),
            {"inventory_item_id": str(self.item.inventory_item_id), "transaction_type": "IN", "quantity": 5},
            format="json",
        )
        count_res = self.client.post(
            reverse("inventorycount-list"),
            {"inventory_item_id": str(self.item.inventory_item_id), "expected_quantity": 50, "actual_quantity": 50},
            format="json",
        )
        transfer_res = self.client.post(reverse("stocktransfer-complete", kwargs={"pk": self.transfer.transfer_id}))
        self.assertEqual(resolve_res.status_code, status.HTTP_200_OK)
        self.assertEqual(tx_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(count_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(transfer_res.status_code, status.HTTP_200_OK)

    def test_manager_can_create_catalog_but_cannot_delete(self):
        self.client.force_authenticate(user=self.manager)
        cat_res = self.client.post(reverse("category-list"), {"name": "Vitamins", "code": "VIT"}, format="json")
        self.assertEqual(cat_res.status_code, status.HTTP_201_CREATED)
        del_res = self.client.delete(reverse("category-detail", kwargs={"pk": cat_res.data["category_id"]}))
        self.assertEqual(del_res.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_can_delete_category(self):
        self.client.force_authenticate(user=self.admin)
        cat = Category.objects.create(name="Temp", code="TMP")
        del_res = self.client.delete(reverse("category-detail", kwargs={"pk": cat.category_id}))
        self.assertEqual(del_res.status_code, status.HTTP_204_NO_CONTENT)


class InventoryExpectedBehaviourTests(APITestCase):
    """Expected-failure tests capturing known data-integrity and validation bugs."""

    def setUp(self):
        self.user = create_test_user(email="manager@example.com", role="MANAGER")
        self.category, self.medication, self.item, self.supplier = (
            create_base_inventory_fixtures()
        )
        self.batch = BatchInfo.objects.create(
            inventory_item=self.item,
            batch_number="BATCH-EXP-1",
            manufacture_date=date.today() - timedelta(days=30),
            expiry_date=date.today() + timedelta(days=365),
            received_quantity=100,
            current_quantity=50,
            supplier=self.supplier,
        )
        self.client.force_authenticate(user=self.user)

    def test_stock_in_transaction_updates_stock_and_batch(self):
        response = self.client.post(
            reverse("stocktransaction-list"),
            {
                "inventory_item_id": str(self.item.inventory_item_id),
                "batch_info_id": self.batch.id,
                "transaction_type": "IN",
                "quantity": 15,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.item.refresh_from_db()
        self.batch.refresh_from_db()
        self.assertEqual(self.item.current_stock, 65)
        self.assertEqual(self.batch.current_quantity, 65)

    def test_stock_out_exceeding_stock_is_rejected(self):
        response = self.client.post(
            reverse("stocktransaction-list"),
            {
                "inventory_item_id": str(self.item.inventory_item_id),
                "batch_info_id": self.batch.id,
                "transaction_type": "OUT",
                "quantity": 999,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.item.refresh_from_db()
        self.batch.refresh_from_db()
        self.assertEqual(self.item.current_stock, 50)
        self.assertEqual(self.batch.current_quantity, 50)
        self.assertEqual(StockTransaction.objects.count(), 0)

    def test_non_positive_quantity_is_rejected(self):
        for bad_qty in (0, -5):
            response = self.client.post(
                reverse("stocktransaction-list"),
                {
                    "inventory_item_id": str(self.item.inventory_item_id),
                    "transaction_type": "IN",
                    "quantity": bad_qty,
                },
                format="json",
            )
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.item.refresh_from_db()
        self.assertEqual(self.item.current_stock, 50)

    def test_outbound_expired_and_damaged_subtract_stock_and_batch(self):
        for tx_type in ("OUT", "EXPIRED", "DAMAGED"):
            res = self.client.post(
                reverse("stocktransaction-list"),
                {
                    "inventory_item_id": str(self.item.inventory_item_id),
                    "batch_info_id": self.batch.id,
                    "transaction_type": tx_type,
                    "quantity": 10,
                },
                format="json",
            )
            self.assertEqual(res.status_code, status.HTTP_201_CREATED)
            self.assertEqual(res.data["quantity"], 10)

        self.item.refresh_from_db()
        self.batch.refresh_from_db()
        self.assertEqual(self.item.current_stock, 20)
        self.assertEqual(self.batch.current_quantity, 20)

    def test_out_rejects_expired_and_recalled_batches_and_rolls_back(self):
        expired_batch = BatchInfo.objects.create(
            inventory_item=self.item,
            batch_number="BATCH-EXPIRED",
            manufacture_date=date.today() - timedelta(days=60),
            expiry_date=date.today() - timedelta(days=1),
            received_quantity=10,
            current_quantity=10,
            supplier=self.supplier,
        )
        recalled_batch = BatchInfo.objects.create(
            inventory_item=self.item,
            batch_number="BATCH-RECALLED",
            manufacture_date=date.today() - timedelta(days=10),
            expiry_date=date.today() + timedelta(days=100),
            received_quantity=10,
            current_quantity=10,
            supplier=self.supplier,
            is_recalled=True,
        )
        for bad_batch in (expired_batch, recalled_batch):
            res = self.client.post(
                reverse("stocktransaction-list"),
                {
                    "inventory_item_id": str(self.item.inventory_item_id),
                    "batch_info_id": bad_batch.id,
                    "transaction_type": "OUT",
                    "quantity": 5,
                },
                format="json",
            )
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
            bad_batch.refresh_from_db()
            self.assertEqual(bad_batch.current_quantity, 10)

        self.item.refresh_from_db()
        self.assertEqual(self.item.current_stock, 50)
        self.assertEqual(StockTransaction.objects.count(), 0)

    def test_adjust_sets_stock_and_records_difference(self):
        res = self.client.post(
            reverse("stocktransaction-list"),
            {
                "inventory_item_id": str(self.item.inventory_item_id),
                "transaction_type": "ADJUST",
                "quantity": 38,
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["quantity"], 12)
        self.item.refresh_from_db()
        self.assertEqual(self.item.current_stock, 38)

    def test_complete_transfer_validates_status_and_creates_transaction(self):
        transfer = StockTransfer.objects.create(
            from_location="A1",
            to_location="B1",
            inventory_item=self.item,
            batch_info=self.batch,
            quantity=10,
            status="IN_TRANSIT",
        )
        url = reverse("stocktransfer-complete", kwargs={"pk": transfer.transfer_id})
        res = self.client.post(url)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, "COMPLETED")
        self.assertIsNotNone(transfer.completed_date)
        self.assertEqual(
            StockTransaction.objects.filter(
                transaction_type="TRANSFER", reference_number=str(transfer.transfer_id)
            ).count(),
            1,
        )

        # Completing an already COMPLETED or CANCELLED transfer is rejected
        self.assertEqual(self.client.post(url).status_code, status.HTTP_400_BAD_REQUEST)
        cancelled = StockTransfer.objects.create(
            from_location="A1",
            to_location="B1",
            inventory_item=self.item,
            quantity=5,
            status="CANCELLED",
        )
        self.assertEqual(
            self.client.post(
                reverse("stocktransfer-complete", kwargs={"pk": cancelled.transfer_id})
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_reconcile_count_updates_last_counted_and_adjusts_discrepancy(self):
        res = self.client.post(
            reverse("inventorycount-list"),
            {
                "inventory_item_id": str(self.item.inventory_item_id),
                "expected_quantity": 50,
                "actual_quantity": 45,
                "notes": "Cycle count",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["status"], "DISCREPANCY")
        self.assertEqual(res.data["discrepancy"], -5)
        self.item.refresh_from_db()
        self.assertEqual(self.item.current_stock, 45)
        self.assertIsNotNone(self.item.last_counted)
        self.assertEqual(
            StockTransaction.objects.filter(transaction_type="ADJUST", quantity=5).count(),
            1,
        )

    def test_service_rolls_back_atomically_on_batch_mismatch(self):
        other_med = Medication.objects.create(
            name="Other",
            generic_name="Other",
            dosage_form="TAB",
            strength="10mg",
            active_ingredient="Other",
            drug_code="NDC-OTHER",
            category=self.category,
        )
        other_item = InventoryItem.objects.create(
            medication=other_med,
            current_stock=10,
            minimum_threshold=1,
            maximum_capacity=50,
            reorder_point=5,
            reorder_quantity=10,
            shelf_location="C1",
            unit_cost="1.00",
            selling_price="2.00",
        )
        with self.assertRaises(Exception):
            services.record_transaction(
                inventory_item=other_item,
                batch_info=self.batch,
                transaction_type="IN",
                quantity=5,
                created_by=self.user,
            )
        other_item.refresh_from_db()
        self.batch.refresh_from_db()
        self.assertEqual(other_item.current_stock, 10)
        self.assertEqual(self.batch.current_quantity, 50)
        self.assertEqual(StockTransaction.objects.count(), 0)

    def test_current_stock_cannot_be_directly_overwritten_via_api(self):
        url = reverse(
            "inventoryitem-detail",
            kwargs={"pk": self.item.inventory_item_id},
        )
        self.client.patch(url, {"current_stock": 999}, format="json")
        self.client.put(
            url,
            {
                "medication_id": str(self.medication.medication_id),
                "current_stock": 999,
                "minimum_threshold": 10,
                "maximum_capacity": 200,
                "reorder_point": 20,
                "reorder_quantity": 50,
                "shelf_location": "A1",
                "unit_cost": "1.50",
                "selling_price": "2.50",
            },
            format="json",
        )
        self.item.refresh_from_db()
        self.assertEqual(self.item.current_stock, 50)

    def test_batch_current_quantity_cannot_be_directly_overwritten_via_api(self):
        url = reverse("batchinfo-detail", kwargs={"pk": self.batch.id})
        self.client.patch(url, {"current_quantity": 999}, format="json")
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.current_quantity, 50)

    def test_stock_transfer_status_is_read_only_on_create_and_patch(self):
        create_res = self.client.post(
            reverse("stocktransfer-list"),
            {
                "from_location": "A1",
                "to_location": "B1",
                "inventory_item_id": str(self.item.inventory_item_id),
                "quantity": 5,
                "status": "COMPLETED",
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(create_res.data["status"], "PENDING")

        detail_url = reverse(
            "stocktransfer-detail", kwargs={"pk": create_res.data["transfer_id"]}
        )
        patch_res = self.client.patch(detail_url, {"status": "COMPLETED"}, format="json")
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data["status"], "PENDING")

    def test_stock_transaction_cannot_be_edited_or_deleted(self):
        tx = StockTransaction.objects.create(
            inventory_item=self.item,
            batch_info=self.batch,
            transaction_type="IN",
            quantity=5,
            created_by=self.user,
        )
        url = reverse("stocktransaction-detail", kwargs={"pk": tx.id})
        self.assertEqual(
            self.client.put(
                url,
                {
                    "inventory_item_id": str(self.item.inventory_item_id),
                    "transaction_type": "IN",
                    "quantity": 100,
                },
                format="json",
            ).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        self.assertEqual(
            self.client.patch(url, {"quantity": 100}, format="json").status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        # Authenticate as ADMIN so DELETE passes role check and hits 405 Method Not Allowed
        admin = create_test_user(email="tx-admin@example.com", role="ADMIN")
        self.client.force_authenticate(user=admin)
        self.assertEqual(
            self.client.delete(url).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )


class InventoryDatabaseConstraintsTests(TestCase):
    """Verify PostgreSQL CheckConstraints reject invalid rows at the database level."""

    def setUp(self):
        self.user = create_test_user(email="constraints@example.com", role="ADMIN")
        self.category, self.medication, self.item, self.supplier = (
            create_base_inventory_fixtures()
        )

    def test_inventory_item_constraints(self):
        med2 = Medication.objects.create(
            name="Med2",
            generic_name="Med2",
            dosage_form="TAB",
            strength="10mg",
            active_ingredient="Med2",
            drug_code="NDC-CON-2",
            category=self.category,
        )
        # minimum_threshold > maximum_capacity
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                InventoryItem.objects.create(
                    medication=med2,
                    current_stock=0,
                    minimum_threshold=50,
                    maximum_capacity=20,
                    reorder_point=20,
                    reorder_quantity=5,
                    shelf_location="Z1",
                    unit_cost="1.00",
                    selling_price="2.00",
                )

        # reorder_point outside [minimum_threshold, maximum_capacity]
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                InventoryItem.objects.create(
                    medication=med2,
                    current_stock=0,
                    minimum_threshold=10,
                    maximum_capacity=50,
                    reorder_point=5,
                    reorder_quantity=5,
                    shelf_location="Z1",
                    unit_cost="1.00",
                    selling_price="2.00",
                )

        # negative unit_cost
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                InventoryItem.objects.create(
                    medication=med2,
                    current_stock=0,
                    minimum_threshold=10,
                    maximum_capacity=50,
                    reorder_point=20,
                    reorder_quantity=5,
                    shelf_location="Z1",
                    unit_cost="-1.00",
                    selling_price="2.00",
                )

    def test_batch_info_constraints(self):
        # received_quantity == 0
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                BatchInfo.objects.create(
                    inventory_item=self.item,
                    batch_number="BAD-RECV-0",
                    manufacture_date=date.today() - timedelta(days=10),
                    expiry_date=date.today() + timedelta(days=10),
                    received_quantity=0,
                    current_quantity=0,
                    supplier=self.supplier,
                )

        # current_quantity > received_quantity
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                BatchInfo.objects.create(
                    inventory_item=self.item,
                    batch_number="BAD-CURR-GT",
                    manufacture_date=date.today() - timedelta(days=10),
                    expiry_date=date.today() + timedelta(days=10),
                    received_quantity=10,
                    current_quantity=15,
                    supplier=self.supplier,
                )

        # expiry_date <= manufacture_date
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                BatchInfo.objects.create(
                    inventory_item=self.item,
                    batch_number="BAD-EXP-DATE",
                    manufacture_date=date.today(),
                    expiry_date=date.today(),
                    received_quantity=10,
                    current_quantity=0,
                    supplier=self.supplier,
                )

    def test_stock_transaction_and_transfer_constraints(self):
        # StockTransaction quantity <= 0
        for bad_qty in (0, -5):
            with self.assertRaises(IntegrityError):
                with transaction.atomic():
                    StockTransaction.objects.create(
                        inventory_item=self.item,
                        transaction_type="IN",
                        quantity=bad_qty,
                        created_by=self.user,
                    )

        # StockTransfer quantity < 1
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StockTransfer.objects.create(
                    from_location="A1",
                    to_location="B1",
                    inventory_item=self.item,
                    quantity=0,
                )


class InventoryStep5ValidationAndAlertsTests(APITestCase):
    """Tests for batch validation, expiry command, category cycles, alerts, and PENDING transfers."""

    def setUp(self):
        self.manager = create_test_user(email="step5-mgr@example.com", role="MANAGER")
        self.category, self.medication, self.item, self.supplier = (
            create_base_inventory_fixtures()
        )
        self.client.force_authenticate(user=self.manager)

    def test_batch_clean_rejects_current_quantity_gt_received_quantity(self):
        bad_batch = BatchInfo(
            inventory_item=self.item,
            batch_number="BATCH-GT",
            manufacture_date=date.today() - timedelta(days=10),
            expiry_date=date.today() + timedelta(days=100),
            received_quantity=10,
            current_quantity=15,
            supplier=self.supplier,
        )
        with self.assertRaises(DjangoValidationError):
            bad_batch.clean()

    def test_update_expired_batches_command_marks_past_expiry_batches(self):
        past_batch = BatchInfo.objects.create(
            inventory_item=self.item,
            batch_number="BATCH-PAST",
            manufacture_date=date.today() - timedelta(days=60),
            expiry_date=date.today() - timedelta(days=2),
            received_quantity=10,
            current_quantity=10,
            supplier=self.supplier,
        )
        # Simulate a batch that aged past expiry without being re-saved
        BatchInfo.objects.filter(pk=past_batch.pk).update(is_expired=False)
        past_batch.refresh_from_db()
        self.assertFalse(past_batch.is_expired)

        call_command("update_expired_batches")
        past_batch.refresh_from_db()
        self.assertTrue(past_batch.is_expired)

    def test_category_cycle_protection_and_descendant_level_cascading(self):
        a = Category.objects.create(name="A", code="CAT-A")
        b = Category.objects.create(name="B", code="CAT-B", parent_category=a)
        c = Category.objects.create(name="C", code="CAT-C", parent_category=b)
        self.assertEqual((a.level, b.level, c.level), (0, 1, 2))

        # Self-parenting rejected in clean() and API
        a.parent_category = a
        with self.assertRaises(DjangoValidationError):
            a.clean()
        a.refresh_from_db()

        self.assertEqual(
            self.client.patch(
                reverse("category-detail", kwargs={"pk": a.category_id}),
                {"parent_category": str(a.category_id)},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # 2-node cycle A -> B -> A rejected
        self.assertEqual(
            self.client.patch(
                reverse("category-detail", kwargs={"pk": a.category_id}),
                {"parent_category": str(b.category_id)},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # 3-node deep cycle A -> B -> C -> A rejected
        a.parent_category = c
        with self.assertRaises(DjangoValidationError):
            a.clean()
        a.refresh_from_db()
        self.assertEqual(
            self.client.patch(
                reverse("category-detail", kwargs={"pk": a.category_id}),
                {"parent_category": str(c.category_id)},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Reparenting B under a new root updates C's level automatically
        new_root = Category.objects.create(name="Root", code="CAT-ROOT")
        new_sub = Category.objects.create(name="Sub", code="CAT-SUB", parent_category=new_root)
        b.parent_category = new_sub
        b.save()
        b.refresh_from_db()
        c.refresh_from_db()
        self.assertEqual(b.level, 2)
        self.assertEqual(c.level, 3)

    def test_stock_alert_creation_deduplication_and_auto_resolve(self):
        # Drop stock from 50 -> 15 (<= reorder_point=20): creates 1 LOW_STOCK alert
        services.record_transaction(
            inventory_item=self.item,
            transaction_type="OUT",
            quantity=35,
            created_by=self.manager,
        )
        self.assertEqual(
            StockAlert.objects.filter(
                inventory_item=self.item, alert_type="LOW_STOCK", is_resolved=False
            ).count(),
            1,
        )

        # Another OUT keeping stock <= reorder_point (15 -> 10) must NOT duplicate LOW_STOCK
        services.record_transaction(
            inventory_item=self.item,
            transaction_type="OUT",
            quantity=5,
            created_by=self.manager,
        )
        self.assertEqual(
            StockAlert.objects.filter(
                inventory_item=self.item, alert_type="LOW_STOCK", is_resolved=False
            ).count(),
            1,
        )

        # Drop to 0: creates OUT_OF_STOCK and resolves LOW_STOCK
        services.record_transaction(
            inventory_item=self.item,
            transaction_type="OUT",
            quantity=10,
            created_by=self.manager,
        )
        self.assertEqual(
            StockAlert.objects.filter(
                inventory_item=self.item, alert_type="OUT_OF_STOCK", is_resolved=False
            ).count(),
            1,
        )
        self.assertEqual(
            StockAlert.objects.filter(
                inventory_item=self.item, alert_type="LOW_STOCK", is_resolved=False
            ).count(),
            0,
        )

        # Restock above reorder_point (0 -> 30): auto-resolves OUT_OF_STOCK
        services.record_transaction(
            inventory_item=self.item,
            transaction_type="IN",
            quantity=30,
            created_by=self.manager,
        )
        self.assertEqual(
            StockAlert.objects.filter(inventory_item=self.item, is_resolved=False).count(),
            0,
        )

    def test_expiring_soon_alert_created_and_auto_resolved_on_depletion(self):
        soon_batch = BatchInfo.objects.create(
            inventory_item=self.item,
            batch_number="BATCH-SOON",
            manufacture_date=date.today() - timedelta(days=30),
            expiry_date=date.today() + timedelta(days=30),
            received_quantity=20,
            current_quantity=0,
            supplier=self.supplier,
        )
        # IN 10 units triggers EXPIRING_SOON alert
        services.record_transaction(
            inventory_item=self.item,
            batch_info=soon_batch,
            transaction_type="IN",
            quantity=10,
            created_by=self.manager,
        )
        self.assertEqual(
            StockAlert.objects.filter(
                inventory_item=self.item,
                batch_info=soon_batch,
                alert_type="EXPIRING_SOON",
                is_resolved=False,
            ).count(),
            1,
        )

        # Depleting batch to 0 auto-resolves EXPIRING_SOON
        services.record_transaction(
            inventory_item=self.item,
            batch_info=soon_batch,
            transaction_type="OUT",
            quantity=10,
            created_by=self.manager,
        )
        self.assertEqual(
            StockAlert.objects.filter(
                inventory_item=self.item,
                batch_info=soon_batch,
                alert_type="EXPIRING_SOON",
                is_resolved=False,
            ).count(),
            0,
        )

    def test_pending_transfer_can_be_completed(self):
        transfer = StockTransfer.objects.create(
            from_location="A1",
            to_location="B1",
            inventory_item=self.item,
            quantity=5,
            status="PENDING",
        )
        res = self.client.post(
            reverse("stocktransfer-complete", kwargs={"pk": transfer.transfer_id})
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        transfer.refresh_from_db()
        self.assertEqual(transfer.status, "COMPLETED")

    @override_settings(DEBUG=False)
    def test_swagger_and_redoc_require_admin_when_debug_is_false(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(
            self.client.get(reverse("schema-swagger-ui")).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            self.client.get(reverse("schema")).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.client.force_authenticate(user=self.manager)
        self.assertEqual(
            self.client.get(reverse("schema-swagger-ui")).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.get(reverse("schema")).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        admin = create_test_user(email="swagger-admin@example.com", role="ADMIN")
        self.client.force_authenticate(user=admin)
        self.assertEqual(
            self.client.get(reverse("schema")).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.client.get(reverse("schema-swagger-ui")).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.client.get(reverse("schema-redoc")).status_code,
            status.HTTP_200_OK,
        )

    @override_settings(DEBUG=True)
    def test_swagger_is_public_when_debug_is_true(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(
            self.client.get(reverse("schema")).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.client.get(reverse("schema-swagger-ui")).status_code,
            status.HTTP_200_OK,
        )

    @override_settings(DEBUG=False)
    def test_openapi_schema_quality(self):
        admin = create_test_user(email="schema-admin@example.com", role="ADMIN")
        self.client.force_authenticate(user=admin)
        response = self.client.get(f"{reverse('schema')}?format=json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        schema = response.json()
        paths = schema.get("paths", {})
        self.assertTrue(paths)

        http_methods = {"get", "post", "put", "patch", "delete"}
        for path, methods in paths.items():
            seen_summaries = set()
            for method, operation in methods.items():
                if method not in http_methods:
                    continue
                summary = operation.get("summary", "")
                self.assertTrue(summary, f"Missing summary for {method.upper()} {path}")
                self.assertLess(len(summary), 60, f"Summary too long for {method.upper()} {path}: {summary}")
                self.assertFalse(summary.endswith("."), f"Summary ends with period: {summary}")
                self.assertNotIn(summary, seen_summaries, f"Duplicate summary on {path}: {summary}")
                seen_summaries.add(summary)
                self.assertTrue(operation.get("tags"), f"Missing tags for {method.upper()} {path}")

        security_schemes = schema.get("components", {}).get("securitySchemes", {})
        self.assertIn("jwtAuth", security_schemes)
        self.assertEqual(security_schemes["jwtAuth"].get("type"), "http")
        self.assertEqual(security_schemes["jwtAuth"].get("scheme"), "bearer")
        self.assertEqual(security_schemes["jwtAuth"].get("bearerFormat"), "JWT")

    def test_transactions_exceeding_batch_received_quantity_return_400(self):
        batch = BatchInfo.objects.create(
            inventory_item=self.item,
            batch_number="BATCH-CAP",
            manufacture_date=date.today() - timedelta(days=10),
            expiry_date=date.today() + timedelta(days=180),
            received_quantity=20,
            current_quantity=15,
            supplier=self.supplier,
        )
        for tx_type, qty in (("IN", 6), ("RETURN", 6), ("ADJUST", 25)):
            res = self.client.post(
                reverse("stocktransaction-list"),
                {
                    "inventory_item_id": str(self.item.inventory_item_id),
                    "batch_info_id": batch.id,
                    "transaction_type": tx_type,
                    "quantity": qty,
                },
                format="json",
            )
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn("quantity", res.data)

        batch.refresh_from_db()
        self.assertEqual(batch.current_quantity, 15)

    def test_invalid_inventory_item_thresholds_return_400(self):
        med2 = Medication.objects.create(
            name="ThreshMed",
            generic_name="ThreshMed",
            dosage_form="TAB",
            strength="10mg",
            active_ingredient="ThreshMed",
            drug_code="NDC-THRESH-1",
            category=self.category,
        )
        base_payload = {
            "medication_id": str(med2.medication_id),
            "minimum_threshold": 50,
            "maximum_capacity": 20,
            "reorder_point": 20,
            "reorder_quantity": 5,
            "shelf_location": "Z1",
            "unit_cost": "1.00",
            "selling_price": "2.00",
        }
        res_min_gt_max = self.client.post(
            reverse("inventoryitem-list"), base_payload, format="json"
        )
        self.assertEqual(res_min_gt_max.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("minimum_threshold", res_min_gt_max.data)

        res_reorder_low = self.client.post(
            reverse("inventoryitem-list"),
            {**base_payload, "minimum_threshold": 10, "maximum_capacity": 50, "reorder_point": 5},
            format="json",
        )
        self.assertEqual(res_reorder_low.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("reorder_point", res_reorder_low.data)

        res_reorder_high = self.client.post(
            reverse("inventoryitem-list"),
            {**base_payload, "minimum_threshold": 10, "maximum_capacity": 50, "reorder_point": 60},
            format="json",
        )
        self.assertEqual(res_reorder_high.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("reorder_point", res_reorder_high.data)

    def test_batch_expiry_date_equal_to_today_boundary(self):
        today_batch = BatchInfo.objects.create(
            inventory_item=self.item,
            batch_number="BATCH-TODAY",
            manufacture_date=date.today() - timedelta(days=30),
            expiry_date=date.today(),
            received_quantity=20,
            current_quantity=10,
            supplier=self.supplier,
        )
        self.assertFalse(today_batch.is_expired)
        # Dispensing on expiry_date == today is still allowed and creates EXPIRING_SOON alert
        res = self.client.post(
            reverse("stocktransaction-list"),
            {
                "inventory_item_id": str(self.item.inventory_item_id),
                "batch_info_id": today_batch.id,
                "transaction_type": "OUT",
                "quantity": 5,
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            StockAlert.objects.filter(
                inventory_item=self.item,
                batch_info=today_batch,
                alert_type="EXPIRING_SOON",
                is_resolved=False,
            ).count(),
            1,
        )

    def test_inventory_item_stock_status_integer_overstock_boundary(self):
        self.item.maximum_capacity = 10
        self.item.minimum_threshold = 2
        self.item.reorder_point = 3
        self.item.current_stock = 9
        self.assertEqual(self.item.stock_status, "OVERSTOCK")
        self.item.current_stock = 8
        self.assertEqual(self.item.stock_status, "NORMAL")

    def test_batch_expiry_before_manufacture_is_rejected(self):
        # Verify model clean() and API serializer both reject expiry_date <= manufacture_date
        bad_batch = BatchInfo(
            inventory_item=self.item,
            batch_number="BATCH-CLEAN-BAD",
            manufacture_date=date.today(),
            expiry_date=date.today() - timedelta(days=5),
            received_quantity=10,
            current_quantity=0,
            supplier=self.supplier,
        )
        with self.assertRaises(DjangoValidationError):
            bad_batch.clean()

        response = self.client.post(
            reverse("batchinfo-list"),
            {
                "inventory_item_id": str(self.item.inventory_item_id),
                "batch_number": "BATCH-BAD-DATE",
                "manufacture_date": date.today().isoformat(),
                "expiry_date": (date.today() - timedelta(days=5)).isoformat(),
                "received_quantity": 10,
                "current_quantity": 0,
                "supplier_id": str(self.supplier.supplier_id),
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
