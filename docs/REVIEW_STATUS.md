# Review Status

Final status of every finding from the initial codebase review after completing Steps 1–7.

## High Severity

| ID | Finding | Status | Proof |
|----|---------|--------|-------|
| H1 | Stock movements, transfers, and counts do not update inventory/batch quantities; `current_stock` writable; transactions editable/deletable | **Fixed** | [backend/apps/inventory/services.py](backend/apps/inventory/services.py), [backend/apps/inventory/serializers.py](backend/apps/inventory/serializers.py#L77-L189), [backend/apps/inventory/views.py](backend/apps/inventory/views.py#L75-L88) |
| H2 | No concurrency control or database constraints preventing negative/inconsistent stock | **Partly fixed** | `transaction.atomic()`, `select_for_update()`, and `F()` implemented in [backend/apps/inventory/services.py](backend/apps/inventory/services.py); 15 DB `CheckConstraint`s added in [backend/apps/inventory/models.py](backend/apps/inventory/models.py#L208-L490) and migration `0002`. *(Note: `InventoryItem.current_stock` vs. `sum(BatchInfo.current_quantity)` cross-table reconciliation is not enforced at DB level.)* |
| H3 | `DEBUG = env('DEBUG')` parsed as string (always truthy when `'False'`) | **Fixed** | [backend/pharmstock/settings.py](backend/pharmstock/settings.py#L33) (`DEBUG = env.bool('DEBUG', default=False)`) |
| H4 | Role-based access control unenforced across business endpoints; `UserViewSet` checked `is_staff` instead of `role` | **Fixed** | [backend/utils/permissions.py](backend/utils/permissions.py), [backend/apps/authentication/views.py](backend/apps/authentication/views.py#L26), [backend/apps/inventory/views.py](backend/apps/inventory/views.py#L34-L163), [backend/apps/suppliers/views.py](backend/apps/suppliers/views.py#L26), [backend/apps/reports/views.py](backend/apps/reports/views.py#L54-L61) |
| H5 | `UserProfileViewSet` allows `POST` (`IntegrityError`) and `DELETE` | **Fixed** | [backend/apps/authentication/views.py](backend/apps/authentication/views.py#L39-L60) (`RetrieveModelMixin`, `UpdateModelMixin`, `ListModelMixin`, `GenericViewSet` + `IsOwnerOrAdmin`) |

## Medium Severity

| ID | Finding | Status | Proof |
|----|---------|--------|-------|
| M1 | `BatchInfo` expiry tracking and validation gaps | **Fixed** | `BatchInfo.clean()` in [backend/apps/inventory/models.py](backend/apps/inventory/models.py#L326-L339), `BatchInfoSerializer.validate()` in [backend/apps/inventory/serializers.py](backend/apps/inventory/serializers.py#L114-L139), `_validate_batch_for_outbound()` in [backend/apps/inventory/services.py](backend/apps/inventory/services.py#L101-L106), and [backend/apps/inventory/management/commands/update_expired_batches.py](backend/apps/inventory/management/commands/update_expired_batches.py) |
| M2 | Report generation unimplemented; `status` client-writable; `start_date > end_date` allowed | **Fixed** | [backend/apps/reports/services.py](backend/apps/reports/services.py), [backend/apps/reports/serializers.py](backend/apps/reports/serializers.py#L25-L36), [backend/apps/reports/views.py](backend/apps/reports/views.py#L63-L66) *(4 of 6 report types implemented as CSV; unsupported types fail safely with `status='FAILED'`)* |
| M3 | `StockAlert` automation missing; `StockTransfer.complete` lacked state-transition validation | **Fixed** | `_sync_stock_alerts()` and `complete_transfer()` in [backend/apps/inventory/services.py](backend/apps/inventory/services.py#L41-L99) |
| M4 | Unbounded loop in `Category._get_level()` and stale descendant levels | **Fixed** | `Category.clean()`, `_get_level()`, and `_update_descendant_levels()` in [backend/apps/inventory/models.py](backend/apps/inventory/models.py#L115-L157); `CategorySerializer.validate()` in [backend/apps/inventory/serializers.py](backend/apps/inventory/serializers.py#L57-L73) |
| M5 | Incomplete settings (`corsheaders`, `authtoken`, `SIMPLE_JWT` 1-day lifetime, media serving) | **Fixed** | [backend/pharmstock/settings.py](backend/pharmstock/settings.py#L49-L80) (`corsheaders`, `TokenAuthentication` removed), [L177-L187](backend/pharmstock/settings.py#L177-L187) (`ACCESS_TOKEN_LIFETIME=30m`, `CORS_ALLOWED_ORIGINS`), [backend/pharmstock/urls.py](backend/pharmstock/urls.py#L45-L46) (`DEBUG` media serving) |
| M6 | No database migrations in repository | **Fixed** | `0001_initial.py` generated for `suppliers`, `inventory`, `reports` and `0002_batchinfo_batch_current_quantity_gte_0_and_more.py` for `inventory` |
| M7 | Swagger/OpenAPI endpoints publicly accessible (`AllowAny`) | **Fixed** | `IsDebugOrAdminRole` in [backend/utils/permissions.py](backend/utils/permissions.py#L47-L53) and [backend/pharmstock/urls.py](backend/pharmstock/urls.py#L24-L25) |

## Low Severity

| ID | Finding | Status | Proof |
|----|---------|--------|-------|
| L1 | `InventoryItem.stock_status` mixes `int`/`float` and lacked threshold ordering validation | **Partly fixed** | Threshold ordering (`minimum_threshold <= reorder_point <= maximum_capacity`) enforced via DB `CheckConstraint`s in [backend/apps/inventory/models.py](backend/apps/inventory/models.py#L229-L239); `stock_status` still uses `self.maximum_capacity * 0.9` ([L263](backend/apps/inventory/models.py#L263)) |
| L2 | `UserProfile` `post_save` signal re-saves profile on every `User.save()` | **Fixed** | [backend/apps/authentication/models.py](backend/apps/authentication/models.py#L115-L119) |
| L3 | Invalid `-` prefix in `ordering_fields` across viewsets | **Fixed** | [backend/apps/inventory/views.py](backend/apps/inventory/views.py#L87-L159), [backend/apps/reports/views.py](backend/apps/reports/views.py#L51-L52) |
| L4 | Missing `swagger_fake_view` guard in `UserProfileViewSet.get_queryset()` | **Fixed** | [backend/apps/authentication/views.py](backend/apps/authentication/views.py#L53-L54) |
| L5 | Dead/empty files, unused dependencies, stray assets, and placeholder comments | **Partly fixed** | Deleted `backend/utils/pagination.py` and `backend/profile_pics/BlinkShot1.png`; removed `pytz` from [backend/requirements.txt](backend/requirements.txt) and commented-out placeholders in backend; **29** empty placeholder files remain in `frontend/` (out of scope) |
