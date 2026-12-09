"""Centralized drf-spectacular OpenAPI 3 schema definitions for PharmStock."""
from apps.authentication.serializers import (
    LogoutSerializer,
    MeSerializer,
    PasswordChangeSerializer,
    UserSerializer,
)
from apps.inventory.serializers import (
    InventoryCountSerializer,
    StockAlertSerializer,
    StockTransactionSerializer,
    StockTransferSerializer,
)
from apps.reports.serializers import ReportSerializer
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers

_UUID_ID_PARAM = OpenApiParameter('id', OpenApiTypes.UUID, OpenApiParameter.PATH)

HealthStatusSerializer = inline_serializer(
    name='HealthStatus',
    fields={'status': serializers.CharField()},
)

DetailMessageSerializer = inline_serializer(
    name='DetailMessage',
    fields={'detail': serializers.CharField()},
)

ErrorMessageSerializer = inline_serializer(
    name='ErrorMessage',
    fields={'error': serializers.CharField()},
)

AlertResolveRequestSerializer = inline_serializer(
    name='AlertResolveRequest',
    fields={'notes': serializers.CharField(required=False, default='Resolved via API.')},
)

TokenObtainPairResponseSerializer = inline_serializer(
    name='TokenObtainPairResponse',
    fields={
        'refresh': serializers.CharField(),
        'access': serializers.CharField(),
        'user': UserSerializer(),
    },
)

TokenRefreshResponseSerializer = inline_serializer(
    name='TokenRefreshResponse',
    fields={
        'access': serializers.CharField(),
        'refresh': serializers.CharField(required=False),
    },
)

HEALTH_SCHEMA = {
    'summary': 'Check service and database health',
    'description': (
        'Unauthenticated liveness and database connectivity check. '
        'Returns 200 when the database responds to SELECT 1, or 503 when unavailable.'
    ),
    'tags': ['Health'],
    'auth': [],
    'responses': {
        200: OpenApiResponse(response=HealthStatusSerializer, description='Service and database are healthy.'),
        503: OpenApiResponse(response=HealthStatusSerializer, description='Database connectivity check failed.'),
    },
}

TOKEN_OBTAIN_SCHEMA = {
    'summary': 'Log in and get JWT tokens',
    'description': (
        'Authenticate with email and password to obtain a short-lived JWT access token, '
        'a rotating refresh token, and the authenticated user payload. Rate-limited under the auth throttle.'
    ),
    'tags': ['Authentication'],
    'auth': [],
    'responses': {
        200: OpenApiResponse(
            response=TokenObtainPairResponseSerializer,
            description='JWT token pair and user details.',
        ),
        400: OpenApiResponse(description='Missing or malformed credentials.'),
        401: OpenApiResponse(
            response=DetailMessageSerializer,
            description='Invalid credentials or inactive account.',
        ),
        429: OpenApiResponse(response=DetailMessageSerializer, description='Auth rate limit exceeded.'),
    },
}

TOKEN_REFRESH_SCHEMA = {
    'summary': 'Refresh JWT access token',
    'description': (
        'Exchange a valid refresh token for a new access token and rotated refresh token, '
        'blacklisting the previous refresh token. Rejects deactivated accounts and is rate-limited.'
    ),
    'tags': ['Authentication'],
    'auth': [],
    'responses': {
        200: OpenApiResponse(
            response=TokenRefreshResponseSerializer,
            description='New access token and rotated refresh token.',
        ),
        400: OpenApiResponse(description='Missing refresh token.'),
        401: OpenApiResponse(
            response=DetailMessageSerializer,
            description='Invalid, expired, blacklisted token, or inactive user.',
        ),
        429: OpenApiResponse(response=DetailMessageSerializer, description='Auth rate limit exceeded.'),
    },
}

LOGOUT_SCHEMA = {
    'summary': 'Log out and revoke refresh token',
    'description': (
        'Blacklist the supplied refresh token belonging to the authenticated user so it cannot be reused. '
        'Returns 205 on success and 400 if the token is missing, invalid, expired, or belongs to another user.'
    ),
    'tags': ['Authentication'],
    'request': LogoutSerializer,
    'responses': {
        205: OpenApiResponse(description='Refresh token blacklisted; client should discard local tokens.'),
        400: OpenApiResponse(response=DetailMessageSerializer, description='Invalid, missing, or expired token.'),
        401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
        429: OpenApiResponse(response=DetailMessageSerializer, description='Auth rate limit exceeded.'),
    },
}

CURRENT_USER_SCHEMA = {
    'get': extend_schema(
        summary='Get my account details',
        description='Return the authenticated user account together with its nested profile.',
        tags=['Authentication'],
        responses={
            200: MeSerializer,
            401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
        },
    ),
    'patch': extend_schema(
        summary='Update my name and profile',
        description=(
            'Update first_name, last_name, and nested profile fields for the authenticated user. '
            'Role, is_active, is_staff, email, and username are read-only.'
        ),
        tags=['Authentication'],
        request=MeSerializer,
        responses={
            200: MeSerializer,
            400: OpenApiResponse(description='Validation error.'),
            401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
        },
    ),
}

