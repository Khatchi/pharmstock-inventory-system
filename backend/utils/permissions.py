"""Role-based DRF permission classes for pharmstock."""
from django.conf import settings
from rest_framework import permissions


def _user_role(request):
    """Return the authenticated user's role, or None if unauthenticated."""
    if not request.user or not request.user.is_authenticated:
        return None
    return getattr(request.user, 'role', None)


class IsAdminRole(permissions.BasePermission):
    """Allow access only to users with role='ADMIN'."""

    def has_permission(self, request, view):
        return _user_role(request) == 'ADMIN'


class IsOwnerOrAdmin(permissions.BasePermission):
    """Allow object access to the owning user or users with role='ADMIN'."""

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if _user_role(request) == 'ADMIN':
            return True
        return getattr(obj, 'user', None) == request.user


class RoleBasedPermission(permissions.BasePermission):
    """
    Allow read-only access to any authenticated user, DELETE to ADMIN only,
    and write operations (POST/PUT/PATCH) to configured roles.
    """
    write_roles = ('ADMIN', 'MANAGER')

    def has_permission(self, request, view):
        role = _user_role(request)
        if role is None:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        if request.method == 'DELETE':
            return role == 'ADMIN'
        return role in self.write_roles


class IsAdminOrManagerWrite(RoleBasedPermission):
    """Allow read to all authenticated users, write to ADMIN/MANAGER, delete to ADMIN."""
    write_roles = ('ADMIN', 'MANAGER')


class IsPharmacyStaffWrite(RoleBasedPermission):
    """Allow read to all authenticated users, write to ADMIN/MANAGER/PHARMACIST, delete to ADMIN."""
    write_roles = ('ADMIN', 'MANAGER', 'PHARMACIST')


class IsDebugOrAdminRole(permissions.BasePermission):
    """Allow access when DEBUG is True; otherwise require role='ADMIN'."""

    def has_permission(self, request, view):
        if settings.DEBUG:
            return True
        return _user_role(request) == 'ADMIN'
