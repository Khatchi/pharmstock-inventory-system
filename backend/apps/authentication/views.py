"""
Views for the authentication app.

This module provides the viewsets for the User and UserProfile models,
incorporating DRF best practices such as query optimization, filtering,
and searching to ensure efficient and secure data handling.
"""
from django.db.models.deletion import ProtectedError
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, mixins, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from utils.permissions import IsAdminRole, IsOwnerOrAdmin

from .models import User, UserProfile
from .serializers import (
    MeSerializer,
    PasswordChangeSerializer,
    UserProfileSerializer,
    UserSerializer,
)


def _blacklist_user_tokens(user):
    """Blacklist all outstanding refresh tokens belonging to `user`."""
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)


def _check_admin_self_and_last_admin(request_user, target_user, action_label):
    """Return an error Response if the action targets self or the last active ADMIN."""
    if target_user.pk == request_user.pk:
        return Response(
            {'detail': f'You cannot {action_label} your own account.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if target_user.role == 'ADMIN' and target_user.is_active:
        has_other_active_admin = (
            User.objects.filter(role='ADMIN', is_active=True)
            .exclude(pk=target_user.pk)
            .exists()
        )
        if not has_other_active_admin:
            return Response(
                {'detail': f'Cannot {action_label} the last active ADMIN.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
    return None

class UserViewSet(viewsets.ModelViewSet):
    """
    API endpoint for viewing and managing users.

    Provides full CRUD functionality for users. Includes filtering by role
    and active status, searching by name and email, and ordering.
    Querysets are optimized using `select_related` to fetch user profiles
    efficiently.
    """
    serializer_class = UserSerializer
    permission_classes = [IsAdminRole]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['role', 'is_active']
    search_fields = ['first_name', 'last_name', 'email']
    ordering_fields = ['email', 'first_name', 'last_name', 'date_joined']

    def get_queryset(self):
        """
        Optimize queryset by pre-fetching related user profiles.
        """
        return User.objects.all().select_related('profile').order_by('-date_joined')

    def destroy(self, request, *args, **kwargs):
        """Delete a user unless protected by self/last-admin rules or audit history."""
        target = self.get_object()
        error_response = _check_admin_self_and_last_admin(request.user, target, 'delete')
        if error_response is not None:
            return error_response
        try:
            target.delete()
        except ProtectedError:
            return Response(
                {'detail': 'Cannot delete user with existing audit records. Deactivate the account instead.'},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'])
    def deactivate(self, request, pk=None):
        """Deactivate a user account and revoke all outstanding refresh tokens."""
        target = self.get_object()
        error_response = _check_admin_self_and_last_admin(request.user, target, 'deactivate')
        if error_response is not None:
            return error_response
        if target.is_active:
            target.is_active = False
            target.save(update_fields=['is_active'])
        _blacklist_user_tokens(target)
        return Response(self.get_serializer(target).data)

    @action(detail=True, methods=['post'])
    def reactivate(self, request, pk=None):
        """Reactivate a previously deactivated user account."""
        target = self.get_object()
        if not target.is_active:
            target.is_active = True
            target.save(update_fields=['is_active'])
        return Response(self.get_serializer(target).data)


class CurrentUserView(generics.RetrieveUpdateAPIView):
    """Retrieve or update the currently authenticated user's name and profile."""
    serializer_class = MeSerializer
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ['get', 'patch', 'head', 'options']

    def get_object(self):
        return User.objects.select_related('profile').get(pk=self.request.user.pk)


class PasswordChangeView(APIView):
    """Allow an authenticated user to change their own password and revoke old tokens."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = PasswordChangeSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        request.user.set_password(serializer.validated_data['new_password'])
        request.user.save(update_fields=['password'])
        _blacklist_user_tokens(request.user)
        return Response({'detail': 'Password updated successfully.'}, status=status.HTTP_200_OK)


class UserProfileViewSet(mixins.RetrieveModelMixin,
                         mixins.UpdateModelMixin,
                         mixins.ListModelMixin,
                         viewsets.GenericViewSet):
    """
    API endpoint for viewing and managing user profiles.

    Allows users to view and edit their own profiles. Administrators can
    access all profiles. Profiles are auto-created with users and cannot
    be created or deleted directly.
    """
    serializer_class = UserProfileSerializer
    permission_classes = [permissions.IsAuthenticated, IsOwnerOrAdmin]

    def get_queryset(self):
        """
        Restricts the returned profiles to the currently authenticated user,
        unless the user has role='ADMIN', who can see all profiles.
        """
        if getattr(self, 'swagger_fake_view', False):
            return UserProfile.objects.none()
        user = self.request.user
        if getattr(user, 'role', None) == 'ADMIN':
            return UserProfile.objects.all().select_related('user')
        return UserProfile.objects.filter(user=user).select_related('user')
