"""API tests for the inventory app."""
import unittest
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.inventory.models import (
    BatchInfo, Category, InventoryItem, Medication, StockAlert, StockTransaction, StockTransfer,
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
            received_quantity=50,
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
                "current_stock": 25,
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

        list_res = self.client.get(reverse("inventoryitem-list"))
        self.assertEqual(list_res.status_code, status.HTTP_200_OK)
        self.assertEqual(list_res.data["count"], 2)

    def test_create_and_list_batch(self):
        self.client.force_authenticate(user=self.pharmacist)
        create_res = self.client.post(
            reverse("batchinfo-list"),
            {
                "inventory_item_id": str(self.item.inventory_item_id),
                "batch_number": "BATCH-002",
                "manufacture_date": (date.today() - timedelta(days=10)).isoformat(),
                "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
                "received_quantity": 20,
                "current_quantity": 20,
                "supplier_id": str(self.supplier.supplier_id),
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)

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

        # Allowed: transactions, counts, transfers, resolve alerts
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
        resolve_res = self.client.post(reverse("stockalert-resolve", kwargs={"pk": self.alert.id}))
        self.assertEqual(tx_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(count_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(transfer_res.status_code, status.HTTP_200_OK)
        self.assertEqual(resolve_res.status_code, status.HTTP_200_OK)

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
            received_quantity=50,
            current_quantity=50,
            supplier=self.supplier,
        )
        self.client.force_authenticate(user=self.user)

    @unittest.expectedFailure
    def test_stock_in_transaction_updates_stock_and_batch(self):
        # Finding H1: StockTransaction IN does not update InventoryItem.current_stock or BatchInfo.current_quantity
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

    @unittest.expectedFailure
    def test_stock_out_exceeding_stock_is_rejected(self):
        # Findings H1 & H2: StockTransaction OUT exceeding current_stock is not rejected
        response = self.client.post(
            reverse("stocktransaction-list"),
            {
                "inventory_item_id": str(self.item.inventory_item_id),
                "batch_info_id": self.batch.id,
                "transaction_type": "OUT",
                "quantity": -999,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    @unittest.expectedFailure
    def test_current_stock_cannot_be_directly_overwritten_via_api(self):
        # Finding H1: InventoryItem.current_stock is writable via API, bypassing StockTransaction
        url = reverse(
            "inventoryitem-detail",
            kwargs={"pk": self.item.inventory_item_id},
        )
        self.client.patch(url, {"current_stock": 999}, format="json")
        self.item.refresh_from_db()
        self.assertEqual(self.item.current_stock, 50)

    @unittest.expectedFailure
    def test_stock_transaction_cannot_be_deleted(self):
        # Finding H1: StockTransactionViewSet allows DELETE on audit trail records
        tx = StockTransaction.objects.create(
            inventory_item=self.item,
            batch_info=self.batch,
            transaction_type="IN",
            quantity=5,
            created_by=self.user,
        )
        url = reverse("stocktransaction-detail", kwargs={"pk": tx.id})
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    @unittest.expectedFailure
    def test_batch_expiry_before_manufacture_is_rejected(self):
        # Finding M1: BatchInfo allows expiry_date <= manufacture_date
        response = self.client.post(
            reverse("batchinfo-list"),
            {
                "inventory_item_id": str(self.item.inventory_item_id),
                "batch_number": "BATCH-BAD-DATE",
                "manufacture_date": date.today().isoformat(),
                "expiry_date": (date.today() - timedelta(days=5)).isoformat(),
                "received_quantity": 10,
                "current_quantity": 10,
                "supplier_id": str(self.supplier.supplier_id),
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