PASSWORD_CHANGE_SCHEMA = {
    'summary': 'Change my password',
    'description': (
        'Validate old_password and AUTH_PASSWORD_VALIDATORS on new_password, update the user password, '
        'and blacklist all of the user\'s outstanding refresh tokens.'
    ),
    'tags': ['Authentication'],
    'request': PasswordChangeSerializer,
    'responses': {
        200: OpenApiResponse(response=DetailMessageSerializer, description='Password updated and tokens revoked.'),
        400: OpenApiResponse(description='Incorrect old password or weak new password.'),
        401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
    },
}

USER_SCHEMA = {
    'list': extend_schema(
        summary='List users (admin only)',
        description='Return all user accounts with nested profiles. Supports filtering by role and active status.',
        tags=['Users'],
    ),
    'create': extend_schema(
        summary='Create a user (admin only)',
        description='Create a new user account with password validation. Accounts are admin-provisioned.',
        tags=['Users'],
    ),
    'retrieve': extend_schema(
        summary='Retrieve a user (admin only)',
        parameters=[_UUID_ID_PARAM],
        tags=['Users'],
    ),
    'update': extend_schema(
        summary='Replace a user (admin only)',
        parameters=[_UUID_ID_PARAM],
        tags=['Users'],
    ),
    'partial_update': extend_schema(
        summary='Partially update a user (admin only)',
        parameters=[_UUID_ID_PARAM],
        tags=['Users'],
    ),
    'destroy': extend_schema(
        summary='Delete a user (admin only)',
        description=(
            'Delete a user account. Rejects deleting your own account or the last active ADMIN (400), '
            'and returns 409 if audit records reference the user (deactivate instead).'
        ),
        parameters=[_UUID_ID_PARAM],
        tags=['Users'],
        responses={
            204: OpenApiResponse(description='User deleted.'),
            400: OpenApiResponse(
                response=DetailMessageSerializer,
                description='Cannot delete own account or the last active ADMIN.',
            ),
            401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
            403: OpenApiResponse(response=DetailMessageSerializer, description='ADMIN role required.'),
            404: OpenApiResponse(response=DetailMessageSerializer, description='User not found.'),
            409: OpenApiResponse(
                response=DetailMessageSerializer,
                description='User is referenced by audit records; deactivate instead.',
            ),
        },
    ),
    'deactivate': extend_schema(
        summary='Deactivate a user (admin only)',
        description=(
            'Set is_active=False and blacklist all outstanding refresh tokens for the user. '
            'Rejects deactivating your own account or the last active ADMIN.'
        ),
        parameters=[_UUID_ID_PARAM],
        request=None,
        tags=['Users'],
        responses={
            200: UserSerializer,
            400: OpenApiResponse(
                response=DetailMessageSerializer,
                description='Cannot deactivate own account or the last active ADMIN.',
            ),
            401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
            403: OpenApiResponse(response=DetailMessageSerializer, description='ADMIN role required.'),
            404: OpenApiResponse(response=DetailMessageSerializer, description='User not found.'),
        },
    ),
    'reactivate': extend_schema(
        summary='Reactivate a user (admin only)',
        description='Set is_active=True so a previously deactivated user can authenticate again.',
        parameters=[_UUID_ID_PARAM],
        request=None,
        tags=['Users'],
        responses={
            200: UserSerializer,
            401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
            403: OpenApiResponse(response=DetailMessageSerializer, description='ADMIN role required.'),
            404: OpenApiResponse(response=DetailMessageSerializer, description='User not found.'),
        },
    ),
}

PROFILE_SCHEMA = {
    'list': extend_schema(
        summary='List user profiles',
        description='ADMIN users see all profiles; other authenticated users see only their own.',
        tags=['Profiles'],
    ),
    'retrieve': extend_schema(
        summary='Retrieve a user profile',
        parameters=[_UUID_ID_PARAM],
        tags=['Profiles'],
    ),
    'update': extend_schema(
        summary='Replace a user profile',
        parameters=[_UUID_ID_PARAM],
        tags=['Profiles'],
    ),
    'partial_update': extend_schema(
        summary='Partially update a user profile',
        parameters=[_UUID_ID_PARAM],
        tags=['Profiles'],
    ),
}

