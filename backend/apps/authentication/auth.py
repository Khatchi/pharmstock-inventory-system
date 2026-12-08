"""
Authentication views and serializers for JWT.
"""
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.authentication.serializers import UserSerializer


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    """
    Custom token obtain pair serializer to add extra user data to the token.
    """
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)

        # Add custom claims
        token['user_id'] = str(user.user_id)
        token['role'] = user.role
        
        return token

    def validate(self, attrs):
        """
        Validate the token and add user data to the response.
        """
        data = super().validate(attrs)
        
        # Add user data to the response
        data['user'] = UserSerializer(self.user).data
        
        return data


class CustomTokenObtainPairView(TokenObtainPairView):
    """
    Custom token obtain pair view to use the custom serializer and auth throttling.
    """
    serializer_class = CustomTokenObtainPairSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'


class CustomTokenRefreshView(TokenRefreshView):
    """
    Custom token refresh view with auth throttling.
    """
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'
