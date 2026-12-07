"""
Views for the authentication app.

This module provides the viewsets for the User and UserProfile models,
incorporating DRF best practices such as query optimization, filtering,
and searching to ensure efficient and secure data handling.
"""
from rest_framework import viewsets, permissions, filters, mixins
from django_filters.rest_framework import DjangoFilterBackend

from .models import User, UserProfile
from .serializers import UserSerializer, UserProfileSerializer
from utils.permissions import IsAdminRole, IsOwnerOrAdmin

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