CATEGORY_SCHEMA = {
    'list': extend_schema(summary='List medication categories', tags=['Categories']),
    'create': extend_schema(summary='Create a category (admin or manager)', tags=['Categories']),
    'retrieve': extend_schema(summary='Retrieve a medication category', tags=['Categories']),
    'update': extend_schema(summary='Replace a category (admin or manager)', tags=['Categories']),
    'partial_update': extend_schema(
        summary='Partially update a category (admin or manager)',
        tags=['Categories'],
    ),
    'destroy': extend_schema(summary='Delete a category (admin only)', tags=['Categories']),
}

MEDICATION_SCHEMA = {
    'list': extend_schema(summary='List medications', tags=['Medications']),
    'create': extend_schema(summary='Create a medication (admin or manager)', tags=['Medications']),
    'retrieve': extend_schema(summary='Retrieve a medication', tags=['Medications']),
    'update': extend_schema(summary='Replace a medication (admin or manager)', tags=['Medications']),
    'partial_update': extend_schema(
        summary='Partially update a medication (admin or manager)',
        tags=['Medications'],
    ),
    'destroy': extend_schema(summary='Delete a medication (admin only)', tags=['Medications']),
}

INVENTORY_ITEM_SCHEMA = {
    'list': extend_schema(summary='List inventory items', tags=['Inventory']),
    'create': extend_schema(summary='Create an inventory item (admin or manager)', tags=['Inventory']),
    'retrieve': extend_schema(summary='Retrieve an inventory item', tags=['Inventory']),
    'update': extend_schema(summary='Replace an inventory item (admin or manager)', tags=['Inventory']),
    'partial_update': extend_schema(
        summary='Partially update an inventory item (admin or manager)',
        tags=['Inventory'],
    ),
    'destroy': extend_schema(summary='Delete an inventory item (admin only)', tags=['Inventory']),
}

BATCH_SCHEMA = {
    'list': extend_schema(summary='List medication batches', tags=['Batches']),
    'create': extend_schema(summary='Create a batch (admin, manager, pharmacist)', tags=['Batches']),
    'retrieve': extend_schema(summary='Retrieve a medication batch', tags=['Batches']),
    'update': extend_schema(summary='Replace a batch (admin, manager, pharmacist)', tags=['Batches']),
    'partial_update': extend_schema(
        summary='Partially update a batch (admin, manager, pharmacist)',
        tags=['Batches'],
    ),
    'destroy': extend_schema(summary='Delete a batch (admin only)', tags=['Batches']),
}

TRANSACTION_SCHEMA = {
    'list': extend_schema(
        summary='List stock transactions',
        description='List append-only stock movement audit records ordered newest first.',
        tags=['Transactions'],
    ),
    'create': extend_schema(
        summary='Record a stock transaction (admin, manager, pharmacist)',
        description=(
            'Atomically update stock levels under row-level locks and append an immutable audit record. '
            'Quantity must be positive: IN and RETURN add to stock (capped at batch received_quantity), '
            'OUT/EXPIRED/DAMAGED subtract (rejecting negative stock or expired/recalled batches on OUT), '
            'and ADJUST sets stock to the given count. Transactions cannot be edited or deleted.'
        ),
        tags=['Transactions'],
        responses={
            201: StockTransactionSerializer,
            400: OpenApiResponse(description='Invalid quantity, insufficient stock, or expired/recalled batch.'),
            401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
            403: OpenApiResponse(
                response=DetailMessageSerializer,
                description='ADMIN, MANAGER, or PHARMACIST role required.',
            ),
        },
    ),
    'retrieve': extend_schema(
        summary='Retrieve a stock transaction',
        tags=['Transactions'],
    ),
}

ALERT_SCHEMA = {
    'list': extend_schema(summary='List stock alerts', tags=['Alerts']),
    'create': extend_schema(summary='Create a stock alert (admin, manager, pharmacist)', tags=['Alerts']),
    'retrieve': extend_schema(summary='Retrieve a stock alert', tags=['Alerts']),
    'update': extend_schema(summary='Replace a stock alert (admin, manager, pharmacist)', tags=['Alerts']),
    'partial_update': extend_schema(
        summary='Partially update a stock alert (admin, manager, pharmacist)',
        tags=['Alerts'],
    ),
    'destroy': extend_schema(summary='Delete a stock alert (admin only)', tags=['Alerts']),
    'resolve': extend_schema(
        summary='Resolve a stock alert (admin, manager, pharmacist)',
        description=(
            'Mark an active alert as resolved, recording the resolving user, timestamp, and optional notes. '
            'Returns 400 if the alert is already resolved.'
        ),
        request=AlertResolveRequestSerializer,
        tags=['Alerts'],
        responses={
            200: StockAlertSerializer,
            400: OpenApiResponse(description='Alert is already resolved.'),
            401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
            403: OpenApiResponse(
                response=DetailMessageSerializer,
                description='ADMIN, MANAGER, or PHARMACIST role required.',
            ),
            404: OpenApiResponse(response=DetailMessageSerializer, description='Alert not found.'),
        },
    ),
}

