"""
URL configuration for the authentication app.
"""
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import CurrentUserView, PasswordChangeView, UserProfileViewSet, UserViewSet
from .auth import CustomTokenObtainPairView, CustomTokenRefreshView, LogoutView



# Create a router and register our viewsets with it.
router = DefaultRouter()
router.register(r'users', UserViewSet, basename='user')
router.register(r'profiles', UserProfileViewSet, basename='userprofile')

# The API URLs are now determined automatically by the router.
urlpatterns = [
    path('', include(router.urls)),
    path('token/', CustomTokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('token/refresh/', CustomTokenRefreshView.as_view(), name='token_refresh'),
    path('logout/', LogoutView.as_view(), name='auth_logout'),
    path('me/', CurrentUserView.as_view(), name='auth_me'),
    path('password/change/', PasswordChangeView.as_view(), name='password_change'),
]