TRANSFER_SCHEMA = {
    'list': extend_schema(summary='List stock transfers', tags=['Transfers']),
    'create': extend_schema(summary='Create a stock transfer (admin, manager, pharmacist)', tags=['Transfers']),
    'retrieve': extend_schema(summary='Retrieve a stock transfer', tags=['Transfers']),
    'update': extend_schema(summary='Replace a stock transfer (admin, manager, pharmacist)', tags=['Transfers']),
    'partial_update': extend_schema(
        summary='Partially update a transfer (admin, manager, pharmacist)',
        tags=['Transfers'],
    ),
    'destroy': extend_schema(summary='Delete a stock transfer (admin only)', tags=['Transfers']),
    'complete': extend_schema(
        summary='Complete a stock transfer (admin, manager, pharmacist)',
        description=(
            'Transition a PENDING or IN_TRANSIT transfer to COMPLETED inside a transaction and log '
            'a TRANSFER stock transaction. Rejects already completed or cancelled transfers.'
        ),
        request=None,
        tags=['Transfers'],
        responses={
            200: StockTransferSerializer,
            400: OpenApiResponse(description='Transfer is not in PENDING or IN_TRANSIT status.'),
            401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
            403: OpenApiResponse(
                response=DetailMessageSerializer,
                description='ADMIN, MANAGER, or PHARMACIST role required.',
            ),
            404: OpenApiResponse(response=DetailMessageSerializer, description='Transfer not found.'),
        },
    ),
}

COUNT_SCHEMA = {
    'list': extend_schema(summary='List inventory counts', tags=['Counts']),
    'create': extend_schema(
        summary='Record an inventory count (admin, manager, pharmacist)',
        description=(
            'Record a physical cycle count against the locked InventoryItem, update last_counted, '
            'and automatically reconcile any discrepancy with an ADJUST transaction.'
        ),
        tags=['Counts'],
        responses={
            201: InventoryCountSerializer,
            400: OpenApiResponse(description='Invalid count data.'),
            401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
            403: OpenApiResponse(
                response=DetailMessageSerializer,
                description='ADMIN, MANAGER, or PHARMACIST role required.',
            ),
        },
    ),
    'retrieve': extend_schema(summary='Retrieve an inventory count', tags=['Counts']),
    'update': extend_schema(summary='Replace an inventory count (admin, manager, pharmacist)', tags=['Counts']),
    'partial_update': extend_schema(
        summary='Partially update a count (admin, manager, pharmacist)',
        tags=['Counts'],
    ),
    'destroy': extend_schema(summary='Delete an inventory count (admin only)', tags=['Counts']),
}

SUPPLIER_SCHEMA = {
    'list': extend_schema(summary='List suppliers', tags=['Suppliers']),
    'create': extend_schema(summary='Create a supplier (admin or manager)', tags=['Suppliers']),
    'retrieve': extend_schema(summary='Retrieve a supplier', tags=['Suppliers']),
    'update': extend_schema(summary='Replace a supplier (admin or manager)', tags=['Suppliers']),
    'partial_update': extend_schema(
        summary='Partially update a supplier (admin or manager)',
        tags=['Suppliers'],
    ),
    'destroy': extend_schema(summary='Delete a supplier (admin only)', tags=['Suppliers']),
}

REPORT_SCHEMA = {
    'list': extend_schema(
        summary='List generated reports',
        description='ADMIN and MANAGER see all reports; PHARMACIST and STAFF see only their own.',
        tags=['Reports'],
    ),
    'create': extend_schema(
        summary='Generate a CSV report',
        description=(
            'Create and synchronously generate a CSV report, transitioning status from PENDING to '
            'COMPLETED (or FAILED on error). Validates start_date <= end_date when both are provided.'
        ),
        tags=['Reports'],
        responses={
            201: ReportSerializer,
            400: OpenApiResponse(description='Invalid report type or date range.'),
            401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
        },
    ),
    'retrieve': extend_schema(
        summary='Retrieve a generated report',
        description='Return report metadata. Non-admin/manager users can only retrieve their own reports.',
        tags=['Reports'],
    ),
    'download': extend_schema(
        summary='Download a report as CSV',
        description=(
            'Stream the generated CSV file as an attachment. ADMIN and MANAGER can download any report; '
            'PHARMACIST and STAFF can only download reports they generated.'
        ),
        tags=['Reports'],
        responses={
            (200, 'text/csv'): OpenApiResponse(
                response=OpenApiTypes.BINARY,
                description='Generated CSV report file attachment.',
            ),
            401: OpenApiResponse(response=DetailMessageSerializer, description='Authentication required.'),
            404: OpenApiResponse(
                response=ErrorMessageSerializer,
                description='Report not found, not accessible, or CSV file unavailable.',
            ),
        },
    ),
}
